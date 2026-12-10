from __future__ import annotations

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest

pytest.importorskip("PySide6")

from PySide6.QtWidgets import QApplication, QToolButton

from ui_qt.context import AppContext
from ui_qt.layout_audit import _dispose_widget
from ui_qt.pages_weights import WeightsPage
from ui_qt.search_skill_bar import (
    SearchSkillAdjustmentsBar,
    SearchSkillAdjustmentsDialog,
)
from uma_legacy_linker.application import SettingsStore, default_skill_priorities_path


class SearchSkillBarAndWeightsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.application = QApplication.instance() or QApplication([])

    def test_bar_shows_compact_trigger_orders_split_chips_and_isolates_transfer(self) -> None:
        with TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            store_path = root / "config.json"
            context = AppContext(SettingsStore(store_path))
            bar = SearchSkillAdjustmentsBar(context)
            bar.set_catalog(
                [
                    ("groundwork", "Groundwork"),
                    ("slick_surge", "Slick Surge"),
                    ("uma_stan", "Uma Stan"),
                    ("focus", "Focus"),
                    ("professor", "Professor"),
                ]
            )

            # Idle bar stays compact: single button, no hidden reset/rerank.
            self.assertEqual(bar.edit_button.text(), "+ White skills")
            self.assertEqual(bar._chips, [])
            self.assertTrue(bar.reset_button.isHidden())
            self.assertTrue(bar.rerank_button.isHidden())

            emitted: list[tuple[tuple[str, str], ...]] = []
            rerank_calls: list[bool] = []
            bar.changed.connect(
                lambda adjustments: (
                    emitted.append(adjustments),
                    context.update_lineage(search_skill_adjustments=adjustments),
                )
            )
            bar.rerank_requested.connect(lambda: rerank_calls.append(True))

            baseline_search_fp = context.family_fingerprint("pairs")
            baseline_transfer_fp = context.transfer_fingerprint(
                {"include_upcoming_cm_context": True}
            )

            bar.set_skill_mode("slick_surge", "reduce")
            bar.set_skill_mode("focus", "ignore")
            bar.set_skill_mode("uma_stan", "priority")
            bar.set_skill_mode("professor", "boost")
            bar.set_skill_mode("groundwork", "build_defining")

            chip_labels = [
                chip.findChild(QToolButton, "searchSkillChipMain").text()
                for chip in bar._chips
            ]
            self.assertEqual(
                chip_labels,
                [
                    "★ Groundwork",
                    "↑↑ Uma Stan",
                    "↑ Professor",
                    "↓ Slick Surge",
                    "✕ Focus",
                ],
            )
            self.assertFalse(bar.reset_button.isHidden())

            # Search fingerprint tracks changes; Transfer Helper fingerprint stays untouched.
            self.assertNotEqual(
                context.family_fingerprint("pairs"), baseline_search_fp
            )
            self.assertEqual(
                context.transfer_fingerprint({"include_upcoming_cm_context": True}),
                baseline_transfer_fp,
            )

            # Switching mode via set_skill_mode updates the chip in place.
            bar.set_skill_mode("professor", "priority")
            self.assertEqual(dict(bar.adjustments())["professor"], "priority")

            # Rerank button emits when active.
            bar.set_rerank_available(True)
            self.assertFalse(bar.rerank_button.isHidden())
            bar.rerank_button.click()
            self.assertEqual(rerank_calls, [True])

            # Long-term persistence across a fresh AppContext reload.
            reloaded = AppContext(SettingsStore(store_path))
            self.assertEqual(
                dict(reloaded.lineage_state().search_skill_adjustments),
                dict(bar.adjustments()),
            )

            # Clicking chip close button removes only that skill; reset clears all.
            first_close = bar._chips[0].findChild(QToolButton, "searchSkillChipClose")
            first_close.click()
            self.assertNotIn("groundwork", dict(bar.adjustments()))
            bar.reset_button.click()
            self.assertEqual(bar.adjustments(), ())
            self.assertTrue(bar.reset_button.isHidden())
            self.assertTrue(emitted)

            _dispose_widget(bar, self.application)

    def test_context_migrates_legacy_boost_reduce_store_keys(self) -> None:
        with TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            store = SettingsStore(root / "config.json")
            store.update(
                {
                    "search_boosted_skills": '["groundwork"]',
                    "search_reduced_skills": '["slick_surge"]',
                }
            )
            context = AppContext(store)
            self.assertEqual(
                context.lineage_state().search_skill_adjustments,
                (("groundwork", "boost"), ("slick_surge", "reduce")),
            )

    def test_dialog_searches_filters_and_updates_six_segment_modes(self) -> None:
        with TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            context = AppContext(SettingsStore(root / "config.json"))
            catalog = [
                ("groundwork", "Groundwork"),
                ("slick_surge", "Slick Surge"),
                ("uma_stan", "Uma Stan"),
            ]
            dialog = SearchSkillAdjustmentsDialog(
                context, catalog, {"slick_surge": "reduce"}
            )
            self.assertEqual(dialog.skill_list.count(), 3)
            self.assertEqual(dialog.summary_label.text(), "1 skill(s) ajusté(s)")

            # Live search selects Groundwork automatically.
            dialog.search.setText("ground")
            self.assertEqual(dialog.skill_list.count(), 1)
            self.assertEqual(dialog.selected_label.text(), "Groundwork")

            # Choosing Build-defining updates draft, explanation, and summary.
            dialog.mode_buttons["build_defining"].click()
            self.assertEqual(
                dict(dialog.adjustments()),
                {"groundwork": "build_defining", "slick_surge": "reduce"},
            )
            self.assertIn("linéairement", dialog.mode_explanation.text())
            self.assertEqual(dialog.summary_label.text(), "2 skill(s) ajusté(s)")

            # Adjusted-only filter works cleanly alongside clear search.
            dialog.search.clear()
            dialog.adjusted_only.setChecked(True)
            self.assertEqual(dialog.skill_list.count(), 2)

            # Clear resets draft and disables clear button.
            dialog.clear_button.click()
            self.assertEqual(dialog.adjustments(), ())
            self.assertFalse(dialog.clear_button.isEnabled())
            self.assertEqual(dialog.summary_label.text(), "Aucun skill ajusté")

            _dispose_widget(dialog, self.application)

    def test_weights_page_removes_full_copy_and_warns_outside_collapsed_section(self) -> None:
        with TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            context = AppContext(SettingsStore(root / "config.json"))
            weights = WeightsPage(context)

            self.assertFalse(hasattr(weights, "create_priority_button"))
            self.assertFalse(hasattr(weights, "create_priority_copy"))
            self.assertFalse(weights.priorities.toggle.isChecked())
            self.assertTrue(weights.priority_warning_frame.isHidden())

            # Configure a full copy of the bundled priorities.
            full_copy = root / "full_copy.json"
            bundled = json.loads(
                default_skill_priorities_path().read_text(encoding="utf-8-sig")
            )
            bundled["generator"]["snapshot_version"] = "old-snapshot"
            full_copy.write_text(json.dumps(bundled), encoding="utf-8")

            weights.priority_picker.set_text(str(full_copy))
            weights.priority_picker.path_changed.emit(str(full_copy))

            self.assertFalse(weights.priority_warning_frame.isHidden())
            self.assertIn("copie", weights.priority_warning_label.text().lower())

            # Clicking the one-click revert button clears config without deleting the file.
            weights.priority_warning_reset_button.click()
            self.assertEqual(context.lineage_state().skill_priorities_path, "")
            self.assertTrue(weights.priority_warning_frame.isHidden())
            self.assertTrue(full_copy.is_file())

            # A partial custom file still shows a visible deprecation banner.
            partial = root / "partial.json"
            partial.write_text(
                json.dumps({"skills": {"groundwork": {"base": 1.1}}}),
                encoding="utf-8",
            )
            weights.priority_picker.set_text(str(partial))
            weights.priority_picker.path_changed.emit(str(partial))
            self.assertFalse(weights.priority_warning_frame.isHidden())
            self.assertIn("déprécié", weights.priority_warning_label.text().lower())

            _dispose_widget(weights, self.application)

    def test_online_retrieval_fingerprint_ignores_white_adjustments_and_scoring(self) -> None:
        with TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            context = AppContext(SettingsStore(root / "config.json"))
            context.update_lineage(
                ace_card_id=100101,
                future_parent_card_id=100201,
                surface="turf",
                distance="medium",
                style="pace_chaser",
            )
            fp_parent = context.online_retrieval_fingerprint("online_parent")
            fp_gp = context.online_retrieval_fingerprint("online_gp")

            # White adjustments and custom scoring do not invalidate the fetched uma.moe pool.
            context.update_lineage(
                search_skill_adjustments=(("groundwork", "priority"),),
                use_custom_scoring=True,
                top_n=100,
            )
            self.assertEqual(context.online_retrieval_fingerprint("online_parent"), fp_parent)
            self.assertEqual(context.online_retrieval_fingerprint("online_gp"), fp_gp)

            # Target parent change invalidates GP retrieval, not parent retrieval.
            context.update_lineage(future_parent_card_id=100301)
            self.assertEqual(context.online_retrieval_fingerprint("online_parent"), fp_parent)
            self.assertNotEqual(context.online_retrieval_fingerprint("online_gp"), fp_gp)

            # Distance or Ace change invalidates both.
            context.update_lineage(distance="mile")
            self.assertNotEqual(context.online_retrieval_fingerprint("online_parent"), fp_parent)


if __name__ == "__main__":
    unittest.main()
