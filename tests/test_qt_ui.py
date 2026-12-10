from __future__ import annotations

import json
import ast
import os
import stat as stat_module
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from tests.check_i18n import FRENCH_MARKERS
from uma_legacy_linker.i18n import EXACT_EN, scoring_label, translate_text
from uma_legacy_linker.output_history import read_json_output_revision
from uma_legacy_linker.course_presets import resolve_course_overrides_path
from uma_legacy_linker.parent_optimizer import OptimizerError
from uma_legacy_linker.scoring_config import iter_leaf_paths, read_json_object
from uma_legacy_linker.application import (
    LinkRequest,
    OnlineSearchRequest,
    OptimizationRequest,
    SettingsStore,
    TransferRequest,
    VeteranOption,
    auto_detect_extractor,
    auto_detect_master,
    default_skill_priorities_path,
    collection_size,
    materialize_skill_priorities,
    run_online_search,
    run_link,
    run_optimization,
    run_transfer_analysis,
)
from ui_qt.lineage_nodes import build_pair_lineage_nodes
from ui_qt.pages_weights import _mode_weights_aware_label
from ui_qt.presentation import (
    online_detail_html,
    result_detail_html,
    transfer_detail_html,
)
from ui_qt.theme import (
    APTITUDE_COLORS,
    COLORS,
    SPARK_COLORS,
)
from ui_qt.weight_controls import (
    is_percentage_setting,
    is_probability_setting,
    is_threshold_percentage,
    percentage_display,
    percentage_limit,
    relative_group_paths,
    relative_group_shares,
    relative_group_shares_with_value,
    weight_category,
    weight_sort_key,
    weight_subcategory,
)
from ui_qt.weight_help import describe_weight
from uma_legacy_linker.uma_moe import UmaMoeError


PROJECT_DIR = Path(__file__).resolve().parents[1]


class QtUiCoreTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.application = QApplication.instance() or QApplication([])

    def test_link_request_forwards_explicit_force_relink(self) -> None:
        request = LinkRequest(
            Path("master.mdb"),
            Path("veterans.json"),
            Path("output"),
            force_relink=True,
        )
        logger = Mock()
        progress = Mock()
        sentinel = object()
        with (
            patch("uma_legacy_linker.application.validate_link_request"),
            patch("uma_legacy_linker.application.link_veterans", return_value=sentinel) as linker,
        ):
            result = run_link(request, logger=logger, progress=progress)

        self.assertIs(result, sentinel)
        linker.assert_called_once_with(
            request.master_path,
            request.veterans_json_path,
            request.output_dir,
            logger,
            force_relink=True,
        )

    def test_data_page_exposes_force_relink_and_freshness_states(self) -> None:
        source = (PROJECT_DIR / "ui_qt" / "pages_home_data.py").read_text(
            encoding="utf-8"
        )
        self.assertIn("force_link_button", source)
        self.assertIn('self.start_link(force=True)', source)
        self.assertIn('freshness.state == "ready"', source)
        self.assertIn('freshness.state == "inputs_changed"', source)

    def test_transfer_page_exposes_the_inline_mass_transfer_list(self) -> None:
        source = (PROJECT_DIR / "ui_qt" / "pages_transfer.py").read_text(
            encoding="utf-8"
        )
        tree = ast.parse(source)
        columns = [
            node.args[0].args[0].value
            for node in ast.walk(tree)
            if isinstance(node, ast.Call)
            and getattr(node.func, "id", None) == "Column"
            and node.args
            and isinstance(node.args[0], ast.Call)
            and node.args[0].args
            and isinstance(node.args[0].args[0], ast.Constant)
        ]
        self.assertEqual(columns, ["Score", "Uma", "Verdict", "Raison"])
        self.assertIn('("all", "transfer", "keep")', source)
        self.assertIn("def _reason_label", source)
        self.assertIn("def _reason_cell_clicked", source)
        self.assertIn("def _show_row_context_menu", source)
        main_window = (PROJECT_DIR / "ui_qt" / "main_window.py").read_text(
            encoding="utf-8"
        )
        self.assertIn('"transfer": TransferPage', main_window)

    def test_partial_white_skill_priorities_merge_recursively(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            custom = root / "lucky_pace.json"
            custom.write_text(
                json.dumps(
                    {
                        "skills": {
                            "groundwork": {
                                "style": {"pace_chaser": 1.28}
                            }
                        }
                    }
                ),
                encoding="utf-8",
            )
            active = materialize_skill_priorities(root, custom)
            payload = read_json_object(active)

        groundwork = payload["skills"]["groundwork"]
        self.assertEqual(groundwork["style"]["pace_chaser"], 1.28)

        defaults = read_json_object(default_skill_priorities_path())
        self.assertEqual(
            groundwork["style"]["front_runner"],
            defaults["skills"]["groundwork"]["style"]["front_runner"],
        )
        self.assertEqual(
            groundwork["base"],
            defaults["skills"]["groundwork"]["base"],
        )
        self.assertIn("tail_held_high", payload["skills"])

    def test_weight_editor_groups_settings_by_user_facing_role(self) -> None:
        cases = {
            ("mode_weights", "parent_pair", "blue"): "global",
            ("aptitude_inheritance", "pink_base_proc_rates", "3"): "aptitudes",
            ("blue_stat_weights_by_distance", "long", "Stamina"): "blue",
            ("white_inheritance", "base_proc_rates", "2"): "white",
            ("star_quality", "3"): "affinity",
            ("affinity", "g1_common_bonus"): "affinity",
            ("course_conditions", "floors", "weather"): "course",
            ("future_grandparent_heuristics", "pink_star_quality", "3"): "future_gp",
            ("unique_star_quality", "3"): "unique",
            ("uma_moe_pair", "final_branch_thresholds"): "online",
            ("transfer_helper", "competitive_utility_floor"): "transfer",
        }
        for path, expected in cases.items():
            with self.subTest(path=path):
                self.assertEqual(weight_category(path), expected)

    def test_weight_editor_distinguishes_probabilities_and_relative_weights(self) -> None:
        probability = ("white_inheritance", "base_proc_rates", "3")
        relative = ("mode_weights", "parent_pair", "blue")
        integer_points = (
            "aptitude_inheritance",
            "distance",
            "start_a_s_probability_weight",
        )
        self.assertTrue(is_percentage_setting(probability, 0.09))
        self.assertTrue(is_probability_setting(probability))
        self.assertEqual(percentage_limit(probability, 0.09), 100.0)
        self.assertTrue(is_percentage_setting(relative, 0.2))
        self.assertFalse(is_probability_setting(relative))
        self.assertEqual(percentage_limit(relative, 0.2), 100.0)
        self.assertEqual(percentage_limit(relative, 1.8), 200.0)
        self.assertFalse(is_percentage_setting(integer_points, 30))
        self.assertEqual(percentage_display(0.3333333333), "33.33 %")
        self.assertTrue(
            is_threshold_percentage(
                ("transfer_helper", "competitive_utility_floor")
            )
        )
        self.assertFalse(is_threshold_percentage(probability))

    def test_spark_highlights_distinguish_major_useful_and_scenario(self) -> None:
        names = ["Priority One", "Priority Two", "Priority Three", "Useful Four"]
        nodes = build_pair_lineage_nodes(
            {"card_name": "Ace"},
            {
                "parent_1": {"card_name": "Parent"},
                "parent_2": {"card_name": "Other"},
                "lineage_preview": {
                    "p1": {
                        "card_name": "Parent",
                        "sparks": [
                            {"name": name, "stars": 2, "type": "white_skill"}
                            for name in reversed(names)
                        ]
                        + [{"name": "Grand Concert", "stars": 2, "type": "scenario"}],
                    }
                },
                "component_details": {
                    "white_skill": {
                        "top_skills": [
                            {
                                "name": name,
                                "catalog_key": name.lower().replace(" ", "_"),
                                "profile_weight": 0.5,
                                "contribution": 1.0 / rank,
                            }
                            for rank, name in enumerate(names, 1)
                        ],
                        "factors": [
                            {
                                "role": "parent_1",
                                "source_type": "white_skill",
                                "source_factor_name": name,
                                "catalog_key": name.lower().replace(" ", "_"),
                                "stars": 2,
                                "profile_weight": 0.5,
                                "contribution": 1.0 / rank,
                                "proc_probability_over_run": 0.12,
                            }
                            for rank, name in enumerate(names, 1)
                        ],
                    }
                },
            },
        )
        whites = [
            factor for factor in nodes["p1"]["sparks"] if factor["type"] == "white_skill"
        ]
        self.assertEqual([factor["name"] for factor in whites], names)
        self.assertEqual(
            [bool(factor.get("is_score_priority")) for factor in whites],
            [True, True, True, False],
        )
        self.assertTrue(whites[3]["is_score_useful"])
        self.assertNotEqual(SPARK_COLORS["scenario"], SPARK_COLORS["white_priority"])
        self.assertNotEqual(SPARK_COLORS["white_useful"], SPARK_COLORS["white_priority"])

    def test_weight_groups_preview_normalised_shares_without_mutation(self) -> None:
        config = read_json_object(
            PROJECT_DIR / "resources" / "default_parent_scoring.json"
        )
        path = ("mode_weights", "parent_pair", "distance_s")
        paths = relative_group_paths(config, path)
        shares = relative_group_shares(config, path)
        self.assertEqual(len(paths), 7)
        self.assertAlmostEqual(sum(share for _path, share in shares), 1.0)
        self.assertAlmostEqual(dict(shares)[path], 0.31)

        original_values = {item: config[item[0]][item[1]][item[2]] for item in paths}
        preview = relative_group_shares_with_value(config, path, 0.40)
        self.assertAlmostEqual(sum(share for _path, share in preview), 1.0)
        expected_total = sum(original_values.values()) - original_values[path] + 0.40
        self.assertAlmostEqual(dict(preview)[path], 0.40 / expected_total)
        self.assertEqual(
            {item: config[item[0]][item[1]][item[2]] for item in paths},
            original_values,
        )
        self.assertEqual(
            relative_group_paths(
                config, ("blue_stat_weights_by_distance", "long", "Stamina")
            ),
            (),
        )
        hidden = {"schema_version", "description", "formula_notes", "notes", "weight_source"}
        groups = {
            relative_group_paths(config, item)
            for item, _value in iter_leaf_paths(config)
            if not any(key in hidden or key.endswith("description") for key in item)
            and relative_group_paths(config, item)
        }
        self.assertEqual(len(groups), 7)
        self.assertEqual(sum(len(group) for group in groups), 32)

    def test_subcategories_cover_every_weight_in_curated_order(self) -> None:
        config = read_json_object(
            PROJECT_DIR / "resources" / "default_parent_scoring.json"
        )
        hidden = {"schema_version", "description", "formula_notes", "notes", "weight_source"}
        paths = [
            path
            for path, _value in iter_leaf_paths(config)
            if not any(key in hidden or key.endswith("description") for key in path)
        ]
        sources = {weight_subcategory(path)[1] for path in paths}
        self.assertEqual(len(sources), 56)
        self.assertNotIn("Autres réglages", sources)
        for source in sources:
            with self.subTest(source=source):
                self.assertNotEqual(translate_text(source, "en"), source)
        ordered = sorted(paths, key=weight_sort_key)
        self.assertEqual(ordered[0][:2], ("mode_weights", "parent_branch"))
        self.assertEqual(ordered[-1][0], "transfer_helper")

    def test_visible_weight_names_never_fall_back_to_json_keys(self) -> None:
        config = read_json_object(
            PROJECT_DIR / "resources" / "default_parent_scoring.json"
        )
        hidden = {"schema_version", "description", "formula_notes", "notes", "weight_source"}
        missing: list[str] = []
        for path, _value in iter_leaf_paths(config):
            if any(key in hidden or key.endswith("description") for key in path):
                continue
            if tuple(path[:3]) == ("transfer_helper", "loop_protection", "projects"):
                continue  # edited in the Transfer Helper, not on the weights page
            for language in ("fr", "en"):
                for key in path:
                    if "_" in key and scoring_label(key, language) == key:
                        missing.append(f"{language}: {key}")
        self.assertEqual(missing, [])

    def test_mode_weights_parent_labels_stay_distinct_from_course_conditions(self) -> None:
        # SCORING_LABELS_EN/FR only carry the generic "Parent pair" / "Parent
        # branch" wording shared with course_conditions; the weight-editor
        # rows for mode_weights must still read as the final-pair-specific
        # variant instead of silently falling back to the generic one.
        for language, branch, pair in (
            ("fr", "Branche parent", "Paire de parents finale"),
            ("en", "Parent branch", "Final parent pair"),
        ):
            with self.subTest(language=language):
                self.assertEqual(
                    _mode_weights_aware_label(("mode_weights", "parent_branch"), "parent_branch", language),
                    branch,
                )
                self.assertEqual(
                    _mode_weights_aware_label(("mode_weights", "parent_pair"), "parent_pair", language),
                    pair,
                )
                # Any other root keeps today's generic course_conditions wording.
                self.assertEqual(
                    _mode_weights_aware_label(("course_conditions", "modes", "parent_pair"), "parent_pair", language),
                    scoring_label("parent_pair", language),
                )

    def test_every_visible_weight_has_bilingual_contextual_help(self) -> None:
        config = read_json_object(
            PROJECT_DIR / "resources" / "default_parent_scoring.json"
        )
        hidden = {"schema_version", "description", "formula_notes", "notes", "weight_source"}
        checked = 0
        for path, value in iter_leaf_paths(config):
            if any(key in hidden or key.endswith("description") for key in path):
                continue
            if tuple(path[:3]) == ("transfer_helper", "loop_protection", "projects"):
                continue  # edited in the Transfer Helper, not on the weights page
            french = describe_weight(path, value, "fr")
            english = describe_weight(path, value, "en")
            with self.subTest(path=path):
                self.assertTrue(french.summary)
                self.assertTrue(french.impact)
                self.assertTrue(french.scope)
                self.assertTrue(french.low_label)
                self.assertTrue(french.high_label)
                self.assertTrue(english.summary)
                self.assertTrue(english.impact)
                self.assertTrue(english.scope)
                self.assertTrue(english.low_label)
                self.assertTrue(english.high_label)
                self.assertNotEqual(french.summary, english.summary)
                self.assertFalse(french.summary.startswith("Règle «"))
            checked += 1
        self.assertEqual(checked, 252)

    def test_settings_updates_preserve_legacy_keys(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "config.json"
            path.write_text(
                json.dumps({"uma_moe_query": "distance = 3", "ui_language": "fr"}),
                encoding="utf-8",
            )
            store = SettingsStore(path)
            store.update({"master_path": "C:/game/master.mdb"})
            saved = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(saved["uma_moe_query"], "distance = 3")
            self.assertEqual(saved["master_path"], "C:/game/master.mdb")

    def test_collection_size_supports_export_wrapper(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "data.json"
            path.write_text(
                json.dumps({"trained_chara_array": [{"id": 1}, {"id": 2}]}),
                encoding="utf-8",
            )
            self.assertEqual(collection_size(path), 2)

    def test_collection_size_treats_permission_error_as_unavailable(self) -> None:
        path = Path("Z:/locked/veterans.json")
        with patch.object(Path, "is_file", side_effect=PermissionError("locked")):
            self.assertIsNone(collection_size(path))

    def test_course_override_detection_falls_back_when_saved_volume_is_locked(self) -> None:
        configured = Path("Z:/game/course_overrides.json")
        bundled = Path("C:/app/resources/course_overrides.json")

        def is_file(path: Path, *_args, **_kwargs):
            if path == configured:
                raise PermissionError("volume is locked")
            return path == bundled

        with patch.object(Path, "is_file", autospec=True, side_effect=is_file):
            self.assertEqual(resolve_course_overrides_path(configured, bundled), bundled)

    def test_auto_detect_master_skips_locked_and_missing_volumes(self) -> None:
        locked = Path("Z:/Steam/locked/master.mdb")
        valid = Path("C:/Steam/working/master.mdb")

        def stat_for(path: Path, *_args, **_kwargs):
            if path == locked:
                raise PermissionError("BitLocker volume is locked")
            if path == valid:
                return type("Stat", (), {"st_mode": stat_module.S_IFREG, "st_mtime": 10})()
            raise FileNotFoundError(str(path))

        with (
            patch("uma_legacy_linker.application.candidate_master_paths", return_value=[locked, valid]),
            patch.object(Path, "stat", autospec=True, side_effect=stat_for),
        ):
            self.assertEqual(auto_detect_master(), valid)

    def test_auto_detect_extractor_skips_unavailable_candidate(self) -> None:
        unavailable = Path("C:/app/umadump.exe")
        available = Path("C:/app/tools/umadump.exe")

        def is_file(path: Path, *_args, **_kwargs):
            if path == unavailable:
                raise OSError("drive disconnected")
            return path == available

        with (
            patch("uma_legacy_linker.application.app_base_dir", return_value=Path("C:/app")),
            patch.object(Path, "is_file", autospec=True, side_effect=is_file),
        ):
            self.assertEqual(auto_detect_extractor(), available)

    def test_latest_result_payload_must_be_an_object(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "ranking.json"
            path.write_text("[]", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "objet JSON"):
                read_json_output_revision(path)

    def test_result_diagnostic_escapes_names_and_keeps_score(self) -> None:
        row = {
            "score": 82.25,
            "parent_1": {"card_name": "A < B"},
            "parent_2": {"card_name": "C & D"},
            "affinity": {"total": 151, "base": 142, "g1_bonus": 9},
            "components": {"blue": 75},
            "distance_viability": {"key": "ready_for_s", "tier": 4},
            "distance_s_summary": {"probability_reach_s": 0.52},
        }
        rendered = result_detail_html(row, "pair", "en", {"distance": "medium"})
        self.assertIn("82.25", rendered)
        self.assertIn("A &lt; B", rendered)
        self.assertNotIn("A < B", rendered)
        self.assertNotIn("Ready for S", rendered)

    def test_pair_diagnostic_lists_shared_and_one_sided_g1_races(self) -> None:
        row = {
            "score": 82.25,
            "parent_1": {"card_name": "Local < Parent"},
            "parent_2": {"card_name": "Remote Parent"},
            "affinity": {"total": 151, "base": 142, "g1_bonus": 9},
            "race_affinity_plan": {
                "races": [{"name": "Shared & Cup"}],
                "shared_race_bonus": 6,
                "one_side_race_bonus": 3,
                "common_g1_names": ["Shared & Cup"],
                "left_only_g1_names": ["Local Stakes"],
                "right_only_g1_names": ["Remote Sho"],
                "race_count": 3,
                "exact_bonus_if_all_won": 12,
            },
            "components": {"blue": 75},
            "distance_viability": {"key": "ready_for_s", "tier": 4},
            "distance_s_summary": {"probability_reach_s": 0.52},
        }

        rendered = result_detail_html(row, "pair", "en")

        self.assertIn("G1 affinity planning", rendered)
        self.assertIn("Shared G1 races (+6)", rendered)
        self.assertIn("Local &lt; Parent only (+3)", rendered)
        self.assertIn("Shared &amp; Cup", rendered)
        self.assertIn("Local Stakes", rendered)
        self.assertIn("Remote Sho", rendered)

    def test_result_summary_uses_game_style_aptitudes_and_aggregates_parent_branches(self) -> None:
        row = {
            "score": 66.37,
            "parent_1": {"card_name": "Parent One"},
            "parent_2": {"card_name": "Parent Two"},
            "affinity": {"total": 215},
            "distance_viability": {"key": "ready_for_s", "tier": 4},
            "distance_s_summary": {
                "base_rank_label": "A",
                "initial_rank_label": "A",
                "probability_reach_a": 1.0,
                "probability_reach_s": 0.44,
            },
            "aptitude_summaries": {
                "surface": {
                    "base_rank_label": "B",
                    "initial_rank_label": "A",
                    "probability_reach_s": 0.13,
                },
                "style": {
                    "base_rank_label": "A",
                    "initial_rank_label": "A",
                    "probability_reach_s": 0.0,
                },
            },
            "lineage_preview": {
                "p1": {
                    "card_name": "Parent One",
                    "sparks": [
                        {"name": "Speed", "stars": 3, "type": "blue_stat"},
                        {"name": "Medium", "stars": 2, "type": "red_aptitude"},
                        {"name": "Unique One", "stars": 1, "type": "unique"},
                        {
                            "name": "Corner Adept",
                            "stars": 2,
                            "type": "white_skill",
                            "proc_probability_over_run": 0.2298,
                        },
                    ],
                },
                "p2": {
                    "card_name": "Parent Two",
                    "sparks": [
                        {"name": "Stamina", "stars": 3, "type": "blue_stat"},
                    ],
                },
                "p1-1": {
                    "card_name": "Grandparent One A",
                    "sparks": [
                        {"name": "Speed", "stars": 3, "type": "blue_stat"},
                        {"name": "Turf", "stars": 1, "type": "red_aptitude"},
                        {
                            "name": "Corner Adept",
                            "stars": 2,
                            "type": "white_skill",
                            "proc_probability_over_run": 0.1565,
                        },
                        {"name": "Tail Held High", "stars": 2, "type": "white_skill"},
                    ],
                },
                "p1-2": {
                    "card_name": "Grandparent One B",
                    "sparks": [
                        {"name": "Speed", "stars": 3, "type": "blue_stat"},
                        {"name": "Medium", "stars": 1, "type": "red_aptitude"},
                    ],
                },
            },
            "component_details": {
                "white_skill": {
                    "inspiration_event_count": 2,
                    "factors": [
                        {
                            "role": "parent_1",
                            "source_type": "white_skill",
                            "source_factor_name": "Corner Adept",
                            "stars": 2,
                            "proc_probability_over_run": 0.2298,
                        },
                        {
                            "role": "parent_1_grandparent_1",
                            "source_type": "white_skill",
                            "source_factor_name": "Corner Adept",
                            "stars": 2,
                            "proc_probability_over_run": 0.1565,
                        },
                    ],
                }
            },
            "components": {"blue": 53.21},
        }
        rendered = result_detail_html(
            row,
            "pair",
            "en",
            {"surface": "dirt", "distance": "medium", "style": "pace_chaser"},
        )
        self.assertIn('alt="S"', rendered)
        self.assertIn("Spark summary by parent", rendered)
        self.assertIn("Dirt", rendered)
        self.assertIn("Medium", rendered)
        self.assertIn("Pace Chaser", rendered)
        self.assertIn("<b>9★</b>", rendered)
        self.assertIn("[Stat]</span>&nbsp;Speed</td>", rendered)
        self.assertIn(">×3</td>", rendered)
        self.assertIn("Corner Adept", rendered)
        self.assertEqual(
            rendered.count("[White]</span>&nbsp;Corner Adept</td>"),
            1,
        )
        self.assertIn("<b>4★</b>", rendered)
        # 1 - (1 - 0.2298) × (1 - 0.1565) = 0.3503 : probabilité qu'au moins un
        # des deux porteurs de la branche fasse procer la skill sur la run.
        self.assertIn("×2 · 35.03%", rendered)
        self.assertIn("Tail Held High", rendered)
        self.assertIn("Unique One", rendered)
        self.assertIn("parent-marker", rendered)
        self.assertIn("class='spark-grid' width='100%'", rendered)
        self.assertIn("class='spark-owner' width='100%'", rendered)
        self.assertIn("class='spark-families' width='100%'", rendered)
        self.assertIn("class='spark-card' width='100%'", rendered)
        self.assertNotIn("class='spark-chip'", rendered)
        self.assertIn("class='aptitude-table' width='100%'", rendered)
        self.assertIn("class='aptitude-heading'", rendered)
        self.assertIn('width="24" height="24"', rendered)
        self.assertLess(rendered.index("Blue Sparks"), rendered.index("Pink Sparks"))
        self.assertLess(rendered.index("Pink Sparks"), rendered.index("Green Sparks"))
        self.assertLess(rendered.index("Green Sparks"), rendered.index("Other Sparks"))

    def test_detail_stylesheets_avoid_selectors_qt_silently_rejects(self) -> None:
        # Qt abandonne le reste d'une feuille de style dès qu'il rencontre un
        # sélecteur qu'il ne sait pas lire : une seule règle « td:nth-child »
        # suffisait à rendre muettes toutes les règles déclarées après elle.
        unsupported = ("nth-child", "nth-of-type", ":hover", "::", "~=", " > ", " + ")
        panels = [
            result_detail_html(
                {"score": 1.0, "parent_1": {"card_name": "A"}, "parent_2": {"card_name": "B"}},
                "pair",
                "fr",
            ),
            online_detail_html(
                {
                    "score": 1.0,
                    "fixed_parent": {"card_name": "A"},
                    "candidate": {"card_name": "B", "online": {"friend_code": "1"}},
                },
                "parent",
                "fr",
            ),
            transfer_detail_html({"card_name": "A", "status": "keep"}, "fr"),
        ]
        for panel in panels:
            for block in panel.split("<style>")[1:]:
                stylesheet = block.split("</style>")[0]
                for selector in unsupported:
                    with self.subTest(selector=selector):
                        self.assertNotIn(selector, stylesheet)

    def test_transfer_detail_explains_spark_protection_deficits(self) -> None:
        row = {
            "card_name": "Candidate",
            "status": "likely_keep",
            "reason_code": "protected_direct_future_gp_spark",
            "dominated_by": {
                "card_name": "Replacement",
                "mean_score_lead": 2.5,
                "worst_context_delta": 0.5,
            },
            "spark_protection": {
                "applied": True,
                "verdict_floor": "likely_keep",
                "reason_codes": [
                    "protected_direct_future_gp_spark",
                    "protected_important_skill_set",
                ],
                "deficits": [
                    {
                        "kind": "skill",
                        "name": "Nimble Navigator",
                        "candidate": {
                            "present": True,
                            "carrier_count": 2,
                            "total_stars": 5,
                            "neutral_probability": 0.267,
                            "direct": True,
                            "direct_total_stars": 3,
                            "white_generation_carrier_count": 2,
                            "direct_support_hint_card_count": 0,
                        },
                        "replacement": {
                            "present": True,
                            "carrier_count": 1,
                            "total_stars": 2,
                            "neutral_probability": 0.116,
                            "direct": False,
                        },
                    },
                    {
                        "kind": "package",
                        "label": "General backliner core",
                        "candidate_distinct_count": 3,
                        "replacement_distinct_count": 3,
                        "candidate_total_stars": 8,
                        "replacement_total_stars": 6,
                        "missing_skills": [],
                        "degraded_skills": ["ramp_up", "uma_stan"],
                    },
                ],
            },
        }

        rendered = transfer_detail_html(row, "en")

        self.assertIn("Spark heritage protection", rendered)
        self.assertIn("Nimble Navigator", rendered)
        self.assertIn("2 carrier(s)", rendered)
        self.assertIn("direct 3★", rendered)
        self.assertIn("generation ×2", rendered)
        self.assertIn("0 support card(s) with a direct hint", rendered)
        self.assertIn("General backliner core", rendered)
        self.assertIn("Reduced coverage: Ramp Up, Uma Stan", rendered)

    def test_detail_html_uses_qt_compatible_tables_for_spacing(self) -> None:
        row = {
            "score": 72.08,
            "parent_1": {"card_name": "Parent One"},
            "parent_2": {"card_name": "Parent Two"},
            "affinity": {"total": 293},
            "distance_viability": {"key": "ready_for_s", "tier": 4},
            "distance_s_summary": {
                "base_rank_label": "A",
                "initial_rank_label": "A",
                "probability_reach_s": 0.404,
            },
            "aptitude_summaries": {
                "surface": {
                    "base_rank_label": "B",
                    "initial_rank_label": "A",
                    "probability_reach_s": 0.35,
                },
            },
        }
        rendered = result_detail_html(row, "pair", "en", {"surface": "dirt"})
        self.assertIn("class='metric-card'", rendered)
        self.assertIn("Modern affinity", rendered)
        self.assertIn("class='affinity-summary'", rendered)
        self.assertIn("class='aptitude-name'", rendered)
        self.assertIn("class='metric-row' width='100%'", rendered)
        self.assertIn("class='affinity-summary' width='100%'", rendered)
        self.assertIn("class='component-table' width='99%'", rendered)
        self.assertNotIn("display:flex", rendered)
        self.assertNotIn("display:grid", rendered)

    def test_result_inspector_exists_before_sorting_can_emit_layout_changed(self) -> None:
        source = (
            PROJECT_DIR / "ui_qt" / "result_panes.py"
        ).read_text(encoding="utf-8")
        result_pane = source[
            source.index("class ResultPane") : source.index("class CardFilterDialog")
        ]
        self.assertLess(
            result_pane.index("self.detail = ResultInspector("),
            result_pane.index("self.model.layoutChanged.connect"),
        )
        self.assertIn("self.detail = ResultInspector(", result_pane)

    def test_online_parent_summary_uses_the_same_three_member_branch_totals(self) -> None:
        row = {
            "score": 81.0,
            "fixed_parent": {
                "card_name": "Local Parent",
                "sparks": [{"name": "Stamina", "stars": 3, "type": "blue_stat"}],
            },
            "candidate": {
                "card_name": "Remote Parent",
                "sparks": [{"name": "Power", "stars": 3, "type": "blue_stat"}],
                "online": {"friend_code": "123", "trainer_name": "Trainer"},
            },
            "lineage_preview": {
                "p1": {
                    "card_name": "Local Parent",
                    "sparks": [{"name": "Stamina", "stars": 3, "type": "blue_stat"}],
                },
                "p1-1": {
                    "card_name": "Local GP A",
                    "sparks": [{"name": "Stamina", "stars": 3, "type": "blue_stat"}],
                },
                "p1-2": {
                    "card_name": "Local GP B",
                    "sparks": [{"name": "Stamina", "stars": 3, "type": "blue_stat"}],
                },
                "p2": {
                    "card_name": "Remote Parent",
                    "sparks": [{"name": "Power", "stars": 3, "type": "blue_stat"}],
                },
            },
        }
        rendered = online_detail_html(row, "parent", "en")
        self.assertIn("Spark summary by parent", rendered)
        self.assertIn("<b>9★</b>", rendered)
        self.assertIn("[Stat]</span>&nbsp;Stamina</td>", rendered)
        self.assertIn(">×3</td>", rendered)
        self.assertIn("present on the direct parent", rendered)

    def test_qt_navigation_and_diagnostics_are_translated(self) -> None:
        sources = (
            "Vue d’ensemble",
            "Données locales",
            "Calcul du score global",
            "Sélectionne une ligne pour afficher le diagnostic.",
            "Recherche locale et uma.moe",
            "Grand-parent distant",
        )
        for source in sources:
            with self.subTest(source=source):
                self.assertNotEqual(translate_text(source, "en"), source)

    def test_optimizer_ui_uses_the_existing_backend_pipeline(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            master = root / "master.mdb"
            veterans = root / "data.json"
            master.touch()
            veterans.write_text("[]", encoding="utf-8")
            linked = SimpleNamespace(
                json_path=root / "veterans_legacy_linked.json",
                skills_catalog_path=root / "skills.json",
                race_factor_skills_path=root / "race_skills.json",
            )
            manual = SimpleNamespace(
                weights_path=root / "manual_skill_weights.json",
                course_weights_path=root / "course_skill_weights.json",
            )
            expected = object()
            request = OptimizationRequest(
                master_path=master,
                veterans_json_path=veterans,
                output_dir=root,
                ace_card_id=1001,
                future_parent_card_id=1002,
                surface="turf",
                distance="medium",
                style="pace_chaser",
                course_key="test_course",
                course_conditions={"weather": 1},
            )
            with (
                patch("uma_legacy_linker.application.link_veterans", return_value=linked) as link,
                patch("uma_legacy_linker.application.generate_manual_skill_weights", return_value=manual) as weights,
                patch("uma_legacy_linker.application.optimize_parents", return_value=expected) as optimise,
            ):
                result = run_optimization(
                    request,
                    logger=lambda _message: None,
                    progress=lambda _value, _message: None,
                )
            self.assertIs(result, expected)
            link.assert_called_once()
            weights.assert_called_once()
            self.assertEqual(optimise.call_args.kwargs["ace_card_id"], 1001)
            self.assertEqual(optimise.call_args.kwargs["course_key"], "test_course")
            self.assertEqual(optimise.call_args.kwargs["search_kind"], "all")
            self.assertEqual(
                optimise.call_args.kwargs["course_conditions"], {"weather": 1}
            )

    def test_parent_only_search_does_not_require_a_future_parent(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            master = root / "master.mdb"
            veterans = root / "data.json"
            master.touch()
            veterans.write_text("[]", encoding="utf-8")
            linked = SimpleNamespace(
                json_path=root / "veterans_legacy_linked.json",
                skills_catalog_path=root / "skills.json",
                race_factor_skills_path=root / "race_skills.json",
            )
            manual = SimpleNamespace(
                weights_path=root / "manual_skill_weights.json",
                course_weights_path=root / "course_skill_weights.json",
            )
            request = OptimizationRequest(
                master_path=master,
                veterans_json_path=veterans,
                output_dir=root,
                ace_card_id=1001,
                future_parent_card_id=0,
                surface="turf",
                distance="medium",
                style="pace_chaser",
                search_kind="branches",
            )
            progress = Mock()
            with (
                patch("uma_legacy_linker.application.link_veterans", return_value=linked),
                patch("uma_legacy_linker.application.generate_manual_skill_weights", return_value=manual),
                patch("uma_legacy_linker.application.optimize_parents", return_value=object()) as optimise,
            ):
                run_optimization(request, logger=Mock(), progress=progress)

            self.assertEqual(optimise.call_args.kwargs["search_kind"], "branches")
            self.assertEqual(optimise.call_args.kwargs["future_parent_card_id"], 0)
            progress.assert_any_call(70, "Classement des parents locaux…")

    def test_future_grandparent_search_still_requires_target_parent(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            master = root / "master.mdb"
            veterans = root / "data.json"
            master.touch()
            veterans.write_text("[]", encoding="utf-8")
            request = OptimizationRequest(
                master_path=master,
                veterans_json_path=veterans,
                output_dir=root,
                ace_card_id=1001,
                future_parent_card_id=0,
                surface="turf",
                distance="medium",
                style="pace_chaser",
                search_kind="future",
            )
            with self.assertRaisesRegex(OptimizerError, "parent à produire"):
                run_optimization(request, logger=Mock(), progress=Mock())

    def test_transfer_page_uses_existing_analysis_pipeline(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            master = root / "master.mdb"
            veterans = root / "data.json"
            master.touch()
            veterans.write_text("[]", encoding="utf-8")
            linked = SimpleNamespace(
                json_path=root / "linked.json",
                skills_catalog_path=root / "skills.json",
                race_factor_skills_path=root / "race.json",
            )
            manual = SimpleNamespace(
                weights_path=root / "weights.json",
                course_weights_path=root / "courses.json",
            )
            expected = object()
            request = TransferRequest(
                master,
                veterans,
                root,
                analysis_mode="exhaustive",
                include_upcoming_cm_context=False,
                upcoming_cm_limit=3,
                include_team_trials=True,
                include_generic_profiles=True,
            )
            with (
                patch("uma_legacy_linker.application.link_veterans", return_value=linked),
                patch("uma_legacy_linker.application.generate_manual_skill_weights", return_value=manual),
                patch("uma_legacy_linker.application.analyze_transfer_candidates", return_value=expected) as analyse,
            ):
                result = run_transfer_analysis(
                    request,
                    logger=lambda _message: None,
                    progress=lambda _value, _message: None,
                )
            self.assertIs(result, expected)
            self.assertEqual(analyse.call_args.args[1], linked.json_path)
            self.assertEqual(
                analyse.call_args.kwargs["course_weights_path"], manual.course_weights_path
            )
            active_config = read_json_object(
                analyse.call_args.kwargs["scoring_config_path"]
            )["transfer_helper"]
            self.assertEqual(active_config["analysis_mode"], "exhaustive")
            self.assertFalse(active_config["include_upcoming_cm_context"])
            self.assertEqual(active_config["upcoming_cm_limit"], 3)
            self.assertTrue(active_config["include_team_trials"])
            self.assertTrue(active_config["include_generic_profiles"])

    def test_online_parent_mode_reuses_exact_pair_ranker(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            master = root / "master.mdb"
            veterans = root / "data.json"
            response = root / "response.json"
            master.touch()
            veterans.write_text("[]", encoding="utf-8")
            response.write_text('{"records": []}', encoding="utf-8")
            linked = SimpleNamespace(
                json_path=root / "linked.json",
                skills_catalog_path=root / "skills.json",
                race_factor_skills_path=root / "race.json",
            )
            manual = SimpleNamespace(
                weights_path=root / "weights.json",
                course_weights_path=root / "courses.json",
            )
            expected = object()
            request = OnlineSearchRequest(
                search_mode="parent",
                master_path=master,
                veterans_json_path=veterans,
                output_dir=root,
                ace_card_id=1001,
                target_parent_card_id=None,
                fixed_local_id=None,
                automatic_pairs=True,
                local_pool_size=50,
                remote_pool_size=60,
                surface="turf",
                distance="medium",
                style="pace_chaser",
                use_import=True,
                response_path=response,
            )
            with (
                patch("uma_legacy_linker.application.link_veterans", return_value=linked),
                patch("uma_legacy_linker.application.generate_manual_skill_weights", return_value=manual),
                patch("uma_legacy_linker.application.generate_auto_uql", return_value=("", {"search_filters": {}})),
                patch("uma_legacy_linker.application.rank_online_parent_pairs", return_value=expected) as ranker,
            ):
                result = run_online_search(
                    request,
                    logger=lambda _message: None,
                    progress=lambda _value, _message: None,
                )
            self.assertIs(result, expected)
            self.assertEqual(ranker.call_args.kwargs["ace_card_id"], 1001)
            self.assertEqual(ranker.call_args.kwargs["local_pool_size"], 50)
            self.assertEqual(ranker.call_args.kwargs["remote_pool_size"], 60)

    def test_live_online_search_pushes_all_filters_before_planned_fetch(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            master = root / "master.mdb"
            veterans = root / "data.json"
            master.touch()
            veterans.write_text("[]", encoding="utf-8")
            linked_path = root / "linked.json"
            linked_path.write_text(
                json.dumps({"veterans": []}),
                encoding="utf-8",
            )
            linked = SimpleNamespace(
                json_path=linked_path,
                skills_catalog_path=root / "skills.json",
                race_factor_skills_path=root / "race.json",
            )
            manual = SimpleNamespace(
                weights_path=root / "weights.json",
                course_weights_path=root / "courses.json",
            )
            client = SimpleNamespace(
                documented_parent_card_filter_keys=lambda: {
                    "allowed": "main_parent_id",
                    "excluded": "exclude_main_parent_id",
                },
                search_many_planned=Mock(
                    return_value=(
                        {"items": []},
                        {"method": "GET", "path": "/api/v3/search"},
                    )
                ),
            )
            generated = {
                "search_filters": {
                    "optional_main_white_factors": [201900],
                    "min_white_count": 12,
                },
                "retrieval_plan": {
                    "cohorts": [
                        {
                            "name": "large",
                            "kind": "broad",
                            "share": 1.0,
                            "filters": {},
                        }
                    ]
                },
            }
            request = OnlineSearchRequest(
                search_mode="parent",
                master_path=master,
                veterans_json_path=veterans,
                output_dir=root,
                ace_card_id=1001,
                target_parent_card_id=None,
                fixed_local_id=None,
                automatic_pairs=True,
                local_pool_size=50,
                remote_pool_size=100,
                surface="turf",
                distance="medium",
                style="pace_chaser",
                lineage_blue_filter=("Stamina", 5),
                allowed_parent_card_ids=(2001,),
                excluded_parent_card_ids=(3001,),
                limit=2000,
            )
            expected = object()
            with (
                patch("uma_legacy_linker.application.link_veterans", return_value=linked),
                patch(
                    "uma_legacy_linker.application.generate_manual_skill_weights",
                    return_value=manual,
                ),
                patch(
                    "uma_legacy_linker.application.generate_auto_uql",
                    return_value=("", generated),
                ) as generate,
                patch(
                    "uma_legacy_linker.application.build_lineage_factor_api_filters",
                    return_value=(
                        {"blue_sparks": [205, 206, 207, 208, 209]},
                        {
                            "blue_sparks": {
                                "factor": "Stamina",
                                "minimum_stars": 5,
                            }
                        },
                    ),
                ),
                patch(
                    "uma_legacy_linker.application.UmaMoeApiClient",
                    return_value=client,
                ),
                patch(
                    "uma_legacy_linker.application.load_ace_options",
                    return_value=[
                        SimpleNamespace(card_id=1001, chara_id=1),
                        SimpleNamespace(card_id=2001, chara_id=2),
                        SimpleNamespace(card_id=3001, chara_id=3),
                        SimpleNamespace(card_id=3002, chara_id=3),
                    ],
                ),
                patch(
                    "uma_legacy_linker.application.rank_online_parent_pairs",
                    return_value=expected,
                ),
            ):
                result = run_online_search(
                    request,
                    logger=lambda _message: None,
                    progress=lambda _value, _message: None,
                )

            self.assertIs(result, expected)
            self.assertEqual(generate.call_args.kwargs["ace_card_id"], 1001)
            self.assertEqual(generate.call_args.kwargs["search_mode"], "parent")
            call = client.search_many_planned.call_args
            self.assertEqual(call.kwargs["desired_candidates"], 2000)
            self.assertEqual(
                call.kwargs["base_filters"],
                {
                    "optional_main_white_factors": [201900],
                    "min_white_count": 12,
                    "blue_sparks": [205, 206, 207, 208, 209],
                    "player_chara_id": 1,
                    "main_parent_id": [2],
                },
            )
            self.assertEqual(
                call.kwargs["retrieval_plan"],
                generated["retrieval_plan"],
            )

    def test_live_grandparent_search_adds_both_affinity_characters(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            master = root / "master.mdb"
            veterans = root / "data.json"
            master.touch()
            veterans.write_text("[]", encoding="utf-8")
            linked_path = root / "linked.json"
            linked_path.write_text(json.dumps({"veterans": []}), encoding="utf-8")
            linked = SimpleNamespace(
                json_path=linked_path,
                skills_catalog_path=root / "skills.json",
                race_factor_skills_path=root / "race.json",
            )
            manual = SimpleNamespace(
                weights_path=root / "weights.json",
                course_weights_path=root / "courses.json",
            )
            client = SimpleNamespace(
                search_many_planned=Mock(
                    return_value=(
                        {"items": []},
                        {"method": "GET", "path": "/api/v3/search"},
                    )
                )
            )
            request = OnlineSearchRequest(
                search_mode="grandparent",
                master_path=master,
                veterans_json_path=veterans,
                output_dir=root,
                ace_card_id=1001,
                target_parent_card_id=2002,
                fixed_local_id=None,
                automatic_pairs=True,
                local_pool_size=20,
                remote_pool_size=40,
                surface="turf",
                distance="medium",
                style="pace_chaser",
            )
            expected = object()
            with (
                patch(
                    "uma_legacy_linker.application._validated_online_request",
                    return_value={1001: 11, 2002: 22},
                ),
                patch("uma_legacy_linker.application.link_veterans", return_value=linked),
                patch(
                    "uma_legacy_linker.application.generate_manual_skill_weights",
                    return_value=manual,
                ),
                patch(
                    "uma_legacy_linker.application.generate_auto_uql",
                    return_value=("", {"search_filters": {}, "retrieval_plan": {}}),
                ),
                patch(
                    "uma_legacy_linker.application.build_lineage_factor_api_filters",
                    return_value=({}, {}),
                ),
                patch("uma_legacy_linker.application.UmaMoeApiClient", return_value=client),
                patch(
                    "uma_legacy_linker.application.rank_online_grandparent_pairs",
                    return_value=expected,
                ),
            ):
                result = run_online_search(
                    request,
                    logger=lambda _message: None,
                    progress=lambda _value, _message: None,
                )

            self.assertIs(result, expected)
            self.assertEqual(
                client.search_many_planned.call_args.kwargs["base_filters"],
                {"player_chara_id": 11, "player_chara_id_2": 22},
            )

    def test_fixed_gp_cannot_match_target_parent_character(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            master = root / "master.mdb"
            veterans = root / "data.json"
            response = root / "response.json"
            master.touch()
            veterans.write_text("[]", encoding="utf-8")
            response.write_text("{}", encoding="utf-8")
            request = OnlineSearchRequest(
                search_mode="grandparent",
                master_path=master,
                veterans_json_path=veterans,
                output_dir=root,
                ace_card_id=1001,
                target_parent_card_id=2002,
                fixed_local_id=77,
                automatic_pairs=False,
                local_pool_size=10,
                remote_pool_size=10,
                surface="turf",
                distance="medium",
                style="pace_chaser",
                use_import=True,
                response_path=response,
            )
            ace_options = [
                SimpleNamespace(card_id=1001, chara_id=1),
                SimpleNamespace(card_id=2002, chara_id=2),
            ]
            local = VeteranOption(77, 2999, 2, "Target", "Alt costume", 9000)
            with (
                patch("uma_legacy_linker.application.load_ace_options", return_value=ace_options),
                patch("uma_legacy_linker.application.load_local_veteran_options", return_value=[local]),
            ):
                with self.assertRaisesRegex(UmaMoeError, "même Uma"):
                    run_online_search(
                        request,
                        logger=lambda _message: None,
                        progress=lambda _value, _message: None,
                    )

    def test_semantic_theme_colours_have_readable_contrast(self) -> None:
        def channel(value: int) -> float:
            normalized = value / 255.0
            return normalized / 12.92 if normalized <= 0.04045 else ((normalized + 0.055) / 1.055) ** 2.4

        def luminance(colour: str) -> float:
            red, green, blue = (int(colour[index:index + 2], 16) for index in (1, 3, 5))
            return 0.2126 * channel(red) + 0.7152 * channel(green) + 0.0722 * channel(blue)

        def contrast(first: str, second: str) -> float:
            high, low = sorted((luminance(first), luminance(second)), reverse=True)
            return (high + 0.05) / (low + 0.05)

        for foreground in ("text", "muted"):
            with self.subTest(foreground=foreground):
                self.assertGreaterEqual(
                    contrast(COLORS[foreground], COLORS["background"]), 4.5
                )
        for foreground, background in (
            ("text", "surface"),
            ("muted", "surface"),
        ):
            self.assertGreaterEqual(
                contrast(COLORS[foreground], COLORS[background]), 4.5
            )
        self.assertGreaterEqual(
            contrast(COLORS["on_accent"], COLORS["accent"]), 4.5
        )
        for foreground in ("success", "warning", "danger", "info"):
            for background in ("surface", "raised"):
                with self.subTest(foreground=foreground, background=background):
                    self.assertGreaterEqual(
                        contrast(COLORS[foreground], COLORS[background]), 4.5
                    )
        for foreground in ("blue", "pink"):
            self.assertGreaterEqual(
                contrast(COLORS[foreground], COLORS["raised"]), 4.5
            )
        for spark_type, (background, _border, foreground) in SPARK_COLORS.items():
            with self.subTest(spark_type=spark_type):
                self.assertGreaterEqual(contrast(foreground, background), 4.5)
        ranks = json.loads((Path(__file__).resolve().parents[1] / "resources/rank-badges/couleurs.json").read_text())
        for rank, variants in ranks.items():
            with self.subTest(rank=rank):
                small = variants["clair_petit"]
                large = variants["clair_grand"]
                self.assertGreaterEqual(contrast(small["lettre"], small["plaque"]), 4.5)
                # The supplied metadata reports ratios rounded to one decimal.
                self.assertGreaterEqual(round(contrast(large["contour"], large["plaque"]), 1), 5.9)
        self.assertGreaterEqual(contrast("#171104", "#f3c85b"), 4.5)
        for foreground in ("cell_foreground", "name", "S", "A", "B", "C", "D", "other"):
            with self.subTest(aptitude=foreground):
                self.assertGreaterEqual(
                    contrast(
                        APTITUDE_COLORS[foreground],
                        APTITUDE_COLORS["cell_background"],
                    ),
                    4.3,
                )
        self.assertGreaterEqual(
            contrast(
                APTITUDE_COLORS["header_foreground"],
                APTITUDE_COLORS["header_background"],
            ),
            4.5,
        )

    def test_visible_qt_copy_has_an_english_translation(self) -> None:
        neutral = {
            "Transfer Helper", "Score", "Trainer", "Surface", "Distance", "Distance S",
            "Whites", "ID", "Copies", "Minimum pink", "Parent", "Parent 1", "Parent 2", "Local",
            "G1", "Points", "Aptitude", "Sparks", "Export", "Verdict", "base",
            "Support", "Spark", "Stats",
            "Fichier introuvable", "Profil par défaut actif", "Profil personnalisé actif",
        }
        missing: list[str] = []
        for path in (PROJECT_DIR / "ui_qt").glob("*.py"):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if not isinstance(node, ast.Call) or not node.args:
                    continue
                source = node.args[0]
                if not isinstance(source, ast.Constant) or not isinstance(source.value, str):
                    continue
                is_translation = (
                    isinstance(node.func, ast.Name) and node.func.id in {"t", "_t"}
                ) or (
                    isinstance(node.func, ast.Attribute) and node.func.attr == "t"
                )
                if not is_translation or source.value in neutral:
                    continue
                if any(character.isalpha() for character in source.value):
                    english = translate_text(source.value, "en")
                    if english == source.value:
                        if EXACT_EN.get(source.value) != source.value:
                            missing.append(f"{path.name}:{node.lineno}: {source.value}")
                    elif FRENCH_MARKERS.search(english):
                        # Partial fragment substitution: the exact key never
                        # matched (a straight/typographic apostrophe mismatch
                        # is the usual cause) and the copy stays French.
                        missing.append(
                            f"{path.name}:{node.lineno}: still French after "
                            f"translation: {english[:80]}"
                        )
        self.assertEqual(missing, [], "Missing Qt translations:\n" + "\n".join(missing))

    def test_online_retrieval_section_has_no_widget_overlap(self) -> None:
        from ui_qt.context import AppContext
        from ui_qt.layout_audit import _dispose_widget
        from ui_qt.online_options import OnlineRetrievalSection

        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as temp_dir:
            context = AppContext(SettingsStore(Path(temp_dir) / "config.json"))
            section = OnlineRetrievalSection(context)
            section.toggle.setChecked(True)
            section.resize(290, 660)
            section.show()
            app.processEvents()
            self.assertFalse(
                section.pink_label.geometry().intersects(section.pink_spin.geometry())
            )
            self.assertFalse(
                section.lineage_blue_combo.geometry().intersects(
                    section.lineage_blue_stars.geometry()
                )
            )
            self.assertFalse(
                section.lineage_pink_combo.geometry().intersects(
                    section.lineage_pink_stars.geometry()
                )
            )
            _dispose_widget(section, app)

    def test_gp_target_parent_aptitudes_render_in_inspector_and_html(self) -> None:
        from PySide6.QtWidgets import QFrame
        from ui_qt.context import AppContext
        from ui_qt.layout_audit import _dispose_widget
        from ui_qt.result_inspector import ResultInspector
        from uma_legacy_linker.parent_optimizer import compute_parent_training_aptitudes

        app = QApplication.instance() or QApplication([])
        target_parent = {
            "training_aptitudes": {
                "surface": {"turf": {"base_rank": 7}, "dirt": {"base_rank": 1}},
                "distance": {
                    "sprint": {"base_rank": 5},
                    "mile": {"base_rank": 7},
                    "medium": {"base_rank": 7},
                    "long": {"base_rank": 6},
                },
                "style": {
                    "front_runner": {"base_rank": 6},
                    "pace_chaser": {"base_rank": 7},
                    "late_surger": {"base_rank": 5},
                    "end_closer": {"base_rank": 3},
                },
            }
        }
        gp1 = {
            "card_id": 100101,
            "card_name": "GP1",
            "factors": {"by_type": {"red_aptitude": [{"name": "Long", "stars": 2}]}},
            "when_used_as_parent": {"grandparent_1": None, "grandparent_2": None},
        }
        gp2 = {
            "card_id": 100201,
            "card_name": "GP2",
            "factors": {
                "by_type": {"red_aptitude": [{"name": "Front Runner", "stars": 1}]}
            },
            "when_used_as_parent": {"grandparent_1": None, "grandparent_2": None},
        }
        aptitudes = compute_parent_training_aptitudes(target_parent, (gp1, gp2))
        row = {
            "score": 66.5,
            "fixed_grandparent": {"card_id": 100101, "card_name": "GP1"},
            "candidate": {
                "card_id": 100201,
                "card_name": "GP2",
                "online": {"friend_code": "123", "trainer_name": "Trainer"},
            },
            "final_parent_affinity": {
                "base": 80,
                "planned_g1_bonus": 18,
                "potential_total": 98,
                "common_g1_count": 3,
                "independent_training_aptitudes": aptitudes,
            },
            "parent_training_aptitudes": aptitudes,
            "race_affinity_plan": {},
            "components": {"blue": 50.0, "pink": 60.0, "white_skill": 70.0},
            "score_breakdown": {"components": {}},
        }
        profile = {"surface": "turf", "distance": "medium", "style": "front_runner"}
        rendered = online_detail_html(row, "grandparent", "en", profile)
        self.assertIn("Target parent aptitudes — Pink roll", rendered)
        self.assertIn("Front Runner", rendered)
        self.assertIn("Ace target", rendered)
        self.assertIn("Raised to A", rendered)
        self.assertIn("16.7%", rendered)
        self.assertIn("6 A aptitudes · 16.7% per Pink", rendered)

        with tempfile.TemporaryDirectory() as temp_dir:
            context = AppContext(SettingsStore(Path(temp_dir) / "config.json"))
            inspector = ResultInspector(
                context,
                lambda: row,
                lambda: "online_grandparent",
                lambda: profile,
            )
            inspector.resize(390, 800)
            inspector.setHtml(rendered)
            inspector.show()
            app.processEvents()
            table = inspector.findChild(QFrame, "parentAptitudeTable")
            self.assertIsNotNone(table)
            _dispose_widget(inspector, app)

        # Legacy payload lacking style still renders surface & distance gracefully.
        legacy_row = {
            "score": 55.0,
            "affinity_raw": 24,
            "g1_count": 4,
            "card_id": 100101,
            "card_name": "Legacy GP",
            "final_parent_affinity": {
                "independent_training_aptitudes": {
                    "surface": {
                        "turf": {"base_rank": 7, "initial_rank": 7, "base_rank_label": "A", "initial_rank_label": "A"}
                    },
                    "distance": {
                        "long": {"base_rank": 6, "initial_rank": 7, "base_rank_label": "B", "initial_rank_label": "A", "inherited_stars": 3}
                    },
                }
            },
        }
        future_html = result_detail_html(legacy_row, "future", "fr", profile)
        self.assertIn("Aptitudes du parent à entraîner", future_html)
        self.assertIn("50.0%", future_html)
        self.assertIn("Passée A", future_html)


if __name__ == "__main__":
    unittest.main()
