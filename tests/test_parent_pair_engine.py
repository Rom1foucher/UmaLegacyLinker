import sqlite3
import unittest

from uma_legacy_linker.parent_optimizer import (
    CooperativeCheckpoint,
    _aptitude_pair_score,
    _blue_score,
    _pink_score,
    _race_scenario_score,
    _white_score,
    evaluate_parent_branch,
    evaluate_parent_pair,
    parent_pair_sort_key,
)
from uma_legacy_linker.scoring_config import read_json_object


class FakeResolver:
    def pair(self, a: int, b: int) -> int:
        return a + b

    def triple(self, a: int, b: int, c: int) -> int:
        return a + b + c


def member(chara_id: int, name: str, g1: list[str], gp1=None, gp2=None):
    return {
        "trained_chara_id": chara_id * 10,
        "card_id": chara_id * 100,
        "chara_id": chara_id,
        "uma_name": name,
        "card_name": name,
        "rank_score": 1000 + chara_id,
        "factors": {"all": [], "by_type": {}},
        "g1_wins": {"count": len(g1), "names": g1, "details": []},
        "when_used_as_parent": {
            "grandparent_1": gp1,
            "grandparent_2": gp2,
        },
    }


def add_red(member_payload, name: str, stars: int):
    factor = {"type": "red_aptitude", "name": name, "stars": stars}
    member_payload["factors"]["all"].append(factor)
    member_payload["factors"]["by_type"].setdefault("red_aptitude", []).append(factor)
    return member_payload


def add_blue(member_payload, name: str, stars: int):
    factor = {"type": "blue_stat", "name": name, "stars": stars}
    member_payload["factors"]["all"].append(factor)
    member_payload["factors"]["by_type"].setdefault("blue_stat", []).append(factor)
    return member_payload




def add_white(member_payload, name: str, stars: int):
    factor = {"type": "white_skill", "name": name, "stars": stars}
    member_payload["factors"]["all"].append(factor)
    member_payload["factors"]["by_type"].setdefault("white_skill", []).append(factor)
    return member_payload


def add_race(member_payload, name: str, stars: int):
    factor = {"type": "white_race", "name": name, "stars": stars}
    member_payload["factors"]["all"].append(factor)
    member_payload["factors"]["by_type"].setdefault("white_race", []).append(factor)
    return member_payload


def add_scenario(member_payload, name: str, stars: int, *stats: str):
    factor = {
        "type": "scenario",
        "name": name,
        "stars": stars,
        "effects": [
            {"target_label": stat.lower(), "value_1": 10, "value_2": 30}
            for stat in stats
        ],
    }
    member_payload["factors"]["all"].append(factor)
    member_payload["factors"]["by_type"].setdefault("scenario", []).append(factor)
    return member_payload

def base_config():
    return {
        "affinity": {
            "g1_common_bonus": 3,
            "parent_branch_thresholds": [[0, 0], [100, 100]],
            "parent_pair_thresholds": [[0, 0], [100, 100]],
        },
        "mode_weights": {
            "parent_final": {
                "affinity": 1.0,
                "pink": 0.0,
                "white_skill": 0.0,
                "race_scenario": 0.0,
                "blue": 0.0,
                "unique": 0.0,
            }
        },
        "position_transmission": {"parent": 1.0, "grandparent": 0.7},
        "pink_dimension_weights": {"surface": 1.0, "distance": 1.0, "style": 1.0},
        "pink_need_multiplier": {"below_a": 1.0, "a_or_s": 1.0},
        "white_saturation": {"parent_branch": 1.0, "parent_pair": 1.0},
        "race_saturation": {"parent_branch": 1.0, "parent_pair": 1.0},
    }


def ace(distance_rank: int = 7, surface_rank: int = 7, style_rank: int = 7):
    labels = {5: "C", 6: "B", 7: "A"}
    return {
        "chara_id": 1,
        "target_aptitudes": {
            "surface": {"rank": surface_rank, "label": labels.get(surface_rank, str(surface_rank))},
            "distance": {"rank": distance_rank, "label": labels.get(distance_rank, str(distance_rank))},
            "style": {"rank": style_rank, "label": labels.get(style_rank, str(style_rank))},
        },
    }


def test_parent_pair_engine_scores_all_six_members_and_five_g1_links():
    local_gp1 = member(4, "Local GP1", ["A"])
    local_gp2 = member(5, "Local GP2", ["B"])
    remote_gp1 = member(6, "Remote GP1", ["C"])
    remote_gp2 = member(7, "Remote GP2", ["D"])
    local = member(2, "Local Parent", ["A", "B", "Z"], local_gp1, local_gp2)
    remote = member(3, "Remote Parent", ["C", "D", "Z"], remote_gp1, remote_gp2)

    resolver = FakeResolver()
    config = base_config()
    local_branch = evaluate_parent_branch(
        resolver,
        ace(),
        local,
        surface="turf",
        distance="medium",
        style="pace_chaser",
        weight_lookup=lambda _key: 0.0,
        race_skills={},
        config=config,
    )
    remote_branch = evaluate_parent_branch(
        resolver,
        ace(),
        remote,
        surface="turf",
        distance="medium",
        style="pace_chaser",
        weight_lookup=lambda _key: 0.0,
        race_skills={},
        config=config,
    )
    pair = evaluate_parent_pair(
        resolver,
        ace(),
        local,
        remote,
        surface="turf",
        distance="medium",
        style="pace_chaser",
        weight_lookup=lambda _key: 0.0,
        race_skills={},
        config=config,
        parent_1_branch=local_branch,
        parent_2_branch=remote_branch,
    )

    # base = local branch (3 + 7 + 8) + remote branch (4 + 10 + 11)
    #        + parent-parent pair (5)
    assert pair["affinity"]["base"] == 48
    # G1 links: local↔GP1, local↔GP2, remote↔GP1, remote↔GP2,
    # and local parent↔remote parent = 5 matches × 3.
    assert pair["affinity"]["g1_bonus"] == 15
    assert pair["affinity"]["total"] == 63
    assert pair["affinity"]["parent_parent_common_g1"] == ["Z"]
    assert pair["race_affinity_plan"]["common_g1_names"] == ["Z"]
    assert pair["race_affinity_plan"]["left_only_g1_names"] == ["A", "B"]
    assert pair["race_affinity_plan"]["right_only_g1_names"] == ["C", "D"]
    assert pair["race_affinity_plan"]["exact_bonus_if_all_won"] == 18
    assert pair["component_details"]["affinity"]["g1_race_plan"] is pair["race_affinity_plan"]
    assert pair["affinity"]["parent_1_branch"]["details"]["parent_gp1_common_g1"] == ["A"]
    assert pair["affinity"]["parent_2_branch"]["details"]["parent_gp2_common_g1"] == ["D"]
    assert pair["component_details"]["blue"]["slot_count"] == 6
    assert pair["component_details"]["pink"]["slot_count"] == 6
    assert pair["component_details"]["unique"]["slot_count"] == 6


