"""Compact filter bar over a loaded result table.

One line above each result table: a "Filter" button, one chip per active
criterion (click a chip to remove it), a "shown / total" counter and a
reset button.  Filtering is instantaneous: it reads the Sparks and costumes
already stored in each ranked row (``uma_legacy_linker.result_filters``) and
never recomputes scores.  Active filters are remembered per result family.
"""

from __future__ import annotations

import json
from typing import Any, Callable

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSpinBox,
    QTabWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from uma_legacy_linker.result_filters import (
    ONLINE_FAMILIES,
    CostumeCriterion,
    Criterion,
    SparkCriterion,
    criteria_from_payload,
    criteria_to_payload,
    filter_options,
    filter_rows,
)
from ui_qt.accessibility import describe_control
from ui_qt.components import FlowLayout, SearchableComboBox, ThemedComboBox, run_modal

SPARK_TYPE_LABELS = (
    ("blue_stat", "Blue"),
    ("red_aptitude", "Pink"),
    ("white_skill", "White"),
    ("white_race", "Race"),
    ("unique", "Unique"),
)
SINGLE_BRANCH_FAMILIES = frozenset({"branch", "future"})


def _family_generation_labels(family: str, t: Callable[[str], str]) -> dict[str, str]:
    if family in {"future", "online_grandparent"}:
        direct, ancestor = t("Candidats GP"), t("Parents des GP")
    else:
        direct, ancestor = t("Parents"), t("Grands-parents")
    return {"any": t("N’importe où"), "direct": direct, "ancestor": ancestor}


def describe_criterion(criterion: Criterion, family: str, t: Callable[[str], str]) -> str:
    """Short chip text, e.g. ``Stamina ≥ 5★`` or ``Sans Taiki · GP``."""

    if isinstance(criterion, SparkCriterion):
        text = f"{criterion.name} ≥ {criterion.min_stars}★"
        if criterion.scope == "branch" and family not in SINGLE_BRANCH_FAMILIES:
            text += f" · {t('une branche')}"
        elif criterion.scope == "member":
            text += f" · {t('une copie')}"
        return text
    label = criterion.label or f"#{criterion.card_id}"
    text = f"{t('Sans')} {label}" if criterion.exclude else label
    parts = []
    if criterion.generation != "any":
        parts.append(_family_generation_labels(family, t)[criterion.generation])
    if criterion.origin != "any":
        parts.append(t("distant") if criterion.origin == "remote" else t("local"))
    return text + (" · " + " · ".join(parts) if parts else "")


