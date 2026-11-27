"""Small editor for build-defining White skills (Weights page).

A build-defining skill keeps its full value for every extra copy: the White
model counts its expected procs instead of flattening them (see
``docs/RESULT_FILTERS_SPEC.md``).  The editor holds
``white_inheritance.build_defining_skills``: catalogue key -> styles, where an
empty list means every style.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QCompleter,
    QHBoxLayout,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from uma_legacy_linker.scoring_config import BUILD_DEFINING_STYLES
from ui_qt.accessibility import describe_control
from ui_qt.components import muted_label

STYLE_SHORT = {
    "front_runner": "Front",
    "pace_chaser": "Pace",
    "late_surger": "Late",
    "end_closer": "End",
}


def load_white_catalog(output_dir: str | Path) -> list[dict[str, Any]]:
    path = Path(output_dir).expanduser() / "skill_condition_catalog.json"
    try:
        payload = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError):
        return []
    groups = payload.get("white_skill_spark_groups") if isinstance(payload, dict) else None
    return [
        group
        for group in groups or []
        if isinstance(group, dict) and group.get("catalog_key")
    ]


class BuildDefiningEditor(QWidget):
    changed = Signal(dict)

    def __init__(self, context, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.context = context
        self._mapping: dict[str, list[str]] = {}
        self._by_name: dict[str, str] = {}
        self._name_by_key: dict[str, str] = {}
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        self.help = muted_label("")
        layout.addWidget(self.help)

        row = QHBoxLayout()
        row.setSpacing(8)
        self.entry = QLineEdit()
        self._completer = QCompleter([], self)
        self._completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self._completer.setFilterMode(Qt.MatchFlag.MatchContains)
        self.entry.setCompleter(self._completer)
        row.addWidget(self.entry, 1)
        self.style_checks: dict[str, QCheckBox] = {}
        for style in BUILD_DEFINING_STYLES:
            check = QCheckBox(STYLE_SHORT[style])
            self.style_checks[style] = check
            row.addWidget(check)
        self.add_button = QPushButton("")
        self.remove_button = QPushButton("")
        self.remove_button.setEnabled(False)
        row.addWidget(self.add_button)
        row.addWidget(self.remove_button)
        layout.addLayout(row)

        self.list = QListWidget()
        self.list.setMaximumHeight(120)
        layout.addWidget(self.list)

        self.add_button.clicked.connect(lambda _checked=False: self._add())
        self.entry.returnPressed.connect(self._add)
        self.remove_button.clicked.connect(lambda _checked=False: self._remove())
        self.list.currentItemChanged.connect(self._selected)
        self.retranslate()

    # -- data -------------------------------------------------------------
    def set_catalog(self, catalog: list[dict[str, Any]]) -> None:
        self._by_name.clear()
        for group in catalog:
            key = str(group["catalog_key"])
            name = str(group.get("spark_name") or group.get("name") or key)
            self._by_name.setdefault(name.casefold(), key)
            # "+" variants share the base key: show the base Spark name.
            if key not in self._name_by_key or self._name_by_key[key].endswith("+"):
                self._name_by_key[key] = name
        self._completer.model().setStringList(sorted(set(self._name_by_key.values())))
        self._rebuild()

    def set_mapping(self, mapping: object) -> None:
        self._mapping = {
            str(key): [str(style) for style in styles]
            for key, styles in (mapping.items() if isinstance(mapping, dict) else ())
            if isinstance(styles, list)
        }
        self._rebuild()

    def mapping(self) -> dict[str, list[str]]:
        return {key: list(styles) for key, styles in self._mapping.items()}

    # -- interaction ------------------------------------------------------
    def _resolve_key(self, text: str) -> str | None:
        text = text.strip()
        if not text:
            return None
        if text.casefold() in self._by_name:
            return self._by_name[text.casefold()]
        if text in self._name_by_key:
            return text
        matches = [
            key for name, key in self._by_name.items() if text.casefold() in name
        ]
        return matches[0] if len(set(matches)) == 1 else None

    def _add(self) -> None:
        key = self._resolve_key(self.entry.text())
        if key is None:
            self.entry.setFocus()
            self.entry.selectAll()
            return
        styles = [
            style for style, check in self.style_checks.items() if check.isChecked()
        ]
        if len(styles) == len(BUILD_DEFINING_STYLES):
            styles = []
        self._mapping[key] = styles
        self.entry.clear()
        self._rebuild(select=key)
        self.changed.emit(self.mapping())

    def _remove(self) -> None:
        item = self.list.currentItem()
        if item is None:
            return
        self._mapping.pop(str(item.data(Qt.ItemDataRole.UserRole)), None)
        self._rebuild()
        self.changed.emit(self.mapping())

    def _selected(self, current: QListWidgetItem | None, _previous=None) -> None:
        self.remove_button.setEnabled(current is not None)
        if current is None:
            return
        key = str(current.data(Qt.ItemDataRole.UserRole))
        styles = self._mapping.get(key, [])
        self.entry.setText(self._name_by_key.get(key, key))
        for style, check in self.style_checks.items():
            check.setChecked(not styles or style in styles)

    def _label(self, key: str, styles: list[str]) -> str:
        name = self._name_by_key.get(key, key)
        if not styles:
            scope = self.context.t("tous les styles")
        else:
            scope = ", ".join(STYLE_SHORT.get(style, style) for style in styles)
        return f"{name} · {scope}"

    def _rebuild(self, select: str | None = None) -> None:
        self.list.blockSignals(True)
        self.list.clear()
        for key in sorted(self._mapping, key=lambda k: self._name_by_key.get(k, k).casefold()):
            item = QListWidgetItem(self._label(key, self._mapping[key]))
            item.setData(Qt.ItemDataRole.UserRole, key)
            self.list.addItem(item)
            if key == select:
                self.list.setCurrentItem(item)
        self.list.blockSignals(False)
        self.list.setVisible(bool(self._mapping))
        self.remove_button.setEnabled(self.list.currentItem() is not None)

    def retranslate(self) -> None:
        t = self.context.t
        self.help.setText(
            t(
                "Pour ces White skills, chaque copie compte autant que la première : "
                "pas de rendement décroissant (ex. Groundwork en Front). Coche les "
                "styles concernés ; aucun coché = tous les styles."
            )
        )
        self.entry.setPlaceholderText(t("Rechercher une White Spark…"))
        self.add_button.setText(t("Ajouter"))
        self.remove_button.setText(t("Retirer"))
        describe_control(self.entry, t("Skills build defining"), self.entry.placeholderText())
        describe_control(self.list, t("Skills build defining"))
        self._rebuild(
            select=(
                str(self.list.currentItem().data(Qt.ItemDataRole.UserRole))
                if self.list.currentItem() is not None
                else None
            )
        )