def test_parent_pair_checkpoint_is_score_neutral_and_reaches_hot_loops():
    local = member(
        2,
        "Local Parent",
        ["A", "Z"],
        add_white(member(4, "Local GP1", ["A"]), "Uma Stan", 3),
        add_red(member(5, "Local GP2", ["B"]), "Medium", 2),
    )
    remote = member(
        3,
        "Remote Parent",
        ["B", "Z"],
        add_blue(member(6, "Remote GP1", ["C"]), "Power", 3),
        add_race(member(7, "Remote GP2", ["D"]), "Arima Kinen", 2),
    )
    kwargs = {
        "surface": "turf",
        "distance": "medium",
        "style": "pace_chaser",
        "weight_lookup": lambda key: 1.0 if key == "uma_stan" else 0.0,
        "race_skills": {"Arima Kinen": ["uma_stan"]},
        "config": base_config(),
        "include_g1_schedule": False,
    }

    expected = evaluate_parent_pair(FakeResolver(), ace(), local, remote, **kwargs)
    calls: list[None] = []
    checkpoint = CooperativeCheckpoint(
        lambda: calls.append(None), interval_seconds=0.0
    )
    actual = evaluate_parent_pair(
        FakeResolver(), ace(), local, remote, checkpoint=checkpoint, **kwargs
    )

    assert actual == expected
    assert len(calls) >= 20


def test_lightweight_parent_pair_keeps_ranking_and_plan_aliases() -> None:
    local = member(2, "Local", ["A", "Shared"])
    remote = member(3, "Remote", ["B", "Shared"])
    resolver = FakeResolver()
    kwargs = {
        "surface": "turf",
        "distance": "medium",
        "style": "pace_chaser",
        "weight_lookup": lambda _key: 0.0,
        "race_skills": {},
        "config": base_config(),
    }

    lightweight = evaluate_parent_pair(
        resolver, ace(), local, remote, include_g1_schedule=False, **kwargs
    )
    complete = evaluate_parent_pair(resolver, ace(), local, remote, **kwargs)

    assert lightweight["score"] == complete["score"]
    assert parent_pair_sort_key(lightweight) == parent_pair_sort_key(complete)
    assert lightweight["affinity"]["total"] == complete["affinity"]["total"]
    assert (
        lightweight["affinity"]["parent_parent_common_g1"]
        == complete["affinity"]["parent_parent_common_g1"]
    )
    assert lightweight["race_affinity_plan"]["schedule_computed"] is False
    assert complete["race_affinity_plan"]["schedule_computed"] is True
    assert (
        lightweight["affinity"]["race_affinity_plan"]
        is lightweight["race_affinity_plan"]
    )
    assert (
        lightweight["component_details"]["affinity"]["g1_race_plan"]
        is lightweight["race_affinity_plan"]
    )


def test_parent_pair_reuses_precomputed_branch_results():
    gp1 = member(4, "GP1", [])
    gp2 = member(5, "GP2", [])
    gp3 = member(6, "GP3", [])
    gp4 = member(7, "GP4", [])
    local = member(2, "Local", [], gp1, gp2)
    remote = member(3, "Remote", [], gp3, gp4)
    resolver = FakeResolver()
    config = base_config()

    left = evaluate_parent_branch(
        resolver, ace(), local,
        surface="turf", distance="medium", style="pace_chaser",
        weight_lookup=lambda _key: 0.0, race_skills={}, config=config,
    )
    right = evaluate_parent_branch(
        resolver, ace(), remote,
        surface="turf", distance="medium", style="pace_chaser",
        weight_lookup=lambda _key: 0.0, race_skills={}, config=config,
    )
    pair = evaluate_parent_pair(
        resolver, ace(), local, remote,
        surface="turf", distance="medium", style="pace_chaser",
        weight_lookup=lambda _key: 0.0, race_skills={}, config=config,
        parent_1_branch=left, parent_2_branch=right,
    )

    assert pair["affinity"]["parent_1_branch"] is left["affinity"]
    assert pair["affinity"]["parent_2_branch"] is right["affinity"]


def test_distance_s_viability_is_separate_from_other_pinks():
    local_gp1 = add_red(member(4, "Local GP1", []), "Medium", 3)
    local_gp2 = add_red(member(5, "Local GP2", []), "Turf", 3)
    remote_gp1 = add_red(member(6, "Remote GP1", []), "Turf", 3)
    remote_gp2 = add_red(member(7, "Remote GP2", []), "Pace Chaser", 3)
    local = add_red(member(2, "Local", [], local_gp1, local_gp2), "Medium", 3)
    remote = add_red(member(3, "Remote", [], remote_gp1, remote_gp2), "Turf", 3)

    config = base_config()
    config["mode_weights"] = {
        "parent_branch": {"distance_s": 1.0},
        "parent_pair": {"distance_s": 1.0},
    }
    pair = evaluate_parent_pair(
        FakeResolver(), ace(), local, remote,
        surface="turf", distance="medium", style="pace_chaser",
        weight_lookup=lambda _key: 0.0, race_skills={}, config=config,
    )

    assert pair["distance_viability"]["key"] == "ready_for_s"
    assert pair["distance_s_summary"]["total_stars"] == 6
    assert pair["distance_s_summary"]["carrier_count"] == 2
    assert pair["components"]["distance_s"] > 0
    assert pair["components"]["pink_other"] > 0


