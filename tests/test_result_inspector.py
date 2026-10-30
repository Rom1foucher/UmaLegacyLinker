"""Interaction checks for the native inspector, independent of network and user data."""
import os
import unittest
from types import SimpleNamespace

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
try:
    from PySide6.QtCore import QCoreApplication, QEvent
    from PySide6.QtWidgets import QApplication, QFrame, QLabel, QToolButton, QPushButton
except ImportError:
    QApplication = None


@unittest.skipUnless(QApplication is not None, 'PySide6 unavailable')
class ResultInspectorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        from ui_qt.result_inspector import ResultInspector
        from uma_legacy_linker.i18n import translate_text
        self.context = SimpleNamespace(language='fr')
        self.context.t = lambda text: translate_text(text, self.context.language)
        self.row = {
            'score': 42.5, 'parent_1': {'card_name': 'Fuji', 'sparks': [
                {'type': 'blue_stat', 'name': 'Power', 'stars': 3},
                {'type': 'red_aptitude', 'name': 'Sprint', 'stars': 2},
                {'type': 'unique', 'name': 'Triumphant Pulse', 'stars': 3},
                {'type': 'white_skill', 'name': 'Winter Runner', 'stars': 2}]},
            'parent_2': {'card_name': 'Oguri', 'sparks': [
                {'type': 'unique', 'name': 'Triumphant Pulse', 'stars': 3},
                {'type': 'white_skill', 'name': 'Sprinting Gear', 'stars': 3}]},
            'affinity': {'total': 144},
            'distance_s_summary': {'base_rank_label': 'A', 'initial_rank_label': 'S', 'probability_reach_s': 0.25},
            'aptitude_summaries': {
                'surface': {'base_rank_label': 'B', 'initial_rank_label': 'A', 'probability_reach_s': 0.4},
                'style': {'base_rank_label': 'A', 'initial_rank_label': 'A', 'probability_reach_s': 0},
            },
            'race_affinity_plan': {'races': [{'name': 'Japan Cup', 'planning_status': 'objective_conflict'}],
                'optimal_bonus': 105, 'optimal_affinity_race_count': 21,
                'common_g1_names': ['Arima Kinen'],
                'schedule_variants': {'trackblazer': {'optimal_bonus': 114}}},
            'score_breakdown': {'components': {'surface_aptitude': {'component_score': 80, 'weight': .1, 'points': 8}}},
        }
        self.mode = 'pair'
        self.panel = ResultInspector(self.context, lambda: self.row, lambda: self.mode,
                                     lambda: {'surface': 'turf', 'distance': 'sprint', 'style': 'pace_chaser'})
        self.panel.resize(390, 800)
        self.panel.setHtml('<p>Full diagnostic</p>')
        self.panel.show()
        self.app.processEvents()

    def tearDown(self):
        self.panel.close()
        self.panel.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)

    def labels(self, widget):
        return ' '.join(label.text() for label in widget.findChildren(QLabel))

    def flush(self):
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.app.processEvents()

    def test_summary_keeps_zero_probability_and_exposes_conflicts(self):
        text = self.labels(self.panel)
        for expected in ('42.50', '144', '1 G1', '0 obj.', '+105', 'Trackblazer +114', 'conflits 1'):
            self.assertIn(expected, text)
        from PySide6.QtWidgets import QTabWidget
        self.assertEqual(self.panel.findChildren(QTabWidget), [])
        self.assertFalse(any(button.isCheckable() for button in self.panel.findChildren(QToolButton)))
        self.assertTrue(any('Japan Cup' in label.toolTip() for label in self.panel.findChildren(QLabel)))
        self.assertIsNone(self.panel.lineage_button)

    def test_chips_wrap_and_long_names_remain_available(self):
        from ui_qt.result_inspector import SparkChip
        long_name = 'A very long Spark name ' * 8
        self.row['parent_1']['sparks'] += [
            {'type': 'white_skill', 'name': name, 'stars': 2}
            for name in ['First skill', 'Second skill', 'Third skill', long_name]
        ]
        self.panel.setHtml('')
        self.flush()
        chips = self.panel.findChildren(SparkChip)
        self.assertTrue(any(c.name == 'Winter Runner' for c in chips))
        self.assertTrue(any(c.name == 'Sprinting Gear' for c in chips))
        long_chip = next(c for c in chips if c.name == long_name)
        self.assertIn(long_name, long_chip.toolTip())
        for width in (390, 520):
            self.panel.resize(width, 800)
            self.flush()
            for chip in chips:
                self.assertLessEqual(chip.geometry().right(), chip.parentWidget().width())
            self.assertEqual(self.panel.scroll.horizontalScrollBar().maximum(), 0)
        group = long_chip.parentWidget()
        self.assertGreater(len({c.y() for c in group.findChildren(SparkChip)}), 1)

    def test_empty_selection_and_reload_do_not_reuse_deleted_header(self):
        self.row = None
        self.panel.setHtml('')
        self.flush()
        self.panel.set_lineage_enabled(False)
        self.assertEqual(self.panel.branches, [])
        self.row = {'card_name': 'New candidate', 'score': 12}
        self.mode = 'future'
        self.context.language = 'en'
        self.panel.setHtml('New diagnostic')
        self.flush()
        self.assertEqual(len(self.panel.branches), 1)
        self.assertIn('New candidate', self.labels(self.panel))
        self.panel.set_lineage_enabled(True)
        self.assertIsNone(self.panel.lineage_button)

    def test_diagnostic_remains_available_without_expanding_summary(self):
        buttons = [button.text() for button in self.panel.findChildren(QPushButton)]
        self.assertIn('Diagnostic', buttons)
        self.assertFalse(any('Calcul du score' in text for text in buttons))

    def test_same_spark_from_both_parents_is_one_combined_chip(self):
        from ui_qt.result_inspector import SparkChip
        green = [chip for chip in self.panel.findChildren(SparkChip) if chip.name == 'Triumphant Pulse']
        self.assertEqual(len(green), 1)
        self.assertEqual(green[0].entry['stars'], 6)
        self.assertEqual(green[0].meta, 'P1/P2 · ×2')

    def test_aptitude_targets_and_legacy_spark_categories_remain_visible(self):
        text = self.labels(self.panel)
        for expected in ('Aptitudes — héritage visé', 'Terrain', 'Turf', 'CHANCE S', '40.0%', 'Distance', '25.0%'):
            self.assertIn(expected, text)
        self.assertIsNotNone(self.panel.findChild(QFrame, 'aptitudeTable'))
        rank_labels = [label for label in self.panel.findChildren(QLabel) if label.accessibleName().startswith('Rang ')]
        self.assertTrue(any(label.accessibleName() == 'Rang B' for label in rank_labels))
        self.assertTrue(any(label.accessibleName() == 'Rang A' for label in rank_labels))
        from ui_qt.result_inspector import SparkChip
        chips = self.panel.findChildren(SparkChip)
        aptitude = next(chip for chip in chips if chip.name == 'Sprint')
        self.assertEqual(aptitude.entry['stars'], 2)
        self.assertEqual(aptitude.meta, 'P1')
        self.assertIn('2 étoiles', aptitude.toolTip())

    def test_guaranteed_inheritance_displays_one_hundred_percent(self):
        from ui_qt.presentation import _spark_probability_text
        self.assertEqual(_spark_probability_text({'has_probability': True, 'failure_probability': 0}), '100.00%')

    def test_remote_friend_id_is_copyable(self):
        self.mode = 'online_parent'
        self.row['fixed_parent'] = self.row.pop('parent_1')
        self.row['candidate'] = self.row.pop('parent_2')
        self.row['candidate']['online'] = {'trainer_name': 'Trainer', 'friend_code': '123456789'}
        self.panel.setHtml('remote')
        self.flush()
        self.assertIn('Trainer', self.labels(self.panel.header))
        button = next(b for b in self.panel.findChildren(QToolButton) if b.text() == 'Friend ID 123456789')
        button.click()
        self.assertEqual(QApplication.clipboard().text(), '123456789')

    def test_real_result_panes_update_on_selection_sort_and_clear(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from ui_qt.context import AppContext
        from ui_qt.result_panes import ResultPane, OnlineResultsPane
        from uma_legacy_linker.application import SettingsStore
        with TemporaryDirectory() as folder:
            context = AppContext(SettingsStore(Path(folder) / 'config.json'))
            for kind in ('pair', 'branch', 'future', 'online_parent', 'online_grandparent'):
                with self.subTest(kind=kind):
                    if kind.startswith('online'):
                        pane = OnlineResultsPane(context)
                        row = dict(self.row, fixed_parent=self.row['parent_1'], fixed_grandparent=self.row['parent_1'], candidate=self.row['parent_2'])
                        pane.set_payload({'results': [row]}, 'parent' if kind == 'online_parent' else 'grandparent')
                    else:
                        pane = ResultPane(kind, context)
                        row = self.row if kind == 'pair' else dict(self.row['parent_1'], score=42.5)
                        pane.set_rows([row], {})
                    self.app.processEvents()
                    self.assertIn('42.50', self.labels(pane.detail.header))
                    pane.table.clearSelection()
                    self.flush()
                    self.assertEqual(pane.detail.branches, [])
                    pane.table.selectRow(0)
                    pane.retranslate()
                    self.flush()
                    self.assertTrue(pane.detail.branches)
                    pane.deleteLater()
                    self.flush()


    def test_compact_results_keep_table_or_inspector_readable(self):
        import tempfile
        from pathlib import Path
        from ui_qt.context import AppContext
        from ui_qt.result_panes import ResultPane
        from uma_legacy_linker.application import SettingsStore
        with tempfile.TemporaryDirectory() as temporary:
            context = AppContext(SettingsStore(Path(temporary) / 'config.json'))
            pane = ResultPane('pair', context)
            pane.resize(1200, 700)
            pane.show()
            self.app.processEvents()
            pane.set_detail_hidden(False)
            pane.resize(700, 700)
            self.app.processEvents()
            self.assertTrue(pane.table.isVisible())
            self.assertFalse(pane.detail.isVisible())
            pane.detail_toggle.click()
            self.app.processEvents()
            self.assertTrue(pane.detail.isVisible())
            self.assertFalse(pane.table.isVisible())
            pane.resize(1200, 700)
            self.app.processEvents()
            self.assertTrue(pane.table.isVisible())
            self.assertTrue(pane.detail.isVisible())
            pane.close()
            pane.deleteLater()
            self.flush()

