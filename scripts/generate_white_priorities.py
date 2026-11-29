"""Generate the default White-skill priorities from a Skill Explorer snapshot.

Developer tool (not shipped). It implements docs/WHITE_PRIORITIES_GENERATOR_SPEC.md:
value per skill = uma.moe Skill Explorer win rate added to the reference build
times the trigger rate, averaged per Surface x Distance cell and per style,
scaled to the 0..1.35 priority scale and written in the schema v3 format used
by ``resources/default_skill_priorities.json``.

The output goes to ``build/white_priorities/<snapshot stamp>/`` with a readable
audit. Replacing the bundled file is a separate, reviewed step.

Usage::

    py scripts/generate_white_priorities.py
    py scripts/generate_white_priorities.py --curve sqrt --out build/wp_sqrt
"""

from __future__ import annotations

import argparse
import csv
import gzip
import json
import math
import statistics
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any, Iterable

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from uma_legacy_linker.manual_weights import (  # noqa: E402
    DISTANCES, STYLES, SURFACES, _mechanically_compatible, _profile_weight,
)
from uma_legacy_linker.scoring_config import validate_skill_priorities_config  # noqa: E402
from uma_legacy_linker.skill_catalog import white_skills_by_catalog_key  # noqa: E402

GENERATOR_VERSION = 1
SNAPSHOT_DIR = ROOT / "data" / "skill_explorer"
DEFAULT_CATALOG = ROOT / "output" / "skill_condition_catalog.json"
DEFAULT_PRIORITIES = ROOT / "resources" / "default_skill_priorities.json"
DEFAULT_COURSES = ROOT / "resources" / "default_course_overrides.json"
DEFAULT_ACCESS = ROOT / "data" / "skill_access.json"
DEFAULT_ADJUSTMENTS = ROOT / "data" / "white_priority_adjustments.json"
DEFAULT_OUT = ROOT / "build" / "white_priorities"

# Keys of the current file with no skill in the Global MDB (spec section 1).
KNOWN_UNMAPPED = frozenset({"past_my_limits", "dirt_corners", "dirt_savvy", "dirt_straightaways"})
# Race conditions the Explorer keeps fixed (spec section 5).
CONDITION_VARIABLES = frozenset({"season", "weather", "ground_condition", "time"})
EXCLUDED_CATEGORIES = frozenset({"recovery"})
UNMODELLED_CATEGORIES = frozenset({"debuff"})
STYLE_SHORT = {"front_runner": "F", "pace_chaser": "P", "late_surger": "L", "end_closer": "E"}

ZERO = 0.005
SHRINK_MIN_COURSES = 4


class GeneratorError(RuntimeError):
    """An input does not match what the generator expects."""


# ---------------------------------------------------------------- parameters

class Params:
    def __init__(self, *, curve: str = "linear", percentile: float = 97.0, cap: float = 1.35,
                 flat_threshold: float = 0.08, residual_abs: float = 0.10,
                 residual_rel: float = 0.20) -> None:
        if curve not in ("linear", "sqrt"):
            raise GeneratorError(f"Unknown curve {curve!r}")
        self.curve = curve
        self.percentile = percentile
        self.cap = cap
        self.flat_threshold = flat_threshold
        self.residual_abs = residual_abs
        self.residual_rel = residual_rel

    def as_dict(self) -> dict[str, Any]:
        return dict(vars(self))


# ---------------------------------------------------------------- inputs

def read_json(path: Path) -> Any:
    opener = gzip.open if path.suffix == ".gz" else open
    with opener(path, "rt", encoding="utf-8-sig") as stream:
        return json.load(stream)


def latest_snapshot(directory: Path = SNAPSHOT_DIR) -> Path:
    files = sorted(directory.glob("*.json.gz"))
    if not files:
        raise GeneratorError(f"No Skill Explorer snapshot in {directory}")
    return files[-1]


def load_access(path: Path | None) -> dict[str, Any]:
    """data/skill_access.json (schema 2): per skill, a multiplier per style (spec section 7)."""
    if path is None or not path.exists():
        return {"skills": {}}
    access = read_json(path)
    for key, entry in (access.get("skills") or {}).items():
        for style in STYLES:  # validates every entry up front
            access_multiplier(access, key, style)
    return access


def access_multiplier(access: dict[str, Any], key: str, style: str) -> float:
    entry = (access.get("skills") or {}).get(key)
    if entry is None:
        return 1.0
    multiplier = entry.get("multiplier")
    if isinstance(multiplier, dict):
        unknown = set(multiplier) - set(STYLES)
        if unknown:
            raise GeneratorError(f"skill_access: unknown style {sorted(unknown)} for {key}")
        value = multiplier.get(style, 1.0)
    else:
        value = multiplier
    if not isinstance(value, (int, float)) or not 0.0 <= value <= 1.0:
        raise GeneratorError(f"skill_access: multiplier of {key} must be a number in 0..1, got {value!r}")
    return float(value)


ADJUSTMENT_OPERATIONS = ("override", "floor", "cap", "multiplier")
ADJUSTMENT_SCOPES = ("generic", "all")


