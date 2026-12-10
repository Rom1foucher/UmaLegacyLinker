from __future__ import annotations

import json

import pytest

pytest.importorskip("PySide6")

from ui_qt.result_filter_bar import (
    ResultFilterBar,
    _CostumeCriterionRow,
    _SparkCriterionRow,
    describe_criterion,
)
from uma_legacy_linker.result_filters import CostumeCriterion, SparkCriterion


class _Store(dict):
    def update(self, values=(), **kwargs):  # noqa: D401 - mimic the app store
        super().update(values, **kwargs)


class _Context:
    def __init__(self) -> None:
        self.store = _Store()
        self.language = "fr"

    @staticmethod
    def t(text: str) -> str:
        return text


def _row(card_id: int, stamina: int) -> dict:
    return {
        "lineage_preview": {
            "p1": {
                "card_id": card_id,
                "card_name": f"Card {card_id}",
                "sparks": [{"type": "blue_stat", "name": "Stamina", "stars": stamina}],
            }
        }
    }


def _rich_row(
    card_id: int,
    *,
    p1_sparks: list[tuple[str, str, int]],
    gp1_sparks: list[tuple[str, str, int]] | None = None,
    remote: bool = False,
) -> dict:
    preview: dict[str, dict] = {
        "p1": {
            "card_id": card_id,
            "card_name": f"Uma {card_id}",
            "sparks": [{"type": t, "name": n, "stars": s} for t, n, s in p1_sparks],
        }
    }
    if gp1_sparks:
        preview["p1-1"] = {
            "card_id": card_id + 100,
            "card_name": f"GP {card_id + 100}",
            "sparks": [{"type": t, "name": n, "stars": s} for t, n, s in gp1_sparks],
        }
    row: dict = {"lineage_preview": preview}
    if remote:
        row["candidate"] = {
            "card_id": card_id,
            "card_name": f"Uma {card_id}",
            "online": {"friend_code": "123"},
        }
        row["fixed_parent"] = {
            "card_id": card_id + 200,
            "card_name": f"Local {card_id}",
        }
    return row


ROWS = [_row(1, 3), _row(2, 5), _row(3, 9)]


def test_bar_filters_counts_and_persists() -> None:
    context = _Context()
    bar = ResultFilterBar(context, "ui_result_filters_branch", lambda: "branch")
    assert bar.apply(ROWS) == ROWS
    assert bar.count.isHidden()
    assert not bar.is_expanded()

    emitted = []
    bar.changed.connect(lambda: emitted.append(True))
    bar._set_criteria((SparkCriterion("blue_stat", "Stamina", 5),))
    assert emitted
    assert len(bar.apply(ROWS)) == 2
    assert bar.count.text() == "2 affichés sur 3"
    assert len(bar._chips) == 1
    assert bar._chips[0].text().startswith("Stamina ≥ 5★")
    stored = json.loads(context.store["ui_result_filters_branch"])
    assert stored[0]["min_stars"] == 5

    # Clicking the chip body expands the inline panel without removing the filter.
    bar._chips[0].main_button.click()
    assert bar.is_expanded()
    assert len(bar.criteria) == 1

    # A new bar for the same family restores the filters.
    again = ResultFilterBar(context, "ui_result_filters_branch", lambda: "branch")
    assert again.criteria == bar.criteria

    bar._chips[0].close_button.click()
    assert bar.criteria == ()
    assert bar.apply(ROWS) == ROWS


