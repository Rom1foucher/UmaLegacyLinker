"""Read-only extraction of the image assets already installed with Umamusume."""

from __future__ import annotations

import io
import importlib
import json
import re
import sqlite3
import struct
import sys
import types
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from uma_legacy_linker.local_image_paths import local_game_image_path


LogCallback = Callable[[str], None]
ProgressCallback = Callable[[int, str], None]

# Region key constants follow the public UmaExporter decryptor reference in THIRD_PARTY.md.
ASSET_BASE_KEYS_JP = bytes(
    [0x53, 0x2B, 0x46, 0x31, 0xE4, 0xA7, 0xB9, 0x47, 0x3E, 0x7C, 0xFB]
)
ASSET_BASE_KEYS_GLOBAL = bytes(
    [
        0x36, 0x23, 0x6B, 0x4C, 0x2A, 0x39, 0x21, 0x75, 0x52, 0x26, 0x32,
        0x76, 0x25, 0x50, 0x3F, 0x35, 0x5D, 0x77, 0x58, 0x6D, 0x40, 0x71,
        0x38, 0x5E, 0x4C, 0x31, 0x28, 0x74, 0x29, 0x59, 0x37, 0x24, 0x53,
    ]
)
DATABASE_BASE_KEY = bytes(
    [
        0xF1, 0x70, 0xCE, 0xA4, 0xDF, 0xCE, 0xA3, 0xE1,
        0xA5, 0xD8, 0xC7, 0x0B, 0xD1, 0x00, 0x00, 0x00,
    ]
)
DATABASE_KEYS = {
    "jp": bytes(
        [
            0x6D, 0x5B, 0x65, 0x33, 0x63, 0x36, 0x63, 0x25,
            0x54, 0x71, 0x2D, 0x73, 0x50, 0x53, 0x63, 0x38,
            0x6D, 0x34, 0x37, 0x7B, 0x35, 0x63, 0x70, 0x23,
            0x37, 0x34, 0x53, 0x29, 0x73, 0x43, 0x36, 0x33,
        ]
    ),
    "global": ASSET_BASE_KEYS_GLOBAL,
}
LOCAL_IMAGE_MANIFEST_VERSION = 2


class LocalGameImageError(RuntimeError):
    """The local game installation could not supply image assets."""


@dataclass(frozen=True)
class LocalGameImagesResult:
    extracted_count: int
    missing_count: int
    bundle_count: int
    warnings: tuple[str, ...] = ()


@dataclass(frozen=True)
class LocalGameImagesStatus:
    state: str
    extracted_count: int = 0
    missing_count: int = 0


@dataclass(frozen=True)
class _MetaResource:
    name: str
    content_hash: str
    key: int


@dataclass
class _BundleJob:
    resource: _MetaResource
    targets: dict[str, list[tuple[str, int]]] = field(default_factory=dict)


def _database_key(region: str) -> bytes:
    raw = DATABASE_KEYS[region]
    return bytes(value ^ DATABASE_BASE_KEY[index % 13] for index, value in enumerate(raw))


def _game_data_root(master_path: Path) -> Path:
    for candidate in master_path.expanduser().resolve().parents:
        if (candidate / "meta").is_file() and (candidate / "dat").is_dir():
            return candidate
    raise LocalGameImageError(
        "Impossible de trouver les dossiers meta et dat à partir du master.mdb sélectionné. "
        "Sélectionne le master.mdb de l’installation locale du jeu."
    )


def _source_signature(master_path: str | Path) -> dict[str, dict[str, int | str]]:
    selected_master = Path(master_path).expanduser()
    if not selected_master.is_file():
        raise LocalGameImageError("Le master.mdb sélectionné n’existe plus.")
    data_root = _game_data_root(selected_master)
    paths = {"master": selected_master, "meta": data_root / "meta"}
    signature: dict[str, dict[str, int | str]] = {}
    for label, path in paths.items():
        try:
            stat = path.stat()
            signature[label] = {
                "path": str(path.resolve()),
                "size": stat.st_size,
                "modified_ns": stat.st_mtime_ns,
            }
        except OSError as exc:
            raise LocalGameImageError(
                f"Impossible de vérifier le fichier local {path.name} : {exc}"
            ) from exc
    return signature


def _manifest_path(cache_dir: str | Path) -> Path:
    return Path(cache_dir).expanduser() / "local-game" / "manifest.json"


def _cached_image_count(cache_dir: str | Path) -> int:
    image_dir = Path(cache_dir).expanduser() / "local-game"
    if not image_dir.is_dir():
        return 0
    try:
        return sum(1 for path in image_dir.glob("*.png") if path.is_file())
    except OSError:
        return 0