def load_adjustments(path: Path | None) -> dict[str, list[dict[str, Any]]]:
    """Expert corrections applied to the Explorer value (spec section 15)."""
    if path is None or not path.exists():
        return {}
    skills = read_json(path).get("skills") or {}
    for key, rules in skills.items():
        for rule in rules:
            if rule.get("operation") not in ADJUSTMENT_OPERATIONS:
                raise GeneratorError(f"adjustments: unknown operation {rule.get('operation')!r} for {key}")
            if rule.get("scope", "all") not in ADJUSTMENT_SCOPES:
                raise GeneratorError(f"adjustments: unknown scope {rule.get('scope')!r} for {key}")
            if not rule.get("reason"):
                raise GeneratorError(f"adjustments: every rule needs a reason ({key})")
            unknown = set(rule.get("match") or {}) - {"surface", "distance", "style"}
            if unknown:
                raise GeneratorError(f"adjustments: unknown match dimension {sorted(unknown)} for {key}")
    return skills


def apply_adjustments(value: float, cell: tuple[str, str, str], rules: list[dict[str, Any]],
                      scope: str, cap: float) -> float:
    """Apply the matching rules in order; ``scope`` is "generic" or "course"."""
    for rule in rules:
        if scope == "course" and rule.get("scope", "all") == "generic":
            continue
        if not _rule_matches(rule.get("match") or {}, cell):
            continue
        operand = float(rule["value"])
        operation = rule["operation"]
        if operation == "override":
            value = operand
        elif operation == "floor":
            value = max(value, operand)
        elif operation == "cap":
            value = min(value, operand)
        else:
            value *= operand
    return max(0.0, min(cap, value))


def _rule_matches(match: dict[str, Any], cell: tuple[str, str, str]) -> bool:
    for name, current in zip(("surface", "distance", "style"), cell):
        expected = match.get(name)
        if expected is None:
            continue
        if current not in (expected if isinstance(expected, list) else [expected]):
            return False
    return True


# ---------------------------------------------------------------- conditions

def _activation_groups(skill: dict[str, Any]) -> list[list[list[dict[str, Any]]]]:
    """Per activation, the OR groups of (precondition AND condition)."""
    result = []
    for activation in skill.get("activations") or []:
        pre = activation.get("precondition", {}).get("or_groups") or [[]]
        cond = activation.get("condition", {}).get("or_groups") or [[]]
        result.append([a + b for a in pre for b in cond])
    return result


def condition_variables(skill: dict[str, Any]) -> set[str]:
    found: set[str] = set()
    for groups in _activation_groups(skill):
        for group in groups:
            found.update(atom.get("variable") for atom in group)
    return found & CONDITION_VARIABLES


def _compare(left: float, operator: str, right: float) -> bool:
    return {
        "==": left == right, "!=": left != right, ">=": left >= right,
        "<=": left <= right, ">": left > right, "<": left < right,
    }[operator]


def condition_satisfied(skill: dict[str, Any], conditions: dict[str, Any]) -> bool | None:
    """Whether the race conditions satisfy the skill's season/weather/ground/time atoms.

    Atoms on other variables are treated as satisfied. ``None`` when a needed
    variable is missing from ``conditions``.
    """
    for groups in _activation_groups(skill):
        for group in groups:
            ok = True
            for atom in group:
                variable = atom.get("variable")
                if variable not in CONDITION_VARIABLES:
                    continue
                if variable not in conditions:
                    return None
                # A list means "one of these values" (Spring = season 1 or 5).
                known = conditions[variable]
                candidates = known if isinstance(known, list) else [known]
                if not any(_compare(float(value), atom["operator"], float(atom["value"])) for value in candidates):
                    ok = False
                    break
            if ok:
                return True
    return False


def cm_condition_history(courses_doc: dict[str, Any]) -> list[dict[str, Any]]:
    history = []
    for entry in (courses_doc.get("courses") or {}).values():
        if str(entry.get("category", "")).startswith("champions_meeting") and entry.get("conditions"):
            history.append(dict(entry["conditions"]))
    return history


def condition_probability(skill: dict[str, Any], history: list[dict[str, Any]]) -> tuple[float, int, int] | None:
    hits = known = 0
    for conditions in history:
        satisfied = condition_satisfied(skill, conditions)
        if satisfied is None:
            continue
        known += 1
        hits += bool(satisfied)
    if not known:
        return None
    return hits / known, hits, known


# ---------------------------------------------------------------- Explorer values

def _row_value(row: list[Any], conditional: bool) -> float:
    win, _win_alone, rate, _mean, expected = row[:5]
    if conditional or expected is None:
        value = (win or 0.0) * (rate or 0.0)
    else:
        value = expected
    return max(0.0, float(value))


def course_row(course: dict[str, Any], style: str, sid: str) -> list[Any] | None:
    """Compact row of a skill on a course for a style.

    Gated skills (Tail Held High, Groundwork...) only pay off in a build set up to
    trigger them; the Explorer's plain row depends on its reference build and is often
    0 on one course. Its "forced" value (build set up for the skill) is used instead.
    """
    row = (course["styles"].get(style) or {}).get(sid)
    gate = ((course.get("gated") or {}).get(style) or {}).get(sid)
    if row is None or not isinstance(gate, dict) or not isinstance(gate.get("forced"), dict):
        return row
    forced = gate["forced"]
    return [forced.get("win"), row[1], forced.get("rate"), forced.get("mean"), forced.get("expected"), *row[5:]]


def is_gated(snapshot: dict[str, Any], skill_id: int) -> bool:
    sid = str(skill_id)
    return any(sid in ((course.get("gated") or {}).get(style) or {})
               for course in snapshot["courses"] for style in STYLES)


