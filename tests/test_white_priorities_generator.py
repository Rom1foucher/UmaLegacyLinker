import pytest

from scripts.generate_white_priorities import (
    GeneratorError, Params, access_multiplier, cell_targets, course_row, condition_probability, condition_satisfied,
    fit_entry, generate, group_rules, percentile, resolve,
)
from uma_legacy_linker.manual_weights import DISTANCES, STYLES, SURFACES

ALL_CELLS = [(s, d, y) for s in SURFACES for d in DISTANCES for y in STYLES]


def atom(variable, value, operator="=="):
    return {"variable": variable, "operator": operator, "value": value, "raw": "", "parsed": True}


def skill(skill_id, key, *, groups=(), hints=None):
    condition = {"or_groups": [list(group) for group in groups], "variables": []}
    return {
        "skill_id": skill_id, "group_id": skill_id // 10, "name": key.replace("_", " ").title(),
        "profile_hints": hints or {},
        "activations": [{"precondition": {"or_groups": []}, "condition": condition}],
        "white_spark": {"catalog_key": key, "is_inherited_hint_variant": True},
    }


def catalog(*skills):
    return {
        "metadata": {"master_sha256": "abc"},
        "skills": list(skills),
        "white_skill_spark_groups": [
            {"catalog_key": s["white_spark"]["catalog_key"], "inherit_skill_id": s["skill_id"],
             "spark_name": s["name"], "direct_support_hint_card_count": 3}
            for s in skills
        ],
    }


def course(surface, distance, rows_by_style):
    return {"surface": surface, "distance_category": distance,
            "styles": {style: rows_by_style.get(style, {}) for style in STYLES}}


def row(expected, *, win=None, rate=1.0):
    win = expected / rate if win is None else win
    return [win, 0.0, rate, 0.5, expected, 1, 0]


def snapshot(courses, categories):
    return {"metadata": {"data_version": "v1", "fetched_at_utc": "2026-11-27T00:00:00+00:00",
                         "model": {"variant": "test"}},
            "skills": {str(k): {"category": v} for k, v in categories.items()},
            "courses": courses}


# ------------------------------------------------------------- conditions

def test_condition_list_means_any_value():
    spring = skill(1, "spring_runner", groups=[[atom("season", 1)], [atom("season", 5)]])
    assert condition_satisfied(spring, {"season": [1, 5]}) is True
    assert condition_satisfied(spring, {"season": 3}) is False
    assert condition_satisfied(spring, {"weather": 1}) is None


def test_condition_ignores_other_variables_and_counts_known_cms():
    muddy = skill(2, "muddy", groups=[[atom("ground_type", 2), atom("ground_condition", 3)]])
    history = [{"ground_condition": 3}, {"ground_condition": 1}, {"ground_condition": 3}, {"season": 1}]
    assert condition_probability(muddy, history) == (2 / 3, 2, 3)
    assert condition_probability(skill(3, "night", groups=[[atom("time", 4)]]), history) is None


# ------------------------------------------------------------- aggregation

def test_cell_targets_average_out_of_scope_and_shrink():
    courses = [course("turf", "mile", {"front_runner": {"10": row(2.0)}}) for _ in range(4)]
    courses += [course("turf", "mile", {}), course("turf", "long", {"front_runner": {"10": row(4.0)}})]
    targets = cell_targets(snapshot(courses, {10: "speed"}), 10, conditional=False)
    # 4 courses with 2.0 and one course without a row: mean 1.6.
    assert targets[("turf", "mile", "front_runner")] == pytest.approx(1.6)
    # One Long course: shrunk toward the turf mean (6 courses, 12 points -> 2.0).
    assert targets[("turf", "long", "front_runner")] == pytest.approx((4.0 + 4 * 2.0) / 5)
    assert targets[("dirt", "mile", "front_runner")] is None
    assert targets[("turf", "mile", "pace_chaser")] is None


def test_conditional_skill_uses_value_when_active_times_probability():
    rows = {"front_runner": {"10": row(0.0, win=3.0, rate=0.5)}}
    courses = [course("turf", "mile", rows) for _ in range(4)]
    targets = cell_targets(snapshot(courses, {10: "stat"}), 10, conditional=True, probability=0.5)
    assert targets[("turf", "mile", "front_runner")] == pytest.approx(0.75)