def test_surface_and_style_pinks_cannot_make_pair_distance_viable():
    local_gp1 = add_red(member(4, "Local GP1", []), "Turf", 3)
    local_gp2 = add_red(member(5, "Local GP2", []), "Pace Chaser", 3)
    remote_gp1 = add_red(member(6, "Remote GP1", []), "Turf", 3)
    remote_gp2 = add_red(member(7, "Remote GP2", []), "Pace Chaser", 3)
    local = add_red(member(2, "Local", [], local_gp1, local_gp2), "Turf", 3)
    remote = add_red(member(3, "Remote", [], remote_gp1, remote_gp2), "Pace Chaser", 3)

    config = base_config()
    config["mode_weights"] = {
        "parent_branch": {"pink_other": 1.0},
        "parent_pair": {"pink_other": 1.0},
    }
    pair = evaluate_parent_pair(
        FakeResolver(), ace(), local, remote,
        surface="turf", distance="medium", style="pace_chaser",
        weight_lookup=lambda _key: 0.0, race_skills={}, config=config,
    )

    assert pair["components"]["pink_other"] > 0
    assert pair["components"]["distance_s"] == 0
    assert pair["distance_viability"]["key"] == "no_s_support"


def test_pair_sort_prioritizes_distance_viability_over_additive_score():
    non_viable = {
        "score": 99.0,
        "distance_viability": {"sort_priority": 0},
        "distance_s_summary": {"weighted_support": 0.0},
        "affinity": {"total": 250},
    }
    viable = {
        "score": 10.0,
        "distance_viability": {"sort_priority": 2},
        "distance_s_summary": {"weighted_support": 1.5},
        "affinity": {"total": 80},
    }

    ranked = sorted([non_viable, viable], key=parent_pair_sort_key, reverse=True)
    assert ranked[0] is viable


def test_pair_sort_uses_weighted_quality_before_small_probability_s_difference():
    higher_probability = {
        "score": 70.0,
        "distance_viability": {"sort_priority": 4},
        "distance_s_summary": {"probability_reach_s": 0.60},
        "components": {"white_skill": 50.0, "blue": 50.0},
    }
    better_lineage = {
        "score": 74.0,
        "distance_viability": {"sort_priority": 4},
        "distance_s_summary": {"probability_reach_s": 0.50},
        "components": {"white_skill": 70.0, "blue": 70.0},
    }

    ranked = sorted([higher_probability, better_lineage], key=parent_pair_sort_key, reverse=True)
    assert ranked[0] is better_lineage


def test_distance_s_probability_curve_has_diminishing_returns_near_sixty_percent():
    config = {
        "aptitude_inheritance": {
            "distance": {
                "start_a_base_score": 70,
                "start_a_s_probability_weight": 30,
                "s_probability_curve": [
                    [0.0, 0.0],
                    [0.4, 70.0],
                    [0.5, 90.0],
                    [0.6, 100.0],
                ],
            }
        }
    }
    score_40 = _aptitude_pair_score("distance", 7, 1.0, 0.40, config)
    score_50 = _aptitude_pair_score("distance", 7, 1.0, 0.50, config)
    score_60 = _aptitude_pair_score("distance", 7, 1.0, 0.60, config)

    assert score_40 == 91.0
    assert score_50 == 97.0
    assert score_60 == 100.0
    assert score_50 - score_40 > score_60 - score_50


def test_blue_relevance_and_influence_change_with_distance():
    stamina_members = [
        (add_blue(member(index, f"S{index}", []), "Stamina", 3), "parent", f"s{index}")
        for index in range(2, 8)
    ]
    power_members = [
        (add_blue(member(index, f"P{index}", []), "Power", 3), "parent", f"p{index}")
        for index in range(8, 14)
    ]
    config = {
        "blue_star_quality": {"1": 0.12, "2": 0.78, "3": 1.0},
        "blue_neutral_score": 50.0,
        "blue_score_influence_by_distance": {
            "sprint": 0.45,
            "mile": 0.65,
            "medium": 0.90,
            "long": 1.0,
        },
        "blue_stat_weights_by_distance": {
            "sprint": {"Speed": 0.65, "Stamina": 0.05, "Power": 1.0, "Guts": 0.35, "Wit": 0.45},
            "mile": {"Speed": 0.65, "Stamina": 0.25, "Power": 1.0, "Guts": 0.40, "Wit": 0.50},
            "medium": {"Speed": 0.65, "Stamina": 1.0, "Power": 0.80, "Guts": 0.45, "Wit": 0.50},
            "long": {"Speed": 0.65, "Stamina": 1.0, "Power": 0.75, "Guts": 0.45, "Wit": 0.50},
        },
    }

    sprint_stamina, _ = _blue_score(stamina_members, "sprint", config)
    sprint_power, sprint_detail = _blue_score(power_members, "sprint", config)
    long_stamina, _ = _blue_score(stamina_members, "long", config)
    long_power, _ = _blue_score(power_members, "long", config)

    assert sprint_power > sprint_stamina
    assert long_stamina > long_power
    assert sprint_detail["distance_influence"] == 0.45
    assert sprint_detail["uncompressed_score"] == 100.0
    assert sprint_power < 100.0  # Sprint compresses blue-score differences.


def test_scenario_spark_adds_expected_same_star_blue_equivalents_with_affinity():
    scenario = add_scenario(
        member(20, "Scenario", []),
        "Climax Scenario",
        3,
        "Stamina",
        "Guts",
    )
    config = {
        "blue_star_quality": {"1": 0.12, "2": 0.78, "3": 1.0},
        "blue_neutral_score": 0.0,
        "blue_score_influence_by_distance": {"medium": 1.0},
        "blue_stat_weights_by_distance": {
            "medium": {"Speed": 0.65, "Stamina": 1.0, "Power": 0.8, "Guts": 0.45, "Wit": 0.5},
        },
        "scenario_inheritance": {
            "base_proc_rates": {"1": 0.03, "2": 0.06, "3": 0.09},
            "inspiration_event_count": 2,
            "per_event_probability_cap": 1.0,
            "blue_equivalent_per_proc": 1.0,
        },
        # Position weights remain available to heuristic components, but the
        # Crazyfellow proc formula contains no extra parent/GP multiplier.
        "position_transmission": {"parent": 1.0, "grandparent": 0.5},
    }

    base_score, base_detail = _blue_score(
        [(scenario, "parent", "carrier")],
        "medium",
        config,
        inheritance_affinities={"carrier": 0.0},
    )
    affinity_score, affinity_detail = _blue_score(
        [(scenario, "parent", "carrier")],
        "medium",
        config,
        inheritance_affinities={"carrier": 100.0},
    )

    assert abs(base_score - 26.1) < 1e-9  # (1.00 + 0.45) × (2 × 9%) × 100
    assert abs(affinity_score - 52.2) < 1e-9
    factor = affinity_detail["scenario_inheritance"]["factors"][0]
    assert factor["stat_targets"] == ["Stamina", "Guts"]
    assert factor["stat_target_source"] == "master_mdb_effects"
    assert factor["proc_probability_per_event"] == 0.18
    assert factor["expected_proc_count"] == 0.36
    assert base_detail["scenario_blue_equivalent_raw"] == 0.261


