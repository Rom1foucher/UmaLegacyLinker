from __future__ import annotations

from copy import deepcopy
from types import SimpleNamespace

import pytest

from uma_legacy_linker.loop_projects import (
    LoopLevel,
    LoopProject,
    lineage_presence,
    loop_deficits,
    loop_level,
    loop_requirements,
    protected_projects,
)
from uma_legacy_linker.scoring_config import (
    ScoringConfigError,
    _validate_loop_projects,
    migrate_loop_presets,
    migrate_scoring_overrides,
)
from uma_legacy_linker.transfer_helper import (
    _loop_coverage,
    _select_portfolio,
    _strict_retained_replacement,
)

NAMES = {"a": "Skill A", "b": "Skill B", "c": "Skill C", "n": "Nice N"}
PROJECT = LoopProject("p", "Late", ("a", "b", "c"), ("n",))


def member(*skills):
    return {"factors": {"by_type": {"white_skill": [
        {"name": name, "stars": stars} for name, stars in skills
    ]}}}


def veteran(own=(), gp1=None, gp2=None):
    result = member(*own)
    lineage = {}
    if gp1 is not None:
        lineage["grandparent_1"] = member(*gp1)
    if gp2 is not None:
        lineage["grandparent_2"] = member(*gp2)
    if lineage:
        result["when_used_as_parent"] = lineage
    return result


def presence(own=(), gp1=None, gp2=None):
    return lineage_presence(veteran(own, gp1, gp2))[0]


# Levels ---------------------------------------------------------------------

def test_level_counts_looped_direct_carriers_nice_and_stars():
    level = loop_level(presence(
        own=[("a", 2), ("b", 1), ("n", 1)],
        gp1=[("a", 1), ("c", 3)],
        gp2=[("a", 3), ("b", 2)],
    ), PROJECT)
    assert level == LoopLevel(looped=1, direct=2, carriers=6, nice=1, stars=3)


def test_level_with_a_missing_grandparent_never_loops():
    level = loop_level(presence(own=[("a", 3)], gp1=[("a", 3)]), PROJECT)
    assert (level.looped, level.direct, level.carriers) == (0, 1, 2)


def test_grandparent_only_skill_is_a_carrier_but_not_direct():
    level = loop_level(presence(gp1=[("b", 3)], gp2=[("b", 1)]), PROJECT)
    assert (level.looped, level.direct, level.carriers, level.stars) == (0, 0, 2, 0)


def test_plus_variants_are_not_carriers():
    level = loop_level(presence(own=[("a +", 3), ("b", 1)], gp1=[("a", 1)]), PROJECT)
    assert (level.direct, level.carriers) == (1, 2)


def test_empty_lineage_has_a_zero_level():
    assert loop_level({}, PROJECT) == LoopLevel(0, 0, 0, 0, 0)


def test_level_order_is_lexicographic():
    assert LoopLevel(1, 0, 0, 0, 0) > LoopLevel(0, 9, 9, 9, 9)
    assert LoopLevel(2, 3, 1, 0, 0) > LoopLevel(2, 2, 9, 9, 9)


def test_protected_projects_keep_protected_order_and_drop_nice_duplicates():
    projects = protected_projects({"projects": {
        "x": {"label": "X", "protect": False, "needed": ["a"]},
        "y": {"label": "Y", "protect": True, "needed": ["a", "b"], "nice": ["b", "n"]},
        "z": {"label": "Z", "protect": True, "needed": []},
    }})
    assert projects == [LoopProject("y", "Y", ("a", "b"), ("n",))]


# Rules R1 to R3 -----------------------------------------------------------------

def records_for(entries):
    records, presences = [], []
    for index, (chara, score, lineage) in enumerate(entries):
        records.append({"trained_chara_id": 100 + index, "chara_id": chara, "rank_score": score})
        presences.append(presence(**lineage))
    return records, presences


def rules(records, presences, **kwargs):
    kwargs.setdefault("frontier_copies", 2)
    kwargs.setdefault("rare_direct_carriers", 0)
    kwargs.setdefault("skill_carrier_scope", "box")
    found = loop_requirements(records, presences, range(len(records)), [PROJECT], NAMES, **kwargs)
    by_rule: dict[str, list[int]] = {}
    for item in found:
        by_rule.setdefault(item["rule"], []).append(next(iter(item["covered_by"])))
    return found, by_rule


FULL = dict(own=[("a", 1), ("b", 1)], gp1=[("a", 1), ("b", 1)], gp2=[("a", 1), ("b", 1)])