def cell_targets(snapshot: dict[str, Any], skill_id: int, *, conditional: bool,
                 probability: float = 1.0) -> dict[tuple[str, str, str], float | None]:
    """Mean Explorer value per (surface, distance, style); ``None`` = out of scope."""
    sid = str(skill_id)
    targets: dict[tuple[str, str, str], float | None] = {}
    for style in STYLES:
        per_cell: dict[tuple[str, str], list[float]] = defaultdict(list)
        has_row: dict[tuple[str, str], bool] = defaultdict(bool)
        for course in snapshot["courses"]:
            cell = (course["surface"], course["distance_category"])
            row = course_row(course, style, sid)
            per_cell[cell].append(_row_value(row, conditional) * probability if row else 0.0)
            has_row[cell] |= row is not None
        surface_values: dict[str, list[float]] = defaultdict(list)
        for (surface, distance), values in per_cell.items():
            if has_row[(surface, distance)]:
                surface_values[surface].extend(values)
        for surface in SURFACES:
            for distance in DISTANCES:
                values = per_cell.get((surface, distance), [])
                if not values or not has_row[(surface, distance)]:
                    targets[(surface, distance, style)] = None
                    continue
                mean = statistics.fmean(values)
                n = len(values)
                if n < SHRINK_MIN_COURSES:
                    surface_mean = statistics.fmean(surface_values[surface])
                    mean = (n * mean + SHRINK_MIN_COURSES * surface_mean) / (n + SHRINK_MIN_COURSES)
                targets[(surface, distance, style)] = mean
    return targets


def style_points(snapshot: dict[str, Any], skill_id: int, style: str) -> tuple[float, float] | None:
    """Mean expected points and mean trigger rate over courses with a row."""
    sid = str(skill_id)
    rows = [course_row(course, style, sid) for course in snapshot["courses"]]
    rows = [row for row in rows if row]
    if not rows:
        return None
    return (statistics.fmean(_row_value(row, False) for row in rows),
            statistics.fmean(float(row[2] or 0.0) for row in rows))


def percentile(values: list[float], pct: float) -> float:
    ordered = sorted(values)
    if not ordered:
        raise GeneratorError("No values to compute the reference percentile")
    position = (len(ordered) - 1) * pct / 100.0
    low = math.floor(position)
    high = min(low + 1, len(ordered) - 1)
    return ordered[low] + (ordered[high] - ordered[low]) * (position - low)


def scale_value(points: float, reference: float, params: Params) -> float:
    ratio = max(0.0, points) / reference
    if params.curve == "sqrt":
        ratio = math.sqrt(ratio)
    return min(params.cap, ratio)


# ---------------------------------------------------------------- schema v3 fit

Cell = tuple[str, str, str]


def _fit_dimensions(targets: dict[Cell, float], iterations: int = 400) -> dict[str, dict[str, float]]:
    """Least squares for (surface + distance + style) / 3 ~ target, each >= 0.01."""
    start = statistics.fmean(targets.values())
    dims: dict[str, dict[str, float]] = {"surface": {}, "distance": {}, "style": {}}
    for surface, distance, style in targets:
        dims["surface"][surface] = start
        dims["distance"][distance] = start
        dims["style"][style] = start
    order = (("surface", 0), ("distance", 1), ("style", 2))
    for _ in range(iterations):
        change = 0.0
        for name, index in order:
            for key in dims[name]:
                residuals = []
                for cell, target in targets.items():
                    if cell[index] != key:
                        continue
                    others = sum(dims[other][cell[other_index]] for other, other_index in order if other != name)
                    residuals.append(3.0 * target - others)
                value = max(0.01, statistics.fmean(residuals))
                change = max(change, abs(value - dims[name][key]))
                dims[name][key] = value
        if change < 1e-7:
            break
    return dims


def group_rules(cells: dict[Cell, float], reason: str) -> list[dict[str, Any]]:
    """Override rules covering ``cells``, merged into Surface x Distance x Style products."""
    rules = []
    by_value: dict[float, list[Cell]] = defaultdict(list)
    for cell, value in cells.items():
        by_value[value].append(cell)
    for value in sorted(by_value):
        styles_by_pair: dict[tuple[str, str], set[str]] = defaultdict(set)
        for surface, distance, style in by_value[value]:
            styles_by_pair[(surface, distance)].add(style)
        pairs_by_styles: dict[tuple[str, ...], list[tuple[str, str]]] = defaultdict(list)
        for pair, styles in styles_by_pair.items():
            pairs_by_styles[tuple(s for s in STYLES if s in styles)].append(pair)
        for styles, pairs in pairs_by_styles.items():
            surfaces = [s for s in SURFACES if any(p[0] == s for p in pairs)]
            distances = [d for d in DISTANCES if any(p[1] == d for p in pairs)]
            if len(surfaces) * len(distances) == len(pairs):
                blocks = [(surfaces, distances)]
            else:
                blocks = [([s], [d for d in DISTANCES if (s, d) in pairs]) for s in surfaces]
            for block_surfaces, block_distances in blocks:
                match: dict[str, Any] = {}
                if len(block_surfaces) < len(SURFACES):
                    match["surface"] = _one_or_list(block_surfaces)
                if len(block_distances) < len(DISTANCES):
                    match["distance"] = _one_or_list(block_distances)
                if len(styles) < len(STYLES):
                    match["style"] = _one_or_list(list(styles))
                rules.append({"match": match, "operation": "override", "value": value, "reason": reason})
    return rules


def _one_or_list(values: list[str]) -> str | list[str]:
    return values[0] if len(values) == 1 else list(values)