def test_scenario_sparks_keep_normal_plus_factor_ids_distinct():
    normal = add_scenario(
        member(120, "Normal", []), "Racing Spirit PWR", 3, "Power"
    )
    plus = add_scenario(
        member(121, "Plus", []), "Racing Spirit PWR+", 3, "Guts"
    )
    normal_factor = normal["factors"]["by_type"]["scenario"][0]
    plus_factor = plus["factors"]["by_type"]["scenario"][0]
    normal_factor.update({"factor_id": 3100103, "factor_group_id": 31001})
    plus_factor.update({"factor_id": 3100203, "factor_group_id": 31002})
    config = {
        "blue_star_quality": {"1": 0.12, "2": 0.78, "3": 1.0},
        "blue_neutral_score": 0.0,
        "blue_score_influence_by_distance": {"medium": 1.0},
        "blue_stat_weights_by_distance": {
            "medium": {"Power": 1.0, "Guts": 1.0},
        },
        "scenario_inheritance": {
            "base_proc_rates": {"1": 0.03, "2": 0.06, "3": 0.09},
            "inspiration_event_count": 2,
            "per_event_probability_cap": 1.0,
            "blue_equivalent_per_proc": 1.0,
        },
        "position_transmission": {"parent": 1.0, "grandparent": 0.5},
    }

    score, detail = _blue_score(
        [
            (normal, "parent", "normal"),
            (plus, "grandparent", "plus"),
        ],
        "medium",
        config,
        inheritance_affinities={"normal": 0.0, "plus": 0.0},
    )

    factors = detail["scenario_inheritance"]["factors"]
    assert [row["factor_identity"] for row in factors] == ["group:31001", "group:31002"]
    assert [row["proc_probability_per_event"] for row in factors] == [0.09, 0.09]
    assert detail["scenario_inheritance"]["factor_count"] == 2
    assert abs(score - 18.0) < 1e-9


def test_scenario_sparks_are_blue_bonuses_and_can_raise_score_above_100():
    carrier = add_scenario(
        add_blue(member(21, "Perfect plus scenario", []), "Stamina", 3),
        "Climax Scenario",
        3,
        "Stamina",
        "Guts",
    )
    config = {
        "blue_star_quality": {"1": 0.12, "2": 0.78, "3": 1.0},
        "blue_neutral_score": 0.0,
        "blue_score_influence_by_distance": {"medium": 1.0},
        "blue_stat_weights_by_distance": {
            "medium": {"Stamina": 1.0, "Guts": 0.45},
        },
        "scenario_inheritance": {
            "base_proc_rates": {"1": 0.03, "2": 0.06, "3": 0.09},
            "inspiration_event_count": 2,
            "per_event_probability_cap": 1.0,
            "blue_equivalent_per_proc": 1.0,
        },
    }

    score, detail = _blue_score(
        [(carrier, "parent", "carrier")], "medium", config
    )

    assert abs(score - 126.1) < 1e-9
    assert detail["can_exceed_100"] is True
    assert detail["blue_raw"] == 1.0
    assert detail["scenario_blue_equivalent_raw"] == 0.261


def test_known_scenario_name_fallback_keeps_old_linked_exports_compatible():
    old_export = add_scenario(member(22, "Old", []), "Unity Cup", 3)
    config = {
        "blue_star_quality": {"1": 0.12, "2": 0.78, "3": 1.0},
        "blue_neutral_score": 0.0,
        "blue_score_influence_by_distance": {"mile": 1.0},
        "blue_stat_weights_by_distance": {"mile": {"Power": 1.0, "Wit": 0.5}},
        "scenario_inheritance": {
            "base_proc_rates": {"1": 0.03, "2": 0.06, "3": 0.09},
            "inspiration_event_count": 2,
            "per_event_probability_cap": 1.0,
            "blue_equivalent_per_proc": 1.0,
        },
    }

    score, detail = _blue_score([(old_export, "grandparent", "old")], "mile", config)

    assert abs(score - 27.0) < 1e-9
    factor = detail["scenario_inheritance"]["factors"][0]
    assert factor["stat_targets"] == ["Power", "Wit"]
    assert factor["stat_target_source"] == "known_name_fallback"


def test_distance_b_compensation_uses_intrinsic_blue_quality_not_compressed_rank_score():
    gp1 = add_blue(member(4, "GP1", []), "Power", 3)
    gp2 = add_blue(member(5, "GP2", []), "Power", 3)
    gp3 = add_blue(member(6, "GP3", []), "Power", 3)
    gp4 = add_blue(member(7, "GP4", []), "Power", 3)
    local = add_blue(add_red(member(2, "Local", [], gp1, gp2), "Sprint", 3), "Power", 3)
    remote = add_blue(member(3, "Remote", [], gp3, gp4), "Power", 3)
    config = base_config()
    config.update({
        "blue_star_quality": {"1": 0.12, "2": 0.78, "3": 1.0},
        "blue_neutral_score": 50.0,
        "blue_score_influence_by_distance": {"sprint": 0.45},
        "blue_stat_weights_by_distance": {
            "sprint": {"Speed": 0.65, "Stamina": 0.05, "Power": 1.0, "Guts": 0.35, "Wit": 0.45}
        },
        "aptitude_inheritance": {
            "distance": {
                "b_compensation": {
                    "minimum_probability_a": 0.0,
                    "minimum_probability_s": 0.0,
                    "minimum_white_score": 0.0,
                    "minimum_blue_score": 75.0,
                }
            }
        },
    })

    pair = evaluate_parent_pair(
        FakeResolver(), ace(distance_rank=5), local, remote,
        surface="turf", distance="sprint", style="pace_chaser",
        weight_lookup=lambda _key: 0.0, race_skills={}, config=config,
    )

    assert pair["components"]["blue"] < 75.0
    assert pair["distance_viability"]["blue_score"] == 100.0
    assert pair["distance_viability"]["key"] == "distance_b_compensated"




