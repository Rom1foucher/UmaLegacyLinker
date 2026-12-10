from __future__ import annotations

import csv
import hashlib
import json
import math
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable

from uma_legacy_linker.output_history import write_json_with_history
from uma_legacy_linker.paths import resource_base_dir
from uma_legacy_linker.veteran_identity import (
    canonical_veteran_label,
    canonical_veteran_labels,
)

from uma_legacy_linker.competitive_events import upcoming_competitive_presets
from uma_legacy_linker.solver_pairs import PairPreparation
from uma_legacy_linker.solver_runtime import solver_search, optimized_solver
from uma_legacy_linker.transfer_portfolio import minimum_portfolio
from uma_legacy_linker.transfer_coverage import build_transfer_reason
from uma_legacy_linker.transfer_comparison import frozen_veteran
from uma_legacy_linker.parent_optimizer import (
    DISTANCES,
    STYLES,
    SURFACES,
    AffinityResolver,
    OptimizerError,
    _affinity_score,
    _blue_score,
    _branch_affinity,
    _branch_inheritance_affinities,
    _candidate_identity,
    _factor_list,
    _future_grandparent_pink_score,
    _future_grandparent_white_score,
    _lineage_members,
    _member_g1,
    _mode_weights,
    _pink_score,
    _race_scenario_score,
    _race_skill_map,
    _selected_weight_lookup,
    _unique_score,
    _weighted_total,
    _white_generation_support_score,
    _white_score,
    load_ace_options,
)
from uma_legacy_linker.loop_projects import (
    carrier_count,
    lineage_presence,
    loop_deficits,
    loop_level,
    loop_requirements,
    protected_projects,
    protected_skills,
)
from uma_legacy_linker.spark_protection import (
    build_spark_heritage,
    compare_spark_heritage,
    effective_skill_keys,
)


class TransferHelperError(RuntimeError):
    pass


@dataclass(frozen=True)
class TransferHelperResult:
    report_json_path: Path
    candidates_csv_path: Path
    summary_txt_path: Path
    protected_count: int
    safe_transfer_count: int
    recommended_transfer_count: int
    review_count: int
    keep_count: int
    records: tuple[dict[str, Any], ...]
    settings: dict[str, Any]


@dataclass(frozen=True)
class ProfileContext:
    key: str
    label: str
    surface: str
    distance: str
    style: str
    course_key: str | None = None
    course_conditions: dict[str, Any] | None = None
    scope: str = "permanent"


FAST_STYLES = ("front_runner", "pace_chaser", "late_surger")
PERMANENT_ARCHETYPES = (
    ("turf", "sprint"),
    ("turf", "mile"),
    ("turf", "medium"),
    ("turf", "long"),
    ("dirt", "sprint"),
    ("dirt", "mile"),
)


@dataclass
class DominanceAccumulator:
    parent_no_worse: bool = True
    grandparent_no_worse: bool = True
    pair_support_no_worse: bool = True
    parent_sum_delta: float = 0.0
    grandparent_sum_delta: float = 0.0
    parent_count: int = 0
    grandparent_count: int = 0
    minimum_delta: float = math.inf
    maximum_delta: float = -math.inf
    context_deltas: list[dict[str, Any]] = field(default_factory=list)

    def _record_context_delta(
        self,
        role: str,
        context: ProfileContext | None,
        loser_score: float,
        winner_score: float,
        delta: float,
    ) -> None:
        if context is None:
            return
        self.context_deltas.append(
            {
                "role": role,
                "context_key": context.key,
                "profile": context.label,
                "scope": context.scope,
                "surface": context.surface,
                "distance": context.distance,
                "style": context.style,
                "course_key": context.course_key,
                "candidate_score": round(float(loser_score), 6),
                "replacement_score": round(float(winner_score), 6),
                "delta": round(float(delta), 6),
            }
        )

    def update_parent(
        self,
        loser_score: float,
        winner_score: float,
        tolerance: float,
        context: ProfileContext | None = None,
    ) -> None:
        delta = float(winner_score) - float(loser_score)
        if delta < -float(tolerance):
            self.parent_no_worse = False
        self.parent_sum_delta += delta
        self.parent_count += 1
        self.minimum_delta = min(self.minimum_delta, delta)
        self.maximum_delta = max(self.maximum_delta, delta)
        self._record_context_delta(
            "parent", context, loser_score, winner_score, delta
        )

    def update_grandparent(
        self,
        loser_score: float,
        winner_score: float,
        tolerance: float,
        context: ProfileContext | None = None,
    ) -> None:
        delta = float(winner_score) - float(loser_score)
        if delta < -float(tolerance):
            self.grandparent_no_worse = False
        self.grandparent_sum_delta += delta
        self.grandparent_count += 1
        self.minimum_delta = min(self.minimum_delta, delta)
        self.maximum_delta = max(self.maximum_delta, delta)
        self._record_context_delta(
            "grandparent", context, loser_score, winner_score, delta
        )

    @property
    def combined_count(self) -> int:
        return self.parent_count + self.grandparent_count

    @property
    def mean_delta(self) -> float:
        if self.combined_count <= 0:
            return 0.0
        return (self.parent_sum_delta + self.grandparent_sum_delta) / self.combined_count

    def as_dict(self) -> dict[str, Any]:
        return {
            "parent_no_worse": self.parent_no_worse,
            "grandparent_no_worse": self.grandparent_no_worse,
            "pair_support_no_worse": self.pair_support_no_worse,
            "parent_mean_delta": round(self.parent_sum_delta / self.parent_count, 6) if self.parent_count else 0.0,
            "grandparent_mean_delta": round(self.grandparent_sum_delta / self.grandparent_count, 6) if self.grandparent_count else 0.0,
            "combined_mean_delta": round(self.mean_delta, 6),
            "minimum_delta": round(self.minimum_delta, 6) if math.isfinite(self.minimum_delta) else 0.0,
            "maximum_delta": round(self.maximum_delta, 6) if math.isfinite(self.maximum_delta) else 0.0,
            "evaluated_parent_contexts": self.parent_count,
            "evaluated_grandparent_contexts": self.grandparent_count,
            "context_deltas": list(self.context_deltas),
        }


def _context_delta_summary(
    context_deltas: Iterable[dict[str, Any]],
) -> dict[str, Any]:
    rows = [dict(item) for item in context_deltas]
    if not rows:
        return {
            "context_deltas": [],
            "worst_context": None,
            "best_context": None,
            "mean_score_lead": 0.0,
            "worst_context_delta": 0.0,
            "best_context_delta": 0.0,
            "viable_parent_comparisons": 0,
            "viable_grandparent_comparisons": 0,
        }
    worst = min(rows, key=lambda item: float(item.get("delta") or 0.0))
    best = max(rows, key=lambda item: float(item.get("delta") or 0.0))
    return {
        "context_deltas": rows,
        "worst_context": dict(worst),
        "best_context": dict(best),
        "mean_score_lead": round(
            sum(float(item.get("delta") or 0.0) for item in rows) / len(rows),
            4,
        ),
        "worst_context_delta": round(float(worst.get("delta") or 0.0), 4),
        "best_context_delta": round(float(best.get("delta") or 0.0), 4),
        "viable_parent_comparisons": sum(
            item.get("role") == "parent" for item in rows
        ),
        "viable_grandparent_comparisons": sum(
            item.get("role") == "grandparent" for item in rows
        ),
    }


def _dominance_evidence(relation: DominanceAccumulator) -> dict[str, Any]:
    summary = _context_delta_summary(relation.context_deltas)
    # Preserve aggregate fields for callers and historical tests that build
    # accumulators without detailed rows.
    summary.update(
        {
            "mean_score_lead": round(relation.mean_delta, 4),
            "worst_context_delta": round(relation.minimum_delta, 4)
            if math.isfinite(relation.minimum_delta)
            else 0.0,
            "best_context_delta": round(relation.maximum_delta, 4)
            if math.isfinite(relation.maximum_delta)
            else 0.0,
            "viable_parent_comparisons": relation.parent_count,
            "viable_grandparent_comparisons": relation.grandparent_count,
        }
    )
    return summary


def _logger_default(_message: str) -> None:
    return


def _read_json(path: Path) -> Any:
    with path.open("r", encoding="utf-8-sig") as stream:
        return json.load(stream)


def _write_json(path: Path, payload: Any) -> None:
    write_json_with_history(path, payload, indent=None)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _write_csv(path: Path, rows: list[dict[str, Any]], fields: list[str]) -> None:
    with path.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields, delimiter=";")
        writer.writeheader()
        for row in rows:
            writer.writerow({field: row.get(field, "") for field in fields})


def _unique_signature(veteran: dict[str, Any]) -> tuple[str, ...]:
    signatures: list[str] = []
    for factor in _factor_list(veteran, "unique"):
        group_id = factor.get("factor_group_id")
        name = str(factor.get("name") or "").strip()
        signatures.append(f"group:{group_id}" if group_id not in (None, 0, "") else f"name:{name}")
    return tuple(sorted(signatures))


def comparison_group_key(veteran: dict[str, Any]) -> str:
    """Return the conservative replacement group for a veteran.

    Costume ID is deliberately preferred over character ID: alternate costumes can
    have different inherited unique skills and must never replace one another.
    The unique signature is retained as a safety check for malformed exports.
    """
    card_id = int(veteran.get("card_id") or 0)
    chara_id = int(veteran.get("chara_id") or 0)
    unique = ",".join(_unique_signature(veteran)) or "none"
    if card_id > 0:
        return f"card:{card_id}|unique:{unique}"
    return f"chara:{chara_id}|unique:{unique}"


def _factor_snapshot(veteran: dict[str, Any]) -> dict[str, Any]:
    """Return a compact, report-friendly view of a veteran's own Sparks."""
    rows: list[dict[str, Any]] = []
    by_type: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for factor in ((veteran.get("factors") or {}).get("all") or []):
        name = str(factor.get("name") or "").strip()
        factor_type = str(factor.get("type") or "unknown")
        try:
            stars = int(factor.get("stars") or 0)
        except (TypeError, ValueError):
            stars = 0
        row = {
            "type": factor_type,
            "name": name,
            "stars": stars,
        }
        rows.append(row)
        by_type[factor_type].append(row)

    type_order = {
        "blue_stat": 0,
        "red_aptitude": 1,
        "white_skill": 2,
        "white_race": 3,
        "race": 3,
        "scenario": 4,
        "unique": 5,
    }
    rows.sort(
        key=lambda row: (
            type_order.get(str(row.get("type")), 99),
            str(row.get("name") or "").casefold(),
            -int(row.get("stars") or 0),
        )
    )
    type_labels = {
        "blue_stat": "Blue",
        "red_aptitude": "Pink",
        "white_skill": "White skill",
        "white_race": "Race",
        "race": "Race",
        "scenario": "Scenario",
        "unique": "Unique",
    }
    summary = "; ".join(
        f"{type_labels.get(str(row.get('type') or ''), str(row.get('type') or 'Spark'))}: "
        f"{row['name']} {row['stars']}★"
        for row in rows
        if row.get("name")
    ) or "none"
    return {
        "all": rows,
        "by_type": {key: value for key, value in sorted(by_type.items())},
        "summary": summary,
    }


def _build_profile_contexts(
    course_payload: dict[str, Any] | None,
    include_course_presets: bool = True,
    *,
    analysis_mode: str = "fast",
    include_permanent_archetypes: bool = True,
    include_upcoming_cm_context: bool = False,
    upcoming_cm_limit: int = 5,
    include_team_trials: bool = False,
    include_generic_profiles: bool = False,
    master_path: str | Path | None = None,
    as_of: datetime | None = None,
) -> list[ProfileContext]:
    """Build a stable cleanup scope, independent from the current CM rotation.

    Fast mode covers six permanent surface/distance archetypes over three
    useful style families.  Upcoming CM/LoH presets are optional extra evidence;
    their absence can never remove a permanent archetype.  Exhaustive mode
    keeps all four styles and may add the legacy course-preset scopes for audit.
    Dirt Medium/Long are event-only: unconditional profiles never include them.
    """

    contexts: list[ProfileContext] = []
    styles = STYLES if analysis_mode == "exhaustive" else FAST_STYLES
    if include_permanent_archetypes:
        contexts.extend(
            ProfileContext(
                key=f"permanent:{surface}:{distance}:{style}",
                label=f"Permanent · {surface}/{distance}/{style}",
                surface=surface,
                distance=distance,
                style=style,
                scope="permanent",
            )
            for surface, distance in PERMANENT_ARCHETYPES
            for style in styles
        )
    if include_generic_profiles and not include_permanent_archetypes:
        contexts.extend(
            ProfileContext(
                key=f"generic:{surface}:{distance}:{style}",
                label=f"Generic · {surface}/{distance}/{style}",
                surface=surface,
                distance=distance,
                style=style,
                scope="generic",
            )
            for surface, distance in PERMANENT_ARCHETYPES
            for style in styles
        )

    if not include_course_presets or not course_payload:
        return contexts

    upcoming = upcoming_competitive_presets(
        course_payload, master_path, as_of=as_of, limit=upcoming_cm_limit,
    )[0] if include_upcoming_cm_context else []
    # include_team_trials is accepted for older callers but no longer adds contexts.
    for course_key, course in upcoming:
        profile = course.get("profile") or {}
        surface = str(profile.get("surface") or "")
        distance = str(profile.get("distance") or "")
        if surface not in SURFACES or distance not in DISTANCES:
            continue
        label = str(course.get("label") or course_key)
        conditions = dict(course.get("conditions") or {})
        category = str(course.get("category") or "")
        scope = ("upcoming_loh" if category.startswith("league_of_heroes") else
                 "upcoming_cm")
        for style in styles:
            contexts.append(
                ProfileContext(
                    key=f"course:{course_key}:{style}",
                    label=f"{label} · {style}",
                    surface=surface,
                    distance=distance,
                    style=style,
                    course_key=str(course_key),
                    course_conditions=conditions,
                    scope=scope,
                )
            )
    # Generic profiles only extend the permanent baseline. Exact-course
    # contexts remain distinct because their weights and conditions can matter.
    return list({context.key: context for context in contexts}.values())


