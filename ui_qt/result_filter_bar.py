"""Inline collapsible uma.moe-style filter bar over a loaded result table.

One compact header bar sits directly above each result table with a toggle
button ("Filtres"), color-coded split chips for every active criterion (click the
chip label to open/adjust, click "×" to remove immediately), a "shown / total"
counter, and a reset button.  Expanding the toggle reveals a live 2×2 panel
inspired by uma.moe: Blue Sparks, Pink Sparks, White / Race / Unique Sparks, and
Costumes.  Every change applies instantaneously in memory over the ranked rows
without recomputing scores, and active filters persist per result family.
"""

from __future__ import annotations

import json
from typing import Any, Callable

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtWidgets import (
    QButtonGroup,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from ui_qt.accessibility import describe_control
from ui_qt.components import FlowLayout, SearchableComboBox, ThemedComboBox
from uma_legacy_linker.result_filters import (
    ONLINE_FAMILIES,
    CostumeCriterion,
    Criterion,
    FilterOptions,
    SparkCriterion,
    criteria_from_payload,
    criteria_to_payload,
    filter_options,
    filter_rows,
)

SPARK_TYPE_LABELS = (
    ("blue_stat", "Blue"),
    ("red_aptitude", "Pink"),
    ("white_skill", "White"),
    ("white_race", "Race"),
    ("unique", "Unique"),
)
SINGLE_BRANCH_FAMILIES = frozenset({"branch", "future"})

BLUE_SPARK_NAMES = ("Speed", "Stamina", "Power", "Guts", "Wit")
PINK_SPARK_GROUPS = (
    ("Turf", "Dirt"),
    ("Sprint", "Mile", "Medium", "Long"),
    ("Front Runner", "Pace Chaser", "Late Surger", "End Closer"),
)
PINK_SPARK_NAMES = tuple(name for group in PINK_SPARK_GROUPS for name in group)
PINK_SHORT_LABELS = {
    "Front Runner": "Front",
    "Pace Chaser": "Pace",
    "Late Surger": "Late",
    "End Closer": "End",
}
OTHER_SPARK_TYPES = ("white_skill", "white_race", "unique")
STAR_PRESETS = (3, 6, 9)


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


def _repolish(widget: QWidget) -> None:
    style = widget.style()
    style.unpolish(widget)
    style.polish(widget)


def _scope_options(family: str, t: Callable[[str], str]) -> tuple[tuple[str, str, str], ...]:
    options: list[tuple[str, str, str]] = [
        ("total", t("Lignée"), t("Toute la lignée (somme)")),
    ]
    if family not in SINGLE_BRANCH_FAMILIES:
        options.append(("branch", t("Branche"), t("Une même branche (parent + ses 2 parents)")))
    options.append(("member", t("Copie"), t("Une seule copie")))
    return tuple(options)


def _best_stars(options: FilterOptions, factor_type: str, name: str) -> int:
    direct = options.sparks.get((factor_type, name))
    if direct is not None:
        return int(direct)
    folded = name.casefold()
    for (opt_type, opt_name), stars in options.sparks.items():
        if opt_type == factor_type and opt_name.casefold() == folded:
            return int(stars)
    return 0


class _CappedScrollArea(QScrollArea):
    """Frameless scroll container that hugs its content up to ``max_height``."""

    def __init__(self, max_height: int = 310, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._max_height = max_height
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Maximum)
        self.setMaximumHeight(max_height)

    def sizeHint(self) -> QSize:  # noqa: N802
        base = super().sizeHint()
        inner = self.widget()
        if inner is None:
            return base
        width = self.viewport().width()
        if width > 0 and inner.hasHeightForWidth():
            content_h = inner.heightForWidth(width)
        else:
            content_h = inner.sizeHint().height()
        height = min(self._max_height, max(80, content_h + 4))
        return QSize(max(base.width(), inner.sizeHint().width()), height)

    def minimumSizeHint(self) -> QSize:  # noqa: N802
        hint = self.sizeHint()
        return QSize(0, min(hint.height(), self._max_height))


class _FilterChip(QFrame):
    """Split chip: click label to open/adjust the panel, click × to remove."""

    def __init__(
        self,
        criterion: Criterion,
        family: str,
        t: Callable[[str], str],
        on_open: Callable[[], None],
        on_remove: Callable[[], None],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        spark_type = criterion.factor_type if isinstance(criterion, SparkCriterion) else "costume"
        exclude = isinstance(criterion, CostumeCriterion) and criterion.exclude
        self.setObjectName("resultFilterChip")
        self.setProperty("sparkType", spark_type)
        self.setProperty("exclude", exclude)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        label = describe_criterion(criterion, family, t)
        self.main_button = QToolButton()
        self.main_button.setObjectName("resultFilterChipMain")
        self.main_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.main_button.setText(label)
        self.main_button.setToolTip(t("Modifier ce filtre"))
        describe_control(self.main_button, label, self.main_button.toolTip())
        self.main_button.clicked.connect(lambda _checked=False: on_open())

        self.close_button = QToolButton()
        self.close_button.setObjectName("resultFilterChipClose")
        self.close_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.close_button.setText("×")
        self.close_button.setToolTip(t("Retirer ce filtre"))
        describe_control(
            self.close_button,
            f"{t('Retirer ce filtre')} · {label}",
            self.close_button.toolTip(),
        )
        self.close_button.clicked.connect(lambda _checked=False: on_remove())

        layout.addWidget(self.main_button)
        layout.addWidget(self.close_button)

    def text(self) -> str:
        return self.main_button.text()


class _SparkCriterionRow(QFrame):
    """Inline live controls (★ stepper, quick presets, scope, ×) for one Spark filter."""

    def __init__(
        self,
        criterion: SparkCriterion,
        best: int,
        family: str,
        t: Callable[[str], str],
        on_update: Callable[[SparkCriterion, SparkCriterion], None],
        on_remove: Callable[[SparkCriterion], None],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.criterion = criterion
        self._best = best
        self._family = family
        self._t = t
        self._on_update = on_update
        self._on_remove = on_remove
        self._updating = False

        self.setObjectName("resultFilterActiveRow")
        self.setProperty("sparkType", criterion.factor_type)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(8, 5, 6, 5)
        outer.setSpacing(4)

        top_row = QHBoxLayout()
        top_row.setContentsMargins(0, 0, 0, 0)
        top_row.setSpacing(6)

        if criterion.factor_type in OTHER_SPARK_TYPES:
            type_text = dict(SPARK_TYPE_LABELS).get(criterion.factor_type, criterion.factor_type)
            badge = QLabel(type_text)
            badge.setObjectName("filterTypeBadge")
            badge.setProperty("sparkType", criterion.factor_type)
            top_row.addWidget(badge)

        self.name_label = QLabel(criterion.name)
        self.name_label.setObjectName("filterRowName")
        self.name_label.setMinimumWidth(0)
        self.name_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.name_label.setToolTip(
            f"{criterion.name} · max {best}★" if best > 0 else criterion.name
        )
        top_row.addWidget(self.name_label, 1)

        self.stars = QSpinBox()
        self.stars.setPrefix("≥ ")
        self.stars.setSuffix("★")
        self.stars.setMinimumWidth(74)
        self.stars.setRange(1, max(best, 18, criterion.min_stars))
        self.stars.setValue(criterion.min_stars)
        describe_control(self.stars, f"{criterion.name} ★", t("Étoiles minimales"))
        self.stars.valueChanged.connect(self._stars_changed)
        top_row.addWidget(self.stars)

        self.remove_button = QToolButton()
        self.remove_button.setObjectName("resultFilterRowRemove")
        self.remove_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.remove_button.setText("×")
        self.remove_button.setToolTip(t("Retirer ce filtre"))
        describe_control(
            self.remove_button,
            f"{t('Retirer ce filtre')} · {criterion.name}",
            self.remove_button.toolTip(),
        )
        self.remove_button.clicked.connect(lambda _checked=False: self._on_remove(self.criterion))
        top_row.addWidget(self.remove_button)
        outer.addLayout(top_row)

        bottom_row = QHBoxLayout()
        bottom_row.setContentsMargins(0, 0, 0, 0)
        bottom_row.setSpacing(6)

        self.preset_buttons: dict[int, QToolButton] = {}
        if criterion.factor_type in ("blue_stat", "red_aptitude"):
            for value in STAR_PRESETS:
                button = QToolButton()
                button.setObjectName("filterStarPreset")
                button.setCheckable(True)
                button.setCursor(Qt.CursorShape.PointingHandCursor)
                button.setText(f"{value}★")
                button.setToolTip(f"{criterion.name} ≥ {value}★")
                describe_control(button, f"{criterion.name} ≥ {value}★", button.toolTip())
                button.clicked.connect(
                    lambda _checked=False, target=value: self._preset_clicked(target)
                )
                bottom_row.addWidget(button)
                self.preset_buttons[value] = button
        bottom_row.addStretch(1)

        self.scope_frame = QFrame()
        self.scope_frame.setObjectName("versusSegmented")
        scope_layout = QHBoxLayout(self.scope_frame)
        scope_layout.setContentsMargins(0, 0, 0, 0)
        scope_layout.setSpacing(0)
        self.scope_group = QButtonGroup(self)
        self.scope_group.setExclusive(True)
        self.scope_buttons: dict[str, QPushButton] = {}
        for key, label, tooltip in _scope_options(family, t):
            button = QPushButton(label)
            button.setObjectName("versusSegmentedOption")
            button.setCheckable(True)
            button.setToolTip(tooltip)
            describe_control(button, f"{criterion.name} · {label}", tooltip)
            self.scope_group.addButton(button)
            self.scope_buttons[key] = button
            scope_layout.addWidget(button)
            button.clicked.connect(
                lambda _checked=False, selected=key: self._scope_clicked(selected)
            )
        bottom_row.addWidget(self.scope_frame)
        outer.addLayout(bottom_row)

        self.update_state(criterion, best=best)

    def update_state(self, criterion: SparkCriterion, *, best: int | None = None) -> None:
        if best is not None:
            self._best = best
        self.criterion = criterion
        self._updating = True
        try:
            if criterion.scope == "member":
                upper = max(3, criterion.min_stars)
            else:
                upper = max(self._best, 18, criterion.min_stars)
            if self.stars.maximum() != upper:
                self.stars.setRange(1, upper)
            if self.stars.value() != criterion.min_stars:
                self.stars.setValue(criterion.min_stars)
            for value, button in self.preset_buttons.items():
                button.setChecked(criterion.min_stars == value)
                if criterion.scope == "member" and value > 3:
                    button.setEnabled(False)
                else:
                    button.setEnabled(
                        not (self._best > 0 and value > self._best and criterion.min_stars < value)
                    )
            for scope_key, button in self.scope_buttons.items():
                button.setChecked(criterion.scope == scope_key)
        finally:
            self._updating = False

    def _stars_changed(self, value: int) -> None:
        if self._updating or value == self.criterion.min_stars:
            return
        updated = SparkCriterion(
            self.criterion.factor_type,
            self.criterion.name,
            int(value),
            self.criterion.scope,
        )
        self._on_update(self.criterion, updated)

    def _preset_clicked(self, value: int) -> None:
        if self._updating:
            return
        if value == self.criterion.min_stars:
            self.preset_buttons[value].setChecked(True)
            return
        updated = SparkCriterion(
            self.criterion.factor_type,
            self.criterion.name,
            int(value),
            self.criterion.scope,
        )
        self._on_update(self.criterion, updated)

    def _scope_clicked(self, scope: str) -> None:
        if self._updating or scope == self.criterion.scope:
            return
        min_stars = min(3, self.criterion.min_stars) if scope == "member" else self.criterion.min_stars
        updated = SparkCriterion(
            self.criterion.factor_type,
            self.criterion.name,
            min_stars,
            scope,
        )
        self._on_update(self.criterion, updated)


class _CostumeCriterionRow(QFrame):
    """Inline live controls (Inclus/Exclu toggle, placement, origin, ×) for one costume."""

    def __init__(
        self,
        criterion: CostumeCriterion,
        family: str,
        t: Callable[[str], str],
        on_update: Callable[[CostumeCriterion, CostumeCriterion], None],
        on_remove: Callable[[CostumeCriterion], None],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.criterion = criterion
        self._family = family
        self._t = t
        self._on_update = on_update
        self._on_remove = on_remove
        self._updating = False

        self.setObjectName("resultFilterActiveRow")
        self.setProperty("sparkType", "costume")
        self.setProperty("exclude", criterion.exclude)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(8, 5, 6, 5)
        outer.setSpacing(4)

        top_row = QHBoxLayout()
        top_row.setContentsMargins(0, 0, 0, 0)
        top_row.setSpacing(6)

        self.mode_button = QToolButton()
        self.mode_button.setObjectName("filterCostumeMode")
        self.mode_button.setCheckable(True)
        self.mode_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.mode_button.clicked.connect(self._toggle_mode)
        top_row.addWidget(self.mode_button)

        label = criterion.label or f"#{criterion.card_id}"
        self.name_label = QLabel(label)
        self.name_label.setObjectName("filterRowName")
        self.name_label.setMinimumWidth(0)
        self.name_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.name_label.setToolTip(label)
        top_row.addWidget(self.name_label, 1)

        self.remove_button = QToolButton()
        self.remove_button.setObjectName("resultFilterRowRemove")
        self.remove_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.remove_button.setText("×")
        self.remove_button.setToolTip(t("Retirer ce filtre"))
        describe_control(
            self.remove_button,
            f"{t('Retirer ce filtre')} · {label}",
            self.remove_button.toolTip(),
        )
        self.remove_button.clicked.connect(lambda _checked=False: self._on_remove(self.criterion))
        top_row.addWidget(self.remove_button)
        outer.addLayout(top_row)

        bottom_row = QHBoxLayout()
        bottom_row.setContentsMargins(0, 0, 0, 0)
        bottom_row.setSpacing(6)

        self.generation = ThemedComboBox()
        self.generation.setMinimumWidth(0)
        self.generation.setSizeAdjustPolicy(
            ThemedComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self.generation.setMinimumContentsLength(6)
        for key, text in _family_generation_labels(family, t).items():
            self.generation.addItem(text, key)
        describe_control(self.generation, f"{label} · {t('Emplacement')}")
        self.generation.currentIndexChanged.connect(self._generation_changed)
        bottom_row.addWidget(self.generation, 1)

        self.origin = ThemedComboBox()
        self.origin.setMinimumWidth(0)
        self.origin.setSizeAdjustPolicy(
            ThemedComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self.origin.setMinimumContentsLength(6)
        self.origin.addItem(t("Local ou distant"), "any")
        self.origin.addItem(t("Local"), "local")
        self.origin.addItem(t("Distant"), "remote")
        describe_control(self.origin, f"{label} · {t('Origine')}")
        self.origin.currentIndexChanged.connect(self._origin_changed)
        if family in ONLINE_FAMILIES:
            bottom_row.addWidget(self.origin, 1)
        else:
            self.origin.hide()
        outer.addLayout(bottom_row)

        self.update_state(criterion)

    def update_state(self, criterion: CostumeCriterion) -> None:
        self.criterion = criterion
        self._updating = True
        try:
            self.setProperty("exclude", criterion.exclude)
            _repolish(self)
            self.mode_button.setChecked(criterion.exclude)
            self.mode_button.setProperty("exclude", criterion.exclude)
            mode_text = self._t("Exclu") if criterion.exclude else self._t("Inclus")
            self.mode_button.setText(mode_text)
            tooltip = (
                self._t("Cliquer pour passer en Inclus")
                if criterion.exclude
                else self._t("Cliquer pour passer en Exclu")
            )
            self.mode_button.setToolTip(tooltip)
            describe_control(
                self.mode_button,
                f"{self.name_label.text()} · {mode_text}",
                tooltip,
            )
            _repolish(self.mode_button)

            gen_idx = self.generation.findData(criterion.generation)
            if gen_idx >= 0 and gen_idx != self.generation.currentIndex():
                self.generation.setCurrentIndex(gen_idx)

            origin_idx = self.origin.findData(criterion.origin)
            if origin_idx >= 0 and origin_idx != self.origin.currentIndex():
                self.origin.setCurrentIndex(origin_idx)
        finally:
            self._updating = False

    def _toggle_mode(self) -> None:
        if self._updating:
            return
        updated = CostumeCriterion(
            self.criterion.card_id,
            self.criterion.label,
            self.criterion.generation,
            self.criterion.origin,
            not self.criterion.exclude,
        )
        self._on_update(self.criterion, updated)

    def _generation_changed(self) -> None:
        if self._updating:
            return
        generation = str(self.generation.currentData() or "any")
        if generation == self.criterion.generation:
            return
        updated = CostumeCriterion(
            self.criterion.card_id,
            self.criterion.label,
            generation,
            self.criterion.origin,
            self.criterion.exclude,
        )
        self._on_update(self.criterion, updated)

    def _origin_changed(self) -> None:
        if self._updating:
            return
        origin = str(self.origin.currentData() or "any")
        if origin == self.criterion.origin:
            return
        updated = CostumeCriterion(
            self.criterion.card_id,
            self.criterion.label,
            self.criterion.generation,
            origin,
            self.criterion.exclude,
        )
        self._on_update(self.criterion, updated)


class ResultFilterBar(QWidget):
    """Toggle button, active split chips, counter, reset, and inline multi-filter panel."""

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
        self._options = FilterOptions({}, [])
        self._options_signature: tuple[Any, ...] | None = None
        self._last_language: str | None = None
        self._last_family: str | None = None
        self._other_category = "all"
        self._expanded = False

        try:
            stored = json.loads(context.store.get(store_key, "[]") or "[]")
        except (TypeError, ValueError):
            stored = []
        self.criteria: tuple[Criterion, ...] = criteria_from_payload(stored)

        self._chips: list[_FilterChip] = []
        self._blue_pills: dict[str, QToolButton] = {}
        self._pink_pills: dict[str, QToolButton] = {}
        self._category_buttons: dict[str, QPushButton] = {}
        self._row_widgets: dict[Criterion, QWidget] = {}

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(6)

        header = QWidget()
        self._flow = FlowLayout(header, spacing=6)
        self._flow.setContentsMargins(0, 0, 0, 0)
        self.add_button = QPushButton("")
        self.add_button.setObjectName("resultFilterToggle")
        self.add_button.setCheckable(True)
        self.add_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.add_button.toggled.connect(self.set_expanded)
        self._flow.addWidget(self.add_button)

        self.count = QLabel("")
        self.count.setObjectName("resultFilterCount")
        self.reset_button = QToolButton()
        self.reset_button.setAutoRaise(True)
        self.reset_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.reset_button.clicked.connect(self.clear)
        self._flow.addWidget(self.count)
        self._flow.addWidget(self.reset_button)
        outer.addWidget(header)

        self.panel = QFrame()
        self.panel.setObjectName("resultFilterPanel")
        self.panel.setVisible(False)
        panel_layout = QVBoxLayout(self.panel)
        panel_layout.setContentsMargins(10, 10, 10, 10)
        panel_layout.setSpacing(6)

        self.scroll = _CappedScrollArea(max_height=310)
        grid_host = QWidget()
        grid = QGridLayout(grid_host)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(8)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)
        self._grid = grid
        self._grid_columns = 2

        # (0, 0) Blue Sparks
        self.blue_section, self.blue_title, blue_body = self._make_section("blue_stat")
        self.blue_pills_host = QWidget()
        self.blue_pills_flow = FlowLayout(self.blue_pills_host, spacing=5)
        self.blue_pills_flow.setContentsMargins(0, 0, 0, 0)
        blue_body.addWidget(self.blue_pills_host)
        self.blue_rows_host, self.blue_rows_layout = self._make_rows_container()
        blue_body.addWidget(self.blue_rows_host)
        blue_body.addStretch(1)
        grid.addWidget(self.blue_section, 0, 0)

        # (0, 1) Pink Sparks
        self.pink_section, self.pink_title, pink_body = self._make_section("red_aptitude")
        self.pink_pills_host = QWidget()
        self.pink_pills_flow = FlowLayout(self.pink_pills_host, spacing=5)
        self.pink_pills_flow.setContentsMargins(0, 0, 0, 0)
        pink_body.addWidget(self.pink_pills_host)
        self.pink_rows_host, self.pink_rows_layout = self._make_rows_container()
        pink_body.addWidget(self.pink_rows_host)
        pink_body.addStretch(1)
        grid.addWidget(self.pink_section, 0, 1)

        # (1, 0) White, Race & Unique Sparks
        self.other_section, self.other_title, other_body = self._make_section(
            "white_skill", with_header_row=True
        )
        other_header = self.other_section.layout().itemAt(0).layout()
        cat_frame = QFrame()
        cat_frame.setObjectName("versusSegmented")
        cat_layout = QHBoxLayout(cat_frame)
        cat_layout.setContentsMargins(0, 0, 0, 0)
        cat_layout.setSpacing(0)
        self.category_group = QButtonGroup(self)
        self.category_group.setExclusive(True)
        for cat_key in ("all", "white_skill", "white_race", "unique"):
            button = QPushButton("")
            button.setObjectName("versusSegmentedOption")
            button.setCheckable(True)
            button.setChecked(cat_key == self._other_category)
            button.clicked.connect(
                lambda _checked=False, selected=cat_key: self._set_other_category(selected)
            )
            self.category_group.addButton(button)
            self._category_buttons[cat_key] = button
            cat_layout.addWidget(button)
        other_header.addWidget(cat_frame)

        other_picker = QHBoxLayout()
        other_picker.setSpacing(6)
        self.other_spark_combo = SearchableComboBox()
        self.other_spark_combo.setMinimumWidth(0)
        self.other_spark_combo.setSizeAdjustPolicy(
            SearchableComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self.other_spark_combo.setMinimumContentsLength(6)
        self.add_other_spark_button = QPushButton("")
        self.add_other_spark_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.add_other_spark_button.clicked.connect(self._add_other_spark)
        if self.other_spark_combo.lineEdit() is not None:
            self.other_spark_combo.lineEdit().returnPressed.connect(self._add_other_spark)
        other_picker.addWidget(self.other_spark_combo, 1)
        other_picker.addWidget(self.add_other_spark_button)
        other_body.addLayout(other_picker)
        self.other_rows_host, self.other_rows_layout = self._make_rows_container()
        other_body.addWidget(self.other_rows_host)
        other_body.addStretch(1)
        grid.addWidget(self.other_section, 1, 0)

        # (1, 1) Costumes
        self.costume_section, self.costume_title, costume_body = self._make_section("costume")
        costume_picker = QHBoxLayout()
        costume_picker.setSpacing(6)
        self.costume_combo = SearchableComboBox()
        self.costume_combo.setMinimumWidth(0)
        self.costume_combo.setSizeAdjustPolicy(
            SearchableComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self.costume_combo.setMinimumContentsLength(6)
        self.include_costume_button = QPushButton("")
        self.include_costume_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.include_costume_button.clicked.connect(lambda _checked=False: self._add_costume(False))
        self.exclude_costume_button = QPushButton("")
        self.exclude_costume_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.exclude_costume_button.clicked.connect(lambda _checked=False: self._add_costume(True))
        if self.costume_combo.lineEdit() is not None:
            self.costume_combo.lineEdit().returnPressed.connect(
                lambda: self._add_costume(False)
            )
        costume_picker.addWidget(self.costume_combo, 1)
        costume_picker.addWidget(self.include_costume_button)
        costume_picker.addWidget(self.exclude_costume_button)
        costume_body.addLayout(costume_picker)
        self.costume_rows_host, self.costume_rows_layout = self._make_rows_container()
        costume_body.addWidget(self.costume_rows_host)
        costume_body.addStretch(1)
        grid.addWidget(self.costume_section, 1, 1)

        self.scroll.setWidget(grid_host)
        panel_layout.addWidget(self.scroll)
        outer.addWidget(self.panel)

        self.retranslate()
        self._rebuild_pills()
        self._rebuild_active_rows()

    @staticmethod
    def _make_section(
        spark_type: str, *, with_header_row: bool = False
    ) -> tuple[QFrame, QLabel, QVBoxLayout]:
        section = QFrame()
        section.setObjectName("resultFilterSection")
        section.setProperty("sparkType", spark_type)
        layout = QVBoxLayout(section)
        layout.setContentsMargins(10, 8, 10, 8)
        layout.setSpacing(6)
        title = QLabel("")
        title.setObjectName("resultFilterSectionTitle")
        title.setProperty("sparkType", spark_type)
        if with_header_row:
            header_row = QHBoxLayout()
            header_row.setContentsMargins(0, 0, 0, 0)
            header_row.setSpacing(6)
            header_row.addWidget(title, 1)
            layout.addLayout(header_row)
        else:
            layout.addWidget(title)
        return section, title, layout

    @staticmethod
    def _make_rows_container() -> tuple[QWidget, QVBoxLayout]:
        host = QWidget()
        layout = QVBoxLayout(host)
        layout.setContentsMargins(0, 2, 0, 0)
        layout.setSpacing(4)
        host.setVisible(False)
        return host, layout

    def _relayout_grid(self) -> None:
        width = self.width()
        columns = 1 if (0 < width < 760) else 2
        if columns == self._grid_columns:
            return
        self._grid_columns = columns
        sections = (
            self.blue_section,
            self.pink_section,
            self.other_section,
            self.costume_section,
        )
        for section in sections:
            self._grid.removeWidget(section)
        if columns == 1:
            self._grid.setColumnStretch(0, 1)
            self._grid.setColumnStretch(1, 0)
            for row, section in enumerate(sections):
                self._grid.addWidget(section, row, 0)
        else:
            self._grid.setColumnStretch(0, 1)
            self._grid.setColumnStretch(1, 1)
            positions = ((0, 0), (0, 1), (1, 0), (1, 1))
            for (row, col), section in zip(positions, sections):
                self._grid.addWidget(section, row, col)
        self._grid.invalidate()

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._relayout_grid()

    # -- expansion --------------------------------------------------------
    def is_expanded(self) -> bool:
        return self._expanded

    def set_expanded(self, expanded: bool) -> None:
        state = bool(expanded)
        self._expanded = state
        if state:
            self._relayout_grid()
        if self.panel.isHidden() == state:
            self.panel.setVisible(state)
        if self.add_button.isChecked() != state:
            self.add_button.blockSignals(True)
            self.add_button.setChecked(state)
            self.add_button.blockSignals(False)
        self._refresh_toggle_button()
        self.updateGeometry()

    # -- filtering --------------------------------------------------------
    def apply(self, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Remember the loaded rows and return those matching every active criterion."""

        self._rows = list(rows)
        family = self._family()
        signature = (family, tuple(id(row) for row in self._rows))
        if signature != self._options_signature:
            self._options_signature = signature
            self._options = filter_options(self._rows, family)
            self._rebuild_pills()
            self._refresh_other_spark_combo()
            self._refresh_costume_combo()
            self._refresh_active_row_bounds()
        kept = filter_rows(self._rows, family, self.criteria)
        self._update_count(len(kept))
        return kept

    def _update_count(self, kept: int) -> None:
        total = len(self._rows)
        narrowed = bool(self.criteria)
        empty = narrowed and kept == 0 and total > 0
        self.count.setVisible(narrowed)
        self.reset_button.setVisible(narrowed)
        self.count.setText(
            self.context.t("{kept} affichés sur {total}").format(kept=kept, total=total)
        )
        self.count.setProperty("narrowed", narrowed)
        self.count.setProperty("empty", empty)
        _repolish(self.count)
        if empty:
            self.count.setToolTip(
                self.context.t(
                    "Aucun résultat ne passe ces filtres. Retire un filtre ou augmente "
                    "le nombre de résultats gardés, puis relance la recherche."
                )
            )
        else:
            self.count.setToolTip("")

    def _set_criteria(
        self,
        criteria: tuple[Criterion, ...],
        *,
        rebuild_rows: bool = True,
    ) -> None:
        self.criteria = criteria
        self.context.store.update(
            {self.store_key: json.dumps(criteria_to_payload(criteria), ensure_ascii=False)}
        )
        self._refresh_toggle_button()
        self._rebuild_chips()
        self._refresh_pill_states()
        if rebuild_rows:
            self._rebuild_active_rows()
        self.changed.emit()

    def clear(self) -> None:
        if self.criteria:
            self._set_criteria(())

    # -- pills & pickers --------------------------------------------------
    def _ordered_pill_names(self, factor_type: str, canonical: tuple[str, ...]) -> list[str]:
        seen = {name.casefold(): name for name in canonical}
        ordered = list(canonical)
        extras = sorted(
            (
                name
                for (opt_type, name) in self._options.sparks
                if opt_type == factor_type and name.casefold() not in seen
            ),
            key=str.casefold,
        )
        for name in extras:
            seen[name.casefold()] = name
            ordered.append(name)
        for criterion in self.criteria:
            if (
                isinstance(criterion, SparkCriterion)
                and criterion.factor_type == factor_type
                and criterion.name.casefold() not in seen
            ):
                seen[criterion.name.casefold()] = criterion.name
                ordered.append(criterion.name)
        return ordered

    def _clear_flow(self, flow: FlowLayout, widgets: dict[str, QToolButton]) -> None:
        while flow.count():
            flow.takeAt(0)
        for widget in widgets.values():
            widget.hide()
            widget.deleteLater()
        widgets.clear()

    def _rebuild_pills(self) -> None:
        t = self.context.t
        self._clear_flow(self.blue_pills_flow, self._blue_pills)
        for name in self._ordered_pill_names("blue_stat", BLUE_SPARK_NAMES):
            pill = self._make_spark_pill("blue_stat", name, name, t)
            self.blue_pills_flow.addWidget(pill)
            self._blue_pills[name] = pill

        self._clear_flow(self.pink_pills_flow, self._pink_pills)
        for name in self._ordered_pill_names("red_aptitude", PINK_SPARK_NAMES):
            display = PINK_SHORT_LABELS.get(name, name)
            pill = self._make_spark_pill("red_aptitude", name, display, t)
            self.pink_pills_flow.addWidget(pill)
            self._pink_pills[name] = pill

        self._refresh_pill_states()
        self.blue_pills_flow.invalidate()
        self.pink_pills_flow.invalidate()

    def _make_spark_pill(
        self,
        factor_type: str,
        canonical_name: str,
        display_name: str,
        t: Callable[[str], str],
    ) -> QToolButton:
        pill = QToolButton()
        pill.setObjectName("filterSparkPill")
        pill.setProperty("sparkType", factor_type)
        pill.setCheckable(True)
        pill.setCursor(Qt.CursorShape.PointingHandCursor)
        pill.setText(display_name)
        pill.clicked.connect(
            lambda _checked=False, ftype=factor_type, cname=canonical_name: self._toggle_spark_pill(
                ftype, cname
            )
        )
        return pill

    def _refresh_pill_states(self) -> None:
        t = self.context.t
        active_by_type: dict[str, set[str]] = {"blue_stat": set(), "red_aptitude": set()}
        for criterion in self.criteria:
            if isinstance(criterion, SparkCriterion) and criterion.factor_type in active_by_type:
                active_by_type[criterion.factor_type].add(criterion.name.casefold())

        for factor_type, widgets in (
            ("blue_stat", self._blue_pills),
            ("red_aptitude", self._pink_pills),
        ):
            active_names = active_by_type[factor_type]
            for canonical_name, pill in widgets.items():
                is_active = canonical_name.casefold() in active_names
                best = _best_stars(self._options, factor_type, canonical_name)
                available = best > 0 or not self._rows
                pill.blockSignals(True)
                pill.setChecked(is_active)
                pill.setEnabled(is_active or available)
                pill.blockSignals(False)
                if best > 0:
                    tip = f"{canonical_name} · max {best}★"
                elif self._rows:
                    tip = t("Absent des résultats chargés")
                else:
                    tip = canonical_name
                pill.setToolTip(tip)
                describe_control(pill, canonical_name, tip)
                _repolish(pill)

    def _toggle_spark_pill(self, factor_type: str, canonical_name: str) -> None:
        folded = canonical_name.casefold()
        remaining = tuple(
            existing
            for existing in self.criteria
            if not (
                isinstance(existing, SparkCriterion)
                and existing.factor_type == factor_type
                and existing.name.casefold() == folded
            )
        )
        if len(remaining) != len(self.criteria):
            self._set_criteria(remaining)
            return
        best = _best_stars(self._options, factor_type, canonical_name)
        default_stars = min(3, best) if best > 0 else 3
        added = SparkCriterion(factor_type, canonical_name, default_stars, "total")
        self._set_criteria((*self.criteria, added))

    def _set_other_category(self, category: str) -> None:
        if category == self._other_category:
            return
        self._other_category = category
        for key, button in self._category_buttons.items():
            button.blockSignals(True)
            button.setChecked(key == category)
            button.blockSignals(False)
        self._refresh_other_spark_combo()

    def _refresh_other_spark_combo(self) -> None:
        type_label = dict(SPARK_TYPE_LABELS)
        type_order = {key: idx for idx, key in enumerate(OTHER_SPARK_TYPES)}
        allowed = (
            set(OTHER_SPARK_TYPES)
            if self._other_category == "all"
            else {self._other_category}
        )
        items = sorted(
            (
                (factor_type, name, best)
                for (factor_type, name), best in self._options.sparks.items()
                if factor_type in allowed
            ),
            key=lambda entry: (type_order.get(entry[0], 9), entry[1].casefold()),
        )
        self.other_spark_combo.blockSignals(True)
        self.other_spark_combo.clear()
        for factor_type, name, best in items:
            label = f"{name} · {type_label.get(factor_type, factor_type)} ({best}★)"
            self.other_spark_combo.addItem(label, (factor_type, name, best))
        self.other_spark_combo.setCurrentIndex(-1)
        if self.other_spark_combo.lineEdit() is not None:
            self.other_spark_combo.lineEdit().clear()
        self.other_spark_combo.blockSignals(False)
        self.add_other_spark_button.setEnabled(bool(items))

    def _refresh_costume_combo(self) -> None:
        self.costume_combo.blockSignals(True)
        self.costume_combo.clear()
        for card_id, label, count in self._options.costumes:
            self.costume_combo.addItem(f"{label}  ({count})", (card_id, label))
        self.costume_combo.setCurrentIndex(-1)
        if self.costume_combo.lineEdit() is not None:
            self.costume_combo.lineEdit().clear()
        self.costume_combo.blockSignals(False)
        has_costumes = bool(self._options.costumes)
        self.include_costume_button.setEnabled(has_costumes)
        self.exclude_costume_button.setEnabled(has_costumes)

    def _add_other_spark(self) -> None:
        if not self.other_spark_combo.resolve_current_text():
            if self.other_spark_combo.currentIndex() < 0:
                return
        data = self.other_spark_combo.currentData()
        if not data:
            return
        factor_type, name, best = data
        default_stars = min(3, int(best)) if int(best) > 0 else 1
        criterion = SparkCriterion(str(factor_type), str(name), default_stars, "total")
        kept = tuple(
            existing
            for existing in self.criteria
            if not (
                isinstance(existing, SparkCriterion)
                and (existing.factor_type, existing.name.casefold(), existing.scope)
                == (criterion.factor_type, criterion.name.casefold(), criterion.scope)
            )
            and existing != criterion
        )
        self.other_spark_combo.setCurrentIndex(-1)
        if self.other_spark_combo.lineEdit() is not None:
            self.other_spark_combo.lineEdit().clear()
        self._set_criteria((*kept, criterion))

    def _add_costume(self, exclude: bool) -> None:
        if not self.costume_combo.resolve_current_text():
            if self.costume_combo.currentIndex() < 0:
                return
        data = self.costume_combo.currentData()
        if not data:
            return
        card_id, label = data
        criterion = CostumeCriterion(int(card_id), str(label), "any", "any", exclude=exclude)
        if criterion in self.criteria:
            return
        kept = tuple(
            existing
            for existing in self.criteria
            if not (
                isinstance(existing, CostumeCriterion)
                and (existing.card_id, existing.generation, existing.origin)
                == (criterion.card_id, criterion.generation, criterion.origin)
            )
        )
        self.costume_combo.setCurrentIndex(-1)
        if self.costume_combo.lineEdit() is not None:
            self.costume_combo.lineEdit().clear()
        self._set_criteria((*kept, criterion))

    # -- active criterion rows --------------------------------------------
    def _clear_rows_layout(self, host: QWidget, layout: QVBoxLayout) -> None:
        while layout.count():
            item = layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.hide()
                widget.deleteLater()
        host.setVisible(False)

    def _rebuild_active_rows(self) -> None:
        self._row_widgets.clear()
        self._clear_rows_layout(self.blue_rows_host, self.blue_rows_layout)
        self._clear_rows_layout(self.pink_rows_host, self.pink_rows_layout)
        self._clear_rows_layout(self.other_rows_host, self.other_rows_layout)
        self._clear_rows_layout(self.costume_rows_host, self.costume_rows_layout)

        t = self.context.t
        family = self._family()
        for criterion in self.criteria:
            if isinstance(criterion, SparkCriterion):
                best = _best_stars(self._options, criterion.factor_type, criterion.name)
                row = _SparkCriterionRow(
                    criterion,
                    best,
                    family,
                    t,
                    self._replace_criterion,
                    self._remove,
                )
                if criterion.factor_type == "blue_stat":
                    target_host, target_layout = self.blue_rows_host, self.blue_rows_layout
                elif criterion.factor_type == "red_aptitude":
                    target_host, target_layout = self.pink_rows_host, self.pink_rows_layout
                else:
                    target_host, target_layout = self.other_rows_host, self.other_rows_layout
            else:
                row = _CostumeCriterionRow(
                    criterion,
                    family,
                    t,
                    self._replace_criterion,
                    self._remove,
                )
                target_host, target_layout = self.costume_rows_host, self.costume_rows_layout
            target_layout.addWidget(row)
            target_host.setVisible(True)
            self._row_widgets[criterion] = row

    def _refresh_active_row_bounds(self) -> None:
        for criterion, widget in self._row_widgets.items():
            if isinstance(criterion, SparkCriterion) and isinstance(widget, _SparkCriterionRow):
                best = _best_stars(self._options, criterion.factor_type, criterion.name)
                widget.update_state(criterion, best=best)

    def _replace_criterion(self, old: Criterion, new: Criterion) -> None:
        if old == new:
            return
        updated_list: list[Criterion] = []
        seen: set[Criterion] = set()
        for existing in self.criteria:
            candidate = new if existing == old else existing
            if isinstance(new, SparkCriterion) and isinstance(candidate, SparkCriterion):
                if (
                    candidate is not new
                    and existing != old
                    and (candidate.factor_type, candidate.name.casefold(), candidate.scope)
                    == (new.factor_type, new.name.casefold(), new.scope)
                ):
                    continue
            elif isinstance(new, CostumeCriterion) and isinstance(candidate, CostumeCriterion):
                if (
                    candidate is not new
                    and existing != old
                    and (candidate.card_id, candidate.generation, candidate.origin)
                    == (new.card_id, new.generation, new.origin)
                ):
                    continue
            if candidate not in seen:
                seen.add(candidate)
                updated_list.append(candidate)

        updated = tuple(updated_list)
        if len(updated) == len(self.criteria) and old in self._row_widgets and new not in self._row_widgets:
            widget = self._row_widgets.pop(old)
            self._row_widgets[new] = widget
            if isinstance(widget, _SparkCriterionRow) and isinstance(new, SparkCriterion):
                best = _best_stars(self._options, new.factor_type, new.name)
                widget.update_state(new, best=best)
            elif isinstance(widget, _CostumeCriterionRow) and isinstance(new, CostumeCriterion):
                widget.update_state(new)
            self._set_criteria(updated, rebuild_rows=False)
            return

        self._set_criteria(updated, rebuild_rows=True)

    def _remove(self, criterion: Criterion) -> None:
        self._set_criteria(tuple(item for item in self.criteria if item != criterion))

    # -- chips & header ---------------------------------------------------
    def _refresh_toggle_button(self) -> None:
        t = self.context.t
        arrow = "▴" if self.is_expanded() else "▾"
        count = len(self.criteria)
        if count:
            self.add_button.setText(f"{t('Filtres')} ({count}) {arrow}")
        else:
            self.add_button.setText(f"{t('Filtres')} {arrow}")
        tip = t("Filtre les résultats affichés par Spark ou par costume, sans relancer le calcul.")
        self.add_button.setToolTip(tip)
        self.add_button.setProperty("active", bool(count) or self.is_expanded())
        _repolish(self.add_button)
        describe_control(self.add_button, self.add_button.text(), tip)

    def _rebuild_chips(self) -> None:
        while self._flow.count():
            self._flow.takeAt(0)
        for chip in self._chips:
            chip.hide()
            chip.deleteLater()
        self._chips = []
        family = self._family()
        t = self.context.t
        self._flow.addWidget(self.add_button)
        for criterion in self.criteria:
            chip = _FilterChip(
                criterion,
                family,
                t,
                on_open=lambda: self.set_expanded(True),
                on_remove=lambda item=criterion: self._remove(item),
            )
            self._flow.addWidget(chip)
            self._chips.append(chip)
        self._flow.addWidget(self.count)
        self._flow.addWidget(self.reset_button)
        self._flow.invalidate()
        self.updateGeometry()
        self._update_count(len(filter_rows(self._rows, family, self.criteria)))

    def retranslate(self) -> None:
        t = self.context.t
        language = getattr(self.context, "language", "fr")
        family = self._family()
        lang_or_family_changed = (language, family) != (self._last_language, self._last_family)
        self._last_language = language
        self._last_family = family

        self._refresh_toggle_button()
        self.reset_button.setText(t("Tout effacer"))
        describe_control(self.reset_button, self.reset_button.text(), t("Tout effacer"))

        if lang_or_family_changed:
            self.blue_title.setText(t("Blue Sparks"))
            self.pink_title.setText(t("Pink Sparks"))
            self.other_title.setText(t("White / Race / Unique"))
            self.costume_title.setText(t("Costumes"))

            cat_labels = {
                "all": t("Tous"),
                "white_skill": "White",
                "white_race": "Race",
                "unique": "Unique",
            }
            for key, label in cat_labels.items():
                button = self._category_buttons[key]
                button.setText(label)
                describe_control(button, label, self.other_title.text())

            if self.other_spark_combo.lineEdit() is not None:
                self.other_spark_combo.lineEdit().setPlaceholderText(t("Rechercher une Spark…"))
            describe_control(
                self.other_spark_combo, self.other_title.text(), t("Rechercher une Spark…")
            )
            self.add_other_spark_button.setText(t("Ajouter"))
            describe_control(
                self.add_other_spark_button, t("Ajouter"), self.other_title.text()
            )

            if self.costume_combo.lineEdit() is not None:
                self.costume_combo.lineEdit().setPlaceholderText(t("Rechercher un costume…"))
            describe_control(
                self.costume_combo, self.costume_title.text(), t("Rechercher un costume…")
            )
            self.include_costume_button.setText(t("+ Inclure"))
            self.exclude_costume_button.setText(t("− Exclure"))
            describe_control(
                self.include_costume_button, t("+ Inclure"), self.costume_title.text()
            )
            describe_control(
                self.exclude_costume_button, t("− Exclure"), self.costume_title.text()
            )
            self._refresh_pill_states()
            self._rebuild_active_rows()
        elif tuple(self._row_widgets) != self.criteria:
            self._rebuild_active_rows()

        self._rebuild_chips()