def test_gated_skill_uses_forced_value():
    course = {"styles": {"front_runner": {"7": [0.0, 0.0, 0.9, 0.3, 0.0, 1, 0]}},
              "gated": {"front_runner": {"7": {"forced": {"win": 4.0, "expected": 3.6, "rate": 0.9, "mean": 0.5}}}}}
    assert course_row(course, "front_runner", "7")[4] == 3.6
    assert course_row(course, "pace_chaser", "7") is None
    del course["gated"]
    assert course_row(course, "front_runner", "7")[4] == 0.0


def test_negative_expected_counts_as_zero():
    courses = [course("turf", "mile", {"front_runner": {"10": row(-1.0)}}) for _ in range(4)]
    targets = cell_targets(snapshot(courses, {10: "speed"}), 10, conditional=False)
    assert targets[("turf", "mile", "front_runner")] == 0.0


def test_percentile_interpolates():
    assert percentile([0, 10], 50) == 5
    assert percentile([1, 2, 3, 4, 5], 100) == 5


# ------------------------------------------------------------- schema v3 fit

def test_flat_skill_gets_base_only():
    entry = fit_entry({cell: 0.50 + (0.05 if cell[2] == "end_closer" else 0.0) for cell in ALL_CELLS}, Params())
    assert entry == {"base": 0.51}


def test_additive_targets_are_recovered_without_rules():
    surface = {"turf": 0.9, "dirt": 0.3}
    distance = {"sprint": 0.2, "mile": 0.6, "medium": 0.9, "long": 1.2}
    style = {"front_runner": 1.2, "pace_chaser": 0.9, "late_surger": 0.3, "end_closer": 0.15}
    targets = {(s, d, y): (surface[s] + distance[d] + style[y]) / 3 for s, d, y in ALL_CELLS}
    entry = fit_entry(targets, Params())
    assert "profiles" not in entry
    assert max(abs(resolve(entry, cell) - value) for cell, value in targets.items()) < 0.02


def test_true_zero_and_residual_cells_get_override_rules():
    targets = {cell: (0.0 if cell[2] == "end_closer" else 0.6) for cell in ALL_CELLS}
    targets[("dirt", "long", "pace_chaser")] = 1.3
    entry = fit_entry(targets, Params())
    assert {"match": {"style": "end_closer"}, "operation": "override", "value": 0.0,
            "reason": "Explorer: no measurable gain"} in entry["profiles"]
    for cell, value in targets.items():
        assert resolve(entry, cell) == pytest.approx(value, abs=0.13)
    assert resolve(entry, ("dirt", "long", "pace_chaser")) == pytest.approx(1.3)


def test_group_rules_merge_products_and_split_others():
    product = {(s, d, "front_runner"): 0.4 for s in SURFACES for d in ("mile", "medium")}
    assert group_rules(product, "r") == [{"match": {"distance": ["mile", "medium"], "style": "front_runner"},
                                          "operation": "override", "value": 0.4, "reason": "r"}]
    ragged = {("turf", "mile", "end_closer"): 0.2, ("dirt", "long", "end_closer"): 0.2}
    rules = group_rules(ragged, "r")
    assert [rule["match"] for rule in rules] == [
        {"surface": "turf", "distance": "mile", "style": "end_closer"},
        {"surface": "dirt", "distance": "long", "style": "end_closer"},
    ]


# ------------------------------------------------------------- end to end

def _inputs():
    speed = skill(10, "speed_skill")
    firm = skill(20, "firm_conditions", groups=[[atom("ground_condition", 1)]])
    recovery = skill(30, "recovery_skill")
    debuff = skill(40, "debuff_skill")
    mile_only = skill(50, "mile_only", hints={"explicit_distances": ["mile"]})
    cat = catalog(speed, firm, recovery, debuff, mile_only)
    rows = {style: {"10": row(2.0), "20": row(0.0, win=2.0), "30": row(1.0), "40": row(0.1), "50": row(1.0)}
            for style in STYLES}
    courses = [course(s, d, rows) for s in SURFACES for d in DISTANCES for _ in range(4)]
    snap = snapshot(courses, {10: "speed", 20: "stat", 30: "recovery", 40: "debuff", 50: "speed"})
    current = {"schema_version": 3, "default_weight": 0.02, "skills": {
        "recovery_skill": {"base": 0.7, "notes": "kept"},
        "speed_skill": {"base": 0.1},
        "past_my_limits": {"base": 0.4},
    }}
    courses_doc = {"courses": {
        "cm1": {"category": "champions_meeting_archive", "conditions": {"ground_condition": 1}},
        "cm2": {"category": "champions_meeting_upcoming", "conditions": {"ground_condition": 2}},
        "loh": {"category": "league_of_heroes_upcoming", "conditions": {"ground_condition": 2}},
    }}
    return snap, cat, current, courses_doc