def test_blue_and_pink_pills_presets_live_stars_and_scopes() -> None:
    rows = [
        _rich_row(
            1,
            p1_sparks=[("blue_stat", "Stamina", 3), ("red_aptitude", "Turf", 3)],
            gp1_sparks=[("blue_stat", "Stamina", 3), ("red_aptitude", "Front Runner", 2)],
        ),
        _rich_row(
            2,
            p1_sparks=[("blue_stat", "Stamina", 2), ("red_aptitude", "Turf", 1)],
        ),
    ]
    family = "branch"
    bar = ResultFilterBar(_Context(), "ui_result_filters_branch", lambda: family)
    bar.apply(rows)
    bar.set_expanded(True)

    # Absent stats/aptitudes are disabled when rows are loaded; present ones are enabled.
    assert bar._blue_pills["Stamina"].isEnabled()
    assert not bar._blue_pills["Speed"].isEnabled()
    assert bar._pink_pills["Turf"].isEnabled()
    assert bar._pink_pills["Front Runner"].isEnabled()
    assert bar._pink_pills["Front Runner"].text() == "Front"
    assert not bar._pink_pills["Dirt"].isEnabled()

    # Clicking Stamina adds ≥3★ total live.
    bar._blue_pills["Stamina"].click()
    assert bar.criteria == (SparkCriterion("blue_stat", "Stamina", 3, "total"),)
    assert len(bar.apply(rows)) == 1
    assert bar._blue_pills["Stamina"].isChecked()

    row_widget = bar._row_widgets[bar.criteria[0]]
    assert isinstance(row_widget, _SparkCriterionRow)
    assert row_widget.preset_buttons[6].isEnabled()
    assert not row_widget.preset_buttons[9].isEnabled()
    assert list(row_widget.scope_buttons) == ["total", "member"]

    # Preset 6★ updates in-place without recreating the row widget.
    row_widget.preset_buttons[6].click()
    assert bar.criteria == (SparkCriterion("blue_stat", "Stamina", 6, "total"),)
    assert bar._row_widgets[bar.criteria[0]] is row_widget

    # Spinbox change also preserves widget identity.
    row_widget.stars.setValue(4)
    assert bar.criteria == (SparkCriterion("blue_stat", "Stamina", 4, "total"),)
    assert bar._row_widgets[bar.criteria[0]] is row_widget

    # Pink pill toggle works live and switching to pair exposes all 3 scopes on rebuild.
    bar._pink_pills["Front Runner"].click()
    assert any(
        isinstance(c, SparkCriterion) and c.factor_type == "red_aptitude" and c.name == "Front Runner"
        for c in bar.criteria
    )
    family = "pair"
    bar.retranslate()
    stamina_row = bar._row_widgets[SparkCriterion("blue_stat", "Stamina", 4, "total")]
    assert isinstance(stamina_row, _SparkCriterionRow)
    assert list(stamina_row.scope_buttons) == ["total", "branch", "member"]
    stamina_row.scope_buttons["member"].click()
    assert SparkCriterion("blue_stat", "Stamina", 3, "member") in bar.criteria

    # Unchecking Stamina pill removes it cleanly.
    bar._blue_pills["Stamina"].click()
    assert all(
        not (isinstance(c, SparkCriterion) and c.name == "Stamina") for c in bar.criteria
    )


def test_other_sparks_category_filter_and_add() -> None:
    rows = [
        _rich_row(
            1,
            p1_sparks=[
                ("white_skill", "Groundwork", 3),
                ("white_race", "Tenno Sho (Spring)", 2),
                ("unique", "Shooting Star", 2),
            ],
        )
    ]
    bar = ResultFilterBar(_Context(), "ui_result_filters_branch", lambda: "branch")
    bar.apply(rows)

    assert bar.other_spark_combo.count() == 3
    bar._category_buttons["white_skill"].click()
    assert bar.other_spark_combo.count() == 1
    assert "Groundwork" in bar.other_spark_combo.itemText(0)

    bar._category_buttons["unique"].click()
    assert bar.other_spark_combo.count() == 1
    assert "Shooting Star" in bar.other_spark_combo.itemText(0)

    bar.other_spark_combo.setCurrentIndex(0)
    bar.add_other_spark_button.click()
    assert bar.criteria == (SparkCriterion("unique", "Shooting Star", 2, "total"),)


