"""Quick per-search White skill adjustments and full-copy detection.

Search adjustments let a player fine-tune specific White skills across five
clear levels (``ignore``, ``reduce``, ``boost``, ``priority``, ``build_defining``)
for Lineage Search (local and uma.moe) without mutating the maintainer-owned
priority files or biasing Transfer Helper decisions.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterable, Mapping
from pathlib import Path
from typing import Any

ADJUSTMENT_MODES = ("ignore", "reduce", "boost", "priority", "build_defining")
ADJUSTMENT_MODE_SET = frozenset(ADJUSTMENT_MODES)
REDUCE_MODES = frozenset({"ignore", "reduce"})
DISPLAY_MODE_ORDER = ("build_defining", "priority", "boost", "reduce", "ignore")

REDUCE_MULTIPLIER = 0.15
REDUCE_CAP = 0.15
BOOST_MULTIPLIER = 1.35
BOOST_FLOOR = 0.95
BOOST_CAP = 1.45
PRIORITY_MULTIPLIER = 1.70
PRIORITY_FLOOR = 1.25
PRIORITY_CAP = 1.75
BUILD_DEFINING_FLOOR = 1.10


def _clean_unique_keys(values: Iterable[str] | None) -> tuple[str, ...]:
    if not values:
        return ()
    seen: set[str] = set()
    for raw in values:
        key = str(raw or "").strip()
        if key:
            seen.add(key)
    return tuple(sorted(seen))


def normalize_skill_adjustments(
    boosted: Iterable[str] | None,
    reduced: Iterable[str] | None,
) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """Normalize legacy boosted/reduced key tuples with mutual exclusion."""
    boosted_tuple = _clean_unique_keys(boosted)
    boosted_set = set(boosted_tuple)
    reduced_tuple = tuple(
        key for key in _clean_unique_keys(reduced) if key not in boosted_set
    )
    return boosted_tuple, reduced_tuple


def normalize_skill_adjustments_map(
    adjustments: Mapping[str, str] | Iterable[tuple[str, str]] | None = None,
    *,
    boosted: Iterable[str] | None = None,
    reduced: Iterable[str] | None = None,
) -> tuple[tuple[str, str], ...]:
    """Normalize ``(catalog_key, mode)`` pairs into a sorted deterministic tuple.

    Unknown modes (including ``"default"``) and blank keys are dropped.
    Optional legacy ``boosted`` / ``reduced`` lists merge in only for keys not
    already set in ``adjustments``, with ``boosted`` taking precedence over
    ``reduced``.
    """
    merged: dict[str, str] = {}
    if adjustments is not None:
        items = adjustments.items() if isinstance(adjustments, Mapping) else adjustments
        for raw_key, raw_mode in items:
            key = str(raw_key or "").strip()
            mode = str(raw_mode or "").strip()
            if key and mode in ADJUSTMENT_MODE_SET:
                merged[key] = mode
    boosted_keys, reduced_keys = normalize_skill_adjustments(boosted, reduced)
    for key in boosted_keys:
        merged.setdefault(key, "boost")
    for key in reduced_keys:
        merged.setdefault(key, "reduce")
    return tuple(sorted(merged.items()))


def parse_stored_skill_keys(raw: object) -> tuple[str, ...]:
    """Parse a JSON array string or iterable into sorted unique skill keys."""
    if isinstance(raw, str):
        text = raw.strip()
        if not text:
            return ()
        try:
            parsed = json.loads(text)
        except (TypeError, ValueError):
            return ()
        if not isinstance(parsed, list):
            return ()
        return _clean_unique_keys(parsed)
    if isinstance(raw, (list, tuple, set, frozenset)):
        return _clean_unique_keys(raw)
    return ()


def dump_stored_skill_keys(keys: Iterable[str] | None) -> str:
    """Serialize normalized skill keys as a compact JSON array string."""
    return json.dumps(list(_clean_unique_keys(keys)), ensure_ascii=False)


def parse_stored_skill_adjustments(
    raw: object,
    *,
    legacy_boosted: object = "",
    legacy_reduced: object = "",
) -> tuple[tuple[str, str], ...]:
    """Parse stored JSON adjustments, migrating legacy boost/reduce lists when needed."""
    parsed_map: dict[str, str] = {}
    if isinstance(raw, str):
        text = raw.strip()
        if text:
            try:
                loaded = json.loads(text)
            except (TypeError, ValueError):
                loaded = None
            if isinstance(loaded, Mapping):
                parsed_map = {str(k): str(v) for k, v in loaded.items()}
    elif isinstance(raw, Mapping):
        parsed_map = {str(k): str(v) for k, v in raw.items()}

    if parsed_map:
        return normalize_skill_adjustments_map(parsed_map)
    return normalize_skill_adjustments_map(
        boosted=parse_stored_skill_keys(legacy_boosted),
        reduced=parse_stored_skill_keys(legacy_reduced),
    )


def dump_stored_skill_adjustments(
    adjustments: Mapping[str, str] | Iterable[tuple[str, str]] | None,
) -> str:
    """Serialize normalized adjustments as a compact JSON object string."""
    normalized = normalize_skill_adjustments_map(adjustments)
    return json.dumps(dict(normalized), ensure_ascii=False)


def adjusted_skill_weight(base: float, mode: str) -> float:
    """Apply one per-search adjustment mode to an effective White skill weight."""
    value = max(0.0, float(base))
    if mode == "ignore":
        return 0.0
    if mode == "reduce":
        return min(value * REDUCE_MULTIPLIER, REDUCE_CAP)
    if mode == "boost":
        return min(max(value * BOOST_MULTIPLIER, BOOST_FLOOR), BOOST_CAP)
    if mode == "priority":
        return min(max(value * PRIORITY_MULTIPLIER, PRIORITY_FLOOR), PRIORITY_CAP)
    if mode == "build_defining":
        return max(value, BUILD_DEFINING_FLOOR)
    return value


def search_skill_adjustments_weight_lookup(
    lookup: Callable[[str], float],
    skill_adjustments: Mapping[str, str] | Iterable[tuple[str, str]] | None = None,
    *,
    boosted_skills: Iterable[str] | None = None,
    reduced_skills: Iterable[str] | None = None,
) -> tuple[Callable[[str], float], dict[str, Any]]:
    """Wrap a White-skill weight lookup with per-search adjustment rules.

    Applied after CM presets and Ace-kit modulation in Lineage Search only.
    """
    normalized = normalize_skill_adjustments_map(
        skill_adjustments,
        boosted=boosted_skills,
        reduced=reduced_skills,
    )
    if not normalized:
        return lookup, {"skills": {}}

    adj_map = dict(normalized)

    def adjusted(catalog_key: str) -> float:
        base = max(0.0, float(lookup(catalog_key)))
        mode = adj_map.get(catalog_key)
        if mode is None:
            return base
        return adjusted_skill_weight(base, mode)

    counts = {
        mode: sum(1 for value in adj_map.values() if value == mode)
        for mode in ADJUSTMENT_MODES
        if any(value == mode for value in adj_map.values())
    }
    diagnostics: dict[str, Any] = {
        "skills": adj_map,
        "counts": counts,
    }
    return adjusted, diagnostics


def config_with_search_skill_adjustments(
    config: dict[str, Any],
    skill_adjustments: Mapping[str, str] | Iterable[tuple[str, str]] | None = None,
    *,
    reduced_skills: Iterable[str] | None = None,
) -> dict[str, Any]:
    """Return a copy of *config* with per-search build-defining overrides applied.

    ``ignore`` and ``reduce`` disable ``build_defining_skills`` for that key;
    ``build_defining`` enables it across styles for the current search.
    """
    adj_map = dict(
        normalize_skill_adjustments_map(skill_adjustments, reduced=reduced_skills)
    )
    if not adj_map:
        return config

    to_disable = {key for key, mode in adj_map.items() if mode in REDUCE_MODES}
    to_enable = {key for key, mode in adj_map.items() if mode == "build_defining"}

    white_cfg = config.get("white_inheritance")
    if not isinstance(white_cfg, dict):
        white_cfg = {}
    existing = white_cfg.get("build_defining_skills")
    if not isinstance(existing, dict):
        existing = {}

    if not to_enable and not any(key in existing for key in to_disable):
        return config

    updated_build_defining = {
        str(key): value
        for key, value in existing.items()
        if str(key) not in to_disable
    }
    for key in sorted(to_enable):
        updated_build_defining[key] = []

    updated = dict(config)
    updated_white = dict(white_cfg)
    updated_white["build_defining_skills"] = updated_build_defining
    updated["white_inheritance"] = updated_white
    return updated


def detect_full_priority_copy(
    custom_path: str | Path,
    default_path: str | Path,
) -> dict[str, Any] | None:
    """Detect whether *custom_path* is a full copy of the bundled defaults.

    Returns ``None`` when either file is missing/unreadable or when *custom_path*
    looks like a small partial override file rather than a duplicated snapshot.
    """
    custom_file = Path(custom_path).expanduser()
    default_file = Path(default_path).expanduser()
    try:
        custom = json.loads(custom_file.read_text(encoding="utf-8-sig"))
        default = json.loads(default_file.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError, TypeError, ValueError):
        return None
    if not isinstance(custom, dict) or not isinstance(default, dict):
        return None

    skills = custom.get("skills")
    skill_count = len(skills) if isinstance(skills, dict) else 0
    default_count = len(default.get("skills") or {})
    generator = custom.get("generator")
    if not isinstance(generator, dict) and skill_count < max(1, default_count // 2):
        return None

    custom_snapshot = (
        generator.get("snapshot_version") if isinstance(generator, dict) else None
    )
    default_generator = default.get("generator")
    default_snapshot = (
        default_generator.get("snapshot_version")
        if isinstance(default_generator, dict)
        else None
    )
    return {
        "skill_count": skill_count,
        "default_count": default_count,
        "snapshot": custom_snapshot,
        "default_snapshot": default_snapshot,
        "stale": custom_snapshot != default_snapshot,
    }
