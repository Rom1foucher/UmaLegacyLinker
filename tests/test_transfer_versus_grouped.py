import os
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QLabel

from ui_qt.transfer_versus_grouped import (
    GroupedVersus, ImpactBar, ParentMarker, grouped_versus, versus_for,
)


def factor(kind, name, stars, group):
    return {"type": kind, "name": name, "stars": stars, "factor_group_id": group, "factor_id": group * 100 + stars}


def veteran(own, gp_a, gp_b):
    by_type = lambda items: {"by_type": {k: [f for f in items if f["type"] == k] for k in {f["type"] for f in items}}}
    return {"comparison_veteran": {"factors": by_type(own), "when_used_as_parent": {
        "grandparent_1": {"factors": by_type(gp_a)}, "grandparent_2": {"factors": by_type(gp_b)}}}}


LEFT = veteran([factor("blue_stat", "Stamina", 2, 2), factor("white_skill", "Uma Stan", 2, 20001),
                factor("white_race", "Arima Kinen", 3, 30001)],
               [factor("blue_stat", "Stamina", 1, 2), factor("white_skill", "Uma Stan", 3, 20001)],
               [factor("blue_stat", "Power", 3, 3), factor("white_skill", "Focus", 2, 20003)])
RIGHT = veteran([factor("blue_stat", "Wit", 2, 5), factor("white_skill", "Ramp Up", 3, 20002)],
                [factor("blue_stat", "Stamina", 3, 2), factor("white_skill", "Focus", 2, 20003)],
                [factor("blue_stat", "Stamina", 1, 2), factor("white_skill", "Uma Stan", 1, 20001)])


def rows(data):
    return data["top"] + data["more"]


class GroupedVersusModelTest(unittest.TestCase):
    def test_totals_and_own_stars_follow_uma_moe(self):
        stamina = next(r for r in rows(grouped_versus(LEFT, RIGHT, {}, None, None)) if r["name"] == "Stamina")
        self.assertEqual(stamina["left"], (3, 2))   # 2 own + 1 from GP A
        self.assertEqual(stamina["right"], (4, 0))  # carried by both GPs only

    def test_only_differences_are_listed_and_identical_ones_are_counted(self):
        data = grouped_versus(LEFT, RIGHT, {}, None, None)
        self.assertTrue(all(r["left"][0] != r["right"][0] for r in rows(data)))
        self.assertEqual(data["identical"], 1)  # Focus: 2 stars on both sides

    def test_rows_are_ranked_by_impact_and_capped(self):
        data = grouped_versus(LEFT, RIGHT, {}, None, None, top=2, more=1)
        impacts = [r["impact"] for r in rows(data)]
        self.assertEqual(impacts, sorted(impacts, reverse=True))
        self.assertLessEqual(len(data["top"]), 2)
        self.assertLessEqual(len(data["more"]), 1)

    def test_pinned_spark_comes_first_even_when_equal(self):
        data = grouped_versus(LEFT, RIGHT, {}, None, None, pinned=["Focus"])
        self.assertEqual(data["top"][0]["name"], "Focus")

    def test_asset_compares_own_stars_and_comes_first(self):
        data = grouped_versus(LEFT, RIGHT, {}, None, None, pinned=["Focus"], asset="Stamina")
        first = data["top"][0]
        self.assertEqual((first["name"], first["left"], first["right"]), ("Stamina", (2, 2), (0, 0)))
        self.assertEqual(first["impact"], 0.0)

    def test_future_gp_counts_only_own_stars(self):
        for row in rows(grouped_versus(LEFT, RIGHT, {}, None, None, "grandparent")):
            self.assertEqual(row["left"][0], row["left"][1])
            self.assertEqual(row["right"][0], row["right"][1])


class VersusForTest(unittest.TestCase):
    def test_selected_duel_context_overrides_candidate_default(self):
        candidate = dict(LEFT, transfer_reason={"roles": [
            {"role": "parent", "context_key": "front", "ace_index": 0}]})
        model = {"contexts": {
            "front": {"surface": "turf", "distance": "mile", "style": "front_runner"},
            "late": {"surface": "dirt", "distance": "long", "style": "late_surger"},
        }}
        with patch("ui_qt.transfer_versus_grouped.grouped_versus", return_value={}) as build:
            data = versus_for(candidate, RIGHT, model,
                              context=("grandparent", "late", 2, "shown"))
        self.assertEqual(data["context"]["profile"], "Dirt · Long · Late Surger")
        self.assertEqual(data["context"]["role"], "grandparent")
        self.assertEqual(build.call_args.args[3:6], ("late", 2, "grandparent"))

    def test_roleless_duel_does_not_infer_an_unrelated_candidate_profile(self):
        candidate = dict(LEFT, transfer_reason={"roles": [
            {"role": "grandparent", "context_key": "unrelated", "ace_index": 0}]})
        data = versus_for(candidate, RIGHT, {}, use_candidate_context=False)
        self.assertIsNone(data["context"]["key"])
        self.assertEqual(data["context"]["origin"], "none")
        self.assertEqual(data["role"], "parent")
        stamina = next(row for row in rows(data) if row["name"] == "Stamina")
        self.assertEqual(stamina["left"], (3, 2))

    def test_header_role_always_matches_the_numbers(self):
        candidate = dict(LEFT, transfer_reason={"roles": []},
                         best_grandparent_context={"context_key": "k", "ace_card_id": 7})
        model = {"contexts": {"k": {"aces": [{"card_id": 7}], "surface": "turf", "distance": "long",
                                    "style": "end_closer"}}}
        data = versus_for(candidate, RIGHT, model)
        self.assertEqual(data["context"]["role"], data["role"])
        self.assertEqual(data["context"]["profile"], "Turf · Long · End Closer")


class GroupedVersusWidgetTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def build(self):
        widget = GroupedVersus(grouped_versus(LEFT, RIGHT, {}, None, None), "A", "B")
        widget.resize(760, 400)
        widget.show()
        self.app.processEvents()
        return widget

    def test_no_wrapping_values_or_names(self):
        widget = self.build()
        labels = [l for l in widget.findChildren(QLabel) if l.objectName() in {"sparkName", "sparkValue"}]
        self.assertTrue(labels)
        self.assertFalse(any(l.wordWrap() for l in labels))

    def test_spark_names_share_one_column(self):
        widget = self.build()
        cells = []
        for label in widget.findChildren(QLabel, "sparkName"):
            parent = label.parentWidget()
            cells.append(parent if parent.objectName() == "sparkNameBox" else label)
        centers = {cell.mapTo(widget, cell.rect().center()).x() for cell in cells}
        self.assertLessEqual(max(centers) - min(centers), 2)

    def test_one_impact_bar_per_differing_row(self):
        widget = self.build()
        self.assertEqual(len(widget.findChildren(ImpactBar)), len(rows(grouped_versus(LEFT, RIGHT, {}, None, None))))

    def test_direct_parent_stars_have_an_icon_without_an_explanatory_footer(self):
        widget = self.build()
        markers = widget.findChildren(ParentMarker)
        self.assertTrue(markers)
        self.assertTrue(all(marker.accessibleName() == "Parent" for marker in markers))
        labels = [label.text() for label in widget.findChildren(QLabel)]
        self.assertFalse(any("uma.moe" in label for label in labels))


if __name__ == "__main__":
    unittest.main()
