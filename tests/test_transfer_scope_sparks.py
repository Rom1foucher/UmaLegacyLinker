from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import pytest

pytest.importorskip("PySide6")

from PySide6.QtWidgets import QApplication, QDialog, QLineEdit, QListWidget, QPushButton

from ui_qt.context import AppContext
from ui_qt.layout_audit import _dispose_widget
from ui_qt.pages_transfer import TransferPage
from uma_legacy_linker.application import SettingsStore


class TransferScopeProtectedSparksTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.application = QApplication.instance() or QApplication([])

    def test_protected_sparks_keep_base_names_across_reopen_when_plus_variants_exist(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            output = root / "output"
            output.mkdir(parents=True, exist_ok=True)
            (output / "skill_condition_catalog.json").write_text(
                json.dumps(
                    {
                        "white_skill_spark_groups": [
                            {
                                "catalog_key": "racing_spirit_stamina",
                                "spark_name": "Racing Spirit: Stamina",
                                "direct_support_hint_card_count": 1,
                            },
                            {
                                "catalog_key": "racing_spirit_stamina",
                                "spark_name": "Racing Spirit: Stamina +",
                                "direct_support_hint_card_count": 1,
                            },
                            {
                                "catalog_key": "ignited_spirit_wit",
                                "spark_name": "Ignited Spirit: Wit",
                                "direct_support_hint_card_count": 1,
                            },
                            {
                                "catalog_key": "ignited_spirit_wit",
                                "spark_name": "Ignited Spirit: Wit +",
                                "direct_support_hint_card_count": 1,
                            },
                        ]
                    }
                ),
                encoding="utf-8",
            )
            store = SettingsStore(root / "config.json")
            store.update({"output_dir": str(output)})
            page = TransferPage(AppContext(store))

            seen_reopened_items: list[str] = []
            seen_completer_items: list[str] = []

            def add_and_accept(dialog: QDialog) -> int:
                entries = [
                    edit
                    for edit in dialog.findChildren(QLineEdit)
                    if edit.placeholderText() == "Rechercher une White Spark…"
                ]
                assert len(entries) == 1
                entry = entries[0]
                completer = entry.completer()
                assert completer is not None
                seen_completer_items.extend(completer.model().stringList())
                add_button = next(
                    btn
                    for btn in dialog.findChildren(QPushButton)
                    if btn.text() == "Ajouter"
                )
                for spark_name in ("Racing Spirit: Stamina", "Ignited Spirit: Wit"):
                    entry.setText(spark_name)
                    add_button.click()
                return QDialog.DialogCode.Accepted

            with patch.object(QDialog, "exec", add_and_accept):
                page.open_scope_dialog()

            self.assertEqual(
                seen_completer_items,
                ["Ignited Spirit: Wit", "Racing Spirit: Stamina"],
            )
            self.assertEqual(
                page._scope_values()["loop_protection_skills"],
                ["racing_spirit_stamina", "ignited_spirit_wit"],
            )

            # Reopen on a fresh TransferPage backed by the same persisted store.
            _dispose_widget(page, self.application)
            reopened = TransferPage(AppContext(SettingsStore(root / "config.json")))

            def inspect_and_reject(dialog: QDialog) -> int:
                spark_list = dialog.findChild(
                    QListWidget, "transferProtectedSparksList"
                )
                assert spark_list is not None
                seen_reopened_items.extend(
                    spark_list.item(index).text() for index in range(spark_list.count())
                )
                return QDialog.DialogCode.Rejected

            with patch.object(QDialog, "exec", inspect_and_reject):
                reopened.open_scope_dialog()

            self.assertEqual(
                seen_reopened_items,
                ["Racing Spirit: Stamina", "Ignited Spirit: Wit"],
            )
            _dispose_widget(reopened, self.application)

    def test_loop_project_skill_editor_filters_plus_from_completer_and_resolves_base(self) -> None:
        from ui_qt.loop_projects_dialog import SkillListEditor

        catalog = [
            {"catalog_key": "ignited_spirit_wit", "spark_name": "Ignited Spirit: Wit +"},
            {"catalog_key": "ignited_spirit_wit", "spark_name": "Ignited Spirit: Wit"},
            {"catalog_key": "racing_spirit_stamina", "spark_name": "Racing Spirit: Stamina"},
            {"catalog_key": "racing_spirit_stamina", "spark_name": "Racing Spirit: Stamina +"},
        ]
        editor = SkillListEditor(
            "Needed",
            [],
            catalog,
            lambda text: text,
            maximum=5,
        )
        completer = editor.entry.completer()
        assert completer is not None
        self.assertEqual(
            completer.model().stringList(),
            ["Ignited Spirit: Wit", "Racing Spirit: Stamina"],
        )

        # Typing either the base name or the "+" name adds the base key and displays the base Spark.
        editor.entry.setText("Racing Spirit: Stamina +")
        editor.add_button.click()
        editor.entry.setText("Ignited Spirit: Wit")
        editor.add_button.click()

        self.assertEqual(editor.keys(), ["racing_spirit_stamina", "ignited_spirit_wit"])
        self.assertEqual(
            [editor.list.item(i).text() for i in range(editor.list.count())],
            ["Racing Spirit: Stamina", "Ignited Spirit: Wit"],
        )
        _dispose_widget(editor, self.application)


if __name__ == "__main__":
    unittest.main()