def resolve(entry: dict[str, Any], cell: Cell) -> float:
    return _profile_weight(entry, *cell)[0]


def fit_entry(targets: dict[Cell, float], params: Params) -> dict[str, Any]:
    """Schema v3 entry approximating ``targets`` (cells the engine does not zero)."""
    values = list(targets.values())
    nonzero = {cell: value for cell, value in targets.items() if value > ZERO}
    if not nonzero:
        return {"base": 0.0}
    if max(values) - min(values) < params.flat_threshold:
        return {"base": round(statistics.fmean(values), 2)}
    entry: dict[str, Any] = {"base": round(statistics.fmean(nonzero.values()), 2)}
    for name, values_by_key in _fit_dimensions(nonzero).items():
        order = {"surface": SURFACES, "distance": DISTANCES, "style": STYLES}[name]
        entry[name] = {key: max(0.01, round(values_by_key[key], 2)) for key in order if key in values_by_key}
    rules = []
    zeros = {cell: 0.0 for cell, value in targets.items() if value <= ZERO}
    if zeros:
        rules += group_rules(zeros, "Explorer: no measurable gain")
        entry["profiles"] = rules
    residuals = {}
    for cell, target in nonzero.items():
        error = abs(resolve(entry, cell) - target)
        if error > params.residual_abs and error > params.residual_rel * target:
            residuals[cell] = round(target, 2)
    if residuals:
        rules += group_rules(residuals, "Explorer: exact cell value")
        entry["profiles"] = rules
    return entry


# ---------------------------------------------------------------- generation

def _source(key: str, skill: dict[str, Any] | None, snapshot: dict[str, Any],
            history: list[dict[str, Any]]) -> tuple[str, str, tuple[float, int, int] | None]:
    if skill is None:
        return "manual_unmapped", "no skill for this Spark in the Global MDB", None
    meta = snapshot["skills"].get(str(skill["skill_id"]))
    if meta is None or not any(
        str(skill["skill_id"]) in (course["styles"].get(style) or {})
        for course in snapshot["courses"] for style in STYLES
    ):
        return "manual_unmodelled", "no Skill Explorer row", None
    if meta.get("category") in EXCLUDED_CATEGORIES:
        return "manual_excluded", "recovery skill, excluded by decision", None
    if meta.get("category") in UNMODELLED_CATEGORIES:
        return "manual_unmodelled", "debuff: the Explorer measures the runner's own gain", None
    if condition_variables(skill):
        probability = condition_probability(skill, history)
        if probability is None:
            return "manual_unmodelled", "condition with no CM history", None
        return "explorer_conditional", "", probability
    return "explorer", "", None


def _engine_cells(skill: dict[str, Any]) -> list[Cell]:
    hints = skill.get("profile_hints") or {}
    return [(s, d, y) for s in SURFACES for d in DISTANCES for y in STYLES
            if _mechanically_compatible(hints, s, d, y)]