def test_pair_exposes_modern_individual_inheritance_affinities():
    local_gp1 = member(4, "Local GP1", ["A"])
    local_gp2 = member(5, "Local GP2", ["B"])
    remote_gp1 = member(6, "Remote GP1", ["C"])
    remote_gp2 = member(7, "Remote GP2", ["D"])
    local = member(2, "Local", ["A", "B", "Z"], local_gp1, local_gp2)
    remote = member(3, "Remote", ["C", "D", "Z"], remote_gp1, remote_gp2)

    pair = evaluate_parent_pair(
        FakeResolver(), ace(), local, remote,
        surface="turf", distance="medium", style="pace_chaser",
        weight_lookup=lambda _key: 0.0, race_skills={}, config=base_config(),
    )
    values = pair["affinity"]["inheritance_affinities"]["values"]
    assert values == {
        "parent_1": 32.0,
        "parent_1_grandparent_1": 10.0,
        "parent_1_grandparent_2": 11.0,
        "parent_2": 39.0,
        "parent_2_grandparent_1": 13.0,
        "parent_2_grandparent_2": 14.0,
    }


def test_distance_c_with_four_stars_starts_at_a_and_needs_one_proc_for_s():
    gp1 = add_red(member(4, "GP1", []), "Medium", 1)
    local = add_red(member(2, "Local", [], gp1, member(5, "GP2", [])), "Medium", 3)
    remote = member(3, "Remote", [], member(6, "GP3", []), member(7, "GP4", []))
    pair = evaluate_parent_pair(
        FakeResolver(), ace(distance_rank=5), local, remote,
        surface="turf", distance="medium", style="pace_chaser",
        weight_lookup=lambda _key: 0.0, race_skills={}, config=base_config(),
    )
    detail = pair["distance_s_summary"]
    assert detail["total_stars"] == 4
    assert detail["initial_rank_label"] == "A"
    assert detail["procs_required_for_a"] == 0
    assert detail["procs_required_for_s"] == 1
    assert pair["distance_viability"]["key"] == "ready_for_s"


def test_distance_c_with_three_stars_starts_at_b_and_needs_two_procs_for_s():
    local = add_red(
        member(2, "Local", [], member(4, "GP1", []), member(5, "GP2", [])),
        "Medium", 3,
    )
    remote = member(3, "Remote", [], member(6, "GP3", []), member(7, "GP4", []))
    pair = evaluate_parent_pair(
        FakeResolver(), ace(distance_rank=5), local, remote,
        surface="turf", distance="medium", style="pace_chaser",
        weight_lookup=lambda _key: 0.0, race_skills={}, config=base_config(),
    )
    detail = pair["distance_s_summary"]
    assert detail["initial_rank_label"] == "B"
    assert detail["procs_required_for_a"] == 1
    assert detail["procs_required_for_s"] == 2
    assert detail["probability_reach_s"] < detail["probability_reach_a"]
    assert pair["distance_viability"]["key"] == "distance_b_uncompensated"


def test_distance_b_can_only_be_promoted_by_all_compensation_checks():
    local = add_red(
        member(2, "Local", [], member(4, "GP1", []), member(5, "GP2", [])),
        "Medium", 3,
    )
    remote = member(3, "Remote", [], member(6, "GP3", []), member(7, "GP4", []))
    config = base_config()
    config["aptitude_inheritance"] = {
        "distance": {
            "b_compensation": {
                "minimum_probability_a": 0.0,
                "minimum_probability_s": 0.0,
                "minimum_white_score": 0.0,
                "minimum_blue_score": 0.0,
            }
        }
    }
    pair = evaluate_parent_pair(
        FakeResolver(), ace(distance_rank=5), local, remote,
        surface="turf", distance="medium", style="pace_chaser",
        weight_lookup=lambda _key: 0.0, race_skills={}, config=config,
    )
    assert pair["distance_viability"]["key"] == "distance_b_compensated"


def test_surface_and_style_b_are_scored_more_softly_than_distance_b():
    local = member(2, "Local", [], member(4, "GP1", []), member(5, "GP2", []))
    remote = member(3, "Remote", [], member(6, "GP3", []), member(7, "GP4", []))
    pair = evaluate_parent_pair(
        FakeResolver(), ace(distance_rank=6, surface_rank=6, style_rank=6), local, remote,
        surface="turf", distance="medium", style="pace_chaser",
        weight_lookup=lambda _key: 0.0, race_skills={}, config=base_config(),
    )
    aptitudes = pair["aptitude_summaries"]
    assert aptitudes["surface"]["score"] > aptitudes["distance"]["score"]
    assert aptitudes["style"]["score"] > aptitudes["surface"]["score"]


def _surface_policy_pair(surface_stars: list[int], *, config=None, surface_rank=3):
    members = [
        member(2, "Local", [], member(4, "GP1", []), member(5, "GP2", [])),
        member(3, "Remote", [], member(6, "GP3", []), member(7, "GP4", [])),
    ]
    visible = [
        members[0],
        members[0]["when_used_as_parent"]["grandparent_1"],
        members[0]["when_used_as_parent"]["grandparent_2"],
        members[1],
        members[1]["when_used_as_parent"]["grandparent_1"],
        members[1]["when_used_as_parent"]["grandparent_2"],
    ]
    for target, stars in zip(visible, surface_stars):
        add_red(target, "Turf", stars)
    add_red(members[0], "Medium", 3)
    add_red(members[1], "Medium", 3)
    effective_config = config or read_json_object(
        "resources/default_parent_scoring.json"
    )
    return evaluate_parent_pair(
        FakeResolver(), ace(distance_rank=7, surface_rank=surface_rank), members[0], members[1],
        surface="turf", distance="medium", style="pace_chaser",
        weight_lookup=lambda _key: 0.0, race_skills={}, config=effective_config,
    )


def test_low_natural_surface_uses_soft_b_minimum_and_a_preferred_policy():
    below_minimum = _surface_policy_pair([])
    starts_b = _surface_policy_pair([3, 3, 1])
    starts_a = _surface_policy_pair([3, 3, 3, 1])

    assert below_minimum["surface_aptitude_summary"]["initial_rank_label"] == "E"
    assert below_minimum["surface_viability"]["key"] == "surface_below_minimum"
    assert starts_b["surface_aptitude_summary"]["initial_rank_label"] == "B"
    assert starts_b["surface_viability"]["key"] == "surface_minimum_met"
    assert starts_a["surface_aptitude_summary"]["initial_rank_label"] == "A"
    assert starts_a["surface_viability"]["key"] == "surface_preferred_met"
    assert (
        below_minimum["components"]["surface_aptitude"]
        < starts_b["components"]["surface_aptitude"]
        < starts_a["components"]["surface_aptitude"]
    )