def test_r1_keeps_the_best_lineages_across_characters():
    records, presences = records_for([
        (1, 1000, dict(own=[("a", 1)])),
        (1, 1000, FULL),
        (2, 1000, dict(own=[("a", 1), ("b", 1)], gp1=[("a", 1)], gp2=[("a", 1)])),
    ])
    _found, by_rule = rules(records, presences)
    assert by_rule["frontier"] == [1, 2]


def test_r1_ties_prefer_the_higher_score_then_the_smaller_id():
    records, presences = records_for([
        (1, 900, dict(own=[("a", 1)])),
        (1, 1000, dict(own=[("a", 1)])),
        (2, 1000, dict(own=[("a", 1)])),
    ])
    _found, by_rule = rules(records, presences)
    assert by_rule["frontier"] == [1, 2]


def test_r2_keeps_each_character_best_lineage():
    records, presences = records_for([
        (1, 1000, dict(own=[("a", 1)])),
        (1, 1000, dict(own=[("a", 1), ("b", 1)])),
        (2, 500, dict(own=[("c", 3)])),
        (3, 500, dict(gp1=[("a", 1)])),
    ])
    _found, by_rule = rules(records, presences, frontier_copies=0, skill_carriers=0)
    # Character 3 carries nothing itself: no loop lineage to keep.
    assert sorted(by_rule["character"]) == [1, 2]


def test_r2_keeps_the_box_best_carriers_of_each_skill_across_characters():
    records, presences = records_for([
        (1, 1000, dict(own=[("a", 1)])),
        (1, 1000, dict(own=[("a", 1)], gp1=[("a", 1)], gp2=[("a", 1)])),
        (2, 1000, dict(gp1=[("a", 1)], gp2=[("a", 2)])),
        (3, 1000, dict(own=[("a", 3)])),
    ])
    found, _by_rule = rules(records, presences, frontier_copies=0)
    owners = [next(iter(item["covered_by"])) for item in found
              if item["rule"] == "skill" and item["skill_key"] == "a"]
    # Three carriers first, then two; character 1's weaker copy and the
    # one-carrier copy of character 3 are not kept for this skill.
    assert owners == [1, 2]


def test_r2_character_scope_keeps_each_character_best_carrier_like_umaladder():
    records, presences = records_for([
        (1, 1000, dict(own=[("a", 1)], gp1=[("a", 1)], gp2=[("a", 1)])),
        (1, 1000, dict(own=[("a", 1)])),
        (2, 1000, dict(own=[("a", 1)], gp1=[("a", 1)])),
        (3, 1000, dict(own=[("b", 1)], gp1=[("a", 1)])),
        (4, 1000, dict(gp1=[("a", 3)])),
    ])
    found, _by_rule = rules(records, presences, frontier_copies=0, skill_carrier_scope="character")
    owners = sorted(next(iter(item["covered_by"])) for item in found
                    if item["rule"] == "skill" and item["skill_key"] == "a")
    # One per character with a loop lineage; character 4 carries nothing itself.
    assert owners == [0, 2, 3]


def test_r2_skill_carrier_ties_prefer_own_stars():
    records, presences = records_for([
        (1, 1000, dict(own=[("a", 3)])),
        (1, 1000, dict(own=[("a", 1)], gp1=[("a", 1)])),
        (1, 1000, dict(own=[("a", 2)], gp1=[("a", 1)])),
    ])
    found, _by_rule = rules(records, presences, frontier_copies=0, skill_carriers=1)
    [owner] = [next(iter(item["covered_by"])) for item in found
               if item["rule"] == "skill" and item["skill_key"] == "a"]
    assert owner == 2


def test_r3_keeps_every_direct_carrier_of_a_rare_skill():
    records, presences = records_for([
        (1, 1000, dict(own=[("c", 1)])),
        (2, 1000, dict(own=[("c", 1)])),
        (3, 1000, dict(gp1=[("c", 3)], own=[("a", 1)])),
        (4, 1000, dict(own=[("a", 1)])),
        (5, 1000, dict(own=[("a", 1)])),
    ])
    _found, by_rule = rules(records, presences, frontier_copies=0, rare_direct_carriers=2)
    assert sorted(by_rule["rare"]) == [0, 1]


# Portfolio integration ----------------------------------------------------------

def portfolio_record(trained_id, chara, score):
    return {
        "trained_chara_id": trained_id, "chara_id": chara, "rank_score": score,
        "_parent_profiles": [{"context_key": "turf:long", "profile": "Long", "score": 90.,
                              "utility": 1., "ace_scores": [90.], "ace_competitive": [True],
                              "ace_ids": [100]}],
        "_grandparent_profiles": [],
    }