def generate(snapshot: dict[str, Any], catalog: dict[str, Any], current: dict[str, Any],
             courses_doc: dict[str, Any], access: dict[str, Any], params: Params,
             adjustments: dict[str, list[dict[str, Any]]] | None = None) -> dict[str, Any]:
    adjustments = adjustments or {}
    skills_by_key = white_skills_by_catalog_key(catalog)
    groups_by_key = {g["catalog_key"]: g for g in catalog.get("white_skill_spark_groups") or [] if g.get("catalog_key")}
    current_skills = current.get("skills") or {}
    missing = sorted(set(current_skills) - set(skills_by_key) - KNOWN_UNMAPPED)
    if missing:
        raise GeneratorError("Keys of the current file missing from the catalogue: " + ", ".join(missing))
    unknown_access = sorted(set(access.get("skills") or {}) - set(skills_by_key))
    if unknown_access:
        raise GeneratorError("skill_access keys missing from the catalogue: " + ", ".join(unknown_access))
    unknown_adjusted = sorted(set(adjustments) - set(skills_by_key))
    if unknown_adjusted:
        raise GeneratorError("adjustment keys missing from the catalogue: " + ", ".join(unknown_adjusted))
    history = cm_condition_history(courses_doc)
    stamp = str(snapshot["metadata"].get("fetched_at_utc", ""))[:10]

    records: dict[str, dict[str, Any]] = {}
    for key in sorted(set(skills_by_key) | set(current_skills)):
        skill = skills_by_key.get(key)
        source, why, probability = _source(key, skill, snapshot, history)
        group = groups_by_key.get(key) or {}
        record: dict[str, Any] = {"key": key, "source": source, "why": why, "skill": skill,
                                  "name": group.get("spark_name") or (skill or {}).get("name") or key,
                                  "hints": group.get("direct_support_hint_card_count")}
        if source.startswith("explorer"):
            p = probability[0] if probability else 1.0
            record["probability"] = probability
            record["points"] = cell_targets(snapshot, skill["skill_id"], conditional=bool(probability), probability=p)
        records[key] = record

    reference = {}
    for style in STYLES:
        means = []
        for record in records.values():
            if record["source"] != "explorer":
                continue
            cells = [v for (s, d, y), v in record["points"].items() if y == style and v is not None]
            if cells:
                means.append(statistics.fmean(cells))
        reference[style] = percentile(means, params.percentile)

    output_skills: dict[str, Any] = {}
    for key, record in records.items():
        skill = record["skill"]
        if not record["source"].startswith("explorer"):
            if key in adjustments:
                raise GeneratorError(f"adjustments only apply to Explorer skills, not {key} ({record['source']})")
            entry = dict(current_skills.get(key) or {"base": current.get("default_weight", 0.02)})
            note = entry.get("notes", "")
            prefix = f"[{record['source']}] {record['why']}."
            # Rerunning on a generated file must not stack the prefix.
            note = note[len(prefix):].lstrip() if note.startswith(prefix) else note
            entry["notes"] = prefix + (f" {note}" if note else "")
            output_skills[key] = entry
            continue
        record["access"] = {style: access_multiplier(access, key, style) for style in STYLES}
        engine_cells = _engine_cells(skill)  # canonical order: reproducible output
        targets = {}
        for cell in engine_cells:
            points = record["points"][cell]
            value = 0.0 if points is None else scale_value(points, reference[cell[2]], params)
            if key in adjustments:
                value = apply_adjustments(value, cell, adjustments[key], "generic", params.cap)
            targets[cell] = value * record["access"][cell[2]]
        record["targets"] = targets
        record["adjustments"] = adjustments.get(key) or []
        entry = fit_entry(targets, params) if targets else {"base": 0.0}
        entry["notes"] = _explorer_note(record, snapshot, stamp)
        output_skills[key] = entry
        record["entry"] = entry

    document = {
        "schema_version": 3,
        "description": (
            "Default White-Spark priorities generated from a hand-taken uma.moe Skill Explorer "
            "snapshot (win rate added to a reference build x trigger rate, averaged per Surface x "
            "Distance x Style and scaled so the 97th percentile of each style is 1.0). Recovery "
            "skills, debuffs and skills the Explorer does not simulate keep their previous manual "
            "values. See docs/WHITE_PRIORITIES_GENERATOR_SPEC.md."
        ),
        "default_weight": current.get("default_weight", 0.02),
        "generator": {
            "version": GENERATOR_VERSION,
            "snapshot_version": snapshot["metadata"].get("data_version"),
            "snapshot_fetched_at_utc": snapshot["metadata"].get("fetched_at_utc"),
            "explorer_model": (snapshot["metadata"].get("model") or {}).get("variant"),
            "catalog_master_sha256": (catalog.get("metadata") or {}).get("master_sha256"),
            "parameters": params.as_dict(),
            "reference_points": {style: round(value, 4) for style, value in reference.items()},
            "access_scenario": access.get("scenario"),
            "source_counts": _count_sources(records),
        },
        "skills": output_skills,
    }
    validate_skill_priorities_config(document)
    return {"document": document, "records": records, "reference": reference}


def _count_sources(records: dict[str, dict[str, Any]]) -> dict[str, int]:
    counts: dict[str, int] = defaultdict(int)
    for record in records.values():
        counts[record["source"]] += 1
    return dict(sorted(counts.items()))


def _explorer_note(record: dict[str, Any], snapshot: dict[str, Any], stamp: str) -> str:
    parts = []
    for style in STYLES:
        stats = style_points(snapshot, record["skill"]["skill_id"], style)
        parts.append(f"{STYLE_SHORT[style]} {stats[0]:.2f}" if stats else f"{STYLE_SHORT[style]} -")
    note = f"[{record['source']}] Skill Explorer {stamp}, pts " + " / ".join(parts)
    if is_gated(snapshot, record["skill"]["skill_id"]):
        note += "; gated: forced value (build set up to trigger it)"
    if record.get("probability"):
        p, hits, known = record["probability"]
        note += f"; condition met in {hits}/{known} CM (x{p:.2f})"
    if record.get("hints") is not None:
        note += f"; support hints {record['hints']}"
    for rule in record.get("adjustments") or []:
        note += f"; adjusted: {rule['operation']} {rule['value']:g} ({rule['reason']})"
    access = record.get("access") or {}
    if any(value < 1.0 for value in access.values()):
        note += "; access x" + "/".join(f"{access[style]:g}" for style in STYLES)
    return note + "."


# ---------------------------------------------------------------- CM layer (spec section 11)

# Preset racecourse labels that differ from the MDB racecourse skill names.
RACECOURSE_ALIASES = {"ooi": "oi"}
COURSE_RULE_MIN_DIFF = 0.05


def racecourse_track_ids(catalog: dict[str, Any]) -> dict[str, int]:
    """Racecourse name (lowercase) -> track_id, read from the "<Name> Racecourse" skills."""
    result: dict[str, int] = {}
    for skill in catalog.get("skills") or []:
        name = str(skill.get("name") or "")
        if " Racecourse" not in name:
            continue
        place = name.split(" Racecourse")[0].strip().lower()
        for groups in _activation_groups(skill):
            for group in groups:
                for atom in group:
                    if atom.get("variable") == "track_id" and atom.get("operator") == "==":
                        result.setdefault(place, int(atom["value"]))
    return result


def preset_courses(preset: dict[str, Any], snapshot: dict[str, Any], tracks: dict[str, int]) -> list[dict[str, Any]]:
    race = preset.get("race") or {}
    place = str(race.get("racecourse") or "").strip().lower()
    track = tracks.get(RACECOURSE_ALIASES.get(place, place))
    if track is None:
        return []
    return [course for course in snapshot["courses"]
            if course.get("track_id") == track and course.get("distance") == race.get("distance_m")
            and course.get("surface") == race.get("surface")]