def test_generate_classifies_sources_and_scales():
    snap, cat, current, courses_doc = _inputs()
    result = generate(snap, cat, current, courses_doc, {"levels": {}, "skills": {}}, Params(percentile=100))
    document = result["document"]
    sources = {key: record["source"] for key, record in result["records"].items()}
    assert sources == {
        "speed_skill": "explorer", "firm_conditions": "explorer_conditional",
        "recovery_skill": "manual_excluded", "debuff_skill": "manual_unmodelled",
        "mile_only": "explorer", "past_my_limits": "manual_unmapped",
    }
    skills = document["skills"]
    # The best explorer skill defines 1.0 at the 100th percentile.
    assert skills["speed_skill"]["base"] == 1.0
    assert skills["mile_only"]["base"] == 0.5
    assert skills["firm_conditions"]["base"] == 0.5  # 2.0 when active x 1/2 CM
    assert skills["recovery_skill"]["base"] == 0.7
    assert skills["recovery_skill"]["notes"].startswith("[manual_excluded]")
    assert skills["debuff_skill"]["base"] == 0.02
    assert skills["past_my_limits"]["base"] == 0.4
    assert document["generator"]["reference_points"]["front_runner"] == 2.0


def test_generate_applies_access_per_style():
    snap, cat, current, courses_doc = _inputs()
    access = {"skills": {"speed_skill": {"multiplier": {"front_runner": 0.3, "pace_chaser": 0.5}}}}
    result = generate(snap, cat, current, courses_doc, access, Params(percentile=100))
    entry = result["document"]["skills"]["speed_skill"]
    assert resolve(entry, ("turf", "mile", "front_runner")) == pytest.approx(0.3)
    assert resolve(entry, ("turf", "mile", "pace_chaser")) == pytest.approx(0.5)
    assert resolve(entry, ("turf", "mile", "late_surger")) == pytest.approx(1.0)  # style left out = 1
    assert "access x0.3/0.5/1/1" in entry["notes"]


def test_access_multiplier_is_validated():
    with pytest.raises(GeneratorError, match="0..1"):
        access_multiplier({"skills": {"k": {"multiplier": {"front_runner": 1.4}}}}, "k", "front_runner")
    with pytest.raises(GeneratorError, match="unknown style"):
        access_multiplier({"skills": {"k": {"multiplier": {"runner": 0.5}}}}, "k", "front_runner")
    assert access_multiplier({"skills": {"k": {"multiplier": 0.6}}}, "k", "end_closer") == 0.6
    assert access_multiplier({"skills": {}}, "k", "end_closer") == 1.0


def test_generate_refuses_a_lost_key():
    snap, cat, current, courses_doc = _inputs()
    current["skills"]["renamed_upstream"] = {"base": 0.5}
    with pytest.raises(GeneratorError, match="renamed_upstream"):
        generate(snap, cat, current, courses_doc, {"skills": {}}, Params())


def test_adjustments_apply_before_the_fit_and_respect_scope():
    from scripts.generate_white_priorities import apply_adjustments
    cap_rule = {"match": {"style": ["late_surger", "end_closer"]}, "operation": "cap", "value": 0.12,
                "scope": "all", "reason": "r"}
    floor_rule = {"match": {"style": "front_runner"}, "operation": "floor", "value": 0.85,
                  "scope": "generic", "reason": "r"}
    rules = [cap_rule, floor_rule]
    assert apply_adjustments(0.9, ("turf", "mile", "end_closer"), rules, "generic", 1.35) == 0.12
    assert apply_adjustments(0.4, ("turf", "mile", "front_runner"), rules, "generic", 1.35) == 0.85
    assert apply_adjustments(0.4, ("turf", "mile", "front_runner"), rules, "course", 1.35) == 0.4
    assert apply_adjustments(0.9, ("turf", "mile", "end_closer"), rules, "course", 1.35) == 0.12


