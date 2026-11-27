from __future__ import annotations

import json

import pytest

pytest.importorskip("PySide6")

from ui_qt.result_filter_bar import AddFilterDialog, ResultFilterBar, describe_criterion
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


ROWS = [_row(1, 3), _row(2, 5), _row(3, 9)]


def test_bar_filters_counts_and_persists() -> None:
    context = _Context()
    bar = ResultFilterBar(context, "ui_result_filters_branch", lambda: "branch")
    assert bar.apply(ROWS) == ROWS
    assert bar.count.isHidden()

    emitted = []
    bar.changed.connect(lambda: emitted.append(True))
    bar._set_criteria((SparkCriterion("blue_stat", "Stamina", 5),))
    assert emitted
    assert len(bar.apply(ROWS)) == 2
    assert bar.count.text() == "2 affichés sur 3"
    assert len(bar._chips) == 1 and bar._chips[0].text().startswith("Stamina ≥ 5★")
    stored = json.loads(context.store["ui_result_filters_branch"])
    assert stored[0]["min_stars"] == 5

    # A new bar for the same family restores the filters.
    again = ResultFilterBar(context, "ui_result_filters_branch", lambda: "branch")
    assert again.criteria == bar.criteria

    bar._chips[0].click()
    assert bar.criteria == ()
    assert bar.apply(ROWS) == ROWS


def test_dialog_previews_the_kept_rows() -> None:
    dialog = AddFilterDialog(_Context(), ROWS, "branch", ())
    dialog.stars.setValue(5)
    assert dialog.criterion() == SparkCriterion("blue_stat", "Stamina", 5, "total")
    assert dialog.preview.text() == "2 résultat(s) sur 3 avec ce filtre"
    # Single-branch families do not offer the "one branch" scope.
    assert [dialog.scope.itemData(i) for i in range(dialog.scope.count())] == ["total", "member"]
    dialog.tabs.setCurrentIndex(1)
    dialog.mode.setCurrentIndex(1)
    criterion = dialog.criterion()
    assert isinstance(criterion, CostumeCriterion) and criterion.exclude
    assert dialog.preview.text() == "2 résultat(s) sur 3 avec ce filtre"
    dialog.deleteLater()


def test_chip_text_is_short() -> None:
    t = _Context.t
    assert describe_criterion(SparkCriterion("blue_stat", "Stamina", 5, "branch"), "pair", t) == "Stamina ≥ 5★ · une branche"
    assert (
        describe_criterion(CostumeCriterion(1, "Taiki", "ancestor", "remote", True), "online_parent", t)
        == "Sans Taiki · Grands-parents · distant"
    )
