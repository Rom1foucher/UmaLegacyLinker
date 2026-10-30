from __future__ import annotations

import os
import unittest
from types import SimpleNamespace

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from uma_legacy_linker.veteran_identity import (
    uma_label, veteran_name, technical_veteran_tooltip,
)


class UmaDisplayTests(unittest.TestCase):
    def test_character_precedes_costume_without_exposing_id(self):
        identity = {'uma_name': 'Copano Rickey',
                    'card_name': '[Eightfold☆Fortune] Copano Rickey (109801)',
                    'card_id': 109801}
        self.assertEqual(veteran_name(identity), 'Copano Rickey - Eightfold☆Fortune')
        self.assertIn('109801', technical_veteran_tooltip(identity))
        self.assertIn(veteran_name(identity), technical_veteran_tooltip(identity))
        self.assertEqual(identity['card_id'], 109801)

    def test_missing_character_and_plain_names_remain_readable(self):
        self.assertEqual(uma_label('', '[Reeling in the Big One] Seiun Sky'),
                         'Seiun Sky - Reeling in the Big One')
        self.assertEqual(uma_label('Fuji Kiseki', 'Fuji Kiseki'), 'Fuji Kiseki')
        self.assertEqual(uma_label('', 'Fuji Kiseki'), 'Fuji Kiseki')


class PlannerRenderingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])

    def test_number_fits_beside_integrated_stepper(self):
        from PySide6.QtWidgets import QSpinBox, QStyle, QStyleOptionSpinBox
        from ui_qt.theme import application_stylesheet
        previous = self.app.styleSheet()
        try:
            for theme in ('light', 'dark'):
                self.app.setStyleSheet(application_stylesheet(theme, 'olive'))
                spin = QSpinBox()
                spin.setRange(0, 2000)
                spin.setValue(2000)
                spin.resize(110, 48)
                spin.show()
                self.app.processEvents()
                edit = spin.lineEdit()
                self.assertGreaterEqual(edit.contentsRect().width(),
                                        edit.fontMetrics().horizontalAdvance('2000') + 2)
                option = QStyleOptionSpinBox()
                spin.initStyleOption(option)
                up = spin.style().subControlRect(QStyle.ComplexControl.CC_SpinBox,
                                                option, QStyle.SubControl.SC_SpinBoxUp, spin)
                down = spin.style().subControlRect(QStyle.ComplexControl.CC_SpinBox,
                                                  option, QStyle.SubControl.SC_SpinBoxDown, spin)
                self.assertEqual(up.left(), down.left())
                self.assertLess(up.center().y(), down.center().y())
                self.assertLess(edit.geometry().right(), up.left())
                spin.close()
        finally:
            self.app.setStyleSheet(previous)

    def test_combo_tooltip_tracks_and_clears_with_selected_item(self):
        from PySide6.QtCore import Qt
        from ui_qt.components import ThemedComboBox
        combo = ThemedComboBox()
        combo.addItem('No costume', None)
        combo.addItem('Seiun Sky - Reeling in the Big One', 106001)
        combo.setItemData(1, 'Full identity · Card ID: 106001', Qt.ItemDataRole.ToolTipRole)
        combo.setCurrentIndex(1)
        self.assertEqual(combo.toolTip(), 'Full identity · Card ID: 106001')
        combo.setCurrentIndex(0)
        self.assertEqual(combo.toolTip(), '')
        combo.close()

    def test_diagnostic_navigation_and_search_keep_report_content(self):
        from ui_qt.diagnostic_dialog import DiagnosticDialog
        from ui_qt.presentation import _section
        context = SimpleNamespace(t=lambda text: text)
        html = '<h2>Old title</h2><p>Score 80.14</p>'
        html += _section('Affinité') + '<p>317 affinity points</p>'
        html += _section('Calcul du score global') + '<p>Unique contribution 18.5</p>'
        html += _section('Identity') + '<p>Copano Rickey - Eightfold☆Fortune</p>'
        dialog = DiagnosticDialog(context, html, 'Seiun Sky - Reeling in the Big One')
        dialog.show()
        self.app.processEvents()
        self.assertEqual(dialog.sections.count(), 4)
        self.assertIn('Unique contribution 18.5', dialog.report.toPlainText())
        self.assertNotIn('Old title', dialog.report.toPlainText())
        dialog.sections.setCurrentRow(2)
        dialog.search.setText('Unique contribution')
        dialog.find_next()
        self.assertEqual(dialog.report.textCursor().selectedText(), 'Unique contribution')
        dialog.find_next()
        self.assertEqual(dialog.report.textCursor().selectedText(), 'Unique contribution')
        dialog.sections.setCurrentRow(3)
        dialog.search.setText('Eightfold☆Fortune')
        dialog.find_next()
        self.assertEqual(dialog.report.textCursor().selectedText(), 'Eightfold☆Fortune')
        dialog.close()

    def test_remote_names_keep_width_tooltips_and_selected_diagnostic_after_sort(self):
        import tempfile
        from pathlib import Path
        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import QLabel
        from ui_qt.context import AppContext
        from ui_qt.result_panes import OnlineResultsPane
        from uma_legacy_linker.application import SettingsStore
        with tempfile.TemporaryDirectory() as temporary:
            context = AppContext(SettingsStore(Path(temporary) / 'config.json'))
            pane = OnlineResultsPane(context)
            local = {'uma_name': 'Seiun Sky',
                     'card_name': '[Reeling in the Big One] Seiun Sky', 'card_id': 106001}
            candidate = {'uma_name': 'Fuji Kiseki',
                         'card_name': '[Shooting Star Revue] Fuji Kiseki', 'card_id': 100501}
            pane.set_payload({'results': [
                {'fixed_parent': local, 'candidate': candidate, 'score': 80.14},
                {'fixed_parent': candidate, 'candidate': local, 'score': 70.2},
            ]}, 'parent')
            pane.resize(1200, 800)
            pane.show()
            self.app.processEvents()
            for column in (2, 3):
                self.assertGreaterEqual(pane.table.columnWidth(column), 180)
            pane.table.sortByColumn(0, Qt.SortOrder.AscendingOrder)
            index = pane.model.index(0, 2)
            self.assertEqual(index.data(), 'Seiun Sky - Reeling in the Big One')
            self.assertIn('106001', index.data(Qt.ItemDataRole.ToolTipRole))
            pane.table.selectRow(0)
            pane.table.sortByColumn(1, Qt.SortOrder.AscendingOrder)
            self.app.processEvents()
            selected_name = veteran_name(pane.selected_row()['fixed_parent'])
            labels = ' '.join(label.text() for label in pane.detail.header.findChildren(QLabel))
            self.assertIn(selected_name, labels)
            self.assertFalse(any(button.text() == context.t("Voir la lignée")
                                 for button in pane.detail.findChildren(type(pane.lineage_button))))
            pane.close()
            pane.deleteLater()