def test_costumes_include_exclude_toggle_placement_and_online_origin() -> None:
    rows = [
        {
            "fixed_parent": {"card_id": 1001, "card_name": "Oguri"},
            "candidate": {
                "card_id": 1002,
                "card_name": "Taiki",
                "online": {"friend_code": "123"},
                "sparks": [{"type": "blue_stat", "name": "Power", "stars": 3}],
            },
        }
    ]
    bar = ResultFilterBar(_Context(), "ui_result_filters_online_parent", lambda: "online_parent")
    bar.apply(rows)

    taiki_idx = next(
        i for i in range(bar.costume_combo.count()) if bar.costume_combo.itemData(i)[0] == 1002
    )
    bar.costume_combo.setCurrentIndex(taiki_idx)
    bar.exclude_costume_button.click()

    expected = CostumeCriterion(1002, "Taiki", "any", "any", exclude=True)
    assert bar.criteria == (expected,)
    costume_row = bar._row_widgets[expected]
    assert isinstance(costume_row, _CostumeCriterionRow)
    assert not costume_row.origin.isHidden()

    costume_row.mode_button.click()
    flipped = CostumeCriterion(1002, "Taiki", "any", "any", exclude=False)
    assert bar.criteria == (flipped,)

    origin_idx = costume_row.origin.findData("remote")
    costume_row.origin.setCurrentIndex(origin_idx)
    assert bar.criteria == (CostumeCriterion(1002, "Taiki", "any", "remote", exclude=False),)


def test_retranslate_preserves_expanded_panel_and_active_row_widgets() -> None:
    bar = ResultFilterBar(_Context(), "ui_result_filters_branch", lambda: "branch")
    bar.apply(ROWS)
    bar.set_expanded(True)
    bar._blue_pills["Stamina"].click()
    row_before = bar._row_widgets[bar.criteria[0]]

    bar.retranslate()
    assert bar.is_expanded()
    assert bar._row_widgets[bar.criteria[0]] is row_before


def test_chip_text_is_short() -> None:
    t = _Context.t
    assert describe_criterion(SparkCriterion("blue_stat", "Stamina", 5, "branch"), "pair", t) == "Stamina ≥ 5★ · une branche"
    assert (
        describe_criterion(CostumeCriterion(1, "Taiki", "ancestor", "remote", True), "online_parent", t)
        == "Sans Taiki · Grands-parents · distant"
    )


def test_member_scope_caps_stars_at_three_and_expanded_panel_fits() -> None:
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    rows = [
        _rich_row(
            1,
            p1_sparks=[("blue_stat", "Stamina", 3), ("red_aptitude", "Medium", 3)],
            gp1_sparks=[("blue_stat", "Stamina", 6), ("white_skill", "Groundwork+", 2)],
            remote=True,
        )
    ]
    bar = ResultFilterBar(_Context(), "ui_result_filters_online_parent", lambda: "online_parent")
    bar.apply(rows)
    bar._set_criteria(
        (
            SparkCriterion("blue_stat", "Stamina", 6, "total"),
            SparkCriterion("red_aptitude", "Medium", 3, "branch"),
            SparkCriterion("white_skill", "Groundwork", 2, "member"),
            CostumeCriterion(1, "Special Week (Original)", "direct", "remote", False),
        )
    )
    bar.set_expanded(True)

    stamina_row = bar._row_widgets[SparkCriterion("blue_stat", "Stamina", 6, "total")]
    assert isinstance(stamina_row, _SparkCriterionRow)
    stamina_row.scope_buttons["member"].click()
    clamped = next(
        c for c in bar.criteria if isinstance(c, SparkCriterion) and c.name == "Stamina"
    )
    assert clamped == SparkCriterion("blue_stat", "Stamina", 3, "member")
    member_row = bar._row_widgets[clamped]
    assert isinstance(member_row, _SparkCriterionRow)
    assert member_row.stars.maximum() == 3
    assert member_row.preset_buttons[3].isEnabled()
    assert not member_row.preset_buttons[6].isEnabled()
    assert not member_row.preset_buttons[9].isEnabled()

    bar.resize(900, 520)
    bar.show()
    app.processEvents()
    assert bar._grid_columns == 2
    assert bar.scroll.widget().width() <= bar.scroll.viewport().width()

    bar.resize(700, 520)
    app.processEvents()
    assert bar._grid_columns == 1
    assert bar.scroll.widget().width() <= bar.scroll.viewport().width()

    bar.close()
    bar.deleteLater()
    app.processEvents()