def course_value(record: dict[str, Any], courses: list[dict[str, Any]], style: str,
                 conditions: dict[str, Any]) -> float:
    """Explorer points on the exact course(s) of a CM, before scaling."""
    sid = str(record["skill"]["skill_id"])
    conditional = record["source"] == "explorer_conditional"
    factor = 1.0
    if conditional:
        satisfied = condition_satisfied(record["skill"], conditions) if conditions else None
        factor = record["probability"][0] if satisfied is None else float(satisfied)
    values = []
    for course in courses:
        row = course_row(course, style, sid)
        values.append(_row_value(row, conditional) * factor if row else 0.0)
    return statistics.fmean(values)


def _has_course_static_condition(skill: dict[str, Any] | None) -> bool:
    return bool(skill) and any(atom.get("category") == "course_static"
                               for groups in _activation_groups(skill)
                               for group in groups for atom in group)


def build_cm_layer(result: dict[str, Any], snapshot: dict[str, Any], catalog: dict[str, Any],
                   courses_doc: dict[str, Any], adjustments: dict[str, list[dict[str, Any]]],
                   params: Params) -> dict[str, Any]:
    """Exact-course override rules for every Champions Meeting preset the Explorer covers."""
    tracks = racecourse_track_ids(catalog)
    reference = result["reference"]
    stamp = str(snapshot["metadata"].get("fetched_at_utc", ""))[:10]
    presets: dict[str, Any] = {}
    for preset_key, preset in sorted((courses_doc.get("courses") or {}).items()):
        if not str(preset.get("category", "")).startswith("champions_meeting"):
            continue
        profile = preset.get("profile") or {}
        surface, distance = profile.get("surface"), profile.get("distance")
        courses = preset_courses(preset, snapshot, tracks)
        report: dict[str, Any] = {"label": preset.get("label", preset_key),
                                  "course_ids": [c["course_id"] for c in courses],
                                  "replaced_rules": len(preset.get("skills") or {}), "skills": {}, "changes": []}
        presets[preset_key] = report
        if not courses:
            continue
        conditions = preset.get("conditions") or {}
        report["source"] = f"Skill Explorer {stamp}, exact course " + ", ".join(str(c["course_id"]) for c in courses)
        for key, record in result["records"].items():
            if not record["source"].startswith("explorer"):
                continue
            access = record.get("access") or {}
            # Greens always get an exact rule: otherwise the engine applies its fixed
            # course-condition values to them.
            always = _has_course_static_condition(record["skill"])
            by_value: dict[float, list[str]] = defaultdict(list)
            for style in STYLES:
                cell = (surface, distance, style)
                if cell not in record["targets"]:
                    continue  # mechanically incompatible: the engine keeps 0
                value = scale_value(course_value(record, courses, style, conditions), reference[style], params)
                value = apply_adjustments(value, cell, adjustments.get(key) or [], "course", params.cap)
                value = round(value * access.get(style, 1.0), 2)
                generic = resolve(record["entry"], cell)
                differs = abs(value - generic) >= COURSE_RULE_MIN_DIFF
                if differs:
                    report["changes"].append((abs(value - generic), record["name"], style, generic, value))
                if differs or always:
                    by_value[value].append(style)
            if not by_value:
                continue
            rules = []
            for value, styles in sorted(by_value.items()):
                # The source is written once per preset (skill_rules_source) to keep the file small.
                rule: dict[str, Any] = {"operation": "override", "value": value}
                if len(styles) < len(STYLES):
                    rule = {"match": {"style": _one_or_list(styles)}, **rule}
                rules.append(rule)
            report["skills"][key] = {"rules": rules}
    return presets


def apply_cm_layer(courses_doc: dict[str, Any], presets: dict[str, Any], snapshot: dict[str, Any]) -> dict[str, Any]:
    document = json.loads(json.dumps(courses_doc))
    for preset_key, report in presets.items():
        if report["course_ids"]:
            document["courses"][preset_key]["skills"] = report["skills"]
            document["courses"][preset_key]["skill_rules_source"] = report["source"]
    document.setdefault("metadata", {})["generated_skill_rules"] = {
        "generator": "scripts/generate_white_priorities.py",
        "snapshot_version": snapshot["metadata"].get("data_version"),
        "presets": sorted(key for key, report in presets.items() if report["course_ids"]),
        "note": "Champions Meeting skill rules are exact-course Skill Explorer values; they replace the generic value.",
    }
    return document


def dump_course_overrides(document: dict[str, Any]) -> str:
    """Indented JSON with one line per skill rule set, to keep the presets file readable and small."""
    copy = json.loads(json.dumps(document))
    blocks: dict[str, str] = {}
    indent = " " * 6  # root > courses > preset > "skills"
    for preset_key, preset in (copy.get("courses") or {}).items():
        skills = preset.get("skills")
        if not skills:
            continue
        token = f"__SKILLS__{preset_key}__"
        lines = [f"{indent}  {json.dumps(key, ensure_ascii=False)}: {json.dumps(value, ensure_ascii=False)}"
                 for key, value in skills.items()]
        blocks[json.dumps(token)] = "{\n" + ",\n".join(lines) + f"\n{indent}}}"
        preset["skills"] = token
    text = json.dumps(copy, ensure_ascii=False, indent=2)
    for token, block in blocks.items():
        text = text.replace(token, block)
    return text + "\n"


# ---------------------------------------------------------------- audit

def _style_mean(entry: dict[str, Any] | None, cells: Iterable[Cell], style: str, default: float) -> float | None:
    values = [resolve(entry, cell) if entry else default for cell in cells if cell[2] == style]
    return statistics.fmean(values) if values else None