class AddFilterDialog(QDialog):
    """Pick one criterion, with a live count of the rows it would keep."""

    def __init__(
        self,
        context,
        rows: list[dict[str, Any]],
        family: str,
        active: tuple[Criterion, ...],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.context = context
        self.rows = rows
        self.family = family
        self.active = active
        t = context.t
        self.setWindowTitle(t("Ajouter un filtre"))
        self.setMinimumWidth(460)
        options = filter_options(rows, family)

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 12)
        root.setSpacing(10)
        self.tabs = QTabWidget()
        root.addWidget(self.tabs)

        spark_page = QWidget()
        spark_form = QFormLayout(spark_page)
        self.spark_combo = SearchableComboBox()
        type_label = dict(SPARK_TYPE_LABELS)
        type_order = {key: index for index, (key, _label) in enumerate(SPARK_TYPE_LABELS)}
        for (factor_type, name), best in sorted(
            options.sparks.items(),
            key=lambda item: (type_order.get(item[0][0], 9), item[0][1].casefold()),
        ):
            self.spark_combo.addItem(
                f"{name} · {type_label.get(factor_type, factor_type)}",
                (factor_type, name, best),
            )
        self.spark_combo.setCurrentIndex(0 if self.spark_combo.count() else -1)
        self.stars = QSpinBox()
        self.stars.setRange(1, 99)
        self.stars.setPrefix("≥ ")
        self.stars.setSuffix("★")
        self.stars.setValue(3)
        self.scope = ThemedComboBox()
        self.scope.addItem(t("Toute la lignée (somme)"), "total")
        if family not in SINGLE_BRANCH_FAMILIES:
            self.scope.addItem(t("Une même branche (parent + ses 2 parents)"), "branch")
        self.scope.addItem(t("Une seule copie"), "member")
        spark_form.addRow(t("Spark"), self.spark_combo)
        spark_form.addRow(t("Minimum"), self.stars)
        spark_form.addRow(t("Compté sur"), self.scope)
        self.tabs.addTab(spark_page, t("Spark"))

        costume_page = QWidget()
        costume_form = QFormLayout(costume_page)
        self.costume_combo = SearchableComboBox()
        for card_id, label, count in options.costumes:
            self.costume_combo.addItem(f"{label}  ({count})", (card_id, label))
        self.costume_combo.setCurrentIndex(0 if self.costume_combo.count() else -1)
        self.mode = ThemedComboBox()
        self.mode.addItem(t("Présent"), False)
        self.mode.addItem(t("Absent"), True)
        self.generation = ThemedComboBox()
        for key, label in _family_generation_labels(family, t).items():
            self.generation.addItem(label, key)
        self.origin = ThemedComboBox()
        self.origin.addItem(t("Local ou distant"), "any")
        self.origin.addItem(t("Local"), "local")
        self.origin.addItem(t("Distant"), "remote")
        costume_form.addRow(t("Costume"), self.costume_combo)
        costume_form.addRow(t("Condition"), self.mode)
        costume_form.addRow(t("Emplacement"), self.generation)
        if family in ONLINE_FAMILIES:
            costume_form.addRow(t("Origine"), self.origin)
        else:
            self.origin.hide()
        self.tabs.addTab(costume_page, t("Costume"))

        self.preview = QLabel("")
        self.preview.setObjectName("resultFilterCount")
        root.addWidget(self.preview)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        self.ok_button = buttons.button(QDialogButtonBox.StandardButton.Ok)
        self.ok_button.setText(t("Ajouter"))
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText(t("Annuler"))
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)

        for signal in (
            self.tabs.currentChanged,
            self.spark_combo.currentIndexChanged,
            self.stars.valueChanged,
            self.scope.currentIndexChanged,
            self.costume_combo.currentIndexChanged,
            self.mode.currentIndexChanged,
            self.generation.currentIndexChanged,
            self.origin.currentIndexChanged,
        ):
            signal.connect(self._update_preview)
        describe_control(self.spark_combo, t("Spark"), t("Rechercher une Spark…"))
        describe_control(self.costume_combo, t("Costume"), t("Rechercher un costume…"))
        self._update_preview()

    def criterion(self) -> Criterion | None:
        if self.tabs.currentIndex() == 0:
            data = self.spark_combo.currentData()
            if not data:
                return None
            factor_type, name, _best = data
            return SparkCriterion(
                factor_type, name, self.stars.value(), str(self.scope.currentData())
            )
        data = self.costume_combo.currentData()
        if not data:
            return None
        card_id, label = data
        return CostumeCriterion(
            int(card_id),
            str(label),
            str(self.generation.currentData()),
            str(self.origin.currentData()) if self.family in ONLINE_FAMILIES else "any",
            bool(self.mode.currentData()),
        )

    def _update_preview(self, *_args: object) -> None:
        criterion = self.criterion()
        if criterion is None:
            self.preview.setText(self.context.t("Choisis une valeur dans la liste."))
            self.ok_button.setEnabled(False)
            return
        kept = len(filter_rows(self.rows, self.family, (*self.active, criterion)))
        self.preview.setText(
            self.context.t("{kept} résultat(s) sur {total} avec ce filtre").format(
                kept=kept, total=len(self.rows)
            )
        )
        self.ok_button.setEnabled(True)