def _ace_variants(
    resolver: AffinityResolver,
    ace_options: Iterable[Any],
    surface: str,
    distance: str,
    style: str,
    *,
    minimum_natural_rank: int | None = None,
) -> list[dict[str, Any]]:
    variants: dict[tuple[int, int, int, int], dict[str, Any]] = {}
    for option in ace_options:
        try:
            ace = resolver.ace_details(int(option.card_id), surface, distance, style)
        except (OptimizerError, KeyError, TypeError, ValueError):
            continue
        aptitudes = ace.get("target_aptitudes") or {}
        if minimum_natural_rank is not None and any(
            int(((aptitudes.get(dimension) or {}).get("rank")) or 0)
            < int(minimum_natural_rank)
            for dimension in ("surface", "distance", "style")
        ):
            continue
        signature = (
            int(ace.get("chara_id") or 0),
            int(((aptitudes.get("surface") or {}).get("rank")) or 0),
            int(((aptitudes.get("distance") or {}).get("rank")) or 0),
            int(((aptitudes.get("style") or {}).get("rank")) or 0),
        )
        variants.setdefault(signature, ace)
    return list(variants.values())


def _rank_percentiles(scores: dict[int, float | None]) -> dict[int, float]:
    valid = [(index, float(score)) for index, score in scores.items() if score is not None]
    if not valid:
        return {}
    valid.sort(key=lambda item: item[1], reverse=True)
    denominator = max(1, len(valid) - 1)
    result: dict[int, float] = {}
    position = 0
    while position < len(valid):
        end = position + 1
        while end < len(valid) and abs(valid[end][1] - valid[position][1]) <= 1e-9:
            end += 1
        percentile = 100.0 * position / denominator
        for index in range(position, end):
            result[valid[index][0]] = percentile
        position = end
    return result


def _profile_quality_metrics(
    scores: dict[int, float | None],
    percentiles: dict[int, float],
    *,
    absolute_floor: float,
    absolute_weight: float,
    leader_weight: float,
    percentile_weight: float,
) -> dict[int, dict[str, float]]:
    valid = [float(score) for score in scores.values() if score is not None]
    if not valid:
        return {}
    leader = max(valid)
    weight_total = max(1e-9, absolute_weight + leader_weight + percentile_weight)
    result: dict[int, dict[str, float]] = {}
    for index, raw_score in scores.items():
        if raw_score is None:
            continue
        score = float(raw_score)
        absolute_component = max(0.0, min(1.0, score / max(1e-9, absolute_floor)))
        leader_component = max(0.0, min(1.0, score / max(1e-9, leader)))
        percentile = float(percentiles.get(index, 100.0))
        percentile_component = max(0.0, min(1.0, 1.0 - percentile / 100.0))
        utility = (
            absolute_component * absolute_weight
            + leader_component * leader_weight
            + percentile_component * percentile_weight
        ) / weight_total
        result[index] = {
            "utility": utility,
            "relative_to_leader": leader_component,
            "leader_score": leader,
            "score_gap_to_leader": leader - score,
        }
    return result

def _is_globally_competitive(
    score: float | None,
    quality: dict[str, float] | None,
    *,
    competitive_score_floor: float,
    competitive_utility_floor: float,
    minimum_absolute_floor_ratio: float,
) -> bool:
    if score is None or not quality:
        return False
    return (
        float(score) >= float(competitive_score_floor) * float(minimum_absolute_floor_ratio)
        and float(quality.get("utility", 0.0)) >= float(competitive_utility_floor)
    )


def _update_group_dominance_for_scores(
    group_indices: list[int],
    relations: dict[tuple[int, int], DominanceAccumulator],
    parent_scores: dict[int, float | None],
    grandparent_scores: dict[int, float | None],
    parent_quality: dict[int, dict[str, float]],
    grandparent_quality: dict[int, dict[str, float]],
    *,
    competitive_score_floor: float,
    competitive_utility_floor: float,
    minimum_absolute_floor_ratio: float,
    dominance_tolerance: float,
    context: ProfileContext | None = None,
    capture_details: bool = True,
) -> tuple[bool, bool]:
    """Update same-costume dominance only in globally viable role contexts.

    A marginal advantage in a context where every copy of that card is globally
    outclassed must not preserve an otherwise redundant veteran. For example,
    the least-bad Mejiro Ryan on Dirt is irrelevant when no Ryan is competitive
    against the complete local parent pool on Dirt.
    """
    parent_viable = any(
        _is_globally_competitive(
            parent_scores.get(index),
            parent_quality.get(index),
            competitive_score_floor=competitive_score_floor,
            competitive_utility_floor=competitive_utility_floor,
            minimum_absolute_floor_ratio=minimum_absolute_floor_ratio,
        )
        for index in group_indices
    )
    grandparent_viable = any(
        _is_globally_competitive(
            grandparent_scores.get(index),
            grandparent_quality.get(index),
            competitive_score_floor=competitive_score_floor,
            competitive_utility_floor=competitive_utility_floor,
            minimum_absolute_floor_ratio=minimum_absolute_floor_ratio,
        )
        for index in group_indices
    )

    for loser_index in group_indices:
        for winner_index in group_indices:
            if loser_index == winner_index:
                continue
            relation = relations.get((loser_index, winner_index))
            if relation is None:
                continue
            if parent_viable:
                loser_parent = parent_scores.get(loser_index)
                winner_parent = parent_scores.get(winner_index)
                if loser_parent is not None and winner_parent is not None:
                    relation.update_parent(
                        loser_parent,
                        winner_parent,
                        dominance_tolerance,
                        context if capture_details else None,
                    )
            if grandparent_viable:
                loser_gp = grandparent_scores.get(loser_index)
                winner_gp = grandparent_scores.get(winner_index)
                if loser_gp is not None and winner_gp is not None:
                    relation.update_grandparent(
                        loser_gp,
                        winner_gp,
                        dominance_tolerance,
                        context if capture_details else None,
                    )
    return parent_viable, grandparent_viable


def _update_best(
    record: dict[str, Any],
    role: str,
    score: float,
    context: ProfileContext,
    ace: dict[str, Any],
) -> None:
    key = f"_best_{role}_score"
    if float(score) <= float(record.get(key, -1.0)):
        return
    record[key] = float(score)
    record[f"_best_{role}_context"] = {
        "context_key": context.key,
        "profile": context.label,
        "surface": context.surface,
        "distance": context.distance,
        "style": context.style,
        "course_key": context.course_key,
        "ace_card_id": ace.get("card_id"),
        "ace_chara_id": ace.get("chara_id"),
        "ace": ace.get("card_name") or ace.get("uma_name"),
    }


def _role_evidence(
    profiles: list[dict[str, Any]],
    *,
    elite_utility_floor: float,
    competitive_utility_floor: float,
    competitive_score_floor: float,
    minimum_absolute_floor_ratio: float,
    minimum_competitive_contexts: int,
    minimum_distinct_profiles: int,
) -> dict[str, Any]:
    competitive = [
        profile
        for profile in profiles
        if float(profile.get("score", 0.0)) >= competitive_score_floor * minimum_absolute_floor_ratio
        and float(profile.get("utility", 0.0)) >= competitive_utility_floor
    ]
    elite = [
        profile
        for profile in profiles
        if float(profile.get("score", 0.0)) >= competitive_score_floor * minimum_absolute_floor_ratio
        and float(profile.get("utility", 0.0)) >= elite_utility_floor
    ]
    distinct_profiles = {
        str(profile.get("course_key") or profile.get("context_key") or "")
        for profile in competitive
    }
    evaluated_profiles = {
        str(profile.get("course_key") or profile.get("context_key") or "")
        for profile in profiles
    }
    repeated = (
        len(competitive) >= minimum_competitive_contexts
        and len(distinct_profiles) >= minimum_distinct_profiles
    )
    return {
        "elite": bool(elite),
        "repeated": repeated,
        "competitive_context_count": len(competitive),
        "competitive_distinct_profile_count": len(distinct_profiles),
        "elite_context_count": len(elite),
        "evaluated_context_count": len(profiles),
        "evaluated_distinct_profile_count": len(evaluated_profiles),
    }


def _protection_rank(level: str | None) -> int:
    return {None: 0, "review": 1, "likely_keep": 2}.get(level, 0)


def _manual_protection(record: dict[str, Any]) -> list[str]:
    reasons: list[str] = []
    if bool(record.get("is_locked")):
        reasons.append("locked_in_game")
    if str(record.get("memo") or "").strip():
        reasons.append("memo_present")
    if bool(record.get("active_loop_project")):
        reasons.append("active_loop_project")
    return reasons


def _portfolio_requirements(
    group_indices: list[int],
    records: list[dict[str, Any]],
    veterans: list[dict[str, Any]],
    *,
    competitive_score_floor: float,
    competitive_utility_floor: float,
    minimum_absolute_floor_ratio: float,
    regret_tolerance: float,
    spark_protection_config: dict[str, Any],
) -> dict[str, dict[str, Any]]:
    """Describe the performance and inheritance assets a costume must retain."""

    requirements: dict[str, dict[str, Any]] = {
        "identity": {
            "kind": "identity",
            "label": "At least one copy of this costume",
            "covered_by": set(group_indices),
        }
    }

    for role in ("parent", "grandparent"):
        profile_key = f"_{role}_profiles"
        context_keys = sorted(
            {
                str(profile.get("context_key") or "")
                for index in group_indices
                for profile in records[index].get(profile_key) or []
                if profile.get("context_key")
            }
        )
        for context_key in context_keys:
            entries = {
                index: next(
                    (
                        profile
                        for profile in records[index].get(profile_key) or []
                        if str(profile.get("context_key") or "") == context_key
                    ),
                    None,
                )
                for index in group_indices
            }
            entries = {index: profile for index, profile in entries.items() if profile}
            if not entries:
                continue
            sample = next(iter(entries.values()))
            has_axis = "ace_scores" in sample
            for ace_index in range(len(sample["ace_scores"])) if has_axis else [None]:
                scores = {
                    index: profile["ace_scores"][ace_index] if has_axis else profile.get("score")
                    for index, profile in entries.items()
                }
                scores = {index: float(score) for index, score in scores.items() if score is not None}
                viable = any(
                    entries[index]["ace_competitive"][ace_index] if has_axis else
                    _is_globally_competitive(
                        score, entries[index], competitive_score_floor=competitive_score_floor,
                        competitive_utility_floor=competitive_utility_floor,
                        minimum_absolute_floor_ratio=minimum_absolute_floor_ratio,
                    ) for index, score in scores.items()
                )
                if not scores or not viable:
                    continue
                best_score = max(scores.values())
                key = f"performance:{role}:{context_key}"
                if ace_index is not None:
                    key += f":ace:{sample['ace_ids'][ace_index]}"
                requirements[key] = {
                    "kind": "performance",
                    "label": f"{role}: {sample.get('profile') or context_key}",
                    "role": role, "context_key": context_key, "ace_index": ace_index,
                    "surface": sample.get("surface"),
                    "distance": sample.get("distance"),
                    "style": sample.get("style"),
                    "scope": sample.get("scope"),
                    "course_key": sample.get("course_key"),
                    "ace_card_id": sample["ace_ids"][ace_index] if has_axis else None,
                    "best_score": round(best_score, 6),
                    "covered_by": {i for i, score in scores.items()
                                   if score >= best_score - float(regret_tolerance) - 1e-9},
                }

    # Stat specialists and G1 pair support are concrete farming assets. A
    # collective recommendation must preserve them as well as scored niches.
    for name in sorted({str(f.get("name") or "") for i in group_indices
                        for f in _factor_list(veterans[i], "blue_stat")
                        if int(f.get("stars") or 0) >= 3}):
        requirements[f"blue:{name}"] = {
            "kind": "blue_3star", "label": f"3★ {name}",
            "covered_by": {i for i in group_indices
                           if any(str(f.get("name") or "") == name and int(f.get("stars") or 0) >= 3
                                  for f in _factor_list(veterans[i], "blue_stat"))},
        }
    if spark_protection_config.get("preserve_local_g1_pair_support", False):
        g1_sets = {i: _member_g1(veterans[i]) for i in group_indices}
        group_chara = int(veterans[group_indices[0]].get("chara_id") or 0)
        partner_signatures: set[frozenset[str]] = set()
        for partner_index, partner in enumerate(veterans):
            if group_chara and int(partner.get("chara_id") or 0) == group_chara:
                continue
            partner_g1 = frozenset(_member_g1(partner))
            if not partner_g1 or partner_g1 in partner_signatures:
                continue
            partner_signatures.add(partner_g1)
            overlaps = {i: len(wins & partner_g1) for i, wins in g1_sets.items()}
            best_overlap = max(overlaps.values(), default=0)
            if best_overlap:
                requirements[f"g1_pair:{partner_index}"] = {
                    "kind": "g1_pair", "label": f"G1 · {canonical_veteran_label(partner)}",
                    "best_overlap": best_overlap,
                    "covered_by": {i for i, count in overlaps.items() if count == best_overlap},
                }

    # A direct 3-star distance/surface factor remains a collection asset even
    # when the current score model does not happen to need it.
    pinks_by_index: dict[int, dict[str, int]] = {}
    ignored_style_names = {
        "front runner",
        "pace chaser",
        "late surger",
        "end closer",
        "front_runner",
        "pace_chaser",
        "late_surger",
        "end_closer",
    }
    for index in group_indices:
        pinks: dict[str, int] = {}
        for factor in _factor_list(veterans[index], "red_aptitude"):
            name = str(factor.get("name") or "").strip()
            pinks[name] = max(pinks.get(name, 0), int(factor.get("stars") or 0))
        pinks_by_index[index] = pinks
    for name in sorted({name for values in pinks_by_index.values() for name in values}):
        if name.casefold() in ignored_style_names:
            continue
        if max(values.get(name, 0) for values in pinks_by_index.values()) < 3:
            continue
        requirements[f"pink:{name}"] = {
            "kind": "pink_3star",
            "label": f"3★ {name}",
            "covered_by": {
                index for index, values in pinks_by_index.items() if values.get(name, 0) >= 3
            },
        }

    ratio = float(spark_protection_config.get("replacement_probability_ratio", 0.90))
    tolerance = float(
        spark_protection_config.get("replacement_probability_tolerance", 0.01)
    )
    heritages = {
        index: records[index].get("_spark_heritage") or {}
        for index in group_indices
    }
    portfolio_direct_min_stars = int(
        spark_protection_config.get("portfolio_direct_white_min_stars", 2)
    )
    portfolio_direct_min_weight = float(
        spark_protection_config.get(
            "portfolio_direct_white_minimum_context_weight", 1.0
        )
    )
    skill_keys = sorted(
        {
            key
            for heritage in heritages.values()
            for key, skill in (heritage.get("skills") or {}).items()
            if key in set(spark_protection_config.get("build_defining_skill_keys", ["straight_descent"]))
            and (skill.get("protection_signals")
            or (
                int(skill.get("direct_white_max_stars") or 0)
                >= portfolio_direct_min_stars
                and float(skill.get("max_context_weight") or 0.0)
                >= portfolio_direct_min_weight
            ))
        }
    )
    for skill_key in skill_keys:
        entries = {
            index: (heritage.get("skills") or {}).get(skill_key)
            for index, heritage in heritages.items()
        }
        entries = {index: skill for index, skill in entries.items() if skill}
        if not entries:
            continue
        best_probability = max(
            float(skill.get("neutral_probability") or 0.0)
            for skill in entries.values()
        )
        best_direct = max(
            float(skill.get("direct_neutral_probability") or 0.0)
            for skill in entries.values()
        )
        direct_required = any(
            signal.get("reason_code") == "protected_direct_future_gp_spark"
            for skill in entries.values()
            for signal in skill.get("protection_signals") or []
        )
        direct_required = direct_required or any(
            int(skill.get("direct_white_max_stars") or 0)
            >= portfolio_direct_min_stars
            and float(skill.get("max_context_weight") or 0.0)
            >= portfolio_direct_min_weight
            for skill in entries.values()
        )
        probability_floor = max(0.0, best_probability * ratio - tolerance)
        direct_floor = max(0.0, best_direct * ratio - tolerance)
        covered_by = {
            index
            for index, skill in entries.items()
            if float(skill.get("neutral_probability") or 0.0) + 1e-12
            >= probability_floor
            and (
                not direct_required
                or (
                    bool(skill.get("direct"))
                    and float(skill.get("direct_neutral_probability") or 0.0) + 1e-12
                    >= direct_floor
                )
            )
        }
        if covered_by:
            sample = next(iter(entries.values()))
            requirements[f"skill:{skill_key}"] = {
                "kind": "protected_skill",
                "label": str(sample.get("name") or skill_key),
                "covered_by": covered_by,
            }

    package_keys = sorted(
        {
            str(package.get("key"))
            for heritage in heritages.values()
            for package in heritage.get("packages") or []
            if _protection_rank(package.get("protection_level")) > 0
        }
    )
    for package_key in package_keys:
        entries: dict[int, dict[str, Any]] = {}
        for index, heritage in heritages.items():
            packages = {
                str(package.get("key")): package
                for package in heritage.get("packages") or []
            }
            if package_key in packages:
                entries[index] = packages[package_key]
        best_rank = max(
            (_protection_rank(package.get("protection_level")) for package in entries.values()),
            default=0,
        )
        covered_by = {
            index
            for index, package in entries.items()
            if _protection_rank(package.get("protection_level")) >= best_rank
        }
        if covered_by:
            sample = next(iter(entries.values()))
            requirements[f"package:{package_key}"] = {
                "kind": "protected_package",
                "label": str(sample.get("label") or package_key),
                "covered_by": covered_by,
            }
    return requirements


