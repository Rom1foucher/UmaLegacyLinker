"""Loop project editor for the Transfer Helper scope dialog.

Projects come from ``transfer_helper.loop_protection.projects``: the four
built-in UmaLadder presets plus user projects. The desktop store keeps only
overrides (``transfer_loop_projects``): ``protect`` flags and edited lists for
built-in presets, complete entries for user projects. See
docs/LOOP_PROTECTION_SPEC.md.
"""

from __future__ import annotations

import copy
import json
import re
from typing import Any, Callable, Mapping

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCompleter,
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from uma_legacy_linker.loop_projects import MAX_NEEDED_SKILLS, MAX_NICE_SKILLS
from uma_legacy_linker.scoring_config import LEGACY_LOOP_PRESET_PROJECTS, deep_merge
from ui_qt.accessibility import describe_control

STORE_KEY = "transfer_loop_projects"
LEGACY_STORE_KEY = "transfer_loop_protection_presets"
PROJECT_FIELDS = ("label", "protect", "needed", "nice")

Translator = Callable[[str], str]


# Pure helpers ---------------------------------------------------------------

def load_overrides(store: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
    """Stored overrides, migrating the legacy Front/Pace/Late/End checkboxes."""
    raw = store.get(STORE_KEY)
    if raw not in (None, ""):
        try:
            value = json.loads(raw) if isinstance(raw, str) else raw
        except (TypeError, json.JSONDecodeError):
            value = None
        if isinstance(value, dict):
            return {
                str(key): dict(entry) for key, entry in value.items() if isinstance(entry, dict)
            }
    legacy = store.get(LEGACY_STORE_KEY)
    try:
        presets = json.loads(legacy) if isinstance(legacy, str) and legacy else legacy
    except (TypeError, json.JSONDecodeError):
        presets = None
    if not isinstance(presets, list):
        return {}
    chosen = {LEGACY_LOOP_PRESET_PROJECTS.get(str(preset)) for preset in presets}
    return {
        project: {"protect": project in chosen}
        for project in LEGACY_LOOP_PRESET_PROJECTS.values()
    }


def effective_projects(
    base: Mapping[str, Any], overrides: Mapping[str, Any]
) -> dict[str, dict[str, Any]]:
    merged = deep_merge(dict(base), dict(overrides))
    return {str(key): dict(value) for key, value in merged.items() if isinstance(value, dict)}


def protected_signature(projects: Mapping[str, Any]) -> dict[str, dict[str, list[str]]]:
    """What a report depends on: protected projects and their skill lists."""
    return {
        str(key): {
            "needed": list(project.get("needed") or []),
            "nice": list(project.get("nice") or []),
        }
        for key, project in sorted(projects.items())
        if isinstance(project, Mapping) and project.get("protect") and project.get("needed")
    }


def overrides_from(
    base: Mapping[str, Any], projects: Mapping[str, Mapping[str, Any]]
) -> dict[str, dict[str, Any]]:
    """Minimal overrides turning ``base`` into ``projects``."""
    result: dict[str, dict[str, Any]] = {}
    for key, project in projects.items():
        original = base.get(key)
        if isinstance(original, Mapping) and original.get("builtin"):
            delta = {
                field: copy.deepcopy(project.get(field))
                for field in PROJECT_FIELDS
                if project.get(field) != original.get(field)
            }
            if delta:
                result[key] = delta
        else:
            entry = {field: copy.deepcopy(project.get(field)) for field in PROJECT_FIELDS}
            entry["builtin"] = False
            entry["protect"] = bool(entry.get("protect"))
            entry["nice"] = list(entry.get("nice") or [])
            result[key] = entry
    return result


def new_project_key(label: str, existing: Mapping[str, Any]) -> str:
    stem = re.sub(r"[^a-z0-9]+", "_", label.casefold()).strip("_") or "project"
    key = f"user_{stem}"
    suffix = 2
    while key in existing:
        key = f"user_{stem}_{suffix}"
        suffix += 1
    return key


def protected_summary(projects: Mapping[str, Mapping[str, Any]], t: Translator) -> str:
    labels = [
        str(project.get("label") or key).split(" · ")[0]
        for key, project in projects.items() if project.get("protect")
    ]
    if not labels:
        return t("Aucun projet de loop protégé")
    return t("Loop protégés : {projects}").replace("{projects}", ", ".join(labels))


# Widgets ---------------------------------------------------------------------

class SkillListEditor(QWidget):
    """Search the White Spark catalogue and keep an ordered list of keys."""

    def __init__(
        self,
        title: str,
        keys: list[str],
        catalog: list[dict[str, Any]],
        t: Translator,
        *,
        maximum: int,
        carried: set[str] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._t = t
        self._maximum = maximum
        self._carried = carried
        self._by_name: dict[str, dict[str, Any]] = {}
        self._by_key: dict[str, dict[str, Any]] = {}
        for group in catalog:
            name = str(group.get("spark_name") or group.get("name") or group["catalog_key"])
            self._by_name.setdefault(name, group)
            key = str(group["catalog_key"])
            # "+" variants share the base key: show the base Spark name.
            if key not in self._by_key or str(
                self._by_key[key].get("spark_name") or ""
            ).endswith("+"):
                self._by_key[key] = group
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        self.title = QLabel(title)
        layout.addWidget(self.title)
        self.entry = QLineEdit()
        self.entry.setPlaceholderText(t("Rechercher une White Spark…"))
        self.entry.setEnabled(bool(catalog))
        completer_names = sorted(
            {
                str(group.get("spark_name") or group.get("name") or key)
                for key, group in self._by_key.items()
            }
        )
        completer = QCompleter(completer_names, self)
        completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        completer.setFilterMode(Qt.MatchFlag.MatchContains)
        self.entry.setCompleter(completer)
        self.add_button = QPushButton(t("Ajouter"))
        self.add_button.setEnabled(bool(catalog))
        self.remove_button = QPushButton(t("Retirer"))
        row = QHBoxLayout()
        row.addWidget(self.entry, 1)
        row.addWidget(self.add_button)
        row.addWidget(self.remove_button)
        layout.addLayout(row)
        self.list = QListWidget()
        self.list.setMinimumHeight(96)
        layout.addWidget(self.list, 1)
        for key in keys:
            self._append(key)
        self.add_button.clicked.connect(lambda _checked=False: self._add_from_entry())
        self.entry.returnPressed.connect(self._add_from_entry)
        completer.activated.connect(lambda _text: self._add_from_entry())
        self.remove_button.clicked.connect(self._remove_current)
        describe_control(self.entry, title, self.entry.placeholderText())
        describe_control(self.list, title)
        self._update_title(title)

    def _update_title(self, title: str | None = None) -> None:
        self._title_text = title or self._title_text
        self.title.setText(f"{self._title_text} ({self.list.count()}/{self._maximum})")

    def _append(self, key: str) -> None:
        group = self._by_key.get(key)
        name = str((group or {}).get("spark_name") or (group or {}).get("name") or key)
        if self._carried is not None and key not in self._carried:
            name = f"{name} · {self._t('aucun porteur dans la box')}"
        item = QListWidgetItem(name)
        item.setData(Qt.ItemDataRole.UserRole, key)
        self.list.addItem(item)

    def _add_from_entry(self) -> None:
        text = self.entry.text().strip()
        group = self._by_name.get(text) or self._by_key.get(text)
        if group is None or self.list.count() >= self._maximum:
            return
        key = str(group["catalog_key"])
        if key in self.keys():
            return
        self._append(key)
        self.entry.clear()
        self._update_title()

    def _remove_current(self) -> None:
        row = self.list.currentRow()
        if row >= 0:
            self.list.takeItem(row)
            self._update_title()

    def keys(self) -> list[str]:
        return [
            str(self.list.item(index).data(Qt.ItemDataRole.UserRole))
            for index in range(self.list.count())
        ]


def edit_project(
    parent: QWidget,
    project: dict[str, Any],
    catalog: list[dict[str, Any]],
    t: Translator,
    *,
    carried: set[str] | None = None,
    default: Mapping[str, Any] | None = None,
) -> dict[str, Any] | None:
    """Modal editor for one project; returns the edited copy or None."""
    dialog = QDialog(parent)
    dialog.setWindowTitle(t("Projet de loop"))
    dialog.setMinimumWidth(560)
    layout = QVBoxLayout(dialog)
    layout.setContentsMargins(20, 18, 20, 16)
    layout.setSpacing(12)
    name_label = QLabel(t("Nom"))
    name_entry = QLineEdit(str(project.get("label") or ""))
    name_entry.setEnabled(not project.get("builtin"))
    describe_control(name_entry, name_label.text())
    layout.addWidget(name_label)
    layout.addWidget(name_entry)
    help_label = QLabel(t(
        "Needed : les skills que tu veux faire passer de génération en génération. "
        "Nice : des bonus, qui ne départagent qu’à égalité."
    ))
    help_label.setWordWrap(True)
    layout.addWidget(help_label)
    lists = QHBoxLayout()
    needed = SkillListEditor(
        t("Needed"), list(project.get("needed") or []), catalog, t,
        maximum=MAX_NEEDED_SKILLS, carried=carried,
    )
    nice = SkillListEditor(
        t("Nice"), list(project.get("nice") or []), catalog, t,
        maximum=MAX_NICE_SKILLS, carried=carried,
    )
    lists.addWidget(needed, 1)
    lists.addWidget(nice, 1)
    layout.addLayout(lists, 1)
    if not catalog:
        hint = QLabel(t(
            "Catalogue de White Sparks indisponible. Générez-le depuis la page Liens pour choisir des sparks."
        ))
        hint.setWordWrap(True)
        layout.addWidget(hint)
    buttons = QDialogButtonBox(
        QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
    )
    buttons.button(QDialogButtonBox.StandardButton.Ok).setText(t("Enregistrer"))
    buttons.button(QDialogButtonBox.StandardButton.Cancel).setText(t("Annuler"))
    if default is not None:
        reset = buttons.addButton(t("Rétablir le preset"), QDialogButtonBox.ButtonRole.ResetRole)
        reset.setToolTip(t("Revenir aux listes du preset UmaLadder."))

        def restore() -> None:
            for editor, field in ((needed, "needed"), (nice, "nice")):
                editor.list.clear()
                for key in default.get(field) or []:
                    editor._append(str(key))
                editor._update_title()

        reset.clicked.connect(restore)
    layout.addWidget(buttons)

    def accept() -> None:
        needed_keys, nice_keys = needed.keys(), nice.keys()
        problem = ""
        if not name_entry.text().strip():
            problem = t("Donne un nom au projet.")
        elif not needed_keys:
            problem = t("Ajoute au moins un skill needed.")
        elif set(needed_keys) & set(nice_keys):
            problem = t("Un skill ne peut pas être à la fois needed et nice.")
        if problem:
            QMessageBox.warning(dialog, dialog.windowTitle(), problem)
            return
        dialog.accept()

    buttons.accepted.connect(accept)
    buttons.rejected.connect(dialog.reject)
    if dialog.exec() != QDialog.DialogCode.Accepted:
        return None
    edited = dict(project)
    edited.update({
        "label": name_entry.text().strip(),
        "needed": needed.keys(),
        "nice": nice.keys(),
    })
    return edited


class LoopProjectsEditor(QWidget):
    """Checkable project list with create, edit, duplicate and delete."""

    def __init__(
        self,
        base: Mapping[str, Any],
        overrides: Mapping[str, Any],
        catalog: list[dict[str, Any]],
        t: Translator,
        *,
        carried: set[str] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._base = {str(key): dict(value) for key, value in base.items() if isinstance(value, dict)}
        self._projects = effective_projects(self._base, overrides)
        self._catalog = catalog
        self._carried = carried
        self._t = t
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 6)
        layout.setSpacing(6)
        title = QLabel(t("Projets de loop protégés"))
        title.setToolTip(t(
            "Chaque projet coché garde ses meilleures lignées, la meilleure lignée de chaque personnage "
            "et les deux meilleurs porteurs de chaque skill needed. Un transfert n’est « sûr » que si "
            "le remplaçant porte le loop au moins aussi bien."
        ))
        layout.addWidget(title)
        self.list = QListWidget()
        self.list.setMinimumHeight(120)
        layout.addWidget(self.list)
        buttons = QHBoxLayout()
        self.edit_button = QPushButton(t("Modifier…"))
        self.new_button = QPushButton(t("Nouveau…"))
        self.duplicate_button = QPushButton(t("Dupliquer"))
        self.delete_button = QPushButton(t("Supprimer"))
        for button in (self.edit_button, self.new_button, self.duplicate_button, self.delete_button):
            buttons.addWidget(button)
        buttons.addStretch(1)
        layout.addLayout(buttons)
        describe_control(self.list, title.text(), title.toolTip())
        self.edit_button.clicked.connect(self._edit)
        self.new_button.clicked.connect(self._new)
        self.duplicate_button.clicked.connect(self._duplicate)
        self.delete_button.clicked.connect(self._delete)
        self.list.currentRowChanged.connect(lambda _row: self._update_buttons())
        self.list.itemDoubleClicked.connect(lambda _item: self._edit())
        self.list.itemChanged.connect(self._toggled)
        self._rebuild()
        # Never let a short dialog squeeze the buttons onto the list.
        self.setMinimumHeight(layout.minimumSize().height())

    # Data -------------------------------------------------------------------
    def projects(self) -> dict[str, dict[str, Any]]:
        return copy.deepcopy(self._projects)

    def overrides(self) -> dict[str, dict[str, Any]]:
        return overrides_from(self._base, self._projects)

    def _current_key(self) -> str | None:
        item = self.list.currentItem()
        return str(item.data(Qt.ItemDataRole.UserRole)) if item else None

    # View -------------------------------------------------------------------
    def _rebuild(self, select: str | None = None) -> None:
        self.list.blockSignals(True)
        self.list.clear()
        ordered = sorted(
            self._projects.items(),
            key=lambda pair: (not pair[1].get("builtin"), str(pair[1].get("label") or pair[0]).casefold()),
        )
        for key, project in ordered:
            label = str(project.get("label") or key)
            needed = len(project.get("needed") or [])
            suffix = (self._t("UmaLadder") if project.get("builtin") else self._t("Perso"))
            item = QListWidgetItem(f"{label} · {suffix} · {needed} needed")
            item.setData(Qt.ItemDataRole.UserRole, key)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(
                Qt.CheckState.Checked if project.get("protect") else Qt.CheckState.Unchecked
            )
            self.list.addItem(item)
            if key == select:
                self.list.setCurrentItem(item)
        self.list.blockSignals(False)
        self._update_buttons()

    def _update_buttons(self) -> None:
        key = self._current_key()
        project = self._projects.get(key or "") or {}
        self.edit_button.setEnabled(bool(key))
        self.duplicate_button.setEnabled(bool(key))
        self.delete_button.setEnabled(bool(key) and not project.get("builtin"))

    def _toggled(self, item: QListWidgetItem) -> None:
        key = str(item.data(Qt.ItemDataRole.UserRole))
        if key in self._projects:
            self._projects[key]["protect"] = item.checkState() == Qt.CheckState.Checked

    # Actions ----------------------------------------------------------------
    def _edit(self) -> None:
        key = self._current_key()
        if not key:
            return
        project = self._projects[key]
        default = self._base.get(key) if project.get("builtin") else None
        edited = edit_project(
            self, project, self._catalog, self._t, carried=self._carried, default=default,
        )
        if edited is not None:
            self._projects[key] = edited
            self._rebuild(key)

    def _new(self) -> None:
        project = {"label": "", "builtin": False, "protect": True, "needed": [], "nice": []}
        edited = edit_project(self, project, self._catalog, self._t, carried=self._carried)
        if edited is not None:
            key = new_project_key(edited["label"], self._projects)
            self._projects[key] = edited
            self._rebuild(key)

    def _duplicate(self) -> None:
        key = self._current_key()
        if not key:
            return
        source = self._projects[key]
        project = {
            "label": self._t("{name} (copie)").replace("{name}", str(source.get("label") or key)),
            "builtin": False,
            "protect": bool(source.get("protect")),
            "needed": list(source.get("needed") or []),
            "nice": list(source.get("nice") or []),
        }
        edited = edit_project(self, project, self._catalog, self._t, carried=self._carried)
        if edited is not None:
            new_key = new_project_key(edited["label"], self._projects)
            self._projects[new_key] = edited
            self._rebuild(new_key)

    def _delete(self) -> None:
        key = self._current_key()
        if not key or self._projects.get(key, {}).get("builtin"):
            return
        self._projects.pop(key, None)
        self._rebuild()