def audit_rows(result: dict[str, Any], current: dict[str, Any]) -> list[dict[str, Any]]:
    rows = []
    default = float(current.get("default_weight", 0.02))
    current_skills = current.get("skills") or {}
    new_skills = result["document"]["skills"]
    for key, record in result["records"].items():
        skill = record["skill"]
        cells = _engine_cells(skill) if skill else [(s, d, y) for s in SURFACES for d in DISTANCES for y in STYLES]
        row: dict[str, Any] = {"key": key, "name": record["name"], "source": record["source"],
                               "hints": record.get("hints")}
        for style in STYLES:
            before = _style_mean(current_skills.get(key), cells, style, default)
            after = _style_mean(new_skills.get(key), cells, style, default)
            row[f"before_{style}"] = before
            row[f"after_{style}"] = after
        targets = record.get("targets") or {}
        entry = record.get("entry")
        row["max_fit_error"] = max((abs(resolve(entry, c) - t) for c, t in targets.items()), default=0.0) if entry else 0.0
        row["rules"] = len((entry or {}).get("profiles") or [])
        rows.append(row)
    return rows


def _fmt(value: float | None) -> str:
    return "-" if value is None else f"{value:.2f}"


def write_audit(result: dict[str, Any], current: dict[str, Any], snapshot: dict[str, Any],
                sqrt_result: dict[str, Any] | None, out_dir: Path,
                presets: dict[str, Any] | None = None) -> None:
    rows = audit_rows(result, current)
    with (out_dir / "audit.csv").open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        for row in rows:
            writer.writerow({k: (round(v, 3) if isinstance(v, float) else v) for k, v in row.items()})

    generator = result["document"]["generator"]
    sqrt_rows = {row["key"]: row for row in audit_rows(sqrt_result, current)} if sqrt_result else {}
    lines = [
        "# Audit des priorités White générées",
        "",
        f"Photo `{generator['snapshot_version']}` ({generator['snapshot_fetched_at_utc']}), "
        f"modèle `{generator['explorer_model']}`, courbe `{generator['parameters']['curve']}`.",
        "",
        "Valeurs moyennes par style sur les cases que le moteur ne met pas à 0. "
        "« Avant » = fichier actuel, « Après » = fichier généré.",
        "",
        "## Références de l'échelle (points de WR = 1,0)",
        "",
        "| Style | Points |", "|---|---|",
    ]
    lines += [f"| {style} | {value:.2f} |" for style, value in result["reference"].items()]
    lines += ["", "## Skills par source", "", "| Source | Nombre |", "|---|---|"]
    lines += [f"| `{source}` | {count} |" for source, count in generator["source_counts"].items()]

    for style in STYLES:
        ranked = sorted((r for r in rows if r["source"].startswith("explorer")),
                        key=lambda r: -(r[f"after_{style}"] or 0.0))[:25]
        lines += ["", f"## Top 25 — {style}", "",
                  "| Skill | Avant | Après | Racine | Pts | Taux | Hints | Source |",
                  "|---|---|---|---|---|---|---|---|"]
        for r in ranked:
            stats = style_points(snapshot, r_skill_id(result, r["key"]), style)
            sqrt_after = (sqrt_rows.get(r["key"]) or {}).get(f"after_{style}")
            lines.append(
                f"| {r['name']} | {_fmt(r[f'before_{style}'])} | {_fmt(r[f'after_{style}'])} | "
                f"{_fmt(sqrt_after)} | {_fmt(stats[0] if stats else None)} | "
                f"{_fmt(stats[1] if stats else None)} | {r['hints'] if r['hints'] is not None else '-'} | "
                f"{r['source']} |")

    def biggest(r: dict[str, Any]) -> float:
        return max(abs((r[f"after_{s}"] or 0.0) - (r[f"before_{s}"] or 0.0)) for s in STYLES)

    changed = sorted(rows, key=lambda r: -biggest(r))[:50]
    lines += ["", "## 50 plus gros écarts", "",
              "| Skill | Source | Avant F/P/L/E | Après F/P/L/E |", "|---|---|---|---|"]
    for r in changed:
        before = " / ".join(_fmt(r[f"before_{s}"]) for s in STYLES)
        after = " / ".join(_fmt(r[f"after_{s}"]) for s in STYLES)
        lines.append(f"| {r['name']} | {r['source']} | {before} | {after} |")

    adjusted = [r for r in rows if result["records"][r["key"]].get("adjustments")]
    lines += ["", "## Ajustements experts", "",
              "| Skill | Règles | Après F/P/L/E |", "|---|---|---|"]
    for r in adjusted:
        rules = "; ".join(f"{rule['operation']} {rule['value']:g} {rule.get('match') or ''} [{rule.get('scope', 'all')}]"
                          for rule in result["records"][r["key"]]["adjustments"])
        lines.append(f"| {r['name']} | {rules} | " + " / ".join(_fmt(r[f"after_{s}"]) for s in STYLES) + " |")

    conditional = [r for r in result["records"].values() if r["source"] == "explorer_conditional"]
    lines += ["", "## Skills de condition", "", "| Skill | Condition remplie | Facteur |", "|---|---|---|"]
    for r in sorted(conditional, key=lambda r: r["key"]):
        p, hits, known = r["probability"]
        lines.append(f"| {r['name']} | {hits}/{known} CM | {p:.2f} |")

    suggestions = sorted((r for r in rows if r["source"].startswith("explorer") and (r["hints"] or 0) >= 12),
                         key=lambda r: -(r["hints"] or 0))
    lines += ["", "## Accès : candidats à examiner (12 cartes support ou plus)", "",
              "Suggestion seulement : rien n'est appliqué sans entrée dans `data/skill_access.json`.", "",
              "| Skill | Cartes | Après F/P/L/E |", "|---|---|---|"]
    for r in suggestions:
        lines.append(f"| {r['name']} | {r['hints']} | " + " / ".join(_fmt(r[f"after_{s}"]) for s in STYLES) + " |")

    manual = sorted((r for r in rows if not r["source"].startswith("explorer")), key=lambda r: (r["source"], r["key"]))
    lines += ["", "## Skills gardés à la main", "", "| Clé | Source | Raison |", "|---|---|---|"]
    for r in manual:
        lines.append(f"| `{r['key']}` | {r['source']} | {result['records'][r['key']]['why']} |")

    if presets:
        lines += ["", "## Couche CM", "",
                  "Valeurs de la course exacte, qui remplacent la valeur générique quand la CM est choisie. "
                  "Une règle n'est écrite que si elle s'écarte d'au moins 0,05 du générique, et toujours pour "
                  "les green skills (le moteur leur appliquerait sinon ses valeurs fixes).", "",
                  "| CM | Course(s) Explorer | Skills réglés | Anciennes règles | Plus gros écarts au générique |",
                  "|---|---|---|---|---|"]
        for report in presets.values():
            if not report["course_ids"]:
                lines.append(f"| {report['label']} | absente | - | gardées ({report['replaced_rules']}) | - |")
                continue
            top = sorted(report["changes"], reverse=True)[:4]
            changes = "; ".join(f"{name} {STYLE_SHORT[style]} {generic:.2f}→{value:.2f}"
                                for _diff, name, style, generic, value in top)
            lines.append(f"| {report['label']} | {', '.join(map(str, report['course_ids']))} | "
                         f"{len(report['skills'])} | remplacées ({report['replaced_rules']}) | {changes} |")

    loose = sorted((r for r in rows if r["max_fit_error"] > 0.05), key=lambda r: -r["max_fit_error"])
    lines += ["", "## Contrôle de l'ajustement (écart max > 0,05)", "",
              "| Skill | Écart max | Règles |", "|---|---|---|"]
    lines += [f"| {r['name']} | {r['max_fit_error']:.2f} | {r['rules']} |" for r in loose]
    lines.append("")
    (out_dir / "audit.md").write_text("\n".join(lines), encoding="utf-8", newline="\n")


