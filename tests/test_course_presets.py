from __future__ import annotations

import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from uma_legacy_linker.course_presets import (
    course_preset_conditions,
    load_course_preset_payload,
    normalize_racecourse_name,
    ordered_course_presets,
    racecourse_names_match,
    resolve_course_overrides_path,
)
from uma_legacy_linker.manual_weights import generate_manual_skill_weights
from uma_legacy_linker.transfer_helper import _build_profile_contexts


PROJECT_DIR = Path(__file__).resolve().parents[1]
DEFAULT_PRESETS = PROJECT_DIR / "resources" / "default_course_overrides.json"


class CoursePresetTests(unittest.TestCase):
    def test_stale_saved_path_falls_back_to_bundled_file(self) -> None:
        resolved = resolve_course_overrides_path(
            PROJECT_DIR / "old-install" / "default_course_overrides.json",
            DEFAULT_PRESETS,
        )
        self.assertEqual(resolved, DEFAULT_PRESETS.resolve())

    def test_valid_custom_file_has_priority(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            custom = Path(temp_dir) / "custom.json"
            custom.write_text('{"courses": {}}', encoding="utf-8")
            resolved = resolve_course_overrides_path(custom, DEFAULT_PRESETS)
            self.assertEqual(resolved, custom.resolve())

    def test_bundled_catalog_contains_all_expected_profiles(self) -> None:
        payload = load_course_preset_payload(DEFAULT_PRESETS)
        courses = payload["courses"]
        self.assertEqual(len(courses), 58)
        self.assertTrue(any(key.startswith("cm16_") for key in courses))
        self.assertTrue(any(key.startswith("cm46_") for key in courses))
        self.assertIn("team_trials_turf_long", courses)
        self.assertIn("team_trials_dirt_mile", courses)

    def test_display_order_prioritizes_future_cms_then_team_trials(self) -> None:
        payload = load_course_preset_payload(DEFAULT_PRESETS)
        ordered = ordered_course_presets(payload)
        keys = [key for key, _course in ordered]
        self.assertTrue(keys[0].startswith("cm21_"))
        self.assertTrue(keys[40].startswith("cm46_"))
        self.assertEqual(keys[41], "team_trials_turf_sprint")
        self.assertTrue(keys[-1].startswith("cm9_"))

    def test_exact_cm_conditions_are_canonical(self) -> None:
        payload = load_course_preset_payload(DEFAULT_PRESETS)
        course = next(
            course for key, course in payload["courses"].items() if key.startswith("cm22_")
        )
        self.assertEqual(
            course_preset_conditions(course),
            {
                "rotation": 2,
                "season": 4,
                "weather": 4,
                "ground_condition": 3,
            },
        )

    def test_ooi_preset_matches_ohi_mdb_label(self) -> None:
        self.assertEqual(normalize_racecourse_name("Ooi"), "ohi")
        self.assertEqual(normalize_racecourse_name("Ohi (10009)"), "ohi")
        self.assertTrue(racecourse_names_match("Ooi", "Ohi (10009)"))

    def test_transfer_helper_uses_permanent_archetypes_by_default(self) -> None:
        payload = load_course_preset_payload(DEFAULT_PRESETS)
        contexts = _build_profile_contexts(payload, include_course_presets=True)
        course_keys = list(dict.fromkeys(context.course_key for context in contexts))

        self.assertEqual(len(contexts), 18)
        self.assertEqual(course_keys, [None])
        self.assertEqual({context.scope for context in contexts}, {"permanent"})
        self.assertIn("permanent:turf:long:late_surger", {context.key for context in contexts})
        self.assertIn("permanent:dirt:sprint:front_runner", {context.key for context in contexts})
        self.assertFalse(any(context.style == "end_closer" for context in contexts))

    def test_generic_profiles_extend_baseline_without_repeating_styles(self) -> None:
        for mode, count in (("fast", 18), ("exhaustive", 24)):
            with self.subTest(mode=mode):
                contexts = _build_profile_contexts(
                    None, analysis_mode=mode, include_generic_profiles=True,
                )
                signatures = {(c.surface, c.distance, c.style) for c in contexts}
                self.assertEqual(len(contexts), count)
                self.assertEqual(len(signatures), count)
                extensions = [c for c in contexts if c.scope == "generic"]
                self.assertEqual(extensions, [])
                self.assertFalse(any(c.surface == "dirt" and c.distance in {"medium", "long"} for c in contexts))

    def test_generic_profiles_can_cover_all_combinations_without_baseline(self) -> None:
        contexts = _build_profile_contexts(
            None, analysis_mode="exhaustive", include_permanent_archetypes=False,
            include_generic_profiles=True,
        )
        self.assertEqual(len(contexts), 24)
        self.assertEqual({c.scope for c in contexts}, {"generic"})

    def test_legacy_team_trials_flag_does_not_duplicate_the_baseline(self) -> None:
        payload = load_course_preset_payload(DEFAULT_PRESETS)
        contexts = _build_profile_contexts(payload, analysis_mode="exhaustive", include_team_trials=True)
        self.assertEqual(len(contexts), 24)
        self.assertEqual({context.scope for context in contexts}, {"permanent"})

    def test_exact_courses_remain_separate_from_generic_profiles(self) -> None:
        payload = {"courses": {"cm99_turf_mile": {
            "category": "champions_meeting_upcoming", "sequence": 99,
            "profile": {"surface": "turf", "distance": "mile"},
            "global_event_window": {"start": "2030-06-01T00:00:00Z", "end": "2030-06-10T00:00:00Z"},
        }}}
        contexts = _build_profile_contexts(
            payload, analysis_mode="exhaustive", include_generic_profiles=True,
            include_upcoming_cm_context=True, as_of=datetime(2030, 5, 1, tzinfo=timezone.utc),
        )
        self.assertEqual(len(contexts), 28)
        self.assertEqual(sum(c.course_key is not None for c in contexts), 4)

    def test_dirt_medium_and_long_are_only_added_by_explicit_events(self) -> None:
        payload = {"courses": {f"cm{index}_dirt_{distance}": {
            "category": "champions_meeting_upcoming", "sequence": index,
            "profile": {"surface": "dirt", "distance": distance},
        } for index, distance in ((50, "medium"), (51, "long"))}}
        for baseline in (True, False):
            with self.subTest(baseline=baseline):
                contexts = _build_profile_contexts(
                    payload, analysis_mode="exhaustive", include_generic_profiles=True,
                    include_permanent_archetypes=baseline, include_upcoming_cm_context=True,
                    upcoming_cm_limit=2,
                )
                event_only = [c for c in contexts if c.surface == "dirt" and c.distance in {"medium", "long"}]
                self.assertEqual(len(event_only), 8)
                self.assertEqual({c.scope for c in event_only}, {"upcoming_cm"})
                self.assertTrue(all(c.course_key for c in event_only))
                self.assertEqual(len(contexts), 32)

    def test_upcoming_cm_is_optional_evidence_above_permanent_baseline(self) -> None:
        payload = load_course_preset_payload(DEFAULT_PRESETS)
        contexts = _build_profile_contexts(
            payload,
            include_course_presets=True,
            include_upcoming_cm_context=True,
            upcoming_cm_limit=1,
            as_of=datetime(2026, 11, 5, tzinfo=timezone.utc),
        )
        self.assertEqual(len(contexts), 21)
        self.assertEqual(sum(context.scope == "permanent" for context in contexts), 18)
        upcoming = [context for context in contexts if context.scope == "upcoming_cm"]
        self.assertEqual(len(upcoming), 3)
        self.assertTrue(all(context.course_key == "cm21_chukyo_1200_turf" for context in upcoming))


class ManualWeightsCourseMetadataTests(unittest.TestCase):
    def test_generated_course_weights_preserve_conditions_and_category(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            catalog = root / "skills.json"
            priorities = root / "priorities.json"
            courses = root / "courses.json"
            catalog.write_text(
                json.dumps(
                    {
                        "skills": [
                            {
                                "skill_id": 1,
                                "description": "test",
                                "white_spark": {
                                    "catalog_key": "test_skill",
                                    "spark_name": "Test Skill",
                                    "factor_group_id": 1,
                                    "factor_ids_by_stars": {"1": 1},
                                },
                                "profile_hints": {},
                            }
                        ]
                    }
                ),
                encoding="utf-8",
            )
            priorities.write_text(
                json.dumps({"default_weight": 0.1, "skills": {}}), encoding="utf-8"
            )
            courses.write_text(
                json.dumps(
                    {
                        "courses": {
                            "cm_test": {
                                "label": "CM Test",
                                "category": "champions_meeting_upcoming",
                                "sequence": 99,
                                "global_event_window": {
                                    "start": "2030-06-01T22:00:00Z",
                                    "end": "2030-06-07T21:59:59Z",
                                    "status": "estimated", "source": "https://uma.moe/timeline",
                                },
                                "profile": {"surface": "turf", "distance": "mile"},
                                "race": {"racecourse": "Tokyo"},
                                "conditions": {"rotation": 2, "season": [1, 5]},
                                "skills": {},
                            }
                        }
                    }
                ),
                encoding="utf-8",
            )
            result = generate_manual_skill_weights(
                catalog, priorities, root / "output", courses
            )
            generated = json.loads(result.course_weights_path.read_text(encoding="utf-8"))
            course = generated["courses"]["cm_test"]
            self.assertEqual(course["category"], "champions_meeting_upcoming")
            self.assertEqual(course["sequence"], 99)
            self.assertEqual(course["conditions"], {"rotation": 2, "season": [1, 5]})
            self.assertEqual(course["global_event_window"]["status"], "estimated")
            contexts = _build_profile_contexts(
                generated, include_permanent_archetypes=False, include_upcoming_cm_context=True,
                as_of=datetime(2030, 5, 1, tzinfo=timezone.utc),
            )
            self.assertEqual({context.course_key for context in contexts}, {"cm_test"})


if __name__ == "__main__":
    unittest.main()


class ExactCourseGreenTests(unittest.TestCase):
    """An exact-course rule beats the fixed course-condition (green) values."""

    def test_course_rule_overrides_fixed_green_value(self) -> None:
        from uma_legacy_linker import parent_optimizer as po

        atom = {"variable": "rotation", "operator": "==", "value": 1, "parsed": True,
                "category": "course_static", "raw": "rotation==1"}
        activation = {"precondition": {"or_groups": []}, "condition": {"or_groups": [[atom]]}}
        catalog = {"skills": [
            {"skill_id": 1, "activations": [activation], "white_spark": {"catalog_key": "right_handed"}},
            {"skill_id": 2, "activations": [activation], "white_spark": {"catalog_key": "right_handed_copy"}},
        ]}
        generic_cell = {"weight": 0.3}
        weights = {"skills": {key: {"weight_matrix": {"turf": {"medium": {"pace_chaser": generic_cell}}}}
                              for key in ("right_handed", "right_handed_copy")}}
        course_payload = {"courses": {"cm": {
            "profile": {"surface": "turf", "distance": "medium"},
            "style_weights": {"pace_chaser": {"skills": {
                "right_handed": {"weight": 0.9, "course_adjustments": [{"operation": "override"}]},
                "right_handed_copy": {"weight": 0.3, "course_adjustments": []},
            }}},
        }}}
        lookup, _, _ = po._selected_weight_lookup(
            weights, course_payload, catalog, "turf", "medium", "pace_chaser", "cm",
            {"rotation": {1}}, 0.12, {"rotation_right": 0.45}, {"rotation_right": "override"})
        self.assertEqual(lookup("right_handed"), 0.9)
        self.assertEqual(lookup("right_handed_copy"), 0.45)