def select(records, veterans, loop_config=None):
    return _select_portfolio(
        {"group": list(range(len(records)))}, records, veterans,
        competitive_score_floor=67.5, competitive_utility_floor=.78,
        minimum_absolute_floor_ratio=.8, regret_tolerance=2.5,
        spark_protection_config={}, loop_protection_config=loop_config,
    )


LOOP_CONFIG = {
    "skills": [], "frontier_copies": 1, "skill_carriers": 1, "rare_direct_carriers": 0,
    "projects": {"late": {"label": "Late", "protect": True, "needed": ["a", "b", "c"]}},
}


def test_no_protected_project_leaves_the_portfolio_unchanged():
    records = [portfolio_record(1, 1, 1000), portfolio_record(2, 1, 900)]
    veterans = [veteran(**FULL), veteran(own=[("a", 1)])]
    baseline = select(deepcopy(records), veterans)
    off = deepcopy(LOOP_CONFIG)
    off["projects"]["late"]["protect"] = False
    assert select(deepcopy(records), veterans, off) == baseline


def test_project_retains_a_lineage_the_performance_portfolio_drops():
    records = [portfolio_record(1, 1, 1000), portfolio_record(2, 1, 900)]
    # Copy 1 is outclassed in racing and would not be retained without the loop.
    records[1]["_parent_profiles"][0].update(score=70., ace_scores=[70.])
    veterans = [veteran(own=[("a", 1)]), veteran(**FULL)]
    assert select(deepcopy(records), veterans)[0] == {0}
    chosen, requirements = select(records, veterans, LOOP_CONFIG)
    assert chosen == {0, 1}
    loop_items = [item for item in requirements["group"].values() if item["kind"] == "loop_project"]
    # Several rules may pick copy 1 (frontier, character, skills): one copy.
    assert {next(iter(item["covered_by"])) for item in loop_items} == {1}
    assert records[1]["selected_in_portfolio"]
    assert any(item["kind"] == "loop_project" for item in records[1]["portfolio_required_for"])


# R4 and coverage ----------------------------------------------------------------

def strict_fixture(candidate, replacement):
    records = [
        {"trained_chara_id": 1, "chara_id": 7, "rank_score": 10416, "_asset_keys": set(),
         "_loop_presence": presence(**candidate)},
        {"trained_chara_id": 2, "chara_id": 7, "rank_score": 11469, "_asset_keys": set(),
         "_loop_presence": presence(**replacement)},
    ]
    relation = SimpleNamespace(
        combined_count=3, parent_no_worse=True, grandparent_no_worse=True,
        pair_support_no_worse=True, mean_delta=5.0, worst_delta=1.0,
        context_deltas=[],
    )
    return records, {(0, 1): relation}


def strict(records, relations, skills=("a", "b", "c")):
    return _strict_retained_replacement(
        0, {1}, records, relations, dominance_mean_margin=1.0,
        spark_protection_config={}, loop_skills=skills,
    )


def test_r4_rejects_a_strict_replacement_with_fewer_loop_carriers():
    # Tamamo 10 416 (5/5) "replaced" by 11 469 (4/5): one skill loses a carrier.
    records, relations = strict_fixture(
        FULL, dict(own=[("a", 1), ("b", 1)], gp1=[("a", 1), ("b", 1)], gp2=[("a", 1)]),
    )
    assert strict(records, relations) is None


def test_r4_accepts_a_replacement_covering_every_skill():
    records, relations = strict_fixture(
        dict(own=[("a", 1)], gp1=[("a", 1)]), FULL,
    )
    assert strict(records, relations) is not None


def test_r4_is_inactive_without_protected_projects():
    records, relations = strict_fixture(FULL, {})
    assert strict(records, relations, skills=()) is not None


@pytest.mark.parametrize("candidate,replacement", [
    # Shapes of the five real Tamamo cases (2026-11-27 reference).
    ((3, 3), (2, 2)),
    ((3, 3), (1, 1)),
    ((2, 2), (1, 2)),
])
def test_r4_non_regression_on_reference_shapes(candidate, replacement):
    def lineage(looped, direct):
        skills = ["a", "b", "c"]
        own = [(skill, 1) for skill in skills[:direct]]
        ancestors = [(skill, 1) for skill in skills[:looped]]
        return dict(own=own, gp1=ancestors, gp2=ancestors)
    records, relations = strict_fixture(lineage(*candidate), lineage(*replacement))
    assert loop_deficits(records[0]["_loop_presence"], records[1]["_loop_presence"], "abc")
    assert strict(records, relations) is None


