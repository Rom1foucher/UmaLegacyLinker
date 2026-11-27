"""Compare two Transfer Helper reports built from the same collection.

The comparison is a development guard for protection changes: it lists every
verdict change, the retention requirements a copy gained or lost, and flags
any copy that became transferable without a protected status or a displayed
transfer reason. It never alters a report.
"""

from __future__ import annotations

from collections import Counter
from typing import Any

TRANSFERABLE_STATUSES = frozenset({"safe_transfer", "recommended_transfer"})
INPUT_SOURCE_KEYS = (
    "source_master",
    "source_veterans",
    "source_skill_weights",
    "source_skill_catalog",
    "source_race_factor_catalog",
    "source_scoring_config",
)


def _records_by_id(report: dict[str, Any]) -> dict[int, dict[str, Any]]:
    return {
        int(record["trained_chara_id"]): record
        for record in report.get("records") or []
        if record.get("trained_chara_id") is not None
    }


def _requirements(record: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Requirements that this copy alone satisfies in its portfolio."""
    return {
        str(item.get("key")): {
            "kind": item.get("kind"),
            "label": item.get("label"),
        }
        for item in record.get("portfolio_required_for") or []
        if item.get("key")
    }


def _has_displayed_reason(record: dict[str, Any]) -> bool:
    return bool(record.get("reason_code")) and bool(record.get("transfer_reason"))


def _label(record: dict[str, Any]) -> str:
    return str(record.get("display_name") or record.get("card_name") or record.get("trained_chara_id"))


def _loop_summary(report: dict[str, Any]) -> dict[str, Any]:
    loop = (report.get("metadata") or {}).get("loop_protection") or {}
    return {
        "retained_copy_count": loop.get("retained_copy_count"),
        "additional_retained_copy_count": loop.get("additional_retained_copy_count"),
        "skills_without_carriers": list(loop.get("skills_without_carriers") or []),
    }


def diff_reports(before: dict[str, Any], after: dict[str, Any]) -> dict[str, Any]:
    """Return a JSON-serializable comparison of two reports."""
    before_records = _records_by_id(before)
    after_records = _records_by_id(after)
    before_meta = before.get("metadata") or {}
    after_meta = after.get("metadata") or {}
    input_differences = [
        key
        for key in INPUT_SOURCE_KEYS
        if (before_meta.get(key) or {}).get("sha256") != (after_meta.get(key) or {}).get("sha256")
    ]

    changes: list[dict[str, Any]] = []
    violations: list[dict[str, Any]] = []
    for trained_id in sorted(set(before_records) & set(after_records)):
        old = before_records[trained_id]
        new = after_records[trained_id]
        old_requirements = _requirements(old)
        new_requirements = _requirements(new)
        if old.get("status") == new.get("status") and old_requirements == new_requirements:
            continue
        change = {
            "trained_chara_id": trained_id,
            "label": _label(new),
            "before_status": old.get("status"),
            "after_status": new.get("status"),
            "before_reason_code": old.get("reason_code"),
            "after_reason_code": new.get("reason_code"),
            "before_loop_levels": old.get("loop_levels") or {},
            "after_loop_levels": new.get("loop_levels") or {},
            "lost_requirements": [
                dict(old_requirements[key], key=key)
                for key in sorted(set(old_requirements) - set(new_requirements))
            ],
            "gained_requirements": [
                dict(new_requirements[key], key=key)
                for key in sorted(set(new_requirements) - set(old_requirements))
            ],
        }
        changes.append(change)
        became_transferable = (
            new.get("status") in TRANSFERABLE_STATUSES
            and old.get("status") not in TRANSFERABLE_STATUSES
        )
        if not became_transferable:
            continue
        if old.get("status") == "protected":
            violations.append(dict(change, violation="protected_copy_became_transferable"))
        elif not _has_displayed_reason(new):
            violations.append(dict(change, violation="transfer_without_displayed_reason"))

    return {
        "comparable_inputs": not input_differences,
        "input_differences": input_differences,
        "removed_copies": sorted(set(before_records) - set(after_records)),
        "added_copies": sorted(set(after_records) - set(before_records)),
        "status_counts": {
            "before": dict(Counter(r.get("status") for r in before_records.values())),
            "after": dict(Counter(r.get("status") for r in after_records.values())),
        },
        "loop_protection": {
            "before": _loop_summary(before),
            "after": _loop_summary(after),
        },
        "changes": changes,
        "violations": violations,
    }


def _requirement_text(items: list[dict[str, Any]]) -> str:
    return "; ".join(f"{item.get('kind')}: {item.get('label') or item.get('key')}" for item in items)


def format_diff(diff: dict[str, Any]) -> str:
    """Plain-text summary for a terminal."""
    lines: list[str] = []
    if not diff["comparable_inputs"]:
        lines.append(
            "ATTENTION : entrées différentes ("
            + ", ".join(diff["input_differences"])
            + "). Les écarts ne viennent pas seulement du code."
        )
    if diff["removed_copies"] or diff["added_copies"]:
        lines.append(
            f"Collection : {len(diff['removed_copies'])} copie(s) disparue(s), "
            f"{len(diff['added_copies'])} copie(s) nouvelle(s)."
        )
    statuses = sorted(set(diff["status_counts"]["before"]) | set(diff["status_counts"]["after"]))
    lines.append("Verdicts (avant → après) :")
    for status in statuses:
        lines.append(
            f"  {status}: {diff['status_counts']['before'].get(status, 0)}"
            f" → {diff['status_counts']['after'].get(status, 0)}"
        )
    loop_before = diff["loop_protection"]["before"]
    loop_after = diff["loop_protection"]["after"]
    lines.append(
        "Protection du looping : copies retenues "
        f"{loop_before['retained_copy_count']} → {loop_after['retained_copy_count']}, "
        f"dont ajoutées {loop_before['additional_retained_copy_count']}"
        f" → {loop_after['additional_retained_copy_count']}"
    )
    lines.append(f"Copies modifiées : {len(diff['changes'])}")
    for change in diff["changes"]:
        lines.append(
            f"  - {change['label']} [{change['trained_chara_id']}] : "
            f"{change['before_status']} → {change['after_status']}"
        )
        if change["lost_requirements"]:
            lines.append(f"      perd : {_requirement_text(change['lost_requirements'])}")
        if change["gained_requirements"]:
            lines.append(f"      gagne : {_requirement_text(change['gained_requirements'])}")
    if diff["violations"]:
        lines.append(f"VIOLATIONS : {len(diff['violations'])}")
        for violation in diff["violations"]:
            lines.append(
                f"  ! {violation['label']} [{violation['trained_chara_id']}] : "
                f"{violation['violation']}"
            )
    else:
        lines.append("Aucune violation.")
    return "\n".join(lines)
