from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from uma_legacy_linker.scoring_config import (
    ScoringConfigError,
    build_overrides,
    deep_merge,
    load_effective_scoring_config,
    materialize_effective_scoring_config,
    migrate_scoring_overrides,
    read_json_object,
    validate_scoring_config,
    validate_skill_priorities_config,
    write_json_object,
)
from uma_legacy_linker.uma_moe import (
    MAX_FETCH_CANDIDATES,
    UmaMoeApiClient,
    _recall_guard_remote_pool_size,
    _select_diverse_parent_branch_pool,
    _future_gp_pair_g1_score,
    _future_gp_preselection_weights,
    _future_gp_scoring_weights,
    build_parent_retrieval_plan,
)


PROJECT_DIR = Path(__file__).resolve().parents[1]
DEFAULT_SCORING = PROJECT_DIR / "resources" / "default_parent_scoring.json"
DEFAULT_SKILL_PRIORITIES = PROJECT_DIR / "resources" / "default_skill_priorities.json"


class ScoringConfigTests(unittest.TestCase):
    def test_default_profile_is_valid(self) -> None:
        default, overrides, effective = load_effective_scoring_config(DEFAULT_SCORING)
        self.assertEqual(overrides, {})
        self.assertEqual(default, effective)
        validate_scoring_config(effective)

    def test_surface_cohort_toggle_is_a_boolean_setting(self) -> None:
        config = read_json_object(DEFAULT_SCORING)
        config["uma_moe_parent_search"]["retrieval"]["surface_cohort_enabled"] = False
        validate_scoring_config(config)

        config["uma_moe_parent_search"]["retrieval"]["surface_cohort_enabled"] = 0
        with self.assertRaises(ScoringConfigError):
            validate_scoring_config(config)

    def test_scenario_inheritance_rates_and_event_count_are_validated(self) -> None:
        config = read_json_object(DEFAULT_SCORING)
        config["scenario_inheritance"]["inspiration_event_count"] = 0
        with self.assertRaises(ScoringConfigError):
            validate_scoring_config(config)

        config = read_json_object(DEFAULT_SCORING)
        del config["scenario_inheritance"]["base_proc_rates"]["3"]
        with self.assertRaises(ScoringConfigError):
            validate_scoring_config(config)

    def test_v20_flat_scenario_value_is_removed_from_overrides(self) -> None:
        default = read_json_object(DEFAULT_SCORING)
        migrated = migrate_scoring_overrides(
            default,
            {
                "schema_version": 20,
                "race_factor": {
                    "base_per_star_quality": 0.04,
                    "scenario_per_star_quality": 99.0,
                },
            },
        )

        self.assertEqual(migrated["schema_version"], 23)
        self.assertEqual(migrated["race_factor"]["base_per_star_quality"], 0.04)
        self.assertNotIn("scenario_per_star_quality", migrated["race_factor"])

    def test_default_parent_pair_weights_match_high_roll_profile(self) -> None:
        config = read_json_object(DEFAULT_SCORING)
        self.assertEqual(
            config["mode_weights"]["parent_pair"],
            {
                "distance_s": 0.31,
                "surface_aptitude": 0.05,
                "pink_other": 0.02,
                "white_skill": 0.39,
                "race_scenario": 0.04,
                "blue": 0.14,
                "unique": 0.05,
            },
        )
        self.assertAlmostEqual(sum(config["mode_weights"]["parent_branch"].values()), 1.0)
        self.assertAlmostEqual(sum(config["transfer_helper"]["branch_weights"].values()), 1.0)

    def test_minimal_overrides_round_trip(self) -> None:
        default = read_json_object(DEFAULT_SCORING)
        current = deep_merge(
            default,
            {
                "blue_stat_weights_by_distance": {"long": {"Stamina": 2.5}},
                "aptitude_inheritance": {
                    "dimension_weights_by_mode": {"parent_pair": {"style": 0.2}}
                },
            },
        )
        overrides = build_overrides(default, current)
        self.assertEqual(overrides["blue_stat_weights_by_distance"]["long"]["Stamina"], 2.5)
        self.assertEqual(
            overrides["aptitude_inheritance"]["dimension_weights_by_mode"]["parent_pair"]["style"],
            0.2,
        )
        self.assertNotIn("mode_weights", overrides)

        with tempfile.TemporaryDirectory() as directory:
            override_path = Path(directory) / "overrides.json"
            effective_path = Path(directory) / "effective.json"
            write_json_object(override_path, overrides)
            materialize_effective_scoring_config(DEFAULT_SCORING, override_path, effective_path)
            reloaded = read_json_object(effective_path)
        self.assertEqual(reloaded, current)

    def test_transfer_helper_scope_is_validated(self) -> None:
        config = read_json_object(DEFAULT_SCORING)
        config["transfer_helper"]["upcoming_cm_limit"] = 2.5
        with self.assertRaises(ScoringConfigError):
            validate_scoring_config(config)

        config = read_json_object(DEFAULT_SCORING)
        config["transfer_helper"]["minimum_ace_aptitude_rank"] = 9
        with self.assertRaises(ScoringConfigError):
            validate_scoring_config(config)

    def test_transfer_helper_spark_protection_is_validated(self) -> None:
        config = read_json_object(DEFAULT_SCORING)
        config["transfer_helper"]["spark_protection"][
            "replacement_probability_ratio"
        ] = 1.2
        with self.assertRaises(ScoringConfigError):
            validate_scoring_config(config)

        config = read_json_object(DEFAULT_SCORING)
        config["transfer_helper"]["spark_protection"]["important_packages"][0][
            "strong_min_distinct"
        ] = 4
        with self.assertRaises(ScoringConfigError):
            validate_scoring_config(config)

        config = read_json_object(DEFAULT_SCORING)
        config["transfer_helper"]["spark_protection"][
            "support_hint_count_overrides"
        ] = {"nimble_navigator": 0}
        validate_scoring_config(config)

        config = read_json_object(DEFAULT_SCORING)
        config["transfer_helper"]["include_team_trials"] = "yes"
        with self.assertRaises(ScoringConfigError):
            validate_scoring_config(config)

    def test_transfer_helper_loop_protection_is_validated(self) -> None:
        config = read_json_object(DEFAULT_SCORING)
        config["transfer_helper"]["loop_protection"]["skills"] = ["one", "one"]
        with self.assertRaises(ScoringConfigError):
            validate_scoring_config(config)

        config = read_json_object(DEFAULT_SCORING)
        config["transfer_helper"]["loop_protection"]["carriers_per_skill"] = 0
        with self.assertRaises(ScoringConfigError):
            validate_scoring_config(config)

        config = read_json_object(DEFAULT_SCORING)
        config["transfer_helper"]["loop_protection"]["skills"] = ["nimble_navigator"]
        validate_scoring_config(config)

        config = read_json_object(DEFAULT_SCORING)
        projects = config["transfer_helper"]["loop_protection"]["projects"]
        self.assertEqual(
            sorted(projects),
            ["umaladder_end", "umaladder_front", "umaladder_late", "umaladder_pace"],
        )
        projects["umaladder_late"]["protect"] = True
        projects["mine"] = {"label": "Mine", "protect": True, "needed": ["outer_swell"]}
        validate_scoring_config(config)

        config = read_json_object(DEFAULT_SCORING)
        config["transfer_helper"]["loop_protection"]["projects"]["umaladder_late"]["nice"] = [
            "uma_stan"
        ]
        with self.assertRaises(ScoringConfigError):
            validate_scoring_config(config)

        config = read_json_object(DEFAULT_SCORING)
        config["transfer_helper"]["loop_protection"]["frontier_copies"] = -1
        with self.assertRaises(ScoringConfigError):
            validate_scoring_config(config)

    def test_negative_weight_is_rejected(self) -> None:
        default = read_json_object(DEFAULT_SCORING)
        invalid = deep_merge(
            default,
            {"aptitude_inheritance": {"dimension_weights_by_mode": {"parent_pair": {"distance": -1}}}},
        )
        with self.assertRaises(ScoringConfigError):
            validate_scoring_config(invalid)

    def test_probability_curve_is_bounded(self) -> None:
        config = read_json_object(DEFAULT_SCORING)
        config["aptitude_inheritance"]["distance"]["s_probability_curve"][-1][0] = 1.2
        with self.assertRaises(ScoringConfigError):
            validate_scoring_config(config)

        config = read_json_object(DEFAULT_SCORING)
        config["aptitude_inheritance"]["distance"]["s_probability_curve"][-1][1] = 120
        with self.assertRaises(ScoringConfigError):
            validate_scoring_config(config)

    def test_white_distinct_skill_curve_is_bounded(self) -> None:
        config = read_json_object(DEFAULT_SCORING)
        config["white_inheritance"]["distinct_skill_probability_curve"][-1][0] = 1.2
        with self.assertRaises(ScoringConfigError):
            validate_scoring_config(config)

        config = read_json_object(DEFAULT_SCORING)
        config["white_inheritance"]["distinct_skill_probability_curve"][-1][1] = 1.2
        with self.assertRaises(ScoringConfigError):
            validate_scoring_config(config)

    def test_blue_influence_requires_every_distance(self) -> None:
        config = read_json_object(DEFAULT_SCORING)
        del config["blue_score_influence_by_distance"]["mile"]
        with self.assertRaises(ScoringConfigError):
            validate_scoring_config(config)

    def test_legacy_parent_final_weights_are_migrated_to_both_parent_roles(self) -> None:
        default = read_json_object(DEFAULT_SCORING)
        migrated = migrate_scoring_overrides(
            default,
            {
                "mode_weights": {
                    "parent_final": {
                        "affinity": 0.10,
                        "pink": 0.40,
                        "white_skill": 0.50,
                    }
                }
            },
        )

        self.assertNotIn("parent_final", migrated["mode_weights"])
        self.assertNotIn("affinity", migrated["mode_weights"]["parent_branch"])
        self.assertEqual(migrated["mode_weights"]["parent_pair"]["white_skill"], 0.50)
        self.assertAlmostEqual(
            migrated["mode_weights"]["parent_branch"]["distance_s"]
            + migrated["mode_weights"]["parent_branch"]["surface_aptitude"]
            + migrated["mode_weights"]["parent_branch"]["pink_other"],
            0.40,
        )
        self.assertAlmostEqual(
            migrated["mode_weights"]["parent_pair"]["distance_s"]
            + migrated["mode_weights"]["parent_pair"]["surface_aptitude"]
            + migrated["mode_weights"]["parent_pair"]["pink_other"],
            0.40,
        )

    def test_pre_v17_other_pink_override_is_split_without_changing_its_total(self) -> None:
        default = read_json_object(DEFAULT_SCORING)
        migrated = migrate_scoring_overrides(
            default,
            {
                "schema_version": 16,
                "mode_weights": {
                    "parent_pair": {"pink_other": 0.14},
                    "parent_branch": {"pink_other": 0.20},
                },
            },
        )

        pair = migrated["mode_weights"]["parent_pair"]
        branch = migrated["mode_weights"]["parent_branch"]
        self.assertAlmostEqual(pair["surface_aptitude"] + pair["pink_other"], 0.14)
        self.assertAlmostEqual(branch["surface_aptitude"] + branch["pink_other"], 0.20)

    def test_surface_rank_policy_is_validated(self) -> None:
        config = read_json_object(DEFAULT_SCORING)
        config["aptitude_inheritance"]["surface"]["minimum_initial_rank"] = 7
        config["aptitude_inheritance"]["surface"]["preferred_initial_rank"] = 6
        with self.assertRaises(ScoringConfigError):
            validate_scoring_config(config)

    def test_v35_future_gp_probability_weights_migrate_back_to_single_pink(self) -> None:
        default = read_json_object(DEFAULT_SCORING)
        migrated = migrate_scoring_overrides(
            default,
            {
                "mode_weights": {
                    "future_grandparent": {
                        "distance_s": 0.14,
                        "pink_other": 0.11,
                        "white_skill": 0.20,
                    }
                },
                "aptitude_inheritance": {
                    "dimension_weights_by_mode": {
                        "future_grandparent": {
                            "distance": 0.55,
                            "surface": 0.27,
                            "style": 0.18,
                        }
                    },
                    "partial_scoring": {
                        "future_grandparent": {"full_star_reference": 3}
                    },
                },
            },
        )

        future = migrated["mode_weights"]["future_grandparent"]
        self.assertAlmostEqual(future["pink"], 0.25)
        self.assertEqual(future["white_skill"], 0.20)
        self.assertNotIn("distance_s", future)
        self.assertNotIn("pink_other", future)
        self.assertNotIn(
            "future_grandparent",
            migrated["aptitude_inheritance"]["dimension_weights_by_mode"],
        )
        self.assertNotIn(
            "future_grandparent",
            migrated["aptitude_inheritance"]["partial_scoring"],
        )

    def test_future_gp_weights_are_the_online_single_source_of_truth(self) -> None:
        config = read_json_object(DEFAULT_SCORING)
        config["mode_weights"]["future_grandparent"] = {
            "affinity": 0.12,
            "g1_potential": 0.09,
            "blue": 0.25,
            "pink": 0.20,
            "white_skill": 0.18,
            "white_generation": 0.15,
            "unique": 0.01,
        }
        self.assertEqual(
            _future_gp_scoring_weights(config),
            config["mode_weights"]["future_grandparent"],
        )
        self.assertEqual(
            _future_gp_preselection_weights(config),
            {
                "candidate_affinity": 0.12,
                "g1_potential": 0.09,
                "blue": 0.25,
                "pink": 0.20,
                "white_skill": 0.18,
                "white_generation": 0.15,
                "unique": 0.01,
            },
        )

    def test_legacy_online_gp_weights_are_migrated_and_removed(self) -> None:
        default = read_json_object(DEFAULT_SCORING)
        migrated = migrate_scoring_overrides(
            default,
            {
                "uma_moe_pair": {
                    "weights": {
                        "final_parent_affinity": 0.22,
                        "production_run_affinity": 0.04,
                        "pink": 0.24,
                        "white_skill": 0.26,
                        "white_generation": 0.18,
                        "blue": 0.06,
                    },
                    "preselection_weights": {"blue": 0.50},
                }
            },
        )
        self.assertNotIn("weights", migrated["uma_moe_pair"])
        self.assertNotIn("preselection_weights", migrated["uma_moe_pair"])
        future = migrated["mode_weights"]["future_grandparent"]
        self.assertEqual(future["affinity"], 0.22)
        self.assertEqual(future["g1_potential"], 0.04)
        self.assertEqual(future["blue"], 0.06)

    def test_online_gp_g1_score_is_normalized_against_the_planned_budget(self) -> None:
        self.assertEqual(
            _future_gp_pair_g1_score(
                {
                    "planned_g1_budget": 15,
                    "g1_bonus_per_link": 3,
                    "planned_g1_bonus": 90,
                }
            ),
            100.0,
        )
        self.assertEqual(
            _future_gp_pair_g1_score(
                {
                    "planned_g1_budget": 15,
                    "g1_bonus_per_link": 3,
                    "planned_g1_bonus": 45,
                }
            ),
            50.0,
        )

    def test_default_online_pair_section_has_no_independent_weights(self) -> None:
        config = read_json_object(DEFAULT_SCORING)
        self.assertNotIn("weights", config["uma_moe_pair"])
        self.assertNotIn("preselection_weights", config["uma_moe_pair"])

    def test_default_white_skill_priorities_are_valid(self) -> None:
        validate_skill_priorities_config(read_json_object(DEFAULT_SKILL_PRIORITIES))

    def test_white_skill_profile_rules_reject_silent_schema_typos(self) -> None:
        config = {
            "default_weight": 0.02,
            "skills": {
                "groundwork": {
                    "base": 0.1,
                    "profiles": [
                        {
                            "match": {"style": ["front_runner", "pace_chaser"]},
                            "operation": "cap",
                            "value": 0.5,
                            "reason": "Valid example",
                        }
                    ],
                }
            },
        }
        validate_skill_priorities_config(config)
        config["skills"]["groundwork"]["profiles"][0][
            "operation"
        ] = "multiply"
        with self.assertRaises(ScoringConfigError):
            validate_skill_priorities_config(config)