def test_generate_applies_adjustments_and_rejects_manual_targets():
    snap, cat, current, courses_doc = _inputs()
    adjustments = {"speed_skill": [{"operation": "multiplier", "value": 0.5, "reason": "lobby"}]}
    result = generate(snap, cat, current, courses_doc, {"levels": {}, "skills": {}}, Params(percentile=100),
                      adjustments)
    entry = result["document"]["skills"]["speed_skill"]
    assert entry["base"] == 0.5
    assert "adjusted: multiplier 0.5 (lobby)" in entry["notes"]
    with pytest.raises(GeneratorError, match="recovery_skill"):
        generate(snap, cat, current, courses_doc, {"levels": {}, "skills": {}}, Params(),
                 {"recovery_skill": [{"operation": "cap", "value": 0.1, "reason": "r"}]})


# ------------------------------------------------------------- CM layer

def _cm_inputs():
    snap, cat, current, courses_doc = _inputs()
    racecourse = skill(60, "tokyo_racecourse", groups=[[dict(atom("track_id", 10006), category="course_static")]])
    cat["skills"].append(racecourse)
    exact = course("turf", "mile", {style: {"10": row(1.0), "20": row(0.0, win=2.0)} for style in STYLES})
    exact.update(track_id=10006, distance=1600, course_id=10602)
    snap["courses"].append(exact)
    courses_doc["courses"]["cm25"] = {
        "category": "champions_meeting_upcoming", "label": "CM25",
        "profile": {"surface": "turf", "distance": "mile"},
        "race": {"racecourse": "Tokyo", "distance_m": 1600, "surface": "turf"},
        "conditions": {"ground_condition": 1},
        "skills": {"old_rule": {"rules": []}},
    }
    courses_doc["courses"]["cm27"] = {
        "category": "champions_meeting_upcoming", "label": "CM27",
        "profile": {"surface": "turf", "distance": "medium"},
        "race": {"racecourse": "Longchamp", "distance_m": 2400, "surface": "turf"},
    }
    return snap, cat, current, courses_doc


def test_cm_layer_uses_the_exact_course_and_known_conditions():
    from scripts.generate_white_priorities import apply_cm_layer, build_cm_layer
    snap, cat, current, courses_doc = _cm_inputs()
    params = Params(percentile=100)
    result = generate(snap, cat, current, courses_doc, {"levels": {}, "skills": {}}, params)
    adjustments = {"speed_skill": [{"match": {"style": "end_closer"}, "operation": "cap", "value": 0.1,
                                    "scope": "all", "reason": "r"}]}
    presets = build_cm_layer(result, snap, cat, courses_doc, adjustments, params)
    cm25 = presets["cm25"]
    assert cm25["course_ids"] == [10602]
    reference = result["reference"]["front_runner"]
    # speed_skill: 1.0 point on the exact course; the "all" cap still applies to End.
    rules = cm25["skills"]["speed_skill"]["rules"]
    assert {"match": {"style": "end_closer"}, "operation": "override", "value": 0.1} in rules
    assert {"match": {"style": ["front_runner", "pace_chaser", "late_surger"]}, "operation": "override",
            "value": round(1.0 / reference, 2)} in rules
    # firm_conditions: the CM is Firm, so the value when active counts in full.
    assert cm25["skills"]["firm_conditions"]["rules"] == [
        {"operation": "override", "value": round(min(1.35, 2.0 / reference), 2)}]
    assert presets["cm27"]["course_ids"] == []
    document = apply_cm_layer(courses_doc, presets, snap)
    assert "old_rule" not in document["courses"]["cm25"]["skills"]
    assert document["courses"]["cm25"]["skill_rules_source"].endswith("exact course 10602")
    assert "skills" not in document["courses"]["cm27"]
    assert document["metadata"]["generated_skill_rules"]["presets"] == ["cm25"]


def test_course_overrides_dump_is_valid_json_with_one_line_per_skill():
    import json
    from scripts.generate_white_priorities import dump_course_overrides
    document = {"metadata": {}, "courses": {"cm": {"label": "x", "skills": {
        "a": {"rules": [{"operation": "override", "value": 0.5}]}, "b": {"rules": []}}}}}
    text = dump_course_overrides(document)
    assert json.loads(text) == document
    assert '"a": {"rules": [{"operation": "override", "value": 0.5}]},' in text