class ResultFilterBar(QWidget):
    """Filter button, active chips, shown/total counter and reset."""

    changed = Signal()

    def __init__(
        self,
        context,
        store_key: str,
        family_getter: Callable[[], str],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.context = context
        self.store_key = store_key
        self._family = family_getter
        self._rows: list[dict[str, Any]] = []
        try:
            stored = json.loads(context.store.get(store_key, "[]") or "[]")
        except (TypeError, ValueError):
            stored = []
        self.criteria: tuple[Criterion, ...] = criteria_from_payload(stored)

        self._flow = FlowLayout(self, spacing=6)
        self._flow.setContentsMargins(0, 0, 0, 0)
        self.add_button = QPushButton("")
        self.add_button.clicked.connect(self._add)
        self._flow.addWidget(self.add_button)
        self._chips: list[QToolButton] = []
        self.count = QLabel("")
        self.count.setObjectName("resultFilterCount")
        self.reset_button = QToolButton()
        self.reset_button.setAutoRaise(True)
        self.reset_button.clicked.connect(self.clear)
        self._flow.addWidget(self.count)
        self._flow.addWidget(self.reset_button)
        self.retranslate()

    # -- filtering --------------------------------------------------------
    def apply(self, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Remember the loaded rows and return those matching every chip."""

        self._rows = list(rows)
        kept = filter_rows(self._rows, self._family(), self.criteria)
        self._update_count(len(kept))
        return kept

    def _update_count(self, kept: int) -> None:
        total = len(self._rows)
        narrowed = bool(self.criteria)
        self.count.setVisible(narrowed)
        self.reset_button.setVisible(narrowed)
        self.count.setText(
            self.context.t("{kept} affichés sur {total}").format(kept=kept, total=total)
        )
        self.count.setProperty("narrowed", narrowed)
        self.count.style().unpolish(self.count)
        self.count.style().polish(self.count)
        if narrowed and kept == 0 and total:
            self.count.setToolTip(
                self.context.t(
                    "Aucun résultat ne passe ces filtres. Retire un filtre ou augmente "
                    "le nombre de résultats gardés, puis relance la recherche."
                )
            )
        else:
            self.count.setToolTip("")

    def _set_criteria(self, criteria: tuple[Criterion, ...]) -> None:
        self.criteria = criteria
        self.context.store.update(
            {self.store_key: json.dumps(criteria_to_payload(criteria), ensure_ascii=False)}
        )
        self._rebuild_chips()
        self.changed.emit()

    def clear(self) -> None:
        if self.criteria:
            self._set_criteria(())

    def _add(self) -> None:
        dialog = AddFilterDialog(
            self.context, self._rows, self._family(), self.criteria, self.window()
        )
        if run_modal(dialog) != QDialog.DialogCode.Accepted:
            return
        criterion = dialog.criterion()
        if criterion is None:
            return
        # A new Spark minimum replaces the previous one on the same Spark/scope.
        kept = tuple(
            existing
            for existing in self.criteria
            if not (
                isinstance(existing, SparkCriterion)
                and isinstance(criterion, SparkCriterion)
                and (existing.factor_type, existing.name.casefold(), existing.scope)
                == (criterion.factor_type, criterion.name.casefold(), criterion.scope)
            )
            and existing != criterion
        )
        self._set_criteria((*kept, criterion))

    def _remove(self, criterion: Criterion) -> None:
        self._set_criteria(tuple(item for item in self.criteria if item != criterion))

    # -- chips --------------------------------------------------------------
    def _rebuild_chips(self) -> None:
        while self._flow.count():
            self._flow.takeAt(0)
        for chip in self._chips:
            chip.hide()
            chip.deleteLater()
        self._chips = []
        family = self._family()
        self._flow.addWidget(self.add_button)
        for criterion in self.criteria:
            chip = QToolButton()
            chip.setObjectName("resultFilterChip")
            chip.setProperty("exclude", isinstance(criterion, CostumeCriterion) and criterion.exclude)
            chip.setCursor(Qt.CursorShape.PointingHandCursor)
            chip.setText(f"{describe_criterion(criterion, family, self.context.t)}  ×")
            chip.setToolTip(self.context.t("Retirer ce filtre"))
            describe_control(chip, chip.text(), self.context.t("Retirer ce filtre"))
            chip.clicked.connect(lambda _checked=False, item=criterion: self._remove(item))
            self._flow.addWidget(chip)
            self._chips.append(chip)
        self._flow.addWidget(self.count)
        self._flow.addWidget(self.reset_button)
        self._flow.invalidate()
        self.updateGeometry()
        self._update_count(len(filter_rows(self._rows, family, self.criteria)))

    def retranslate(self) -> None:
        t = self.context.t
        self.add_button.setText(t("+ Filtrer"))
        self.add_button.setToolTip(
            t("Filtre les résultats affichés par Spark ou par costume, sans relancer le calcul.")
        )
        self.reset_button.setText(t("Tout effacer"))
        describe_control(self.add_button, self.add_button.text(), self.add_button.toolTip())
        self._rebuild_chips()