def test_surface_below_minimum_scores_progress_toward_b_for_turf_f():
    zero = _surface_policy_pair([], surface_rank=2)
    four = _surface_policy_pair([2, 2], surface_rank=2)
    seven = _surface_policy_pair([3, 2, 2], surface_rank=2)
    ten = _surface_policy_pair([3, 3, 2, 2], surface_rank=2)

    assert zero["surface_aptitude_summary"]["stars_required_to_start_at_minimum"] == 10
    assert zero["surface_aptitude_summary"]["initial_minimum_readiness"] == 0.0
    assert four["surface_aptitude_summary"]["initial_minimum_readiness"] == 0.4
    assert seven["surface_aptitude_summary"]["initial_minimum_readiness"] == 0.7
    assert ten["surface_aptitude_summary"]["initial_rank_label"] == "B"
    assert ten["surface_viability"]["key"] == "surface_minimum_met"
    assert (
        zero["components"]["surface_aptitude"]
        < four["components"]["surface_aptitude"]
        < seven["components"]["surface_aptitude"]
        < ten["components"]["surface_aptitude"]
    )


def test_f_cannot_start_at_a_even_with_the_maximum_initial_gain():
    pair = _surface_policy_pair([3, 3, 2, 2], surface_rank=2)
    detail = pair["surface_aptitude_summary"]

    assert detail["initial_rank_label"] == "B"
    assert detail["maximum_initial_rank_label"] == "B"
    assert detail["can_start_at_a"] is False
    assert detail["stars_required_to_start_at_a"] is None


def test_e_can_start_at_a_with_ten_stars():
    pair = _surface_policy_pair([3, 3, 2, 2], surface_rank=3)
    detail = pair["surface_aptitude_summary"]

    assert detail["initial_rank_label"] == "A"
    assert detail["maximum_initial_rank_label"] == "A"
    assert detail["can_start_at_a"] is True
    assert detail["stars_required_to_start_at_a"] == 10


def test_surface_policy_thresholds_are_configurable():
    config = read_json_object("resources/default_parent_scoring.json")
    config["aptitude_inheritance"]["surface"]["minimum_initial_rank"] = 3
    config["aptitude_inheritance"]["surface"]["preferred_initial_rank"] = 6

    pair = _surface_policy_pair([], config=config)

    assert pair["surface_viability"]["key"] == "surface_minimum_met"
    assert pair["surface_viability"]["minimum_initial_rank_label"] == "E"
    assert pair["surface_viability"]["preferred_initial_rank_label"] == "B"


def test_surface_minimum_is_secondary_to_distance_while_a_remains_compensable():
    distance_ready_surface_b = {
        "score": 80.0,
        "distance_viability": {"sort_priority": 4},
        "surface_viability": {"key": "surface_minimum_met", "tier": 1},
        "surface_aptitude_summary": {"probability_reach_preferred": 0.40},
    }
    distance_ready_surface_a = {
        "score": 75.0,
        "distance_viability": {"sort_priority": 4},
        "surface_viability": {"key": "surface_preferred_met", "tier": 2},
        "surface_aptitude_summary": {"probability_reach_preferred": 1.0},
    }
    distance_b_surface_a = {
        "score": 99.0,
        "distance_viability": {"sort_priority": 3},
        "surface_viability": {"key": "surface_preferred_met", "tier": 2},
        "surface_aptitude_summary": {"probability_reach_preferred": 1.0},
    }
    distance_ready_below_surface_minimum = {
        "score": 99.0,
        "distance_viability": {"sort_priority": 4},
        "surface_viability": {
            "key": "surface_below_minimum",
            "tier": 0,
            "sort_priority": 0,
        },
        "surface_aptitude_summary": {"probability_reach_preferred": 0.25},
    }
    distance_ready_surface_b["surface_viability"]["sort_priority"] = 1
    distance_ready_surface_a["surface_viability"]["sort_priority"] = 1
    distance_b_surface_a["surface_viability"]["sort_priority"] = 1

    ranked = sorted(
        [
            distance_b_surface_a,
            distance_ready_below_surface_minimum,
            distance_ready_surface_a,
            distance_ready_surface_b,
        ],
        key=parent_pair_sort_key,
        reverse=True,
    )
    assert ranked == [
        distance_ready_surface_b,
        distance_ready_surface_a,
        distance_ready_below_surface_minimum,
        distance_b_surface_a,
    ]


