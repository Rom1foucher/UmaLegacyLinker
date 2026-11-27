"""Frozen Transfer Helper reference for before/after protection changes.

Three commands:

  freeze  Copy master.mdb and the collection export, materialize every analysis
          input with the desktop app's current Transfer Helper settings, then
          compute the reference report at a fixed calendar instant.
  run     Recompute a report from a frozen set with the code of this checkout.
  diff    Compare two reports and fail on unexplained protection losses.

The frozen set lives outside the repository (personal collection data) and is
never written back to the app's output folder.

Usage:
    python scripts/transfer_baseline.py freeze [--dest DIR]
    python scripts/transfer_baseline.py run FROZEN_DIR --out DIR
    python scripts/transfer_baseline.py diff BEFORE.json AFTER.json [--json OUT]
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from uma_legacy_linker.transfer_report_diff import diff_reports, format_diff  # noqa: E402

DEFAULT_ROOT = Path.home() / "Documents" / "UmaLegacyLinker" / "baselines"
MANIFEST = "manifest.json"
REPORT = "transfer_helper_report.json"


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _git_head() -> str:
    try:
        return subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"], cwd=REPO,
            capture_output=True, text=True, check=True,
        ).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return "unknown"


def _read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _print(message: str) -> None:
    print(message, flush=True)


def _store_flag(store: dict, key: str, default: bool) -> bool:
    value = store.get(key)
    return default if value is None else str(value) in {"1", "true", "True"}


def _store_list(store: dict, key: str) -> tuple[str, ...] | None:
    value = store.get(key)
    if value in (None, ""):
        return None
    return tuple(json.loads(value) if isinstance(value, str) else value)


def freeze(dest: Path) -> int:
    from uma_legacy_linker.application import (
        TransferRequest, active_course_overrides_path, config_path, run_transfer_analysis,
    )

    store = _read_json(config_path())
    master = Path(store["master_path"]).expanduser()
    veterans = Path(store["json_path"]).expanduser()
    inputs = dest / "inputs"
    if dest.exists():
        _print(f"Destination déjà présente : {dest}")
        return 2
    inputs.mkdir(parents=True)
    shutil.copy2(master, inputs / "master.mdb")
    shutil.copy2(veterans, inputs / veterans.name)

    priority_text = str(store.get("skill_priorities_path") or "").strip()
    request = TransferRequest(
        master_path=inputs / "master.mdb",
        veterans_json_path=inputs / veterans.name,
        output_dir=inputs,
        course_overrides_path=active_course_overrides_path(store.get("course_overrides_path")),
        use_custom_scoring=_store_flag(store, "use_custom_scoring", False),
        skill_priorities_path=Path(priority_text).expanduser() if priority_text else None,
        analysis_mode=str(store.get("transfer_analysis_mode") or "exhaustive"),
        include_upcoming_cm_context=_store_flag(store, "transfer_include_upcoming_cm", True),
        upcoming_cm_limit=int(store.get("transfer_upcoming_cm_limit") or 5),
        include_team_trials=_store_flag(store, "transfer_include_team_trials", False),
        include_generic_profiles=_store_flag(store, "transfer_include_generic_profiles", False),
        loop_protection_skills=_store_list(store, "transfer_loop_protection_skills"),
        loop_protection_presets=_store_list(store, "transfer_loop_protection_presets"),
    )
    _print("Matérialisation des entrées avec les réglages actuels de l'application…")
    materialized = run_transfer_analysis(
        request, logger=lambda _message: None, progress=lambda _value, text: _print(text),
    )
    # The materializing run is not the reference: its calendar instant is not
    # recorded. Keep only the analysis inputs.
    for path in (materialized.report_json_path, materialized.candidates_csv_path,
                 materialized.summary_txt_path):
        Path(path).unlink(missing_ok=True)

    manifest = {
        "as_of_utc": datetime.now(timezone.utc).isoformat(),
        "frozen_at_commit": _git_head(),
        "settings": {
            "analysis_mode": request.analysis_mode,
            "include_upcoming_cm_context": request.include_upcoming_cm_context,
            "upcoming_cm_limit": request.upcoming_cm_limit,
            "include_team_trials": request.include_team_trials,
            "include_generic_profiles": request.include_generic_profiles,
            "loop_protection_skills": list(request.loop_protection_skills or ()),
            "loop_protection_presets": list(request.loop_protection_presets or ()),
            "use_custom_scoring": request.use_custom_scoring,
        },
        "inputs": {
            path.name: _sha256(path) for path in sorted(inputs.iterdir()) if path.is_file()
        },
    }
    (dest / MANIFEST).write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
    _print("Calcul du rapport de référence…")
    report = run(dest, dest / "baseline")
    _print(f"Référence gelée : {report}")
    return 0


def _current_scoring(frozen_scoring: Path, out: Path, overrides: list[str] | None = None) -> Path:
    """Frozen scoring with its loop protection upgraded to this checkout.

    A set frozen before loop projects stores the legacy ``presets`` list. The
    app migrates it over the current defaults; do the same so a comparison
    measures the new rules with the same user choices.
    """
    from uma_legacy_linker.paths import resource_base_dir
    from uma_legacy_linker.scoring_config import (
        deep_merge, migrate_loop_presets, validate_scoring_config,
    )

    payload = _read_json(frozen_scoring)
    helper = payload.get("transfer_helper") or {}
    loop = helper.get("loop_protection") or {}
    if "projects" in loop and not overrides:
        return frozen_scoring
    defaults = _read_json(resource_base_dir() / "default_parent_scoring.json")
    default_loop = defaults["transfer_helper"]["loop_protection"]
    if "projects" not in loop:
        helper["loop_protection"] = deep_merge(default_loop, migrate_loop_presets(loop))
    for assignment in overrides or []:
        # dotted.path=json, for example transfer_helper.competitive_utility_floor=0.9
        dotted, _, raw = assignment.partition("=")
        *parents, leaf = dotted.split(".")
        node = payload
        for key in parents:
            node = node.setdefault(key, {})
        node[leaf] = json.loads(raw)
    validate_scoring_config(payload)
    migrated = out / "migrated_parent_scoring.json"
    migrated.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    return migrated


def run(frozen: Path, out: Path, overrides: list[str] | None = None) -> Path:
    from uma_legacy_linker.transfer_helper import analyze_transfer_candidates

    manifest = _read_json(frozen / MANIFEST)
    inputs = frozen / "inputs"
    changed = [
        name for name, digest in manifest["inputs"].items()
        if not (inputs / name).is_file() or _sha256(inputs / name) != digest
    ]
    if changed:
        raise SystemExit(f"Entrées gelées modifiées : {', '.join(changed)}")
    course_weights = inputs / "course_skill_weights.json"
    out.mkdir(parents=True, exist_ok=True)
    scoring = _current_scoring(inputs / "active_parent_scoring.json", out, overrides)
    result = analyze_transfer_candidates(
        inputs / "master.mdb",
        inputs / "veterans_legacy_linked.json",
        inputs / "manual_skill_weights.json",
        inputs / "race_factor_skill_catalog.json",
        inputs / "skill_condition_catalog.json",
        out,
        course_weights_path=course_weights if course_weights.is_file() else None,
        scoring_config_path=scoring,
        as_of=datetime.fromisoformat(manifest["as_of_utc"]),
        logger=lambda _message: None,
    )
    (out / "run.json").write_text(json.dumps({
        "commit": _git_head(),
        "overrides": list(overrides or []),
        "frozen_set": str(frozen),
        "ran_at_utc": datetime.now(timezone.utc).isoformat(),
    }, indent=2), encoding="utf-8")
    return Path(result.report_json_path)


def diff(before: Path, after: Path, json_out: Path | None) -> int:
    result = diff_reports(_read_json(before), _read_json(after))
    _print(format_diff(result))
    if json_out is not None:
        json_out.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    return 1 if result["violations"] else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    freeze_parser = commands.add_parser("freeze")
    freeze_parser.add_argument(
        "--dest", type=Path,
        default=DEFAULT_ROOT / datetime.now().strftime("%Y-%m-%d"),
    )
    run_parser = commands.add_parser("run")
    run_parser.add_argument("frozen", type=Path)
    run_parser.add_argument("--out", type=Path, required=True)
    run_parser.add_argument(
        "--set", action="append", default=[], metavar="PATH=JSON",
        help="Scoring override for this run, e.g. transfer_helper.competitive_utility_floor=0.9",
    )
    diff_parser = commands.add_parser("diff")
    diff_parser.add_argument("before", type=Path)
    diff_parser.add_argument("after", type=Path)
    diff_parser.add_argument("--json", type=Path)
    args = parser.parse_args(argv)
    sys.stdout.reconfigure(encoding="utf-8")
    if args.command == "freeze":
        return freeze(args.dest.expanduser().resolve())
    if args.command == "run":
        report = run(args.frozen.expanduser().resolve(), args.out.expanduser().resolve(), args.set)
        _print(f"Rapport : {report}")
        return 0
    return diff(args.before, args.after, args.json)


if __name__ == "__main__":
    raise SystemExit(main())
