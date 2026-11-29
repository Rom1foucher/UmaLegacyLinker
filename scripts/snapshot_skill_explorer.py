"""Take a dated, offline snapshot of uma.moe's Skill Explorer data (developer tool).

The Skill Explorer has no stable public endpoint yet: its files are versioned by
the index ETag and the model behind them changes. The application therefore
never downloads them. This script is run by hand to refresh the snapshot that
the White-priority generator reads:

1. raw files, exactly as served, go to ``build/skill_explorer_raw/<stamp>/``
   (git-ignored, kept for debugging and re-decoding);
2. a compact, decoded snapshot goes to ``data/skill_explorer/<stamp>.json.gz``
   (committed, so the generated priorities stay reproducible).

Row layout decoded from the Explorer page (``$n`` in SkillExplorerPage):
``[skill_id, win, win_alone, rate, mean, courses, sections[24] (per mille),
expected?, forced_courses?]``. ``win`` is the estimated win-rate points added
to the 20-skill reference build when the skill activates; ``expected`` is the
same over all races (``win`` x activation rate when absent).
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import gzip
import json
from pathlib import Path
import time
from typing import Any, Callable
import urllib.error
import urllib.request

BASE_URL = "https://uma.moe"
API_PREFIX = "/api/sim/skill-explorer"
SOURCES_PATH = "/skill-explorer/umas.json.gz"
PAGE_URL = BASE_URL + "/tools/skill-explorer"
USER_AGENT = "UmaLegacyLinker dev snapshot (manual, low rate)"
ROOT = Path(__file__).resolve().parents[1]
RAW_DIR = ROOT / "build" / "skill_explorer_raw"
SNAPSHOT_DIR = ROOT / "data" / "skill_explorer"
SNAPSHOT_SCHEMA = 1

SURFACES = {1: "turf", 2: "dirt"}
DISTANCES = {1: "sprint", 2: "mile", 3: "medium", 4: "long"}
STYLES = {"1": "front_runner", "2": "pace_chaser", "3": "late_surger", "4": "end_closer"}
SECTION_COUNT = 24


class SnapshotFormatError(ValueError):
    """The Explorer changed its format; fail loudly instead of guessing."""


def load_payload(data: bytes) -> Any:
    return json.loads(gzip.decompress(data) if data[:2] == b"\x1f\x8b" else data)


def _number(value: Any, what: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise SnapshotFormatError(f"invalid {what}: {value!r}")
    return value


def decode_row(row: Any) -> dict[str, Any]:
    if not isinstance(row, list) or len(row) not in (7, 9) or not isinstance(row[6], list):
        raise SnapshotFormatError(f"invalid skill row: {str(row)[:80]}")
    if len(row[6]) != SECTION_COUNT:
        raise SnapshotFormatError("invalid section count")
    win = _number(row[1], "win points")
    rate = _number(row[3], "fire rate")
    return {
        "skill_id": int(_number(row[0], "skill id")),
        "win": win,
        "win_alone": _number(row[2], "win points alone"),
        "rate": rate,
        "mean": _number(row[4], "fire point"),
        "courses": int(_number(row[5], "course count")),
        "expected": _number(row[7], "expected win") if len(row) == 9 else win * rate,
        "forced_courses": int(_number(row[8], "forced count")) if len(row) == 9 else 0,
        "sections": [_number(value, "section share") / 1000 for value in row[6]],
    }


def decode_scope(payload: Any) -> dict[str, Any]:
    """Decode one course or group file into per-style skill records."""
    if not isinstance(payload, dict) or not isinstance(payload.get("styles"), dict):
        raise SnapshotFormatError("scope file has no styles")
    gated = payload.get("gated") if isinstance(payload.get("gated"), dict) else {}
    styles: dict[str, dict[str, Any]] = {}
    for code, style in STYLES.items():
        rows = payload["styles"].get(code) or []
        decoded = {}
        for raw in rows:
            record = decode_row(raw)
            gate = (gated.get(code) or {}).get(str(record["skill_id"]))
            if gate is not None:
                forced = gate.get("forced")
                if not isinstance(forced, list) or len(forced) != 4:
                    raise SnapshotFormatError("invalid gated skill")
                record["gated"] = {
                    "forced": dict(zip(("win", "expected", "rate", "mean"), forced)),
                    "setup": gate.get("setup"),
                }
            decoded[str(record["skill_id"])] = record
        styles[style] = decoded
    builds = payload.get("builds") if isinstance(payload.get("builds"), dict) else {}
    partners = payload.get("partners") if isinstance(payload.get("partners"), dict) else {}
    margins = payload.get("margins") if isinstance(payload.get("margins"), dict) else {}
    return {
        "course_count": int(_number(payload.get("courses"), "course count")),
        "styles": styles,
        "reference_builds": {STYLES[k]: list(v) for k, v in builds.items() if k in STYLES},
        "partners": {STYLES[k]: v for k, v in partners.items() if k in STYLES},
        "margins": {STYLES[k]: v for k, v in margins.items() if k in STYLES},
    }


def course_path(course: dict[str, Any]) -> str:
    try:
        surface = SURFACES[int(course["surface"])]
        distance = DISTANCES[int(course["distance_type"])]
    except KeyError as error:
        raise SnapshotFormatError(f"unknown course scope: {course}") from error
    return f"{surface}/{distance}/{int(course['course_id'])}.json.gz"


def group_paths() -> list[str]:
    surfaces = ["all", *SURFACES.values()]
    distances = ["all", *DISTANCES.values()]
    return [f"{s}/{d}.json.gz" for s in surfaces for d in distances]


def compact_record(record: dict[str, Any]) -> list[Any]:
    """[win, win_alone, rate, mean, expected, courses, forced_courses]."""
    return [round(record["win"], 4), round(record["win_alone"], 4), round(record["rate"], 4),
            round(record["mean"], 4), round(record["expected"], 4),
            record["courses"], record["forced_courses"]]


COMPACT_FIELDS = ["win", "win_alone", "rate", "mean", "expected", "courses", "forced_courses"]


def compact_scope(scope: dict[str, Any]) -> dict[str, Any]:
    styles = {}
    gated = {}
    for style, records in scope["styles"].items():
        styles[style] = {skill: compact_record(record) for skill, record in records.items()}
        style_gated = {skill: record["gated"] for skill, record in records.items() if "gated" in record}
        if style_gated:
            gated[style] = style_gated
    return {"course_count": scope["course_count"], "styles": styles, "gated": gated,
            "reference_builds": scope["reference_builds"], "partners": scope["partners"],
            "margins": scope["margins"]}


def build_snapshot(raw: dict[str, Any], *, fetched_at: datetime, version: str) -> dict[str, Any]:
    """Turn raw files ({relative path: payload}) into the committed compact snapshot."""
    index = raw["index.json.gz"]
    if not isinstance(index, dict) or not isinstance(index.get("courses"), list):
        raise SnapshotFormatError("index has no course list")
    courses = []
    for course in index["courses"]:
        path = course_path(course)
        if path not in raw:
            raise SnapshotFormatError(f"missing course file {path}")
        courses.append({
            "course_id": int(course["course_id"]), "track_id": int(course["track_id"]),
            "surface": SURFACES[int(course["surface"])],
            "distance_category": DISTANCES[int(course["distance_type"])],
            "distance": int(course["distance"]),
            **compact_scope(decode_scope(raw[path])),
        })
    groups = {path.removesuffix(".json.gz"): compact_scope(decode_scope(raw[path]))
              for path in group_paths() if path in raw}
    skills = {skill: {"category": value[0], "icon_id": value[1]}
              for skill, value in index["skills"].items()}
    sources = raw.get("umas.json.gz")
    statlines = raw.get("statlines.json.gz")
    return {
        "schema_version": SNAPSHOT_SCHEMA,
        "metadata": {
            "source": PAGE_URL, "api_prefix": BASE_URL + API_PREFIX,
            "fetched_at_utc": fetched_at.astimezone(timezone.utc).isoformat(),
            "data_version": version, "model": index.get("model"),
            "reference_build_size": index.get("buildSize"),
            "record_fields": COMPACT_FIELDS,
            "sources_generated": (sources or {}).get("generated"),
            "sources_global_master": (sources or {}).get("globalMaster"),
            "statlines_generated": (statlines or {}).get("generated"),
            "note": "Undocumented, versioned uma.moe data; snapshot taken by hand. "
                    "Not downloaded by the application.",
        },
        "skills": skills,
        "courses": courses,
        "groups": groups,
        "skill_sources": (sources or {}).get("cards", []),
        "statlines": statlines,
    }


def fetch_all(read: Callable[[str], tuple[bytes, dict[str, str]]], *,
              delay: float = 0.4, log: Callable[[str], None] = print) -> tuple[dict[str, bytes], str]:
    """Download every file the snapshot needs. ``read`` returns (body, headers)."""
    files: dict[str, bytes] = {}
    body, headers = read(BASE_URL + API_PREFIX + "/index.json.gz")
    version = (headers.get("etag") or "").removeprefix("W/").strip('"')
    if not version:
        raise SnapshotFormatError("index has no ETag version")
    files["index.json.gz"] = body
    index = load_payload(body)
    paths = ["statlines.json.gz", *group_paths(), *(course_path(c) for c in index["courses"])]
    for number, path in enumerate(paths, 1):
        time.sleep(delay)
        files[path], _ = read(f"{BASE_URL}{API_PREFIX}/{path}?v={version}")
        if number % 20 == 0:
            log(f"  {number}/{len(paths)} files")
    time.sleep(delay)
    files["umas.json.gz"], _ = read(BASE_URL + SOURCES_PATH)
    return files, version


def http_read(url: str) -> tuple[bytes, dict[str, str]]:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    for attempt in range(3):
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                return response.read(), {k.lower(): v for k, v in response.headers.items()}
        except urllib.error.HTTPError as error:
            if error.code < 500 or attempt == 2:
                raise
        time.sleep(2 * (attempt + 1))
    raise AssertionError("unreachable")


def write_raw(files: dict[str, bytes], directory: Path) -> None:
    for path, body in files.items():
        target = directory / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(body)


def read_raw(directory: Path) -> dict[str, bytes]:
    return {path.relative_to(directory).as_posix(): path.read_bytes()
            for path in sorted(directory.rglob("*.json.gz"))}


def write_snapshot(snapshot: dict[str, Any], target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(snapshot, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
    # mtime=0 keeps the committed file byte-identical for identical data.
    target.write_bytes(gzip.compress(text.encode("utf-8"), mtime=0))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--from-raw", type=Path,
                        help="Rebuild the compact snapshot from an existing raw directory")
    parser.add_argument("--delay", type=float, default=0.4, help="Seconds between requests")
    args = parser.parse_args()
    if args.from_raw:
        files = read_raw(args.from_raw)
        meta = json.loads((args.from_raw / "fetch.json").read_text(encoding="utf-8"))
        fetched_at = datetime.fromisoformat(meta["fetched_at_utc"])
        version = meta["data_version"]
        raw_dir = args.from_raw
    else:
        fetched_at = datetime.now(timezone.utc)
        print(f"Downloading Skill Explorer data from {BASE_URL} ...")
        files, version = fetch_all(http_read, delay=args.delay)
        raw_dir = RAW_DIR / f"{fetched_at:%Y%m%d}-{version}"
        write_raw(files, raw_dir)
        (raw_dir / "fetch.json").write_text(json.dumps(
            {"fetched_at_utc": fetched_at.isoformat(), "data_version": version,
             "file_count": len(files)}, indent=2) + "\n", encoding="utf-8")
    payloads = {path: load_payload(body) for path, body in files.items()}
    snapshot = build_snapshot(payloads, fetched_at=fetched_at, version=version)
    target = SNAPSHOT_DIR / f"{fetched_at:%Y%m%d}-{version}.json.gz"
    write_snapshot(snapshot, target)
    print(f"Raw files: {raw_dir} ({len(files)})")
    print(f"Snapshot:  {target} ({target.stat().st_size // 1024} KiB, "
          f"{len(snapshot['courses'])} courses, {len(snapshot['skills'])} skills)")


if __name__ == "__main__":
    main()
