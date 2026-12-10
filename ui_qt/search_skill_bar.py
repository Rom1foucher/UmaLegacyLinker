"""Compact per-search White skill adjustment bar and modal editor.

Lives directly above the search result tabs so active adjustments stay visible
even when the left configuration rail is collapsed.  Users open a focused modal
dialog (``+ White skills``) to search and fine-tune skills across 5 levels
(``ignore``, ``reduce``, ``boost``, ``priority``, ``build_defining``), or click
any active chip to change its level or remove it in one click.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QPushButton,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from ui_qt.accessibility import describe_control
from ui_qt.components import FlowLayout, muted_label, run_modal
from uma_legacy_linker.application import default_skill_priorities_path
from uma_legacy_linker.search_skill_adjustments import (
    ADJUSTMENT_MODES,
    DISPLAY_MODE_ORDER,
    normalize_skill_adjustments_map,
)

DIALOG_MODE_ORDER = (
    "ignore",
    "reduce",
    "default",
    "boost",
    "priority",
    "build_defining",
)

MODE_PREFIXES = {
    "ignore": "✕",
    "reduce": "↓",
    "boost": "↑",
    "priority": "↑↑",
    "build_defining": "★",
}

MODE_LABELS = {
    "ignore": "Ignorer",
    "reduce": "Réduire",
    "default": "Défaut",
    "boost": "Favoriser",
    "priority": "Prioritaire",
    "build_defining": "Build-defining",
}

MODE_EXPLANATIONS = {
    "ignore": "Poids à 0 et build-defining désactivé pour cette recherche.",
    "reduce": "Réduit à ×0,15 (max 0,15) et désactive build-defining pour cette recherche.",
    "default": "Utilise la priorité par défaut du profil ou de la CM.",
    "boost": "Multiplie par 1,35 (plancher 0,95 · plafond 1,45) après la CM et le kit de l’Ace.",
    "priority": "Multiplie par 1,70 (plancher 1,25 · plafond 1,75) après la CM et le kit de l’Ace.",
    "build_defining": "Chaque copie compte linéairement sans rendement décroissant ni saturation White (plancher 1,10).",
}

_MODE_RANK = {mode: index for index, mode in enumerate(DISPLAY_MODE_ORDER)}


def _fallback_label(catalog_key: str) -> str:
    return catalog_key.replace("_", " ").strip().title() or catalog_key


def load_white_skill_catalog(output_dir: str | Path) -> list[tuple[str, str]]:
    """Return ``(catalog_key, display_name)`` pairs for White skills."""
    names_by_key: dict[str, str] = {}
    catalog_path = Path(output_dir).expanduser() / "skill_condition_catalog.json"
    try:
        payload = json.loads(catalog_path.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError):
        payload = None
    groups = payload.get("white_skill_spark_groups") if isinstance(payload, dict) else None
    for group in groups or ():
        if not isinstance(group, dict) or not group.get("catalog_key"):
            continue
        key = str(group["catalog_key"])
        name = str(group.get("spark_name") or group.get("name") or key)
        if key not in names_by_key or names_by_key[key].endswith("+"):
            names_by_key[key] = name

    try:
        defaults = json.loads(
            default_skill_priorities_path().read_text(encoding="utf-8-sig")
        )
    except (OSError, json.JSONDecodeError):
        defaults = None
    skills = defaults.get("skills") if isinstance(defaults, dict) else None
    if isinstance(skills, dict):
        for raw_key in skills:
            key = str(raw_key)
            names_by_key.setdefault(key, _fallback_label(key))

    return sorted(names_by_key.items(), key=lambda item: (item[1].casefold(), item[0]))


def _mode_button_text(mode: str, t) -> str:
    label = t(MODE_LABELS[mode])
    prefix = MODE_PREFIXES.get(mode)
    return f"{prefix} {label}" if prefix else label


class SearchSkillAdjustmentsDialog(QDialog):
    """Modal picker to tune White skills across 5 per-search modes."""

    def __init__(
        self,
        context,
        catalog: Iterable[tuple[str, str]],
        active: Mapping[str, str] | Iterable[tuple[str, str]],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.context = context
        t = context.t
        self._catalog: list[tuple[str, str]] = sorted(
            {(str(key), str(name) or _fallback_label(str(key))) for key, name in catalog if str(key).strip()},
            key=lambda item: (item[1].casefold(), item[0]),
        )
        self._name_by_key = dict(self._catalog)
        self._draft: dict[str, str] = dict(normalize_skill_adjustments_map(active))
        for key in self._draft:
            if key not in self._name_by_key:
                name = _fallback_label(key)
                self._name_by_key[key] = name
                self._catalog.append((key, name))
        self._catalog.sort(key=lambda item: (item[1].casefold(), item[0]))

        self.setWindowTitle(t("Ajuster les White skills"))
        self.setMinimumSize(640, 520)

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 12)
        root.setSpacing(10)

        self.subtitle = muted_label(
            t(
                "Ces réglages s’appliquent uniquement à la recherche de lignées (locale et uma.moe), après les presets de CM et le kit de l’Ace. Transfer Helper les ignore."
            )
        )
        self.subtitle.setWordWrap(True)
        root.addWidget(self.subtitle)

        filter_row = QHBoxLayout()
        filter_row.setSpacing(8)
        self.search = QLineEdit()
        self.search.setClearButtonEnabled(True)
        self.search.setPlaceholderText(t("Rechercher un White skill…"))
        self.adjusted_only = QCheckBox(t("Ajustés uniquement"))
        filter_row.addWidget(self.search, 1)
        filter_row.addWidget(self.adjusted_only)
        root.addLayout(filter_row)

        self.skill_list = QListWidget()
        self.skill_list.setAlternatingRowColors(True)
        root.addWidget(self.skill_list, 1)

        editor = QFrame()
        editor.setObjectName("subtlePanel")
        editor_layout = QVBoxLayout(editor)
        editor_layout.setContentsMargins(12, 10, 12, 10)
        editor_layout.setSpacing(8)

        self.selected_label = QLabel("")
        self.selected_label.setObjectName("sectionTitle")
        editor_layout.addWidget(self.selected_label)

        segmented = QFrame()
        segmented.setObjectName("versusSegmented")
        segmented_layout = QHBoxLayout(segmented)
        segmented_layout.setContentsMargins(0, 0, 0, 0)
        segmented_layout.setSpacing(0)
        self.mode_group = QButtonGroup(self)
        self.mode_group.setExclusive(True)
        self.mode_buttons: dict[str, QPushButton] = {}
        for mode in DIALOG_MODE_ORDER:
            button = QPushButton(_mode_button_text(mode, t))
            button.setObjectName("versusSegmentedOption")
            button.setCheckable(True)
            button.setToolTip(t(MODE_EXPLANATIONS[mode]))
            describe_control(button, button.text(), button.toolTip())
            self.mode_group.addButton(button)
            self.mode_buttons[mode] = button
            segmented_layout.addWidget(button, 1)
            button.clicked.connect(
                lambda _checked=False, selected_mode=mode: self._set_selected_mode(
                    selected_mode
                )
            )
        editor_layout.addWidget(segmented)

        self.mode_explanation = muted_label("")
        self.mode_explanation.setWordWrap(True)
        editor_layout.addWidget(self.mode_explanation)
        root.addWidget(editor)

        footer = QHBoxLayout()
        footer.setSpacing(8)
        self.summary_label = muted_label("")
        self.clear_button = QPushButton(t("Tout effacer"))
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText(t("Appliquer"))
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText(t("Annuler"))
        footer.addWidget(self.summary_label, 1)
        footer.addWidget(self.clear_button)
        footer.addWidget(buttons)
        root.addLayout(footer)

        describe_control(
            self.search,
            t("Ajuster les White skills"),
            self.search.placeholderText(),
        )
        describe_control(
            self.adjusted_only,
            self.adjusted_only.text(),
            t("Ajuster les White skills"),
        )
        describe_control(
            self.skill_list,
            t("White skills"),
            self.subtitle.text(),
        )
        describe_control(
            self.clear_button,
            self.clear_button.text(),
            t("Ajuster les White skills"),
        )

        self.search.textChanged.connect(lambda _text: self._rebuild_list(select_first=True))
        self.adjusted_only.toggled.connect(lambda _checked: self._rebuild_list())
        self.skill_list.currentItemChanged.connect(self._selection_changed)
        self.clear_button.clicked.connect(self._clear_draft)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)

        self._rebuild_list(select_first=True)

    def adjustments(self) -> tuple[tuple[str, str], ...]:
        return normalize_skill_adjustments_map(self._draft)

    def _item_text(self, key: str) -> str:
        name = self._name_by_key.get(key, _fallback_label(key))
        mode = self._draft.get(key)
        if mode is None:
            return name
        return f"{name}  ·  {_mode_button_text(mode, self.context.t)}"

    def _sorted_keys(self) -> list[str]:
        query = self.search.text().strip().casefold()
        only_adjusted = self.adjusted_only.isChecked()
        matches: list[tuple[str, str]] = []
        for key, name in self._catalog:
            if only_adjusted and key not in self._draft:
                continue
            if query and query not in name.casefold() and query not in key.casefold():
                continue
            matches.append((key, name))
        matches.sort(
            key=lambda item: (
                0 if item[0] in self._draft else 1,
                _MODE_RANK.get(self._draft.get(item[0], ""), 99),
                item[1].casefold(),
            )
        )
        return [key for key, _name in matches]

    def _rebuild_list(self, *, select_first: bool = False) -> None:
        current_item = self.skill_list.currentItem()
        previous_key = (
            str(current_item.data(Qt.ItemDataRole.UserRole))
            if current_item is not None
            else None
        )
        self.skill_list.blockSignals(True)
        self.skill_list.clear()
        target_row = -1
        for index, key in enumerate(self._sorted_keys()):
            item = QListWidgetItem(self._item_text(key))
            item.setData(Qt.ItemDataRole.UserRole, key)
            self.skill_list.addItem(item)
            if not select_first and key == previous_key:
                target_row = index
        if self.skill_list.count():
            self.skill_list.setCurrentRow(target_row if target_row >= 0 else 0)
        self.skill_list.blockSignals(False)
        self._refresh_editor()
        self._refresh_summary()

    def _selection_changed(
        self,
        _current: QListWidgetItem | None,
        _previous: QListWidgetItem | None = None,
    ) -> None:
        self._refresh_editor()

    def _selected_key(self) -> str | None:
        item = self.skill_list.currentItem()
        if item is None:
            return None
        return str(item.data(Qt.ItemDataRole.UserRole))

    def _refresh_editor(self) -> None:
        t = self.context.t
        key = self._selected_key()
        has_selection = key is not None
        for button in self.mode_buttons.values():
            button.setEnabled(has_selection)
        if key is None:
            self.selected_label.setText(t("Aucun White skill sélectionné"))
            self.mode_explanation.setText("")
            return
        name = self._name_by_key.get(key, _fallback_label(key))
        mode = self._draft.get(key, "default")
        self.selected_label.setText(name)
        button = self.mode_buttons.get(mode)
        if button is not None:
            button.setChecked(True)
        self.mode_explanation.setText(t(MODE_EXPLANATIONS[mode]))

    def _set_selected_mode(self, mode: str) -> None:
        key = self._selected_key()
        if key is None:
            return
        if mode == "default":
            self._draft.pop(key, None)
        else:
            self._draft[key] = mode
        item = self.skill_list.currentItem()
        if item is not None:
            item.setText(self._item_text(key))
        self._refresh_editor()
        self._refresh_summary()

    def _clear_draft(self) -> None:
        if not self._draft:
            return
        self._draft.clear()
        self._rebuild_list()

    def _refresh_summary(self) -> None:
        t = self.context.t
        count = len(self._draft)
        if count:
            self.summary_label.setText(
                t("{count} skill(s) ajusté(s)").format(count=count)
            )
        else:
            self.summary_label.setText(t("Aucun skill ajusté"))
        self.clear_button.setEnabled(bool(count))


class SearchSkillAdjustmentsBar(QWidget):
    """Compact ``+ White skills`` trigger, clickable level chips, and re-rank."""

    changed = Signal(tuple)
    rerank_requested = Signal()

    def __init__(self, context, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.context = context
        self._adjustments: tuple[tuple[str, str], ...] = ()
        self._catalog: list[tuple[str, str]] = []
        self._name_by_key: dict[str, str] = {}
        self._rerank_available = False
        self._busy = False

        self._flow = FlowLayout(self, spacing=6)
        self._flow.setContentsMargins(0, 0, 0, 0)

        self.edit_button = QPushButton("")
        self.edit_button.clicked.connect(self.open_dialog)
        self._chips: list[QFrame] = []
        self.rerank_button = QPushButton("")
        self.rerank_button.setVisible(False)
        self.rerank_button.clicked.connect(self.rerank_requested.emit)
        self.reset_button = QToolButton()
        self.reset_button.setAutoRaise(True)
        self.reset_button.setVisible(False)
        self.reset_button.clicked.connect(self.clear)

        self.retranslate()

    # -- catalog & state --------------------------------------------------
    def set_catalog(self, items: Iterable[tuple[str, str]]) -> None:
        cleaned = sorted(
            {(str(key).strip(), str(name).strip() or _fallback_label(str(key))) for key, name in items if str(key).strip()},
            key=lambda item: (item[1].casefold(), item[0]),
        )
        self._catalog = cleaned
        self._name_by_key = dict(cleaned)
        self._rebuild_chips()

    def set_adjustments(
        self,
        adjustments: Mapping[str, str] | Iterable[tuple[str, str]] | None,
    ) -> None:
        normalized = normalize_skill_adjustments_map(adjustments)
        if normalized == self._adjustments:
            return
        self._adjustments = normalized
        self._rebuild_chips()

    def adjustments(self) -> tuple[tuple[str, str], ...]:
        return self._adjustments

    def set_skill_mode(self, key: str, mode: str) -> None:
        updated = dict(self._adjustments)
        if mode == "default":
            updated.pop(key, None)
        else:
            updated[key] = mode
        self._emit_adjustments(updated)

    def remove_skill(self, key: str) -> None:
        updated = dict(self._adjustments)
        if key in updated:
            del updated[key]
            self._emit_adjustments(updated)

    def set_rerank_available(self, available: bool) -> None:
        self._rerank_available = bool(available)
        self.rerank_button.setVisible(self._rerank_available)
        self.rerank_button.setEnabled(self._rerank_available and not self._busy)
        self._flow.invalidate()
        self.updateGeometry()

    def set_busy(self, busy: bool) -> None:
        self._busy = bool(busy)
        self.edit_button.setEnabled(not self._busy)
        self.reset_button.setEnabled(not self._busy)
        for chip in self._chips:
            chip.setEnabled(not self._busy)
        self.rerank_button.setEnabled(self._rerank_available and not self._busy)

    def clear(self) -> None:
        if self._adjustments:
            self._emit_adjustments(())

    def open_dialog(self) -> None:
        dialog = SearchSkillAdjustmentsDialog(
            self.context,
            self._catalog,
            self._adjustments,
            self.window(),
        )
        if run_modal(dialog) == QDialog.DialogCode.Accepted:
            self._emit_adjustments(dialog.adjustments())

    # -- internals --------------------------------------------------------
    def _emit_adjustments(
        self,
        adjustments: Mapping[str, str] | Iterable[tuple[str, str]] | None,
    ) -> None:
        normalized = normalize_skill_adjustments_map(adjustments)
        if normalized == self._adjustments:
            return
        self._adjustments = normalized
        self._rebuild_chips()
        self.changed.emit(self._adjustments)

    def _display_name(self, key: str) -> str:
        return self._name_by_key.get(key, _fallback_label(key))

    def _chip_menu(self, key: str, current_mode: str, anchor: QWidget) -> QMenu:
        t = self.context.t
        menu = QMenu(anchor)
        for mode in ADJUSTMENT_MODES:
            action = menu.addAction(_mode_button_text(mode, t))
            action.setCheckable(True)
            action.setChecked(mode == current_mode)
            action.triggered.connect(
                lambda _checked=False, k=key, m=mode: self.set_skill_mode(k, m)
            )
        menu.addSeparator()
        remove = menu.addAction(t("Retirer"))
        remove.triggered.connect(lambda _checked=False, k=key: self.remove_skill(k))
        return menu

    def _show_chip_menu(self, key: str, current_mode: str, anchor: QWidget) -> None:
        menu = self._chip_menu(key, current_mode, anchor)
        menu.exec(anchor.mapToGlobal(anchor.rect().bottomLeft()))

    def _ordered_adjustments(self) -> list[tuple[str, str]]:
        return sorted(
            self._adjustments,
            key=lambda item: (
                _MODE_RANK.get(item[1], 99),
                self._display_name(item[0]).casefold(),
            ),
        )

    def _rebuild_chips(self) -> None:
        while self._flow.count():
            self._flow.takeAt(0)
        for chip in self._chips:
            chip.hide()
            chip.deleteLater()
        self._chips = []

        self._flow.addWidget(self.edit_button)
        t = self.context.t
        remove_tip = t("Retirer cet ajustement")
        switch_tip = t("Cliquer pour changer le niveau de ce White skill")

        for key, mode in self._ordered_adjustments():
            label = self._display_name(key)
            prefix = MODE_PREFIXES.get(mode, "")
            chip = QFrame()
            chip.setObjectName("searchSkillChip")
            chip.setProperty("mode", mode)
            chip.setEnabled(not self._busy)
            chip_layout = QHBoxLayout(chip)
            chip_layout.setContentsMargins(0, 0, 0, 0)
            chip_layout.setSpacing(0)

            main_button = QToolButton(chip)
            main_button.setObjectName("searchSkillChipMain")
            main_button.setAutoRaise(True)
            main_button.setCursor(Qt.CursorShape.PointingHandCursor)
            main_button.setText(f"{prefix} {label}".strip())
            main_button.setToolTip(f"{t(MODE_EXPLANATIONS[mode])}\n{switch_tip}")
            describe_control(main_button, main_button.text(), switch_tip)
            main_button.clicked.connect(
                lambda _checked=False, k=key, m=mode, btn=main_button: self._show_chip_menu(
                    k, m, btn
                )
            )

            close_button = QToolButton(chip)
            close_button.setObjectName("searchSkillChipClose")
            close_button.setAutoRaise(True)
            close_button.setCursor(Qt.CursorShape.PointingHandCursor)
            close_button.setText("×")
            close_button.setToolTip(remove_tip)
            describe_control(close_button, f"{label} ×", remove_tip)
            close_button.clicked.connect(
                lambda _checked=False, k=key: self.remove_skill(k)
            )

            chip_layout.addWidget(main_button)
            chip_layout.addWidget(close_button)
            self._flow.addWidget(chip)
            self._chips.append(chip)

        self.reset_button.setVisible(bool(self._adjustments))
        self.rerank_button.setVisible(self._rerank_available)
        self._flow.addWidget(self.rerank_button)
        self._flow.addWidget(self.reset_button)
        self._flow.invalidate()
        self.updateGeometry()

    def retranslate(self) -> None:
        t = self.context.t
        self.edit_button.setText(t("+ White skills"))
        self.edit_button.setToolTip(
            t(
                "Ajuste certains White skills pour cette recherche : ignorer, réduire, favoriser, prioritaire ou build-defining."
            )
        )
        self.rerank_button.setText(t("Reclasser"))
        self.rerank_button.setToolTip(
            t(
                "Relance le classement avec les ajustements actuels (sans appel à l’API si un JSON uma.moe est disponible)."
            )
        )
        self.reset_button.setText(t("Tout effacer"))
        describe_control(
            self.edit_button,
            self.edit_button.text(),
            self.edit_button.toolTip(),
        )
        describe_control(
            self.rerank_button,
            self.rerank_button.text(),
            self.rerank_button.toolTip(),
        )
        describe_control(
            self.reset_button,
            self.reset_button.text(),
            t("Ajuster les White skills"),
        )
        self._rebuild_chips()