def _write_manifest(
    cache_dir: str | Path,
    source: dict[str, dict[str, int | str]],
    result: LocalGameImagesResult,
    logger: LogCallback,
) -> None:
    path = _manifest_path(cache_dir)
    payload = {
        "version": LOCAL_IMAGE_MANIFEST_VERSION,
        "source": source,
        "extracted_count": result.extracted_count,
        "missing_count": result.missing_count,
        "bundle_count": result.bundle_count,
    }
    temporary = path.with_suffix(".tmp")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        temporary.replace(path)
    except OSError as exc:
        logger(f"État des visuels locaux non mémorisé : {exc}")


def local_game_image_status(
    master_path: str | Path, cache_dir: str | Path
) -> LocalGameImagesStatus:
    """Compare two local file stats with the last extraction manifest.

    This check is intentionally cheap: it does not open the encrypted meta
    database or scan any asset bundles.
    """

    try:
        source = _source_signature(master_path)
    except (LocalGameImageError, OSError):
        return LocalGameImagesStatus("unavailable")

    try:
        manifest = json.loads(_manifest_path(cache_dir).read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        return LocalGameImagesStatus("not_prepared")
    if (
        not isinstance(manifest, dict)
        or manifest.get("version") != LOCAL_IMAGE_MANIFEST_VERSION
    ):
        return LocalGameImagesStatus("not_prepared")

    try:
        extracted_count = max(0, int(manifest.get("extracted_count", 0) or 0))
        missing_count = max(0, int(manifest.get("missing_count", 0) or 0))
    except (TypeError, ValueError):
        return LocalGameImagesStatus("not_prepared")
    if manifest.get("source") != source:
        return LocalGameImagesStatus("updated", extracted_count, missing_count)
    cached_count = _cached_image_count(cache_dir)
    if cached_count < extracted_count:
        return LocalGameImagesStatus(
            "cache_missing",
            extracted_count,
            extracted_count - cached_count,
        )
    if missing_count:
        return LocalGameImagesStatus("incomplete", extracted_count, missing_count)
    return LocalGameImagesStatus("ready", extracted_count, 0)


def _open_meta(meta_path: Path):
    try:
        import apsw
    except ImportError as exc:
        raise LocalGameImageError(
            "Le lecteur SQLite3MC requis pour lire meta n’est pas installé dans cette version de l’application."
        ) from exc

    for region in ("global", "jp"):
        connection = None
        try:
            connection = apsw.Connection(
                str(meta_path),
                flags=apsw.SQLITE_OPEN_READONLY | apsw.SQLITE_OPEN_URI,
            )
            connection.pragma("cipher", "chacha20")
            connection.pragma("cipher_page_size", 4096)
            connection.pragma("hexkey", _database_key(region).hex())
            connection.execute("SELECT n, h, e FROM a LIMIT 1").fetchone()
            return connection, region
        except Exception as exc:
            if connection is not None:
                try:
                    connection.close()
                except Exception:
                    pass
    raise LocalGameImageError(
        "Impossible de lire le catalogue meta avec les clés Global et JP. "
        "Mets à jour les fichiers locaux du jeu puis réessaie."
    )


def _build_asset_index(connection) -> dict[str, list[_MetaResource]]:
    """Read matching meta rows in one pass instead of rescanning the DB per ID."""

    rows = connection.execute(
        "SELECT n, h, e FROM a WHERE "
        "instr(lower(n), 'chara_stand_') > 0 OR "
        "instr(lower(n), 'utx_ico_skill_') > 0 OR "
        "instr(lower(n), 'tex_race_rt_') > 0"
    )
    asset_index: dict[str, list[_MetaResource]] = {}
    stem_pattern = re.compile(
        r"chara_stand_\d+_\d+|utx_ico_skill_\d+|tex_race_rt_\d+",
        re.IGNORECASE,
    )
    for name, content_hash, key in rows:
        if name is None or content_hash is None or key is None:
            continue
        resource = _MetaResource(str(name), str(content_hash), int(key))
        for match in stem_pattern.finditer(resource.name):
            asset_index.setdefault(match.group(0).casefold(), []).append(resource)
    return asset_index


def _best_asset_record(
    asset_index: dict[str, list[_MetaResource]],
    stem: str,
) -> tuple[str, _MetaResource] | None:
    records = [
        (stem.casefold(), resource)
        for resource in asset_index.get(stem.casefold(), ())
    ]
    if not records:
        return None
    records.sort(
        key=lambda item: (len(item[1].name), item[1].name.casefold(), item[0])
    )
    return records[0]


def _normalize_costume_name(value: object) -> str:
    name = unicodedata.normalize("NFKC", str(value or "")).strip()
    if name.startswith("[") and name.endswith("]"):
        name = name[1:-1].strip()
    return " ".join(name.split()).casefold()


def _register(
    jobs: dict[tuple[str, int], _BundleJob],
    resource: _MetaResource,
    expected_name: str,
    kind: str,
    asset_id: int,
) -> None:
    key = (resource.content_hash, resource.key)
    job = jobs.setdefault(key, _BundleJob(resource))
    target = (kind, asset_id)
    job.targets.setdefault(expected_name, [])
    if target not in job.targets[expected_name]:
        job.targets[expected_name].append(target)


def _build_bundle_jobs(master_path: Path, connection) -> tuple[dict, int, list[str]]:
    try:
        master = sqlite3.connect(
            f"file:{master_path.resolve().as_posix()}?mode=ro", uri=True
        )
        master.row_factory = sqlite3.Row
    except sqlite3.Error as exc:
        raise LocalGameImageError(
            f"Impossible d’ouvrir master.mdb en lecture seule : {exc}"
        ) from exc

    jobs: dict[tuple[str, int], _BundleJob] = {}
    missing_count = 0
    warnings: list[str] = []

    def missing(label: str) -> None:
        nonlocal missing_count
        missing_count += 1
        if len(warnings) < 8:
            warnings.append(label)

    try:
        asset_index = _build_asset_index(connection)
        cards = list(
            master.execute(
                "SELECT card.id, card.chara_id, costume.text AS costume_name "
                "FROM card_data AS card "
                "LEFT JOIN text_data AS costume "
                "ON costume.category = 5 AND costume.\"index\" = card.id "
                "ORDER BY card.id"
            )
        )
        dress_ids_by_costume: dict[tuple[int, str], list[int]] = {}
        try:
            # Card IDs and 3D dress IDs diverge for some alts. Category 5
            # names the card costume; category 14 names the corresponding
            # dress_data row used in chara_stand_{chara_id}_{dress_id}.
            dresses = master.execute(
                "SELECT dress.id, dress.chara_id, costume.text AS costume_name "
                "FROM dress_data AS dress "
                "JOIN text_data AS costume "
                "ON costume.category = 14 AND costume.\"index\" = dress.id "
                "ORDER BY dress.id"
            )
            for row in dresses:
                key = (
                    int(row["chara_id"]),
                    _normalize_costume_name(row["costume_name"]),
                )
                if key[1]:
                    dress_ids_by_costume.setdefault(key, []).append(int(row["id"]))
        except sqlite3.Error:
            # Older master databases may not expose costume-to-dress metadata.
            dress_ids_by_costume = {}

        for row in cards:
            card_id = int(row["id"])
            chara_id = int(row["chara_id"])
            costume_name = row["costume_name"]
            candidate_dress_ids = [card_id]
            costume_key = (chara_id, _normalize_costume_name(costume_name))
            for dress_id in dress_ids_by_costume.get(costume_key, ()):
                if dress_id not in candidate_dress_ids:
                    candidate_dress_ids.append(dress_id)

            match = None
            for dress_id in candidate_dress_ids:
                stem = f"chara_stand_{chara_id}_{dress_id}"
                match = _best_asset_record(asset_index, stem)
                if match is not None:
                    break
            if match is None:
                label = str(costume_name or "costume exact indisponible")
                missing(f"portrait #{card_id} ({label})")
                continue
            source_stem, record = match
            _register(jobs, record, source_stem, "trainee", card_id)

        skill_columns = {
            str(row[1]) for row in master.execute("PRAGMA table_info(skill_data)")
        }
        if {"id", "icon_id"} <= skill_columns:
            for row in master.execute(
                "SELECT id, icon_id FROM skill_data WHERE icon_id > 0 ORDER BY id"
            ):
                skill_id = int(row["id"])
                icon_id = int(row["icon_id"])
                stem = f"utx_ico_skill_{icon_id}"
                match = _best_asset_record(asset_index, stem)
                if match is None:
                    missing(f"skill #{skill_id} (icône {icon_id})")
                    continue
                source_stem, record = match
                _register(jobs, record, source_stem, "skill", skill_id)

        race_columns = {
            str(row[1]) for row in master.execute("PRAGMA table_info(race)")
        }
        if {"id", "group", "grade", "thumbnail_id"} <= race_columns:
            for row in master.execute(
                'SELECT id, thumbnail_id FROM race WHERE grade = 100 AND "group" = 1 '
                "AND thumbnail_id > 0 ORDER BY id"
            ):
                race_id = int(row["id"])
                thumbnail_id = int(row["thumbnail_id"])
                stem = f"tex_race_rt_{thumbnail_id}"
                match = _best_asset_record(asset_index, stem)
                if match is None:
                    missing(f"race #{race_id} (bannière {thumbnail_id})")
                    continue
                source_stem, record = match
                _register(jobs, record, source_stem, "race", race_id)
    except sqlite3.Error as exc:
        raise LocalGameImageError(
            f"Le schéma de master.mdb ne permet pas de préparer les images : {exc}"
        ) from exc
    finally:
        master.close()

    return jobs, missing_count, warnings


def _bundle_path(data_root: Path, content_hash: str) -> Path | None:
    if not re.fullmatch(r"[A-Za-z0-9_-]{8,128}", content_hash):
        return None
    for name in (content_hash, content_hash.upper(), content_hash.lower()):
        candidate = data_root / "dat" / name[:2] / name
        if candidate.is_file():
            return candidate
    return None


def _decrypt_bundle(payload: bytes, key: int, base_key: bytes) -> bytearray:
    data = bytearray(payload)
    if len(data) <= 256 or not base_key:
        return data
    key_bytes = struct.pack("<q", key)
    expanded = bytearray(len(base_key) * 8)
    for base_index, value in enumerate(base_key):
        for key_index, key_byte in enumerate(key_bytes):
            expanded[base_index * 8 + key_index] = value ^ key_byte
    period = len(expanded)
    for index in range(256, len(data)):
        data[index] ^= expanded[index % period]
    return data


def _texture2d_converter(UnityPy):
    """Load UnityPy's texture converter without its unrelated audio exports."""

    package_name = "UnityPy.export"
    package = sys.modules.get(package_name)
    created_package = package is None
    if package is None:
        # UnityPy.export.__init__ eagerly imports AudioClipConverter, which in
        # turn loads FMOD's native DLL. This app only decodes images and must
        # not bundle FMOD as a desktop tool, so load the texture module alone.
        package_path = Path(UnityPy.__file__).resolve().parent / "export"
        package = types.ModuleType(package_name)
        package.__package__ = package_name
        package.__path__ = [str(package_path)]
        package.__file__ = str(package_path / "__init__.py")
        sys.modules[package_name] = package

    converter_name = f"{package_name}.Texture2DConverter"
    converter = sys.modules.get(converter_name)
    if converter is None:
        try:
            converter = importlib.import_module(converter_name)
        except Exception:
            if created_package:
                sys.modules.pop(package_name, None)
            raise
    package.Texture2DConverter = converter
    return converter


def _decode_textures(payload: bytearray, expected_names: set[str]) -> dict[str, bytes]:
    try:
        import UnityPy
    except ImportError as exc:
        raise LocalGameImageError(
            "Le lecteur UnityPy requis pour décoder les textures n’est pas installé dans cette version de l’application."
        ) from exc

    environment = UnityPy.load(bytes(payload))
    texture_converter = _texture2d_converter(UnityPy)
    textures: list[tuple[str, int, bytes]] = []
    for obj in environment.objects:
        if getattr(getattr(obj, "type", None), "name", "") != "Texture2D":
            continue
        try:
            texture = obj.read()
            image = texture_converter.get_image_from_texture2d(texture)
            width, height = int(image.width), int(image.height)
            if width <= 0 or height <= 0 or width > 8192 or height > 8192:
                continue
            stream = io.BytesIO()
            image.save(stream, format="PNG")
            png = stream.getvalue()
            if not png.startswith(b"\x89PNG\r\n\x1a\n"):
                continue
            textures.append((str(getattr(texture, "name", "")), width * height, png))
        except Exception:
            continue

    decoded: dict[str, bytes] = {}
    for expected in expected_names:
        expected_folded = expected.casefold()
        matches = [
            texture
            for texture in textures
            if expected_folded in texture[0].casefold()
        ]
        if not matches and len(textures) == 1 and len(expected_names) == 1:
            matches = textures
        if matches:
            decoded[expected] = max(matches, key=lambda item: item[1])[2]
    return decoded


def _extract_bundle(
    bundle_path: Path,
    resource: _MetaResource,
    expected_names: set[str],
    preferred_base_key: bytes,
) -> tuple[dict[str, bytes], bytes | None]:
    encrypted = bundle_path.read_bytes()
    candidates = (
        preferred_base_key,
        *(
            candidate
            for candidate in (ASSET_BASE_KEYS_JP, ASSET_BASE_KEYS_GLOBAL)
            if candidate != preferred_base_key
        ),
    )
    for base_key in candidates:
        try:
            decoded = _decode_textures(
                _decrypt_bundle(encrypted, resource.key, base_key), expected_names
            )
        except Exception:
            continue
        if decoded:
            return decoded, base_key
    return {}, None


def extract_local_game_images(
    master_path: str | Path,
    cache_dir: str | Path,
    *,
    logger: LogCallback = lambda _message: None,
    progress: ProgressCallback = lambda _value, _message: None,
) -> LocalGameImagesResult:
    """Decode supported image textures from the installed game into the app cache.

    The installed ``meta``, ``dat`` and ``master.mdb`` files are opened read-only.
    No bundles or other game files are copied or modified.
    """

    try:
        import UnityPy  # noqa: F401
    except ImportError as exc:
        raise LocalGameImageError(
            "Le lecteur UnityPy requis pour décoder les textures n’est pas installé dans cette version de l’application."
        ) from exc

    selected_master = Path(master_path).expanduser()
    if not selected_master.is_file():
        raise LocalGameImageError("Le master.mdb sélectionné n’existe plus.")
    source_signature = _source_signature(selected_master)
    data_root = _game_data_root(selected_master)
    meta_path = data_root / "meta"
    connection, region = _open_meta(meta_path)
    try:
        progress(0, "Lecture du catalogue local du jeu…")
        logger("Lecture du catalogue local meta et des identifiants d’images…")
        jobs, missing_count, warnings = _build_bundle_jobs(
            selected_master, connection
        )
        if not jobs:
            for warning in warnings:
                logger(f"Visuel local ignoré : {warning}")
            progress(100, "Visuels locaux préparés.")
            result = LocalGameImagesResult(0, missing_count, 0, tuple(warnings))
            _write_manifest(cache_dir, source_signature, result, logger)
            return result

        logger(
            f"Préparation des visuels locaux : {len(jobs)} bundles et "
            f"{sum(len(targets) for job in jobs.values() for targets in job.targets.values())} "
            "images ciblées…"
        )
        base_keys = {
            "jp": ASSET_BASE_KEYS_JP,
            "global": ASSET_BASE_KEYS_GLOBAL,
        }
        preferred_base_key = base_keys[region]
        cache_root = Path(cache_dir).expanduser()
        extracted_count = 0
        total_jobs = len(jobs)
        completed = 0
        for job in jobs.values():
            completed += 1
            resource = job.resource
            bundle = _bundle_path(data_root, resource.content_hash)
            expected_names = set(job.targets)
            decoded: dict[str, bytes] = {}
            bundle_error = ""
            if bundle is None:
                bundle_error = f"bundle {resource.content_hash} introuvable"
            else:
                try:
                    decoded, used_base_key = _extract_bundle(
                        bundle, resource, expected_names, preferred_base_key
                    )
                    if used_base_key is not None:
                        preferred_base_key = used_base_key
                    elif not decoded:
                        bundle_error = f"texture illisible dans {resource.content_hash}"
                except Exception as exc:
                    bundle_error = f"bundle {resource.content_hash} : {exc}"
            for expected_name, targets in job.targets.items():
                png = decoded.get(expected_name)
                if png is None:
                    missing_count += len(targets)
                    if len(warnings) < 8:
                        warnings.append(bundle_error or f"texture {expected_name}")
                    continue
                for kind, asset_id in targets:
                    destination = local_game_image_path(cache_root, kind, asset_id)
                    try:
                        destination.parent.mkdir(parents=True, exist_ok=True)
                        temporary = destination.with_suffix(".tmp")
                        temporary.write_bytes(png)
                        temporary.replace(destination)
                    except OSError as exc:
                        missing_count += 1
                        if len(warnings) < 8:
                            warnings.append(f"cache {kind} #{asset_id}: {exc}")
                        continue
                    extracted_count += 1
            if completed == 1 or completed % 5 == 0 or completed == total_jobs:
                progress(
                    min(100, round(completed * 100 / total_jobs)),
                    f"Visuels locaux · bundle {completed}/{total_jobs}",
                )
        summary = (
            f"Visuels locaux prêts : {extracted_count} images, "
            f"{missing_count} éléments indisponibles localement."
        )
        logger(summary)
        for warning in warnings:
            logger(f"Visuel local ignoré : {warning}")
        progress(100, "Visuels locaux préparés.")
        result = LocalGameImagesResult(
            extracted_count, missing_count, total_jobs, tuple(warnings)
        )
        _write_manifest(cache_dir, source_signature, result, logger)
        return result
    finally:
        connection.close()