def _solve_portfolio_group(
    group_key: str,
    group_indices: list[int],
    requirements: dict[str, dict[str, Any]],
    records: list[dict[str, Any]],
    *,
    node_budget: int,
):
    mandatory = {index for index in group_indices if _manual_protection(records[index])}
    identity_only = bool(requirements) and all(
        item.get("kind") == "identity" for item in requirements.values()
    )
    def priority(index):
        score = sum(
            float(profile.get("score") or 0.0)
            for role in ("parent", "grandparent")
            for profile in records[index].get(f"_{role}_profiles") or []
        )
        rank_score = int(records[index].get("rank_score") or 0)
        return (rank_score, score) if identity_only else (score, rank_score)
    priorities = {index: priority(index) for index in group_indices}
    try:
        selection = minimum_portfolio(
            group_indices,
            (item["covered_by"] for item in requirements.values()),
            mandatory,
            priorities=priorities,
            prefer_quality=identity_only,
            node_budget=node_budget,
        )
    except ValueError as exc:
        raise TransferHelperError(
            f"Portefeuille impossible à couvrir pour {group_key}: {exc}"
        ) from exc
    return selection


def _loop_skill_keys(loop_config: dict[str, Any] | None) -> list[str]:
    """Manual loop skills and the needed skills of every protected project."""
    config = loop_config or {}
    skills = [
        str(skill).strip() for skill in (config.get("skills") or [])
        if str(skill).strip()
    ]
    skills.extend(protected_skills(protected_projects(config)))
    return list(dict.fromkeys(skills))


def _loop_presences(
    records: list[dict[str, Any]],
    veterans: list[dict[str, Any]],
) -> tuple[list[dict[str, dict[str, int]]], dict[str, str]]:
    """Lineage presence per record, cached on the record."""
    names: dict[str, str] = {}
    presences = []
    for index, record in enumerate(records):
        presence = record.get("_loop_presence")
        if presence is None:
            veteran = veterans[index] if index < len(veterans) else {}
            presence, found = lineage_presence(veteran or {})
            record["_loop_presence"] = presence
            record["_loop_names"] = found
        names.update(record.get("_loop_names") or {})
        presences.append(presence)
    return presences, names