def r_skill_id(result: dict[str, Any], key: str) -> int:
    return result["records"][key]["skill"]["skill_id"]


# ---------------------------------------------------------------- CLI

def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--snapshot", type=Path, help="Skill Explorer snapshot (default: latest)")
    parser.add_argument("--catalog", type=Path, default=DEFAULT_CATALOG)
    parser.add_argument("--current", type=Path, default=DEFAULT_PRIORITIES)
    parser.add_argument("--courses", type=Path, default=DEFAULT_COURSES)
    parser.add_argument("--access", type=Path, default=DEFAULT_ACCESS)
    parser.add_argument("--adjustments", type=Path, default=DEFAULT_ADJUSTMENTS)
    parser.add_argument("--out", type=Path, help="Output directory")
    parser.add_argument("--curve", choices=("linear", "sqrt"), default="linear")
    parser.add_argument("--percentile", type=float, default=97.0)
    parser.add_argument("--cap", type=float, default=1.35)
    args = parser.parse_args(argv)

    snapshot_path = args.snapshot or latest_snapshot()
    snapshot = read_json(snapshot_path)
    catalog = read_json(args.catalog)
    current = read_json(args.current)
    courses_doc = read_json(args.courses)
    access = load_access(args.access)
    adjustments = load_adjustments(args.adjustments)
    params = Params(curve=args.curve, percentile=args.percentile, cap=args.cap)
    result = generate(snapshot, catalog, current, courses_doc, access, params, adjustments)
    other_curve = "sqrt" if params.curve == "linear" else "linear"
    other = generate(snapshot, catalog, current, courses_doc, access,
                     Params(curve=other_curve, percentile=args.percentile, cap=args.cap), adjustments)

    out_dir = args.out or DEFAULT_OUT / snapshot_path.name.removesuffix(".json.gz")
    out_dir.mkdir(parents=True, exist_ok=True)
    target = out_dir / "default_skill_priorities.json"
    with target.open("w", encoding="utf-8", newline="\n") as stream:
        json.dump(result["document"], stream, ensure_ascii=False, indent=2)
        stream.write("\n")
    presets = build_cm_layer(result, snapshot, catalog, courses_doc, adjustments, params)
    (out_dir / "default_course_overrides.json").write_text(
        dump_course_overrides(apply_cm_layer(courses_doc, presets, snapshot)), encoding="utf-8", newline="\n")
    write_audit(result, current, snapshot, other if params.curve == "linear" else None, out_dir, presets)
    covered = sum(1 for report in presets.values() if report["course_ids"])
    print(f"CM presets with exact-course rules: {covered}/{len(presets)}")
    counts = result["document"]["generator"]["source_counts"]
    print(f"Wrote {target} ({len(result['document']['skills'])} skills: {counts})")
    print(f"Audit: {out_dir / 'audit.md'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