def test_loop_coverage_names_the_retained_copy_or_reports_the_loss():
    records = [
        {"trained_chara_id": 1, "chara_id": 7, "rank_score": 1,
         "_loop_presence": presence(**FULL), "_loop_names": {"a": "Skill A", "b": "Skill B"}},
        {"trained_chara_id": 2, "chara_id": 7, "rank_score": 2, "_loop_presence": presence(**FULL)},
        {"trained_chara_id": 3, "chara_id": 7, "rank_score": 3,
         "_loop_presence": presence(own=[("a", 1)])},
        {"trained_chara_id": 4, "chara_id": 8, "rank_score": 4, "_loop_presence": presence(**FULL)},
    ]
    covered = _loop_coverage(0, {1, 2, 3}, records, ("a", "b", "c"))
    assert [ref["trained_chara_id"] for ref in covered["covered_by"]] == [2]
    assert covered["losses"] == []
    lost = _loop_coverage(0, {2, 3}, records, ("a", "b", "c"))
    assert [ref["trained_chara_id"] for ref in lost["covered_by"]] == []
    assert [(loss["skill_name"], loss["before"], loss["after"]) for loss in lost["losses"]] == [
        ("Skill A", 3, 1), ("Skill B", 3, 0)
    ]
    assert _loop_coverage(3, {0}, records, ("c",)) is None


# Configuration ------------------------------------------------------------------

def valid_loop(**projects):
    return {"frontier_copies": 2, "skill_carriers": 2, "skill_carrier_scope": "box",
            "rare_direct_carriers": 2, "projects": projects}


@pytest.mark.parametrize("project", [
    {"label": "", "needed": ["a"]},
    {"label": "X", "needed": []},
    {"label": "X", "needed": ["a", "a"]},
    {"label": "X", "needed": [f"s{i}" for i in range(11)]},
    {"label": "X", "needed": ["a"], "nice": ["a"]},
    {"label": "X", "needed": ["a"], "protect": "yes"},
])
def test_invalid_projects_are_rejected(project):
    with pytest.raises(ScoringConfigError):
        _validate_loop_projects(valid_loop(x=project))


def test_valid_project_passes_validation():
    _validate_loop_projects(valid_loop(x={"label": "X", "protect": True, "needed": ["a"], "nice": ["b"]}))


def test_legacy_presets_become_protected_umaladder_projects():
    migrated = migrate_loop_presets({"presets": ["late", "end", "bogus"], "preset_skills": {}, "skills": ["x"]})
    assert migrated == {"skills": ["x"], "projects": {
        "umaladder_late": {"protect": True}, "umaladder_end": {"protect": True},
    }}


def test_scoring_override_migration_converts_legacy_presets():
    migrated = migrate_scoring_overrides({}, {"transfer_helper": {"loop_protection": {"presets": ["front"]}}})
    assert migrated["transfer_helper"]["loop_protection"] == {
        "projects": {"umaladder_front": {"protect": True}}
    }


def test_white_generation_support_score_ignores_plus_variants():
    from uma_legacy_linker.parent_optimizer import _white_generation_support_score

    plus_member = {"factors": {"by_type": {"white_skill": [
        {"name": "Racing Spirit: Stamina +", "stars": 3},
        {"name": "Ignited Spirit: Wit", "stars": 2, "is_plus": True},
    ]}}}
    base_member = {"factors": {"by_type": {"white_skill": [
        {"name": "Racing Spirit: Stamina", "stars": 2},
    ]}}}
    cfg = {"white_generation": {"bonus_per_lineage_copy": 0.025, "max_lineage_copies": 6, "saturation": 0.18}}
    score, details = _white_generation_support_score(
        [(plus_member, "grandparent", "gp1"), (base_member, "parent", "parent")],
        lambda _key: 1.0,
        cfg,
        include_details=True,
    )
    assert score > 0.0
    assert len(details["skills"]) == 1
    entry = details["skills"][0]
    assert entry["catalog_key"] == "racing_spirit_stamina"
    assert entry["name"] == "Racing Spirit: Stamina"
    assert entry["lineage_copy_count"] == 1


def test_canonical_white_groups_prefers_base_over_plus_regardless_of_order():
    from uma_legacy_linker.skill_catalog import _canonical_white_groups

    base = {"catalog_key": "racing_spirit_stamina", "spark_name": "Racing Spirit: Stamina", "factor_group_id": 100}
    plus = {"catalog_key": "racing_spirit_stamina", "spark_name": "Racing Spirit: Stamina +", "factor_group_id": 200}

    assert _canonical_white_groups([base, plus]) == [base]
    assert _canonical_white_groups([plus, base]) == [base]