def test_online_parent_search_exports_canonical_pair_results(tmp_path, monkeypatch):
    import json
    from uma_legacy_linker import uma_moe

    local_gp1 = member(4, "Local GP1", ["A"])
    local_gp2 = member(5, "Local GP2", ["B"])
    remote_gp1 = member(6, "Remote GP1", ["C"])
    remote_gp2 = member(7, "Remote GP2", ["D"])
    local = member(2, "Local Parent", ["A", "B", "Z"], local_gp1, local_gp2)
    remote = member(3, "Remote Parent", ["C", "D", "Z"], remote_gp1, remote_gp2)
    remote["online"] = {
        "inheritance_id": 987,
        "friend_code": "123456789",
        "trainer_name": "Tester",
        "updated_at": "2026-07-14T00:00:00Z",
        "follow_status": "available",
    }
    incomplete_remote = member(8, "Incomplete Remote", [], None, None)
    incomplete_remote["online"] = {
        "inheritance_id": 988,
        "friend_code": "987654321",
        "trainer_name": "Incomplete",
    }

    linked_path = tmp_path / "linked.json"
    weights_path = tmp_path / "weights.json"
    race_path = tmp_path / "race.json"
    skill_path = tmp_path / "skills.json"
    config_path = tmp_path / "config.json"
    master_path = tmp_path / "master.mdb"
    master_path.write_bytes(b"fake")
    linked_path.write_text(json.dumps({"veterans": [local]}), encoding="utf-8")
    weights_path.write_text(json.dumps({"skills": {}}), encoding="utf-8")
    race_path.write_text(json.dumps({"race_factors": []}), encoding="utf-8")
    skill_path.write_text(json.dumps({"skills": []}), encoding="utf-8")
    config_path.write_text(json.dumps(base_config()), encoding="utf-8")

    class FakeNormalizer:
        def __init__(self, _master):
            pass

        def close(self):
            pass

        def normalize_records(self, _payload):
            return [remote, incomplete_remote], {"normalized_count": 2}

    class SearchResolver(FakeResolver):
        def __init__(self, _master):
            # Empty MDB: the Ace kit lookup finds no card and lowers nothing.
            self.connection = sqlite3.connect(":memory:")

        def ace_details(self, _card_id, _surface, _distance, _style):
            return {"card_id": 100, "card_name": "Ace", **ace()}

        def close(self):
            self.connection.close()

    monkeypatch.setattr(uma_moe, "OnlineRecordNormalizer", FakeNormalizer)
    monkeypatch.setattr(uma_moe, "AffinityResolver", SearchResolver)
    schedule_modes = []
    real_evaluate_parent_pair = uma_moe.evaluate_parent_pair

    def tracked_evaluate_parent_pair(*args, **kwargs):
        schedule_modes.append(kwargs.get("include_g1_schedule", True))
        return real_evaluate_parent_pair(*args, **kwargs)

    monkeypatch.setattr(
        uma_moe, "evaluate_parent_pair", tracked_evaluate_parent_pair
    )
    checkpoints = []

    result = uma_moe.rank_online_parent_pairs(
        master_path,
        linked_path,
        weights_path,
        race_path,
        skill_path,
        tmp_path,
        ace_card_id=100,
        fixed_parent_trained_id=20,
        surface="turf",
        distance="medium",
        style="pace_chaser",
        raw_payload={"items": []},
        scoring_config_path=config_path,
        top_n=10,
        checkpoint=lambda: checkpoints.append(True),
    )

    assert result.result_count == 1
    assert result.pair_mode == "fixed_local_parent"
    assert result.top_results[0]["affinity"]["total"] == 63
    assert result.top_results[0]["fixed_parent"]["card_name"] == "Local Parent"
    assert result.top_results[0]["candidate"]["online"]["friend_code"] == "123456789"
    payload = json.loads(result.rankings_json_path.read_text(encoding="utf-8"))
    assert payload["metadata"]["scoring_engine"] == "parent_optimizer.evaluate_parent_pair"
    assert payload["metadata"]["complete_branch_validation"]["remote_incomplete_excluded"] == 1
    assert payload["metadata"]["g1_schedule_hydration"] == {
        "strategy": "top_n_after_ranking",
        "hydrated_pair_count": 1,
        "full_ranking_csv_unhydrated_schedule_metrics": "blank",
    }
    assert payload["results"][0]["component_details"]["blue"]["slot_count"] == 6
    assert payload["results"][0]["surface_viability"]["key"] == "surface_preferred_met"
    assert "surface_aptitude" in payload["results"][0]["components"]
    assert result.rankings_csv_path.is_file()
    assert result.diagnostics_path.is_file()
    assert schedule_modes == [False, True]
    assert checkpoints
    assert result.top_results[0]["race_affinity_plan"]["schedule_computed"] is True


def test_white_skill_score_uses_individual_affinity_and_combines_duplicate_carriers():
    parent = add_white(member(2, "Parent", []), "Uma Stan", 3)
    grandparent = add_white(member(3, "Grandparent", []), "Uma Stan", 3)
    score, detail = _white_score(
        [
            (parent, "parent", "parent"),
            (grandparent, "grandparent", "grandparent"),
        ],
        lambda key: 1.0 if key == "uma_stan" else 0.0,
        {
            "white_inheritance": {
                "base_proc_rates": {"1": 0.03, "2": 0.06, "3": 0.09},
                "inspiration_event_count": 2,
                "per_event_probability_cap": 1.0,
            },
            "white_saturation": {"parent_pair": 1.0},
            "position_transmission": {"parent": 1.0, "grandparent": 0.5},
        },
        "parent_pair",
        inheritance_affinities={"parent": 100.0, "grandparent": 0.0},
    )

    skill = detail["top_skills"][0]
    factors = {row["role"]: row for row in detail["top_factors"]}
    expected = 1.0 - (1.0 - 0.18) ** 2 * (1.0 - 0.09) ** 2

    assert abs(skill["probability_at_least_once"] - expected) < 1e-8
    assert factors["parent"]["proc_probability_per_event"] == 0.18
    assert factors["grandparent"]["proc_probability_per_event"] == 0.09
    assert factors["parent"]["standalone_contribution"] > factors["grandparent"]["standalone_contribution"]
    assert abs(skill["probability_contribution"] - expected) < 1e-8
    assert skill["probability_utility"] > skill["probability_at_least_once"]
    assert score > 0.0


def test_pink_probability_uses_affinity_without_extra_position_multiplier():
    parent = add_red(member(130, "Parent", []), "Medium", 3)
    grandparent = add_red(member(131, "Grandparent", []), "Medium", 3)
    config = {
        "position_transmission": {"parent": 1.0, "grandparent": 0.5},
        "aptitude_inheritance": {
            "pink_base_proc_rates": {"1": 0.01, "2": 0.03, "3": 0.05},
            "inspiration_event_count": 2,
            "dimension_weights_by_mode": {
                "parent_pair": {"distance": 1.0, "surface": 0.0, "style": 0.0}
            },
        },
    }
    _score, detail = _pink_score(
        [
            (parent, "parent", "parent"),
            (grandparent, "grandparent", "grandparent"),
        ],
        ace(),
        "turf",
        "medium",
        "pace_chaser",
        config,
        mode="parent_pair",
        inheritance_affinities={"parent": 0.0, "grandparent": 0.0},
    )

    distance = detail["distance_s"]
    factors = {row["role"]: row for row in distance["factors"]}
    expected = 1.0 - (1.0 - 0.05) ** 4
    assert abs(distance["probability_reach_s"] - expected) < 1e-8
    assert factors["parent"]["proc_probability_per_event"] == 0.05
    assert factors["grandparent"]["proc_probability_per_event"] == 0.05