def _select_portfolio(
    groups: dict[str, list[int]],
    records: list[dict[str, Any]],
    veterans: list[dict[str, Any]],
    *,
    competitive_score_floor: float,
    competitive_utility_floor: float,
    minimum_absolute_floor_ratio: float,
    regret_tolerance: float,
    spark_protection_config: dict[str, Any],
    loop_protection_config: dict[str, Any] | None = None,
    node_budget: int = 50000,
) -> tuple[set[int], dict[str, dict[str, dict[str, Any]]]]:
    all_requirements: dict[str, dict[str, dict[str, Any]]] = {}

    for group_key, group_indices in groups.items():
        requirements = _portfolio_requirements(
            group_indices,
            records,
            veterans,
            competitive_score_floor=competitive_score_floor,
            competitive_utility_floor=competitive_utility_floor,
            minimum_absolute_floor_ratio=minimum_absolute_floor_ratio,
            regret_tolerance=regret_tolerance,
            spark_protection_config=spark_protection_config,
        )
        all_requirements[group_key] = requirements

    # Pass one remains the existing performance and asset portfolio.
    first_pass: dict[str, set[int]] = {}
    selections = {}
    for group_key, group_indices in groups.items():
        selection = _solve_portfolio_group(
            group_key, group_indices, all_requirements[group_key], records,
            node_budget=node_budget,
        )
        selections[group_key] = selection
        first_pass[group_key] = set(selection.selected)
    first_selected = set().union(*first_pass.values()) if first_pass else set()
    final_selected = set(first_selected)

    loop_config = loop_protection_config or {}
    manual_loop_skills = list(dict.fromkeys(
        str(key).strip() for key in loop_config.get("skills") or [] if str(key).strip()
    ))
    projects = protected_projects(loop_config)
    try:
        carriers_per_skill = max(1, int(loop_config.get("carriers_per_skill", 2)))
    except (TypeError, ValueError):
        carriers_per_skill = 2
    if manual_loop_skills or projects:
        group_for_index = {
            index: group_key
            for group_key, indices in groups.items()
            for index in indices
        }
        loop_evidence = {
            index: ((records[index].get("_spark_heritage") or {}).get("skills") or {})
            for index in range(len(records))
        }
        loop_presence_totals = {
            index: sum(
                int((loop_evidence[index].get(skill) or {}).get("white_generation_carrier_count") or 0)
                for skill in manual_loop_skills
            )
            for index in range(len(records))
        }
        affected_groups: set[str] = set()

        # R5: each manually selected skill retains its own top carriers. A
        # direct carrier passes first: only its own Spark survives when it
        # later becomes a grandparent.
        for skill_key in manual_loop_skills:
            candidates = []
            for index, record in enumerate(records):
                heritage_skill = loop_evidence[index].get(skill_key) or {}
                presence_count = int(heritage_skill.get("white_generation_carrier_count") or 0)
                if presence_count <= 0 or index not in group_for_index:
                    continue
                candidates.append((
                    index, presence_count, bool(heritage_skill.get("direct")),
                    index in first_selected,
                    int(heritage_skill.get("direct_white_max_stars") or 0),
                    str(heritage_skill.get("name") or skill_key),
                ))
            candidates.sort(key=lambda row: (
                -int(row[2]), -row[1], -row[4],
                -int(records[row[0]].get("rank_score") or 0),
                str(records[row[0]].get("trained_chara_id") or ""),
            ))
            for ordinal, (index, presence_count, direct, preselected, stars, display_name) in enumerate(
                candidates[:carriers_per_skill], 1
            ):
                group_key = group_for_index[index]
                all_requirements[group_key][f"loop_skill:{skill_key}:{ordinal}"] = {
                    "kind": "loop_skill",
                    "label": f"{display_name} ({presence_count}/3)",
                    "skill_key": skill_key,
                    "loop_presence_count": presence_count,
                    "direct": direct,
                    "total_loop_presences": loop_presence_totals[index],
                    "stars": stars,
                    "was_previously_selected": preselected,
                    "carrier_ordinal": ordinal,
                    "covered_by": {index},
                }
                affected_groups.add(group_key)

        # R1 to R3: protected loop projects.
        if projects:
            presences, names = _loop_presences(records, veterans)
            try:
                frontier_copies = max(0, int(loop_config.get("frontier_copies", 2)))
            except (TypeError, ValueError):
                frontier_copies = 2
            try:
                rare_direct_carriers = max(0, int(loop_config.get("rare_direct_carriers", 2)))
            except (TypeError, ValueError):
                rare_direct_carriers = 2
            try:
                skill_carriers = max(0, int(loop_config.get("skill_carriers", 2)))
            except (TypeError, ValueError):
                skill_carriers = 2
            skill_carrier_scope = str(loop_config.get("skill_carrier_scope") or "character")
            for requirement in loop_requirements(
                records, presences, group_for_index, projects, names,
                frontier_copies=frontier_copies,
                skill_carriers=skill_carriers,
                skill_carrier_scope=skill_carrier_scope,
                rare_direct_carriers=rare_direct_carriers,
            ):
                index = next(iter(requirement["covered_by"]))
                group_key = group_for_index[index]
                requirement["was_previously_selected"] = index in first_selected
                all_requirements[group_key][requirement.pop("key")] = requirement
                affected_groups.add(group_key)

        # Add all requirements first, then rerun only affected costume groups.
        for group_key in affected_groups:
            selection = _solve_portfolio_group(
                group_key, groups[group_key], all_requirements[group_key], records,
                node_budget=node_budget,
            )
            selections[group_key] = selection
            final_selected.difference_update(groups[group_key])
            final_selected.update(selection.selected)

    for group_key, group_indices in groups.items():
        requirements = all_requirements[group_key]
        selection = selections[group_key]
        group_selected = final_selected & set(group_indices)
        for index in group_indices:
            covered_requirements = [
                {
                    "key": key,
                    "kind": requirement["kind"],
                    "label": requirement["label"],
                    "preset_key": requirement.get("preset_key"),
                    "package_score": requirement.get("package_score"),
                    "package_max": requirement.get("package_max"),
                    "package_skills": requirement.get("package_skills"),
                    "direct_skill_count": requirement.get("direct_skill_count"),
                    "package_stars": requirement.get("package_stars"),
                    "role": requirement.get("role"),
                    "context_key": requirement.get("context_key"),
                    "ace_card_id": requirement.get("ace_card_id"),
                    "skill_key": requirement.get("skill_key"),
                    "skill_name": requirement.get("skill_name"),
                    "loop_presence_count": requirement.get("loop_presence_count"),
                    "direct": requirement.get("direct"),
                    "total_loop_presences": requirement.get("total_loop_presences"),
                    "stars": requirement.get("stars"),
                    "was_previously_selected": requirement.get("was_previously_selected"),
                    "best_presence_count": requirement.get("best_presence_count"),
                    "sole_source": requirement.get("sole_source"),
                    "rule": requirement.get("rule"),
                    "project_key": requirement.get("project_key"),
                    "project_label": requirement.get("project_label"),
                    "level": requirement.get("level"),
                    "carriers": requirement.get("carriers"),
                    "chara_id": requirement.get("chara_id"),
                    "ordinal": requirement.get("ordinal"),
                    "direct_carrier_count": requirement.get("direct_carrier_count"),
                    "project_skills": requirement.get("project_skills"),
                }
                for key, requirement in requirements.items()
                if index in requirement["covered_by"]
            ]
            uniquely_required = [
                item
                for item in covered_requirements
                if set(requirements[item["key"]]["covered_by"]) & group_selected == {index}
            ]
            def compact(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
                result: dict[str, dict[str, Any]] = {}
                for item in items:
                    key = (f"performance:{item['role']}:{item['context_key']}"
                           if item["kind"] == "performance" else item["key"])
                    if key not in result:
                        result[key] = dict(item, matched_ace_count=0)
                    if item["kind"] == "performance":
                        result[key]["matched_ace_count"] += 1
                return list(result.values())
            records[index]["portfolio_assets"] = compact(covered_requirements)
            records[index]["portfolio_required_for"] = compact(uniquely_required)
            records[index]["_asset_keys"] = {item["key"] for item in covered_requirements
                                             if item["kind"] != "performance"}
            records[index]["selected_in_portfolio"] = index in group_selected
            records[index]["_portfolio_selected_before_loop"] = index in first_pass[group_key]
            records[index]["portfolio_solver"] = {
                "optimal": selection.optimal, "nodes": selection.nodes,
                "greedy_count": selection.greedy_count, "retained_count": len(group_selected),
            }
            records[index]["manual_protection_reasons"] = _manual_protection(records[index])
    return final_selected, all_requirements


def _loop_protection_report(
    loop_config: dict[str, Any],
    records: list[dict[str, Any]],
    requirements: dict[str, dict[str, dict[str, Any]]],
) -> dict[str, Any]:
    manual_carriers: dict[str, list[dict[str, Any]]] = {}
    project_copies: dict[str, dict[str, list[dict[str, Any]]]] = {}
    retained_indices: set[int] = set()
    additional_indices: set[int] = set()
    for group_requirements in requirements.values():
        for requirement in group_requirements.values():
            kind = requirement.get("kind")
            if kind not in {"loop_skill", "loop_project"}:
                continue
            index = next(iter(requirement.get("covered_by") or ()), None)
            if index is None or index >= len(records):
                continue
            record = records[index]
            retained_indices.add(index)
            if not requirement.get("was_previously_selected"):
                additional_indices.add(index)
            entry = {
                "trained_chara_id": record.get("trained_chara_id"),
                "display_name": record.get("display_name") or record.get("card_name"),
                "rank_score": record.get("rank_score"),
                "label": requirement.get("label"),
                "already_retained_for_performance": bool(
                    requirement.get("was_previously_selected")
                ),
            }
            if kind == "loop_skill":
                entry.update({
                    "presence_count": requirement.get("loop_presence_count", 0),
                    "direct": bool(requirement.get("direct")),
                    "total_loop_presences": requirement.get("total_loop_presences", 0),
                    "spark_stars": requirement.get("stars", 0),
                })
                manual_carriers.setdefault(str(requirement.get("skill_key") or ""), []).append(entry)
            else:
                entry.update({
                    "level": requirement.get("level"),
                    "skill_key": requirement.get("skill_key"),
                })
                project_copies.setdefault(
                    str(requirement.get("project_key") or ""), {}
                ).setdefault(str(requirement.get("rule") or ""), []).append(entry)
    projects = protected_projects(loop_config)
    project_reports = []
    for project in projects:
        presences = [record.get("_loop_presence") or {} for record in records]
        levels = [loop_level(presence, project) for presence in presences]
        box = max(((level.looped, level.direct) for level in levels), default=(0, 0))
        project_reports.append({
            "key": project.key,
            "label": project.label,
            "needed": list(project.needed),
            "nice": list(project.nice),
            "box_level": list(box),
            "skills_without_carriers": sorted(
                skill for skill in project.needed
                if not any(carrier_count(presence, skill) for presence in presences)
            ),
            "retained": project_copies.get(project.key, {}),
        })
    manual_skills = [
        str(skill).strip() for skill in loop_config.get("skills") or [] if str(skill).strip()
    ]
    available_manual = {
        skill
        for record in records
        for skill, evidence in (((record.get("_spark_heritage") or {}).get("skills") or {}).items())
        if int((evidence or {}).get("white_generation_carrier_count") or 0) > 0
    }
    return {
        "skills": manual_skills,
        "carriers_per_skill": int(loop_config.get("carriers_per_skill", 2) or 2),
        "frontier_copies": int(loop_config.get("frontier_copies", 2) or 0),
        "rare_direct_carriers": int(loop_config.get("rare_direct_carriers", 2) or 0),
        "skill_carriers": int(loop_config.get("skill_carriers", 2) or 0),
        "skill_carrier_scope": str(loop_config.get("skill_carrier_scope") or "character"),
        "projects": project_reports,
        "selected_carriers": manual_carriers,
        "skills_without_carriers": sorted(set(manual_skills) - available_manual),
        "retained_copy_count": len(retained_indices),
        "additional_retained_copy_count": len(additional_indices),
    }


def _strict_retained_replacement(
    index: int,
    selected: set[int],
    records: list[dict[str, Any]],
    relations: dict[tuple[int, int], DominanceAccumulator],
    *,
    dominance_mean_margin: float,
    spark_protection_config: dict[str, Any],
    loop_skills: Iterable[str] = (),
) -> tuple[int, DominanceAccumulator, dict[str, Any]] | None:
    candidates: list[tuple[int, DominanceAccumulator, dict[str, Any]]] = []
    loop_skills = tuple(loop_skills)
    for replacement_index in selected:
        relation = relations.get((index, replacement_index))
        if relation is None or relation.combined_count <= 0:
            continue
        # R4: a strict replacement must cover the loop skill by skill.
        if loop_skills and loop_deficits(
            records[index].get("_loop_presence") or {},
            records[replacement_index].get("_loop_presence") or {},
            loop_skills,
        ):
            continue
        if not set(records[index].get("_asset_keys") or ()) <= set(
            records[replacement_index].get("_asset_keys") or ()
        ):
            continue
        if not (
            relation.parent_no_worse
            and relation.grandparent_no_worse
            and relation.pair_support_no_worse
            and relation.mean_delta >= float(dominance_mean_margin)
        ):
            continue
        protection = compare_spark_heritage(
            records[index].get("_spark_heritage"),
            records[replacement_index].get("_spark_heritage"),
            spark_protection_config,
        )
        if protection.get("applied"):
            continue
        candidate_skills = (
            (records[index].get("_spark_heritage") or {}).get("skills") or {}
        )
        replacement_skills = (
            (records[replacement_index].get("_spark_heritage") or {}).get("skills")
            or {}
        )
        portfolio_direct_min_stars = int(
            spark_protection_config.get("portfolio_direct_white_min_stars", 2)
        )
        portfolio_direct_min_weight = float(
            spark_protection_config.get(
                "portfolio_direct_white_minimum_context_weight", 1.0
            )
        )
        ratio = float(
            spark_protection_config.get("replacement_probability_ratio", 0.90)
        )
        tolerance = float(
            spark_protection_config.get("replacement_probability_tolerance", 0.01)
        )
        direct_assets_preserved = True
        for skill_key, candidate_skill in candidate_skills.items():
            if skill_key not in set(spark_protection_config.get("build_defining_skill_keys", ["straight_descent"])):
                continue
            if not (
                int(candidate_skill.get("direct_white_max_stars") or 0)
                >= portfolio_direct_min_stars
                and float(candidate_skill.get("max_context_weight") or 0.0)
                >= portfolio_direct_min_weight
            ):
                continue
            replacement_skill = replacement_skills.get(skill_key) or {}
            required = max(
                0.0,
                float(candidate_skill.get("direct_neutral_probability") or 0.0)
                * ratio
                - tolerance,
            )
            if (
                not replacement_skill.get("direct")
                or float(
                    replacement_skill.get("direct_neutral_probability") or 0.0
                )
                + 1e-12
                < required
            ):
                direct_assets_preserved = False
                break
        if not direct_assets_preserved:
            continue
        candidates.append((replacement_index, relation, protection))
    if not candidates:
        return None
    return max(candidates, key=lambda item: item[1].mean_delta)


def _portfolio_context_evidence(
    index: int,
    selected: set[int],
    records: list[dict[str, Any]],
    requirements: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    """Compare one redundant copy with the retained portfolio per context."""

    rows_by_context: dict[tuple[str, str], dict[str, Any]] = {}
    profile_maps = {
        (i, role): {str(p.get("context_key") or ""): p
                    for p in records[i].get(f"_{role}_profiles") or []}
        for i in (selected | {index}) for role in ("parent", "grandparent")
    }
    total_delta = 0.0
    count = 0
    role_counts: Counter[str] = Counter()
    best: dict[str, Any] | None = None
    for requirement in requirements.values():
        if requirement.get("kind") != "performance":
            continue
        role = str(requirement.get("role") or "")
        context_key = str(requirement.get("context_key") or "")
        ace_index = requirement.get("ace_index")
        def score(profile: dict[str, Any] | None) -> float | None:
            if profile is None:
                return None
            value = profile["ace_scores"][ace_index] if ace_index is not None else profile.get("score")
            return float(value) if value is not None else None
        candidate = profile_maps[index, role].get(context_key)
        candidate_score = score(candidate)
        retained = [(i, score(profile_maps[i, role].get(context_key))) for i in sorted(selected)]
        retained = [(i, value) for i, value in retained if value is not None]
        if candidate_score is None or not retained:
            continue
        replacement_score = max(value for _, value in retained)
        retained_best = [
            selected_index
            for selected_index, value in retained
            if abs(value - replacement_score)
            <= 1e-9
        ]
        row = {
                "role": role,
                "context_key": context_key,
                "profile": candidate.get("profile") or context_key,
                "scope": candidate.get("scope"),
                "surface": candidate.get("surface"),
                "distance": candidate.get("distance"),
                "style": candidate.get("style"),
                "course_key": candidate.get("course_key"),
                "ace_index": ace_index,
                "ace_card_id": requirement.get("ace_card_id"),
                "candidate_score": round(candidate_score, 6),
                "replacement_score": round(replacement_score, 6),
                "delta": round(replacement_score - candidate_score, 6),
                "retained_by": [
                    {
                        "trained_chara_id": records[selected_index].get(
                            "trained_chara_id"
                        ),
                        "card_name": records[selected_index].get("card_name"),
                        "uma_name": records[selected_index].get("uma_name"),
                        "rank": records[selected_index].get("rank"),
                        "rank_score": records[selected_index].get("rank_score"),
                    }
                    for selected_index in retained_best
                ],
            }
        delta = replacement_score - candidate_score
        total_delta += delta
        count += 1
        role_counts[role] += 1
        key = (role, context_key)
        if key not in rows_by_context or delta < rows_by_context[key]["delta"]:
            rows_by_context[key] = row
        if best is None or delta > best["delta"]:
            best = row
    rows = list(rows_by_context.values())
    summary = _context_delta_summary(rows)
    if count:
        summary.update({"mean_score_lead": round(total_delta / count, 6),
                        "best_context": best, "best_context_delta": best["delta"],
                        "viable_parent_comparisons": role_counts["parent"],
                        "viable_grandparent_comparisons": role_counts["grandparent"]})
    return {
        "comparison_kind": "retained_portfolio",
        "target_policy": "matched_ace",
        "context_rows_policy": "worst matched-Ace delta per role and context",
        **summary,
    }


def classify_portfolio_records(
    records: list[dict[str, Any]],
    groups: dict[str, list[int]],
    selected: set[int],
    requirements: dict[str, dict[str, dict[str, Any]]],
    relations: dict[tuple[int, int], DominanceAccumulator],
    *,
    dominance_mean_margin: float,
    spark_protection_config: dict[str, Any],
    regret_tolerance: float = 1.0,
    allow_strict_transfers: bool = True,
    loop_skills: Iterable[str] = (),
) -> None:
    """Assign protection/portfolio verdicts without inventing one replacement."""
    loop_skills = tuple(loop_skills)

    for group_key, group_indices in groups.items():
        group_selected = selected & set(group_indices)
        for index in group_indices:
            record = records[index]
            alternatives = group_selected - {index}
            record["dominated_by"] = None
            record["portfolio_comparison"] = (
                _portfolio_context_evidence(
                    index,
                    alternatives,
                    records,
                    requirements.get(group_key) or {},
                )
                if alternatives
                else None
            )
            record["covered_by_portfolio"] = [
                {
                    "trained_chara_id": records[selected_index].get("trained_chara_id"),
                    "card_name": records[selected_index].get("card_name"),
                    "uma_name": records[selected_index].get("uma_name"),
                    "rank": records[selected_index].get("rank"),
                    "rank_score": records[selected_index].get("rank_score"),
                    "sparks": records[selected_index].get("sparks") or {},
                    "manual_protection_reasons": records[selected_index].get(
                        "manual_protection_reasons"
                    ) or [],
                }
                for selected_index in sorted(alternatives)
            ]
            manual_reasons = list(record.get("manual_protection_reasons") or [])
            record["transfer_eligible"] = False
            essential = any(set(r["covered_by"]) & group_selected == {index}
                            for r in (requirements.get(group_key) or {}).values())
            if index in selected and (not manual_reasons or essential):
                record["analysis_status"] = "keep"
                record["analysis_reason_code"] = "required_by_collection_portfolio"
                record["status"] = "protected" if manual_reasons else "keep"
                record["reason_code"] = manual_reasons[0] if manual_reasons else "required_by_collection_portfolio"
                continue

            strict = None
            if allow_strict_transfers:
                strict = _strict_retained_replacement(
                    index,
                    selected,
                    records,
                    relations,
                    dominance_mean_margin=dominance_mean_margin,
                    spark_protection_config=spark_protection_config,
                    loop_skills=loop_skills,
                )
            if strict is not None:
                replacement_index, relation, protection = strict
                replacement = records[replacement_index]
                record["status"] = "safe_transfer"
                record["reason_code"] = "strictly_dominated_same_card"
                record["spark_protection"] = protection
                record["dominated_by"] = {
                    "trained_chara_id": replacement.get("trained_chara_id"),
                    "card_name": replacement.get("card_name"),
                    "uma_name": replacement.get("uma_name"),
                    "rank": replacement.get("rank"),
                    "rank_score": replacement.get("rank_score"),
                    "stats": replacement.get("stats") or {},
                    "grandparent_1": replacement.get("grandparent_1"),
                    "grandparent_2": replacement.get("grandparent_2"),
                    "sparks": replacement.get("sparks") or {},
                    **_dominance_evidence(relation),
                }
                if not relation.context_deltas:
                    evidence = _portfolio_context_evidence(
                        index, {replacement_index}, records, requirements.get(group_key) or {},
                    )
                    record["dominated_by"].update({k: evidence[k] for k in
                        ("context_deltas", "worst_context", "best_context", "comparison_kind")})
            elif group_selected:
                record["status"] = "recommended_transfer"
                record["reason_code"] = "redundant_in_collection_portfolio"
            else:
                # Defensive fallback: identity is always a requirement, so a
                # valid group should never reach this branch.
                record["status"] = "review"
                record["reason_code"] = "portfolio_coverage_incomplete"
            record["analysis_status"] = record["status"]
            record["analysis_reason_code"] = record["reason_code"]
            record["transfer_eligible"] = not manual_reasons and record["status"] in {
                "safe_transfer", "recommended_transfer"
            }
            if manual_reasons:
                record["status"] = "protected"
                record["reason_code"] = manual_reasons[0]

        group_requirements = requirements.get(group_key) or {}
        for index in group_indices:
            records[index]["transfer_reason"] = build_transfer_reason(
                index, group_indices, group_selected, group_requirements, records,
                regret_tolerance,
            )
            coverage = (
                _loop_coverage(index, selected, records, loop_skills)
                if loop_skills and records[index].get("status") in {
                    "safe_transfer", "recommended_transfer", "protected"
                } else None
            )
            records[index]["loop_coverage"] = coverage
            if coverage:
                records[index]["transfer_reason"]["loop_coverage"] = coverage


def _loop_coverage(
    index: int,
    selected: set[int],
    records: list[dict[str, Any]],
    loop_skills: tuple[str, ...],
) -> dict[str, Any] | None:
    """Which retained copies of the same character cover this copy's loop.

    A protected or transferable copy's loop skills are covered skill by skill
    by retained copies of the same character with at least as many lineage
    carriers. Uncovered skills are reported as losses.
    """
    record = records[index]
    presence = record.get("_loop_presence") or {}
    skills = [skill for skill in loop_skills if carrier_count(presence, skill) > 0]
    if not skills:
        return None
    names = record.get("_loop_names") or {}
    character = record.get("chara_id")
    retained = [
        other for other in selected
        if other != index and character is not None
        and records[other].get("chara_id") == character
    ]

    def covered(other: int) -> set[str]:
        other_presence = records[other].get("_loop_presence") or {}
        return {
            skill for skill in skills
            if carrier_count(other_presence, skill) >= carrier_count(presence, skill)
        }

    remaining = set(skills)
    refs = []
    while remaining and retained:
        best = max(retained, key=lambda other: (
            len(covered(other) & remaining),
            int(records[other].get("rank_score") or 0),
        ))
        gained = covered(best) & remaining
        if not gained:
            break
        remaining -= gained
        retained.remove(best)
        refs.append({
            "trained_chara_id": records[best].get("trained_chara_id"),
            "rank_score": records[best].get("rank_score"),
            "card_name": records[best].get("card_name"),
            "uma_name": records[best].get("uma_name"),
            "rank": records[best].get("rank"),
        })
    losses = []
    for skill in skills:
        if skill not in remaining:
            continue
        best_after = max(
            (carrier_count(records[other].get("_loop_presence") or {}, skill)
             for other in selected
             if other != index and records[other].get("chara_id") == character),
            default=0,
        )
        losses.append({
            "skill_key": skill,
            "skill_name": names.get(skill) or skill,
            "before": carrier_count(presence, skill),
            "after": best_after,
        })
    return {"covered_by": refs, "losses": losses}


@solver_search
def analyze_transfer_candidates(
    master_path: str | Path,
    linked_veterans_path: str | Path,
    skill_weights_path: str | Path,
    race_factor_catalog_path: str | Path,
    skill_catalog_path: str | Path,
    output_dir: str | Path,
    *,
    course_weights_path: str | Path | None = None,
    scoring_config_path: str | Path | None = None,
    logger: Callable[[str], None] | None = None,
    as_of: datetime | None = None,
    active_loop_ids: Iterable[int] = (),
) -> TransferHelperResult:
    log = logger or _logger_default
    # Use one calendar instant for both evaluated contexts and saved provenance.
    as_of = as_of or datetime.now(timezone.utc)
    master = Path(master_path).expanduser().resolve()
    linked_path = Path(linked_veterans_path).expanduser().resolve()
    weights_path = Path(skill_weights_path).expanduser().resolve()
    race_catalog_path = Path(race_factor_catalog_path).expanduser().resolve()
    skill_catalog_path_resolved = Path(skill_catalog_path).expanduser().resolve()
    destination = Path(output_dir).expanduser().resolve()
    course_path = Path(course_weights_path).expanduser().resolve() if course_weights_path else None
    config_path = (
        Path(scoring_config_path).expanduser().resolve()
        if scoring_config_path
        else resource_base_dir() / "default_parent_scoring.json"
    )

    required = (master, linked_path, weights_path, race_catalog_path, skill_catalog_path_resolved, config_path)
    for path in required:
        if not path.is_file():
            raise TransferHelperError(f"Fichier requis introuvable : {path}")

    destination.mkdir(parents=True, exist_ok=True)
    log("Chargement des vétérans locaux et des profils de score du Transfer Helper…")
    linked_payload = _read_json(linked_path)
    weights_payload = _read_json(weights_path)
    race_catalog = _read_json(race_catalog_path)
    skill_catalog = _read_json(skill_catalog_path_resolved)
    from uma_legacy_linker.transfer_policy import transfer_scoring_config, restrict_heritage
    config = transfer_scoring_config(_read_json(config_path))
    course_payload = _read_json(course_path) if course_path and course_path.is_file() else None
    veterans = list(linked_payload.get("veterans") or [])
    if not veterans:
        raise TransferHelperError("Aucun vétéran dans veterans_legacy_linked.json")

    helper_config = config.get("transfer_helper") or {}
    analysis_mode = str(helper_config.get("analysis_mode") or "exhaustive")
    if analysis_mode not in {"fast", "exhaustive"}:
        raise TransferHelperError(
            "transfer_helper.analysis_mode doit valoir 'fast' ou 'exhaustive'."
        )
    competitive_score_floor = float(helper_config.get("competitive_score_floor", 67.5))
    competitive_utility_floor = float(helper_config.get("competitive_utility_floor", 0.9))
    elite_utility_floor = float(helper_config.get("elite_utility_floor", 0.92))
    minimum_absolute_floor_ratio = float(helper_config.get("minimum_absolute_floor_ratio", 0.80))
    utility_absolute_weight = float(helper_config.get("utility_absolute_weight", 0.50))
    utility_leader_weight = float(helper_config.get("utility_leader_weight", 0.40))
    utility_percentile_weight = float(helper_config.get("utility_percentile_weight", 0.10))
    minimum_competitive_contexts = max(1, int(helper_config.get("minimum_competitive_contexts", 3)))
    minimum_distinct_profiles = max(1, int(helper_config.get("minimum_distinct_profiles", 2)))
    dominance_tolerance = float(helper_config.get("dominance_tolerance", 0.0))
    dominance_mean_margin = float(helper_config.get("dominance_mean_margin", 1.0))
    portfolio_regret_tolerance = float(
        helper_config.get("portfolio_regret_tolerance", 1.0)
    )
    include_course_presets = bool(helper_config.get("include_course_presets", True))
    include_permanent_archetypes = bool(
        helper_config.get("include_permanent_archetypes", True)
    )
    include_upcoming_cm_context = bool(
        helper_config.get("include_upcoming_cm_context", False)
    )
    upcoming_cm_limit = max(0, int(helper_config.get("upcoming_cm_limit", 5)))
    include_team_trials = False  # Retired: these contexts duplicate the permanent baseline.
    include_generic_profiles = bool(helper_config.get("include_generic_profiles", False))
    portfolio_node_budget = max(1, int(helper_config.get("portfolio_node_budget", 50000)))
    minimum_ace_aptitude_rank = max(
        1, int(helper_config.get("minimum_ace_aptitude_rank", 6))
    )
    spark_protection_config = dict(helper_config.get("spark_protection") or {})
    loop_protection_config = dict(helper_config.get("loop_protection") or {})
    settings = {
        "analysis_mode": analysis_mode,
        "competitive_score_floor": competitive_score_floor,
        "competitive_utility_floor": competitive_utility_floor,
        "elite_utility_floor": elite_utility_floor,
        "minimum_absolute_floor_ratio": minimum_absolute_floor_ratio,
        "utility_absolute_weight": utility_absolute_weight,
        "utility_leader_weight": utility_leader_weight,
        "utility_percentile_weight": utility_percentile_weight,
        "minimum_competitive_contexts": minimum_competitive_contexts,
        "minimum_distinct_profiles": minimum_distinct_profiles,
        "dominance_tolerance": dominance_tolerance,
        "dominance_mean_margin": dominance_mean_margin,
        "portfolio_regret_tolerance": portfolio_regret_tolerance,
        "include_course_presets": include_course_presets,
        "include_permanent_archetypes": include_permanent_archetypes,
        "include_upcoming_cm_context": include_upcoming_cm_context,
        "upcoming_cm_limit": upcoming_cm_limit,
        "include_team_trials": include_team_trials,
        "include_generic_profiles": include_generic_profiles,
        "portfolio_node_budget": portfolio_node_budget,
        "minimum_ace_aptitude_rank": minimum_ace_aptitude_rank,
        "loop_protection": {
            "skills": list(loop_protection_config.get("skills") or []),
            "projects": json.loads(json.dumps(loop_protection_config.get("projects") or {})),
            "carriers_per_skill": int(loop_protection_config.get("carriers_per_skill", 2)),
            "frontier_copies": int(loop_protection_config.get("frontier_copies", 2)),
            "rare_direct_carriers": int(loop_protection_config.get("rare_direct_carriers", 2)),
            "skill_carriers": int(loop_protection_config.get("skill_carriers", 2)),
            "skill_carrier_scope": str(loop_protection_config.get("skill_carrier_scope") or "character"),
        },
        "course_preset_scope": "six permanent archetypes by default; upcoming CM/LoH events are optional extra evidence",
        "portfolio_scope": "minimum same-costume collection covering every competitive permanent niche within the configured regret and every protected inheritance asset",
        "replacement_scope": "same costume ID and inherited Unique signature only",
        "strict_transfer_scope": "model equivalence only; transfer requires manual review of racing use and refarming costs",
        "grandparent_affinity_mode": "unknown future affinity has zero weight; old GP ancestry is diagnostic only",
        "dominance_context_scope": "same-costume comparisons only count roles where at least one copy is globally competitive against the full local veteran pool",
        "spark_protection": spark_protection_config,
        "spark_protection_utility_scope": "maximum skill utility across active Transfer Helper contexts; never averaged across unrelated profiles",
        "support_hint_metadata_available": bool(
            (skill_catalog.get("summary") or {}).get(
                "direct_support_hint_metadata_available", False
            )
        ),
    }

    contexts = _build_profile_contexts(
        course_payload,
        include_course_presets,
        analysis_mode=analysis_mode,
        include_permanent_archetypes=include_permanent_archetypes,
        include_upcoming_cm_context=include_upcoming_cm_context,
        upcoming_cm_limit=upcoming_cm_limit,
        include_team_trials=include_team_trials,
        include_generic_profiles=include_generic_profiles,
        master_path=master,
        as_of=as_of,
    )
    settings["competitive_calendar"] = upcoming_competitive_presets(
        course_payload or {}, master, as_of=as_of,
        limit=upcoming_cm_limit if include_upcoming_cm_context and include_course_presets else 0,
    )[1]
    # Retain the old report key for readers predating the combined event scope.
    settings["cm_calendar"] = settings["competitive_calendar"]
    if not contexts:
        raise TransferHelperError(
            "Aucun profil actif pour le Transfer Helper. Activez le socle permanent "
            "ou un périmètre additionnel dans transfer_helper."
        )
    settings["evaluated_profile_count"] = len({context.course_key or context.key for context in contexts})
    settings["evaluated_context_count"] = len(contexts)
    settings["evaluated_course_keys"] = list(
        dict.fromkeys(context.course_key for context in contexts if context.course_key)
    )
    groups: dict[str, list[int]] = defaultdict(list)
    reference_counts: Counter[int] = Counter()
    records: list[dict[str, Any]] = []
    loop_ids = {int(value) for value in active_loop_ids}
    for index, veteran in enumerate(veterans):
        group = comparison_group_key(veteran)
        groups[group].append(index)
        lineage = veteran.get("when_used_as_parent") or {}
        for position in ("grandparent_1", "grandparent_2"):
            local_id = (lineage.get(position) or {}).get("local_trained_chara_id")
            if isinstance(local_id, int):
                reference_counts[local_id] += 1
        record = {
            **_candidate_identity(veteran),
            "display_name": canonical_veteran_label(veteran),
            "is_locked": bool(veteran.get("is_locked")),
            "is_saved": bool(veteran.get("is_saved")),
            "icon_type": int(veteran.get("icon_type") or 0),
            "memo": str(veteran.get("memo") or ""),
            "active_loop_project": int(veteran.get("trained_chara_id") or 0) in loop_ids,
            "comparison_group": group,
            "same_card_copy_count": 0,
            "referenced_by_local_veterans": 0,
            "sparks": _factor_snapshot(veteran),
            "comparison_veteran": frozen_veteran(veteran),
            "comparison_affinities": {},
            "_best_parent_score": 0.0,
            "_best_grandparent_score": 0.0,
            "_best_parent_percentile": 100.0,
            "_best_grandparent_percentile": 100.0,
            "_parent_profiles": [],
            "_grandparent_profiles": [],
        }
        records.append(record)

    for index, record in enumerate(records):
        record["same_card_copy_count"] = len(groups[record["comparison_group"]])
        trained_id = record.get("trained_chara_id")
        record["referenced_by_local_veterans"] = reference_counts.get(trained_id, 0) if isinstance(trained_id, int) else 0

    relations: dict[tuple[int, int], DominanceAccumulator] = {}
    for indices in groups.values():
        if len(indices) < 2:
            continue
        for loser_index in indices:
            for winner_index in indices:
                if loser_index != winner_index:
                    relations[(loser_index, winner_index)] = DominanceAccumulator()

    # Pair-specific base compatibility is identical inside a same-costume group. The
    # only pair support that can differ is G1 overlap, so compare it against every
    # possible local partner once and carry the result into the dominance rule.
    if spark_protection_config.get("preserve_local_g1_pair_support", False):
        for (loser_index, winner_index), relation in relations.items():
            loser_g1 = _member_g1(veterans[loser_index])
            winner_g1 = _member_g1(veterans[winner_index])
            for partner_index, partner in enumerate(veterans):
                if partner_index in {loser_index, winner_index}:
                    continue
                partner_g1 = _member_g1(partner)
                if len(winner_g1 & partner_g1) < len(loser_g1 & partner_g1):
                    relation.pair_support_no_worse = False
                    break

    resolver = AffinityResolver(master)
    ace_options = load_ace_options(master)
    race_skills = _race_skill_map(race_catalog)
    protection_skill_keys = effective_skill_keys(
        veterans, race_skills, spark_protection_config
    )
    active_skill_utility: dict[str, dict[str, Any]] = {}
    affinity_cfg = config.get("affinity") or {}
    g1_bonus_value = int(affinity_cfg.get("g1_common_bonus", 3))
    branch_thresholds = affinity_cfg.get("parent_branch_thresholds") or [[0, 0], [95, 100]]
    future_g1_thresholds = affinity_cfg.get("future_g1_thresholds") or [[0, 0], [20, 100]]
    parent_weights = _mode_weights(config, "parent_branch")
    grandparent_weights = _mode_weights(config, "future_grandparent")
    course_condition_config = config.get("course_conditions") or {}
    active_green_floor = float(course_condition_config.get("active_green_floor", 0.12))
    green_floors = {str(key): float(value) for key, value in (course_condition_config.get("floors") or {}).items()}
    green_modes = {str(key): str(value) for key, value in (course_condition_config.get("modes") or {}).items()}

    affinity_cache: dict[tuple[int, int], dict[str, Any]] = {}
    inheritance_cache: dict[tuple[int, int], dict[str, float]] = {}
    ace_cache: dict[tuple[str, str, str], list[dict[str, Any]]] = {}
    skill_labels: dict[str, str] = {}
    for row in skill_catalog.get("white_skill_spark_groups") or []:
        key = str(row.get("catalog_key") or "")
        name = str(row.get("spark_name") or "")
        if not key or not name:
            continue
        if key not in skill_labels or skill_labels[key].endswith("+"):
            skill_labels[key] = name
    comparison_model: dict[str, Any] = {
        "config": config, "race_skills": race_skills, "contexts": {},
        "skill_labels": skill_labels,
    }
    parent_weight_text = ", ".join(
        f"{key}={float(value):.1%}" for key, value in parent_weights.items()
    )
    gp_weight_text = ", ".join(
        f"{key}={float(value):.1%}" for key, value in grandparent_weights.items()
    )
    try:
        log(f"Pondération Transfer Helper — parent : {parent_weight_text}")
        log(f"Pondération Transfer Helper — futur GP : {gp_weight_text}")
        log(
            f"Évaluation de {len(veterans)} vétérans dans {len(contexts)} contextes de profil/catégorie…"
        )
        for context_index, context in enumerate(contexts, 1):
            cache_key = (context.surface, context.distance, context.style)
            aces = ace_cache.get(cache_key)
            if aces is None:
                aces = _ace_variants(
                    resolver,
                    ace_options,
                    context.surface,
                    context.distance,
                    context.style,
                    minimum_natural_rank=(
                        minimum_ace_aptitude_rank
                        if analysis_mode == "fast"
                        else None
                    ),
                )
                ace_cache[cache_key] = aces
            if not aces:
                continue

            weight_lookup, _weight_source, _diagnostics = _selected_weight_lookup(
                weights_payload,
                course_payload,
                skill_catalog,
                context.surface,
                context.distance,
                context.style,
                context.course_key,
                context.course_conditions or {},
                active_green_floor,
                green_floors,
                green_modes,
            )
            comparison_model["contexts"][context.key] = {
                **context.__dict__, "aces": aces,
                "skill_weights": {key: float(weight_lookup(key)) for key in protection_skill_keys},
            }
            preparation = PairPreparation(resolver, {}, config, weight_lookup, race_skills, context.style) if optimized_solver() else None
            for skill_key in protection_skill_keys:
                weight = max(0.0, float(weight_lookup(skill_key)))
                current = active_skill_utility.get(skill_key)
                if current is None or weight > float(current.get("weight") or 0.0):
                    active_skill_utility[skill_key] = {
                        "weight": round(weight, 6),
                        "context": {
                            "context_key": context.key,
                            "profile": context.label,
                            "surface": context.surface,
                            "distance": context.distance,
                            "style": context.style,
                            "course_key": context.course_key,
                        },
                    }

            parent_static: list[dict[str, float]] = []
            gp_static: list[dict[str, float]] = []
            for veteran in veterans:
                parent_members = _lineage_members(veteran)
                blue, _ = _blue_score(parent_members, context.distance, config, include_details=False)
                race, _ = _race_scenario_score(
                    parent_members, weight_lookup, race_skills, config, "parent_branch"
                )
                unique, _ = _unique_score(parent_members, config, "parent_branch")
                parent_static.append(
                    {
                        "blue": blue,
                        "race_scenario": race,
                        "unique": unique,
                    }
                )

                own_member = [(veteran, "grandparent", "candidate")]
                gp_blue, _ = _blue_score(own_member, context.distance, config, include_details=False)
                gp_white, _ = _future_grandparent_white_score(
                    own_member, weight_lookup, config, race_skills, include_details=False,
                    style=context.style,
                )
                gp_generation, _ = _white_generation_support_score(
                    _lineage_members(veteran), weight_lookup, config, include_details=False,
                )
                gp_unique, _ = _unique_score(
                    own_member, config, "future_grandparent"
                )
                gp_g1 = _affinity_score(
                    float(len(_member_g1(veteran))), future_g1_thresholds
                )
                gp_static.append(
                    {
                        "blue": gp_blue,
                        "white_skill": gp_white,
                        "white_generation": gp_generation,
                        "unique": gp_unique,
                        "g1_potential": gp_g1,
                        # An optimistic constant avoids falsely discarding a GP whose
                        # compatibility niche simply is not selected in this global scan.
                        "affinity": 100.0,
                    }
                )

            profile_parent_max: dict[int, float | None] = {index: None for index in range(len(veterans))}
            profile_gp_max: dict[int, float | None] = {index: None for index in range(len(veterans))}
            gp_score_cache: dict[tuple[int, int, int], list[float]] = {}
            parent_vectors: list[list[float | None]] = [[] for _ in veterans]
            gp_vectors: list[list[float]] = [[] for _ in veterans]

            for ace in aces:
                ace_chara = int(ace.get("chara_id") or 0)
                target_aptitudes = ace.get("target_aptitudes") or {}
                gp_signature = tuple(
                    int(((target_aptitudes.get(dimension) or {}).get("rank")) or 0)
                    for dimension in ("surface", "distance", "style")
                )
                cached_gp_scores = gp_score_cache.get(gp_signature)
                if cached_gp_scores is None:
                    cached_gp_scores = []
                    for veteran_index, veteran in enumerate(veterans):
                        gp_components = dict(gp_static[veteran_index])
                        gp_pink, _ = _future_grandparent_pink_score(
                            [(veteran, "grandparent", "candidate")],
                            ace,
                            context.surface,
                            context.distance,
                            context.style,
                            config,
                            include_details=False,
                        )
                        gp_components["pink"] = gp_pink
                        cached_gp_scores.append(
                            _weighted_total(gp_components, grandparent_weights)
                        )
                    gp_score_cache[gp_signature] = cached_gp_scores
                for veteran_index, veteran in enumerate(veterans):
                    parent_score: float | None
                    if int(veteran.get("chara_id") or 0) == ace_chara:
                        parent_score = None
                    else:
                        affinity_key = (ace_chara, veteran_index)
                        affinity = affinity_cache.get(affinity_key)
                        if affinity is None:
                            affinity = _branch_affinity(
                                resolver, ace_chara, veteran, g1_bonus_value
                            )
                            affinity_cache[affinity_key] = affinity
                        parent_components = dict(parent_static[veteran_index])
                        parent_inheritance_affinities = inheritance_cache.get(affinity_key)
                        if parent_inheritance_affinities is None:
                            parent_inheritance_affinities = _branch_inheritance_affinities(
                                resolver, ace_chara, veteran, g1_bonus_value,
                            )
                            inheritance_cache[affinity_key] = parent_inheritance_affinities
                            records[veteran_index]["comparison_affinities"][str(ace_chara)] = [
                                parent_inheritance_affinities.get(key, 0.0)
                                for key in ("parent", "grandparent_1", "grandparent_2")
                            ] + [float(affinity["total"])]
                        if preparation is not None:
                            parent_white, _ = preparation.white_score(
                                _lineage_members(veteran), parent_inheritance_affinities,
                                "parent_branch", lambda: None,
                            )
                        else:
                            parent_white, _ = _white_score(
                                _lineage_members(veteran), weight_lookup, config, "parent_branch",
                                inheritance_affinities=parent_inheritance_affinities,
                                race_skill_map=race_skills,
                                style=context.style,
                            )
                        parent_components["white_skill"] = parent_white
                        parent_pink, parent_pink_detail = _pink_score(
                            _lineage_members(veteran),
                            ace,
                            context.surface,
                            context.distance,
                            context.style,
                            config,
                            mode="parent_branch",
                            inheritance_affinities=parent_inheritance_affinities,
                            include_details=False,
                        )
                        parent_components["pink"] = parent_pink
                        parent_components["distance_s"] = float(parent_pink_detail["distance_s"]["score"])
                        parent_components["surface_aptitude"] = float(
                            parent_pink_detail["surface_aptitude"]["score"]
                        )
                        parent_components["pink_other"] = float(parent_pink_detail["pink_other"]["score"])
                        parent_components["affinity"] = _affinity_score(
                            float(affinity["total"]), branch_thresholds
                        )
                        parent_score = _weighted_total(parent_components, parent_weights)
                        _update_best(records[veteran_index], "parent", parent_score, context, ace)
                        current_max = profile_parent_max[veteran_index]
                        if current_max is None or parent_score > current_max:
                            profile_parent_max[veteran_index] = parent_score

                    gp_score = cached_gp_scores[veteran_index]
                    _update_best(records[veteran_index], "grandparent", gp_score, context, ace)
                    current_gp_max = profile_gp_max[veteran_index]
                    if current_gp_max is None or gp_score > current_gp_max:
                        profile_gp_max[veteran_index] = gp_score
                    parent_vectors[veteran_index].append(
                        round(parent_score, 6) if parent_score is not None else None
                    )
                    gp_vectors[veteran_index].append(round(gp_score, 6))

            competitive_vectors = {role: [[] for _ in veterans] for role in ("parent", "grandparent")}
            for ace_index in range(len(aces)):
                scores_by_role = {
                    "parent": {i: parent_vectors[i][ace_index] for i in range(len(veterans))},
                    "grandparent": {i: gp_vectors[i][ace_index] for i in range(len(veterans))},
                }
                quality_by_role = {}
                for role, scores in scores_by_role.items():
                    quality = _profile_quality_metrics(
                        scores, _rank_percentiles(scores), absolute_floor=competitive_score_floor,
                        absolute_weight=utility_absolute_weight, leader_weight=utility_leader_weight,
                        percentile_weight=utility_percentile_weight,
                    )
                    quality_by_role[role] = quality
                    for i in range(len(veterans)):
                        competitive_vectors[role][i].append(_is_globally_competitive(
                            scores[i], quality.get(i), competitive_score_floor=competitive_score_floor,
                            competitive_utility_floor=competitive_utility_floor,
                            minimum_absolute_floor_ratio=minimum_absolute_floor_ratio,
                        ))
                for group_indices in groups.values():
                    if len(group_indices) < 2:
                        continue
                    _update_group_dominance_for_scores(
                        group_indices, relations, scores_by_role["parent"], scores_by_role["grandparent"],
                        quality_by_role["parent"], quality_by_role["grandparent"],
                        competitive_score_floor=competitive_score_floor,
                        competitive_utility_floor=competitive_utility_floor,
                        minimum_absolute_floor_ratio=minimum_absolute_floor_ratio,
                        dominance_tolerance=dominance_tolerance, capture_details=False,
                    )

            parent_percentiles = _rank_percentiles(profile_parent_max)
            gp_percentiles = _rank_percentiles(profile_gp_max)
            parent_quality = _profile_quality_metrics(
                profile_parent_max, parent_percentiles,
                absolute_floor=competitive_score_floor,
                absolute_weight=utility_absolute_weight,
                leader_weight=utility_leader_weight,
                percentile_weight=utility_percentile_weight,
            )
            gp_quality = _profile_quality_metrics(
                profile_gp_max, gp_percentiles,
                absolute_floor=competitive_score_floor,
                absolute_weight=utility_absolute_weight,
                leader_weight=utility_leader_weight,
                percentile_weight=utility_percentile_weight,
            )
            for veteran_index, record in enumerate(records):
                parent_score = profile_parent_max[veteran_index]
                gp_score = profile_gp_max[veteran_index]
                if parent_score is not None:
                    record["_parent_profiles"].append(
                        {
                            "context_key": context.key,
                            "profile": context.label,
                            "score": round(parent_score, 6),
                            "percentile": round(parent_percentiles.get(veteran_index, 100.0), 4),
                            "utility": round(parent_quality.get(veteran_index, {}).get("utility", 0.0), 6),
                            "relative_to_leader": round(parent_quality.get(veteran_index, {}).get("relative_to_leader", 0.0), 6),
                            "score_gap_to_leader": round(parent_quality.get(veteran_index, {}).get("score_gap_to_leader", 0.0), 6),
                            "leader_score": round(parent_quality.get(veteran_index, {}).get("leader_score", 0.0), 6),
                            "course_key": context.course_key,
                            "scope": context.scope,
                            "surface": context.surface,
                            "distance": context.distance,
                            "style": context.style,
                            "ace_scores": parent_vectors[veteran_index],
                            "ace_competitive": competitive_vectors["parent"][veteran_index],
                            "ace_ids": [int(ace["card_id"]) for ace in aces],
                        }
                    )
                    record["_best_parent_percentile"] = min(
                        float(record["_best_parent_percentile"]),
                        parent_percentiles.get(veteran_index, 100.0),
                    )
                if gp_score is not None:
                    record["_grandparent_profiles"].append(
                        {
                            "context_key": context.key,
                            "profile": context.label,
                            "score": round(gp_score, 6),
                            "percentile": round(gp_percentiles.get(veteran_index, 100.0), 4),
                            "utility": round(gp_quality.get(veteran_index, {}).get("utility", 0.0), 6),
                            "relative_to_leader": round(gp_quality.get(veteran_index, {}).get("relative_to_leader", 0.0), 6),
                            "score_gap_to_leader": round(gp_quality.get(veteran_index, {}).get("score_gap_to_leader", 0.0), 6),
                            "leader_score": round(gp_quality.get(veteran_index, {}).get("leader_score", 0.0), 6),
                            "course_key": context.course_key,
                            "scope": context.scope,
                            "surface": context.surface,
                            "distance": context.distance,
                            "style": context.style,
                            "ace_scores": gp_vectors[veteran_index],
                            "ace_competitive": competitive_vectors["grandparent"][veteran_index],
                            "ace_ids": [int(ace["card_id"]) for ace in aces],
                        }
                    )
                    record["_best_grandparent_percentile"] = min(
                        float(record["_best_grandparent_percentile"]),
                        gp_percentiles.get(veteran_index, 100.0),
                    )

            if context_index % 8 == 0 or context_index == len(contexts):
                log(f"Profils Transfer Helper : {context_index}/{len(contexts)}")
    finally:
        resolver.close()

    loop_protection_enabled = bool(_loop_skill_keys(loop_protection_config))
    if bool(spark_protection_config.get("enabled", False)) or loop_protection_enabled:
        log(
            "Protection des Sparks : normalisation du patrimoine et comparaison "
            "avec les remplaçants dominants…"
        )
        for veteran, record in zip(veterans, records):
            heritage = build_spark_heritage(
                veteran,
                race_skills,
                skill_catalog,
                active_skill_utility,
                config,
            )
            record["_spark_heritage"] = (
                restrict_heritage(heritage, spark_protection_config)
                if spark_protection_config.get("enabled", False)
                else heritage
            )

    for record in records:
        record["parent_evidence"] = _role_evidence(
            list(record.get("_parent_profiles") or []),
            elite_utility_floor=elite_utility_floor,
            competitive_utility_floor=competitive_utility_floor,
            competitive_score_floor=competitive_score_floor,
            minimum_absolute_floor_ratio=minimum_absolute_floor_ratio,
            minimum_competitive_contexts=minimum_competitive_contexts,
            minimum_distinct_profiles=minimum_distinct_profiles,
        )
        record["grandparent_evidence"] = _role_evidence(
            list(record.get("_grandparent_profiles") or []),
            elite_utility_floor=elite_utility_floor,
            competitive_utility_floor=competitive_utility_floor,
            competitive_score_floor=competitive_score_floor,
            minimum_absolute_floor_ratio=minimum_absolute_floor_ratio,
            minimum_competitive_contexts=minimum_competitive_contexts,
            minimum_distinct_profiles=minimum_distinct_profiles,
        )

    selected_portfolio, portfolio_requirements = _select_portfolio(
        groups,
        records,
        veterans,
        competitive_score_floor=competitive_score_floor,
        competitive_utility_floor=competitive_utility_floor,
        minimum_absolute_floor_ratio=minimum_absolute_floor_ratio,
        regret_tolerance=portfolio_regret_tolerance,
        spark_protection_config=spark_protection_config,
        loop_protection_config=loop_protection_config,
        node_budget=portfolio_node_budget,
    )
    loop_protection_report = _loop_protection_report(
        loop_protection_config, records, portfolio_requirements
    )
    classify_portfolio_records(
        records,
        groups,
        selected_portfolio,
        portfolio_requirements,
        relations,
        dominance_mean_margin=dominance_mean_margin,
        spark_protection_config=spark_protection_config,
        regret_tolerance=portfolio_regret_tolerance,
        allow_strict_transfers=analysis_mode == "exhaustive",
        loop_skills=protected_skills(protected_projects(loop_protection_config)),
    )
    relevant_aces: dict[str, dict[str, dict[str, list[int]]]] = {}
    for group_key, requirements in portfolio_requirements.items():
        axes: dict[str, dict[str, list[int]]] = {"parent": {}, "grandparent": {}}
        for requirement in requirements.values():
            if requirement["kind"] == "performance" and requirement.get("ace_index") is not None:
                axes[requirement["role"]].setdefault(requirement["context_key"], []).append(requirement["ace_index"])
        relevant_aces[group_key] = axes
    comparison_model["relevant_aces"] = relevant_aces
    solver_audit = {group: dict(records[indices[0]].get("portfolio_solver") or {})
                    for group, indices in groups.items()}

    portfolio_regrets: list[dict[str, Any]] = []
    uncovered_assets: list[dict[str, Any]] = []
    profile_maps = {(i, role): {p["context_key"]: p for p in records[i].get(f"_{role}_profiles") or []}
                    for i in selected_portfolio for role in ("parent", "grandparent")}
    for group_key, group_requirements in portfolio_requirements.items():
        group_selected = selected_portfolio & set(groups[group_key])
        for requirement_key, requirement in group_requirements.items():
            retained_cover = set(requirement["covered_by"]) & group_selected
            if not retained_cover:
                uncovered_assets.append(
                    {
                        "comparison_group": group_key,
                        "requirement": requirement_key,
                        "kind": requirement.get("kind"),
                        "label": requirement.get("label"),
                    }
                )
                continue
            if requirement.get("kind") != "performance":
                continue
            role = str(requirement.get("role") or "")
            context_key = str(requirement.get("context_key") or "")
            ace_index = requirement.get("ace_index")
            retained_scores = []
            for index in group_selected:
                profile = profile_maps[index, role].get(context_key)
                if profile is None:
                    continue
                score = profile["ace_scores"][ace_index] if ace_index is not None else profile.get("score")
                if score is not None:
                    retained_scores.append(float(score))
            retained_best = max(retained_scores) if retained_scores else 0.0
            best_score = float(requirement.get("best_score") or 0.0)
            portfolio_regrets.append(
                {
                    "comparison_group": group_key,
                    "role": role,
                    "context_key": context_key,
                    "ace_card_id": requirement.get("ace_card_id"),
                    "label": requirement.get("label"),
                    "best_score": round(best_score, 6),
                    "retained_best_score": round(retained_best, 6),
                    "regret": round(max(0.0, best_score - retained_best), 6),
                }
            )
    portfolio_regrets.sort(key=lambda item: float(item["regret"]), reverse=True)
    portfolio_audit = {
        "performance_requirement_count": len(portfolio_regrets),
        "maximum_regret": round(
            max((float(item["regret"]) for item in portfolio_regrets), default=0.0),
            6,
        ),
        "requirements_over_tolerance": sum(
            float(item["regret"]) > portfolio_regret_tolerance + 1e-9
            for item in portfolio_regrets
        ),
        "uncovered_asset_count": len(uncovered_assets),
        "worst_regrets": portfolio_regrets[:20],
        "uncovered_assets": uncovered_assets,
    }

    status_order = {
        "safe_transfer": 0,
        "recommended_transfer": 1,
        "review": 2,
        "keep": 3,
        "protected": 4,
    }
    report_loop_projects = protected_projects(loop_protection_config)
    for record in records:
        record["model_transfer_candidate"] = bool(record.get("transfer_eligible"))
        record["transfer_eligible"] = False
        record["requires_manual_cost_review"] = bool(record["model_transfer_candidate"])
        record["best_parent_score"] = round(float(record.pop("_best_parent_score")), 4)
        record["best_grandparent_score"] = round(float(record.pop("_best_grandparent_score")), 4)
        record["best_parent_percentile"] = round(float(record.pop("_best_parent_percentile")), 4)
        record["best_grandparent_percentile"] = round(float(record.pop("_best_grandparent_percentile")), 4)
        record["best_parent_context"] = record.pop("_best_parent_context", None)
        record["best_grandparent_context"] = record.pop("_best_grandparent_context", None)
        parent_profiles = record.pop("_parent_profiles")
        grandparent_profiles = record.pop("_grandparent_profiles")
        record.pop("_spark_heritage", None)
        record.pop("_asset_keys", None)
        loop_presence = record.pop("_loop_presence", None) or {}
        record.pop("_loop_names", None)
        record["loop_levels"] = {
            project.key: loop_level(loop_presence, project).as_dict(len(project.needed))
            for project in report_loop_projects
        }
        record.pop("_portfolio_selected_before_loop", None)
        record["comparison_profiles"] = {
            role: {p["context_key"]: p["ace_scores"] for p in profiles if "ace_scores" in p}
            for role, profiles in (("parent", parent_profiles), ("grandparent", grandparent_profiles))
        }
        for profile in parent_profiles + grandparent_profiles:
            for key in ("ace_scores", "ace_competitive", "ace_ids"):
                profile.pop(key, None)
        record["top_parent_profiles"] = sorted(
            parent_profiles,
            key=lambda item: (item["score"], -item["percentile"]),
            reverse=True,
        )[:8]
        record["top_grandparent_profiles"] = sorted(
            grandparent_profiles,
            key=lambda item: (item["score"], -item["percentile"]),
            reverse=True,
        )[:8]

    records.sort(
        key=lambda record: (
            status_order.get(str(record.get("status")), 99),
            -float(((record.get("dominated_by") or {}).get("mean_score_lead")) or 0.0),
            float(record.get("best_parent_score") or 0.0)
            + float(record.get("best_grandparent_score") or 0.0),
        )
    )

    counts = Counter(str(record.get("status")) for record in records)
    requirement_counts = Counter(
        str(requirement.get("kind") or "unknown")
        for group_requirements in portfolio_requirements.values()
        for requirement in group_requirements.values()
    )
    generated_at = datetime.now(timezone.utc).isoformat()
    # Do not include the full pairwise matrix in the normal report: it is large and
    # the selected dominator already carries the useful evidence.
    payload = {
        "metadata": {
            "format_version": 15,
            "prototype": True,
            "decision_scope": "individual branches; local pairs do not drive default retention",
            "unmodeled_costs": ["refarming effort", "current racing/team use", "future borrowed parent availability"],
            "generated_at_utc": generated_at,
            "purpose": "Selective helper for identifying redundant local veterans before transferring them in game.",
            "source_master": {"filename": master.name, "sha256": _sha256(master)},
            "source_veterans": {"filename": linked_path.name, "sha256": _sha256(linked_path)},
            "source_skill_weights": {"filename": weights_path.name, "sha256": _sha256(weights_path)},
            "source_skill_catalog": {
                "filename": skill_catalog_path_resolved.name,
                "sha256": _sha256(skill_catalog_path_resolved),
            },
            "source_race_factor_catalog": {
                "filename": race_catalog_path.name,
                "sha256": _sha256(race_catalog_path),
            },
            "source_scoring_config": {"filename": config_path.name, "sha256": _sha256(config_path)},
            "veteran_count": len(veterans),
            "profile_context_count": len(contexts),
            "permanent_profile_count": sum(context.scope == "permanent" for context in contexts),
            "generic_profile_count": sum(context.scope == "generic" for context in contexts),
            "course_profile_count": sum(context.course_key is not None for context in contexts),
            "upcoming_cm_context_count": sum(context.scope == "upcoming_cm" for context in contexts),
            "upcoming_loh_context_count": sum(context.scope == "upcoming_loh" for context in contexts),
            "team_trials_context_count": sum(context.scope == "team_trials" for context in contexts),
            "ace_variant_counts": {
                "/".join(key): len(value) for key, value in sorted(ace_cache.items())
            },
            "status_counts": dict(sorted(counts.items())),
            "portfolio_selected_count": len(selected_portfolio),
            "portfolio_requirement_counts": dict(sorted(requirement_counts.items())),
            "loop_protection": loop_protection_report,
            "portfolio_audit": portfolio_audit,
            "portfolio_solver_optimal_groups": sum(bool(item.get("optimal")) for item in solver_audit.values()),
            "portfolio_solver": solver_audit,
            "portfolio_group_count": len(groups),
            "protected_redundant_count": sum(r.get("status") == "protected" and
                r.get("analysis_status") in {"safe_transfer", "recommended_transfer"} for r in records),
            "spark_protection_floor_count": sum(
                bool((record.get("spark_protection") or {}).get("applied"))
                for record in records
            ),
            "safety_notes": [
                "The helper never modifies the source collection export and never transfers a veteran automatically.",
                "Locked veterans and veterans carrying a memo are always Protected before portfolio selection.",
                "The default exhaustive scope covers six permanent surface/distance archetypes with all four running styles and all Ace variants; it does not shrink when the upcoming Champion Meeting rotation changes.",
                "Keep means the copy is required by the minimum same-costume collection portfolio to stay within the configured regret in every competitive niche or to preserve a protected inheritance asset.",
                "Model equivalence compares the same Ace in every viable context; it requires a retained same-costume/same-Unique replacement within the dominance tolerance, individually preserved critical inheritance assets. This is model equivalence, not an in-game safety guarantee.",
                "Recommended transfer means the copy is redundant at collection level. Its coverage may come from several retained veterans, so the report deliberately does not invent a single replacement.",
                "Every transfer verdict compares identical Ace targets: against the strict replacement when one exists, otherwise against the best retained portfolio copy for each competitive role/context/Ace. Evidence identifies the worst Ace witness per context.",
                "Grandparent retention uses own factors and own G1 wins only; unknown future affinity and historical White-generation support have zero weight.",
                "Alternate costumes are never treated as interchangeable, even when they share the same base character.",
                "Only explicitly listed build-defining skills can impose White coverage obligations. Ordinary Whites still contribute to the score.",
            ],
        },
        "settings": settings,
        "contexts": [context.__dict__ for context in contexts],
        "comparison_model": comparison_model,
        "records": records,
    }

    report_path = destination / "transfer_helper_report.json"
    csv_path = destination / "transfer_helper_candidates.csv"
    summary_path = destination / "transfer_helper_summary.txt"
    _write_json(report_path, payload)

    csv_rows = []
    for record in records:
        dominated_by = record.get("dominated_by") or {}
        portfolio_comparison = record.get("portfolio_comparison") or {}
        comparison = dominated_by or portfolio_comparison
        protection = record.get("spark_protection") or {}
        protection_deficits = list(protection.get("deficits") or [])
        deficit_labels = []
        for deficit in protection_deficits:
            if deficit.get("kind") == "skill":
                deficit_labels.append(
                    str(deficit.get("name") or deficit.get("catalog_key") or "")
                )
            else:
                deficit_labels.append(
                    str(deficit.get("label") or deficit.get("key") or "")
                )
        csv_rows.append(
            {
                "status": record.get("status"),
                "analysis_status": record.get("analysis_status"),
                "transfer_eligible": record.get("transfer_eligible"),
                "reason": record.get("reason_code"),
                "is_locked": record.get("is_locked"),
                "memo": record.get("memo"),
                "icon_type": record.get("icon_type"),
                "trained_chara_id": record.get("trained_chara_id"),
                "card_id": record.get("card_id"),
                "uma_name": record.get("uma_name"),
                "card_name": record.get("card_name"),
                "display_name": canonical_veteran_label(record),
                "rank": record.get("rank"),
                "rank_score": record.get("rank_score"),
                "speed": (record.get("stats") or {}).get("speed"),
                "stamina": (record.get("stats") or {}).get("stamina"),
                "power": (record.get("stats") or {}).get("power"),
                "guts": (record.get("stats") or {}).get("guts"),
                "wisdom": (record.get("stats") or {}).get("wiz"),
                "grandparent_1": record.get("grandparent_1"),
                "grandparent_2": record.get("grandparent_2"),
                "same_card_copies": record.get("same_card_copy_count"),
                "referenced_by": record.get("referenced_by_local_veterans"),
                "best_parent_score": record.get("best_parent_score"),
                "best_parent_percentile": record.get("best_parent_percentile"),
                "best_parent_profile": ((record.get("best_parent_context") or {}).get("profile")),
                "best_grandparent_score": record.get("best_grandparent_score"),
                "best_grandparent_percentile": record.get("best_grandparent_percentile"),
                "best_grandparent_profile": ((record.get("best_grandparent_context") or {}).get("profile")),
                "parent_competitive_contexts": ((record.get("parent_evidence") or {}).get("competitive_context_count")),
                "parent_distinct_profiles": ((record.get("parent_evidence") or {}).get("competitive_distinct_profile_count")),
                "grandparent_competitive_contexts": ((record.get("grandparent_evidence") or {}).get("competitive_context_count")),
                "grandparent_distinct_profiles": ((record.get("grandparent_evidence") or {}).get("competitive_distinct_profile_count")),
                "dominated_by_id": dominated_by.get("trained_chara_id"),
                "dominated_by": dominated_by.get("card_name"),
                "dominated_by_display_name": (
                    canonical_veteran_label(dominated_by) if dominated_by else ""
                ),
                "comparison_kind": (
                    "strict_replacement"
                    if dominated_by
                    else portfolio_comparison.get("comparison_kind")
                ),
                "mean_score_lead": comparison.get("mean_score_lead"),
                "worst_context_delta": comparison.get("worst_context_delta"),
                "best_context_delta": comparison.get("best_context_delta"),
                "worst_context": (
                    (comparison.get("worst_context") or {}).get("profile")
                ),
                "best_context": (
                    (comparison.get("best_context") or {}).get("profile")
                ),
                "context_delta_count": len(comparison.get("context_deltas") or []),
                "viable_parent_comparisons": comparison.get("viable_parent_comparisons"),
                "viable_grandparent_comparisons": comparison.get("viable_grandparent_comparisons"),
                "spark_protection_floor": protection.get("verdict_floor"),
                "spark_protection_reasons": ",".join(
                    str(reason) for reason in protection.get("reason_codes") or []
                ),
                "spark_protection_deficits": "; ".join(
                    label for label in deficit_labels if label
                ),
                "portfolio_required_for": "; ".join(
                    str(item.get("label") or item.get("key") or "")
                    for item in record.get("portfolio_required_for") or []
                ),
                "portfolio_coverage_ids": ",".join(
                    str(item.get("trained_chara_id"))
                    for item in record.get("covered_by_portfolio") or []
                    if item.get("trained_chara_id") is not None
                ),
                "portfolio_coverage": "; ".join(
                    canonical_veteran_labels(
                        record.get("covered_by_portfolio") or []
                    )
                ),
                "reason_code": (record.get("transfer_reason") or {}).get("code", ""),
                "reason_refs": json.dumps(
                    (record.get("transfer_reason") or {}).get("refs") or [],
                    ensure_ascii=False,
                    separators=(",", ":"),
                ),
            }
        )
    _write_csv(
        csv_path,
        csv_rows,
        [
            "status",
            "analysis_status",
            "transfer_eligible",
            "reason",
            "is_locked",
            "memo",
            "icon_type",
            "trained_chara_id",
            "card_id",
            "uma_name",
            "card_name",
            "display_name",
            "rank",
            "rank_score",
            "speed",
            "stamina",
            "power",
            "guts",
            "wisdom",
            "grandparent_1",
            "grandparent_2",
            "same_card_copies",
            "referenced_by",
            "best_parent_score",
            "best_parent_percentile",
            "best_parent_profile",
            "best_grandparent_score",
            "best_grandparent_percentile",
            "best_grandparent_profile",
            "parent_competitive_contexts",
            "parent_distinct_profiles",
            "grandparent_competitive_contexts",
            "grandparent_distinct_profiles",
            "dominated_by_id",
            "dominated_by",
            "dominated_by_display_name",
            "comparison_kind",
            "mean_score_lead",
            "worst_context_delta",
            "best_context_delta",
            "worst_context",
            "best_context",
            "context_delta_count",
            "viable_parent_comparisons",
            "viable_grandparent_comparisons",
            "spark_protection_floor",
            "spark_protection_reasons",
            "spark_protection_deficits",
            "portfolio_required_for",
            "portfolio_coverage_ids",
            "portfolio_coverage",
            "reason_code",
            "reason_refs",
        ],
    )

    summary_lines = [
        "Uma Legacy Linker — Transfer Helper",
        "=" * 38,
        f"Generated: {generated_at}",
        f"Veterans analysed: {len(veterans)}",
        f"Profile/category contexts: {len(contexts)}",
        f"Protected: {counts.get('protected', 0)}",
        f"Protected but analytically redundant (never eligible): {payload['metadata']['protected_redundant_count']}",
        f"Keep: {counts.get('keep', 0)}",
        f"Model-equivalent candidates: {counts.get('safe_transfer', 0)}",
        f"Recommended transfer: {counts.get('recommended_transfer', 0)}",
        f"Review: {counts.get('review', 0)}",
        "",
        "Transfer candidates",
        "-------------------",
    ]
    safe_records = [
        record
        for record in records
        if record.get("status") in {"safe_transfer", "recommended_transfer"}
    ]
    if not safe_records:
        summary_lines.append("None.")
    for record in safe_records:
        replacement = record.get("dominated_by") or {}
        if replacement:
            worst = replacement.get("worst_context") or {}
            summary_lines.append(
                f"- STRICT {canonical_veteran_label(record)} -> "
                f"{canonical_veteran_label(replacement)} "
                f"(mean lead {replacement.get('mean_score_lead')}; "
                f"tightest {worst.get('profile') or 'n/a'} "
                f"{worst.get('delta') if worst else 'n/a'})"
            )
        else:
            comparison = record.get("portfolio_comparison") or {}
            worst = comparison.get("worst_context") or {}
            coverage = ", ".join(
                canonical_veteran_labels(
                    record.get("covered_by_portfolio") or []
                )
            )
            summary_lines.append(
                f"- RECOMMENDED {canonical_veteran_label(record)} — "
                f"portfolio: {coverage}; tightest {worst.get('profile') or 'n/a'} "
                f"{worst.get('delta') if worst else 'n/a'}"
            )
    protected_records = [
        record
        for record in records
        if bool((record.get("spark_protection") or {}).get("applied"))
    ]
    summary_lines.extend(
        [
            "",
            "Spark-protection floors",
            "-----------------------",
        ]
    )
    if not protected_records:
        summary_lines.append("None.")
    for record in protected_records:
        replacement = record.get("dominated_by") or {}
        protection = record.get("spark_protection") or {}
        labels = []
        for deficit in protection.get("deficits") or []:
            labels.append(
                str(
                    deficit.get("name")
                    or deficit.get("label")
                    or deficit.get("catalog_key")
                    or deficit.get("key")
                    or "unknown"
                )
            )
        summary_lines.append(
            f"- {canonical_veteran_label(record)} -> "
            f"{canonical_veteran_label(replacement)}: "
            f"{protection.get('verdict_floor')} "
            f"({', '.join(protection.get('reason_codes') or [])}); "
            f"deficits: {', '.join(labels)}"
        )
    summary_lines.extend(
        [
            "",
            "Important: no verdict triggers an in-game action. Confirm every candidate against the detailed JSON evidence and the current in-game lock/memo state before transferring it.",
        ]
    )
    summary_path.write_text("\n".join(summary_lines) + "\n", encoding="utf-8")

    for record in safe_records:
        replacement = record.get("dominated_by") or {}
        if not replacement:
            continue
        log(
            f"Équivalence dans le modèle détaillée : {canonical_veteran_label(record)} "
            f"— Sparks : "
            f"{((record.get('sparks') or {}).get('summary') or 'aucune')}"
        )
        log(
            f"Remplaçant vérifié : {canonical_veteran_label(replacement)} "
            f"— Sparks : "
            f"{((replacement.get('sparks') or {}).get('summary') or 'aucune')} — "
            f"avance moyenne {float(replacement.get('mean_score_lead') or 0):+.3f}"
        )
    for record in protected_records:
        replacement = record.get("dominated_by") or {}
        protection = record.get("spark_protection") or {}
        deficit_names = [
            str(
                deficit.get("name")
                or deficit.get("label")
                or deficit.get("catalog_key")
                or deficit.get("key")
                or "inconnu"
            )
            for deficit in protection.get("deficits") or []
        ]
        log(
            f"Plancher de protection Spark : {canonical_veteran_label(record)} reste "
            f"{protection.get('verdict_floor')} face à "
            f"{canonical_veteran_label(replacement)} — "
            f"déficits : {', '.join(deficit_names)}"
        )

    log(f"Transfer Helper terminé : {report_path}")
    return TransferHelperResult(
        report_json_path=report_path,
        candidates_csv_path=csv_path,
        summary_txt_path=summary_path,
        protected_count=counts.get("protected", 0),
        safe_transfer_count=counts.get("safe_transfer", 0),
        recommended_transfer_count=counts.get("recommended_transfer", 0),
        review_count=counts.get("review", 0),
        keep_count=counts.get("keep", 0),
        records=tuple(records),
        settings=settings,
    )