class FakeUmaMoeClient(UmaMoeApiClient):
    def __init__(self) -> None:
        super().__init__("https://example.invalid/api")
        self.requested_pages: list[int] = []

    def search(self, *, filters=None, limit: int = 100, page: int = 0):  # type: ignore[override]
        self.requested_pages.append(page)
        items = [
            {"inheritance": {"inheritance_id": page * limit + index + 1}}
            for index in range(limit)
        ]
        return {"items": items, "total_pages": 100}, {
            "method": "GET",
            "path": "/api/v3/search",
            "page": page,
            "limit": limit,
        }


class UmaMoeFetchLimitTests(unittest.TestCase):
    def test_hard_filter_recall_guard_keeps_all_350_valid_candidates(self) -> None:
        self.assertEqual(
            _recall_guard_remote_pool_size(
                100,
                350,
                hard_filter_active=True,
            ),
            350,
        )
        self.assertEqual(
            _recall_guard_remote_pool_size(
                100,
                350,
                hard_filter_active=False,
            ),
            100,
        )
        self.assertEqual(
            _recall_guard_remote_pool_size(
                100,
                2000,
                hard_filter_active=True,
            ),
            500,
        )

    def test_search_many_hard_caps_at_2000_candidates(self) -> None:
        client = FakeUmaMoeClient()
        payload, operation = client.search_many(desired_candidates=5000, page_size=100)
        self.assertEqual(len(payload["items"]), MAX_FETCH_CANDIDATES)
        self.assertEqual(operation["requested_candidates"], MAX_FETCH_CANDIDATES)
        self.assertEqual(len(client.requested_pages), 20)

    def test_planned_parent_search_shares_the_same_global_2000_cap(self) -> None:
        class PlannedClient(UmaMoeApiClient):
            def __init__(self) -> None:
                super().__init__("https://example.invalid/api")
                self.budgets: list[int] = []

            def search_many(  # type: ignore[override]
                self, *, filters=None, desired_candidates=250, page_size=100, skip_identities=None, max_pages=None, logger=None
            ):
                budget = int(desired_candidates)
                self.budgets.append(budget)
                marker = len(self.budgets) * 10000
                items = [
                    {"inheritance": {"inheritance_id": marker + index}}
                    for index in range(budget)
                ]
                return {"items": items}, {
                    "method": "GET",
                    "path": "/api/v3/search",
                    "requested_candidates": budget,
                    "filters": filters or {},
                }

        client = PlannedClient()
        plan = {
            "enabled": True,
            "cohorts": [
                {"name": "distance", "kind": "distance", "share": 0.45, "filters": {"pink_sparks": [3201]}},
                {"name": "surface", "kind": "surface", "share": 0.40, "filters": {"pink_sparks": [1105]}},
                {"name": "broad", "kind": "broad", "share": 0.15, "filters": {}},
            ],
        }
        payload, operation = client.search_many_planned(
            retrieval_plan=plan,
            desired_candidates=5000,
            page_size=100,
        )

        self.assertEqual(client.budgets, [900, 800, 300])
        self.assertEqual(sum(client.budgets), MAX_FETCH_CANDIDATES)
        self.assertEqual(len(payload["items"]), MAX_FETCH_CANDIDATES)
        self.assertTrue(operation["retrieval_plan_applied"])

    def test_parent_retrieval_plan_targets_balanced_turf_f_branches(self) -> None:
        config = read_json_object(DEFAULT_SCORING)
        plan = build_parent_retrieval_plan(
            ace_target_aptitudes={
                "surface": {"rank": 2, "label": "F"},
                "distance": {"rank": 7, "label": "A"},
            },
            surface="turf",
            distance="mile",
            config=config,
            pink_group_ids={"Turf": 110, "Mile": 320},
        )

        cohorts = {row["kind"]: row for row in plan["cohorts"]}
        self.assertEqual(plan["surface"]["final_pair_star_target"], 10)
        self.assertEqual(plan["surface"]["balanced_remote_branch_minimum"], 5)
        self.assertEqual(cohorts["surface"]["filters"]["pink_sparks"], [1105, 1106, 1107, 1108, 1109])
        self.assertNotIn("distance", cohorts)
        self.assertAlmostEqual(cohorts["surface"]["share"], 0.40)
        self.assertAlmostEqual(cohorts["broad"]["share"], 0.60)

    def test_parent_retrieval_returns_distance_share_to_broad_when_ace_is_a(self) -> None:
        config = read_json_object(DEFAULT_SCORING)
        plan = build_parent_retrieval_plan(
            ace_target_aptitudes={
                "surface": {"rank": 7, "label": "A"},
                "distance": {"rank": 7, "label": "A"},
            },
            surface="turf",
            distance="mile",
            config=config,
            pink_group_ids={"Turf": 110, "Mile": 320},
        )

        cohorts = {row["kind"]: row for row in plan["cohorts"]}
        self.assertNotIn("distance", cohorts)
        self.assertEqual(cohorts["broad"]["share"], 1.0)

    def test_diverse_branch_pool_keeps_surface_rich_candidates(self) -> None:
        config = read_json_object(DEFAULT_SCORING)
        rows = []
        for index in range(100):
            surface_stars = index // 10
            rows.append({
                "veteran": {"trained_chara_id": index + 1},
                "score": 100.0 - index,
                "affinity": {"total": 100 - index},
                "components": {"distance_s": 50, "surface_aptitude": surface_stars * 5},
                "distance_s_summary": {"total_stars": 1, "probability_any_proc": 0.1},
                "surface_aptitude_summary": {
                    "total_stars": surface_stars,
                    "probability_any_proc": surface_stars / 10,
                },
            })
        selected, diagnostics = _select_diverse_parent_branch_pool(
            rows,
            pool_size=10,
            ace_target_aptitudes={"surface": {"rank": 2}},
            config=config,
        )

        self.assertEqual(len(selected), 10)
        self.assertEqual(diagnostics["quotas"]["surface"], 4)
        self.assertGreaterEqual(
            max(row["surface_aptitude_summary"]["total_stars"] for row in selected),
            9,
        )


if __name__ == "__main__":
    unittest.main()