def test_white_diversity_curve_prefers_several_meaningful_rare_skills_over_one_concentrated_skill():
    diversified_members = [
        (add_white(member(20, "D1", []), "Slipstream", 1), "parent", "d1"),
        (add_white(member(21, "D2", []), "Playtime's Over!", 1), "parent", "d2"),
        (add_white(member(22, "D3", []), "Uma Stan", 1), "parent", "d3"),
    ]
    concentrated_members = [
        (add_white(member(23, "C1", []), "Uma Stan", 3), "parent", "c1"),
    ]
    config = {
        "white_inheritance": {
            "base_proc_rates": {"1": 0.20, "2": 0.40, "3": 0.80},
            "inspiration_event_count": 1,
            "per_event_probability_cap": 1.0,
            "distinct_skill_probability_curve": [
                [0.0, 0.0],
                [0.10, 0.10],
                [0.20, 0.30],
                [0.40, 0.52],
                [0.60, 0.64],
                [0.80, 0.70],
                [1.0, 0.73],
            ],
        },
        "white_saturation": {"parent_pair": 10.0},
    }
    diversified_score, diversified = _white_score(
        diversified_members,
        lambda _key: 1.0,
        config,
        "parent_pair",
        inheritance_affinities={"d1": 0.0, "d2": 0.0, "d3": 0.0},
    )
    concentrated_score, concentrated = _white_score(
        concentrated_members,
        lambda _key: 1.0,
        config,
        "parent_pair",
        inheritance_affinities={"c1": 0.0},
    )

    assert abs(diversified["probability_raw"] - 0.60) < 1e-12
    assert abs(concentrated["probability_raw"] - 0.80) < 1e-12
    assert abs(diversified["raw"] - 0.90) < 1e-12
    assert abs(concentrated["raw"] - 0.70) < 1e-12
    assert diversified_score > concentrated_score
    assert diversified["skill_count"] == 3
    assert concentrated["skill_count"] == 1

def test_parent_pair_white_score_receives_exact_six_member_affinities():
    local_gp1 = add_white(member(4, "Local GP1", ["A"]), "Uma Stan", 3)
    local_gp2 = member(5, "Local GP2", [])
    remote_gp1 = member(6, "Remote GP1", [])
    remote_gp2 = member(7, "Remote GP2", [])
    local = add_white(member(2, "Local", ["A", "Z"], local_gp1, local_gp2), "Uma Stan", 3)
    remote = member(3, "Remote", ["Z"], remote_gp1, remote_gp2)
    config = base_config()
    config["mode_weights"] = {"parent_branch": {"white_skill": 1.0}, "parent_pair": {"white_skill": 1.0}}
    config["white_inheritance"] = {
        "base_proc_rates": {"1": 0.03, "2": 0.06, "3": 0.09},
        "inspiration_event_count": 2,
        "per_event_probability_cap": 1.0,
    }

    pair = evaluate_parent_pair(
        FakeResolver(), ace(), local, remote,
        surface="turf", distance="medium", style="pace_chaser",
        weight_lookup=lambda key: 1.0 if key == "uma_stan" else 0.0,
        race_skills={}, config=config,
    )

    factors = {row["role"]: row for row in pair["component_details"]["white_skill"]["top_factors"]}
    affinities = pair["affinity"]["inheritance_affinities"]["values"]
    assert factors["parent_1"]["inheritance_affinity"] == affinities["parent_1"]
    assert factors["parent_1_grandparent_1"]["inheritance_affinity"] == affinities["parent_1_grandparent_1"]
    assert factors["parent_1"]["proc_probability_per_event"] > factors["parent_1_grandparent_1"]["proc_probability_per_event"]


def test_parent_white_score_combines_race_and_direct_white_using_actual_base_rates():
    direct = add_white(member(30, "Direct", []), "Fall Runner ○", 3)
    race = add_race(member(31, "Race", []), "Tenno Sho (Autumn)", 3)
    score, detail = _white_score(
        [(direct, "parent", "direct"), (race, "grandparent", "race")],
        lambda key: 1.0 if key == "fall_runner" else 0.0,
        {
            "white_inheritance": {
                "base_proc_rates": {"1": 0.03, "2": 0.06, "3": 0.09},
                "race_base_proc_rates": {"1": 0.01, "2": 0.02, "3": 0.03},
                "inspiration_event_count": 2,
                "per_event_probability_cap": 1.0,
            },
            "white_saturation": {"parent_pair": 1.0},
        },
        "parent_pair",
        inheritance_affinities={"direct": 0.0, "race": 0.0},
        race_skill_map={"Tenno Sho (Autumn)": ["fall_runner"]},
    )

    skill = detail["top_skills"][0]
    expected = 1.0 - (1.0 - 0.09) ** 2 * (1.0 - 0.03) ** 2
    assert abs(skill["probability_at_least_once"] - expected) < 1e-8
    assert skill["source_types"] == ["white_race", "white_skill"]
    factors = {row["source_type"]: row for row in detail["top_factors"]}
    assert factors["white_skill"]["proc_probability_per_event"] == 0.09
    assert factors["white_race"]["proc_probability_per_event"] == 0.03
    assert score > 0.0


def test_race_scenario_component_no_longer_scores_granted_skill_weight():
    race = add_race(member(32, "Race", []), "Tenno Sho (Autumn)", 3)
    config = {
        "position_transmission": {"parent": 1.0},
        "star_quality": {"1": 0.33, "2": 0.67, "3": 1.0},
        "race_factor": {
            "base_per_star_quality": 0.025,
            "granted_skill_multiplier": 99.0,
            "scenario_per_star_quality": 0.06,
        },
        "race_saturation": {"parent_pair": 1.0},
    }
    high_weight, detail_high = _race_scenario_score(
        [(race, "parent", "parent")],
        lambda _key: 100.0,
        {"Tenno Sho (Autumn)": ["fall_runner"]},
        config,
        "parent_pair",
    )
    zero_weight, _ = _race_scenario_score(
        [(race, "parent", "parent")],
        lambda _key: 0.0,
        {"Tenno Sho (Autumn)": ["fall_runner"]},
        config,
        "parent_pair",
    )
    assert high_weight == zero_weight
    assert detail_high["top_factors"][0]["granted_skills_scored_in"] == "white_skill"


def test_race_scenario_legacy_component_does_not_double_count_scenario_sparks():
    scenario = add_scenario(
        member(33, "Scenario", []), "Climax Scenario", 3, "Stamina", "Guts"
    )
    score, detail = _race_scenario_score(
        [(scenario, "parent", "parent")],
        lambda _key: 0.0,
        {},
        {
            "position_transmission": {"parent": 1.0},
            "star_quality": {"1": 0.33, "2": 0.67, "3": 1.0},
            "race_factor": {"base_per_star_quality": 0.025},
            "race_saturation": {"parent_pair": 1.0},
        },
        "parent_pair",
    )

    assert score == 0.0
    assert detail["factor_count"] == 0
    assert detail["scenario_sparks_scored_in"] == "blue"


class ParentPairG1DiagnosticTests(unittest.TestCase):
    def test_shared_and_one_sided_g1_diagnostic(self):
        test_parent_pair_engine_scores_all_six_members_and_five_g1_links()
