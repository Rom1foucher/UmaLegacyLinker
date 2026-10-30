import os
import unittest
from types import SimpleNamespace

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PySide6.QtWidgets import QApplication, QLabel


class DiagnosticSectionsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        from tests.test_result_inspector import ResultInspectorTests
        self.fixture = ResultInspectorTests('test_summary_keeps_zero_probability_and_exposes_conflicts')
        self.fixture.app = self.app
        self.fixture.setUp()
        self.panel = self.fixture.panel
        self.row = self.fixture.row

    def tearDown(self):
        self.fixture.tearDown()

    def test_probability_is_in_header_and_preserves_zero(self):
        self.assertIn('25.0%', self.fixture.labels(self.panel.header))
        self.row['distance_s_summary']['probability_reach_s'] = 0
        self.panel.setHtml('')
        self.fixture.flush()
        self.assertIn('0.0%', self.fixture.labels(self.panel.header))
        self.assertEqual(len(self.panel.findChildren(QLabel, 'identityPortrait')), 2)

    def test_probability_uses_legacy_details_when_summary_is_absent(self):
        detail = self.row.pop('distance_s_summary')
        self.row['component_details'] = {'pink': {'distance_s': detail}}
        self.panel.setHtml('')
        self.fixture.flush()
        self.assertIn('25.0%', self.fixture.labels(self.panel.header))

    def test_portrait_uses_cached_image_without_network(self):
        from PySide6.QtCore import QObject, Signal
        from PySide6.QtGui import QPixmap, QColor
        from ui_qt.identity_portrait import IdentityPortrait
        class Repository(QObject):
            image_ready = Signal(str, object)
            def pixmap(self, _kind, _asset_id):
                pixmap = QPixmap(60, 120)
                pixmap.fill(QColor('#c43d30'))
                return pixmap
        repository = Repository()
        context = SimpleNamespace(store=object(), _image_repository=repository)
        from unittest.mock import patch
        with patch('ui_qt.identity_portrait.image_repository', return_value=repository):
            portrait = IdentityPortrait(context, {'card_id': 102002, 'uma_name': 'Seiun Sky'})
        self.assertFalse(portrait.pixmap().isNull())
        self.assertEqual(portrait.pixmap().width(), 40)
        self.assertEqual(portrait.accessibleName(), 'Seiun Sky')
        portrait.deleteLater()

    def test_rank_transition_is_centered_for_one_or_two_badges(self):
        for ranks in [('A', 'A'), ('B', 'S')]:
            widget = self.panel._rank_transition_widget(*ranks)
            widget.resize(200, 36)
            widget.show()
            self.app.processEvents()
            labels = widget.findChildren(QLabel)
            left = min(label.geometry().left() for label in labels)
            right = max(label.geometry().right() for label in labels)
            self.assertLessEqual(abs((left + right) / 2 - widget.rect().center().x()), 2)
            widget.close()
            widget.deleteLater()

    def test_diagnostic_uses_same_chips_without_merging_parents(self):
        from ui_qt.presentation import result_detail_html
        from ui_qt.result_inspector import SparkChip
        self.panel.setHtml(result_detail_html(self.row, 'pair', 'fr'))
        dialog = self.panel._create_diagnostic_dialog()
        spark_title = self.panel.context.t('Résumé des Sparks par parent')
        self.assertIn(spark_title, dialog.section_names)
        dialog.sections.setCurrentRow(dialog.section_names.index(spark_title))
        page = dialog.content_stack.currentWidget()
        self.assertEqual(len(page.parent_groups), 2)
        chips = [chip for chip in page.findChildren(SparkChip) if chip.name == 'Triumphant Pulse']
        self.assertEqual(len(chips), 2)
        self.assertEqual([chip.entry['stars'] for chip in chips], [3, 3])
        self.assertNotIn('Facteurs principaux', dialog.section_names)
        self.assertNotIn('Préparation Distance', dialog.section_names)
        score_title = self.panel.context.t('Calcul du score global')
        dialog.show()
        self.app.processEvents()
        dialog.sections.setCurrentRow(dialog.section_names.index(score_title))
        dialog.search.setText('Triumphant Pulse')
        dialog.find_next()
        spark_page = dialog.native_pages[spark_title]
        self.assertIs(dialog.content_stack.currentWidget(), spark_page)
        focused = self.app.focusWidget()
        self.assertIsInstance(focused, SparkChip)
        self.assertEqual(focused.name, 'Triumphant Pulse')
        plan_title = self.panel.context.t('Planning G1 d’affinité')
        dialog.sections.setCurrentRow(dialog.section_names.index(plan_title))
        dialog.search.setText('42.50')
        dialog.find_next()
        self.assertIs(dialog.content_stack.currentWidget(), dialog.report)
        self.assertIn('42.50', dialog.report.toPlainText())
        dialog.sections.setCurrentRow(dialog.section_names.index(score_title))
        self.assertIs(dialog.content_stack.currentWidget(), dialog.report)
        text = dialog.report.toPlainText()
        self.assertIn(score_title, text)
        self.assertNotIn('Planning G1', text)
        self.assertNotIn('Résumé des Sparks', text)
        dialog.close()
        dialog.deleteLater()

    def test_planning_variants_keep_dates_conflicts_and_filtering(self):
        from ui_qt.diagnostic_sections import RacePlanSection
        standard = {'optimal_bonus': 0, 'optimal_affinity_race_count': 0,
                    'scheduled_objective_race_count': 1, 'races': [
                        {'name': 'Affinity Cup', 'shared': True, 'affinity_bonus': 6,
                         'planning_status': 'objective_conflict', 'planned_slot': None},
                        {'name': 'Mandatory Trial', 'mandatory_objective': True,
                         'planning_status': 'scheduled', 'planned_slot': {'year': 2, 'month': 5, 'half': 1}}]}
        track = {'optimal_bonus': 6, 'optimal_affinity_race_count': 1,
                 'scheduled_objective_race_count': 0, 'races': [
                     {'name': 'Affinity Cup', 'shared': True, 'affinity_bonus': 6,
                      'planning_status': 'scheduled', 'planned_slot': {'year': 2, 'month': 5, 'half': 1}}]}
        page = RacePlanSection(SimpleNamespace(t=lambda text: text),
                               {'schedule_variants': {'standard': standard, 'trackblazer': track}})
        self.assertEqual(page.table.rowCount(), 2)
        self.assertIn('Conflit objectif', [page.table.item(i, 4).text() for i in range(2)])
        page.filter.setText('Affinity')
        self.assertEqual(sum(not page.table.isRowHidden(i) for i in range(2)), 1)
        page.variant.setCurrentIndex(1)
        self.assertEqual(page.table.rowCount(), 1)
        self.assertEqual(page.table.item(0, 1).text(), 'Y2 · 5/1')
        self.assertEqual(page.table.item(0, 3).text(), '+6')
        self.assertEqual(page.table.item(0, 4).text(), 'Planifiée')
        page.close()
        page.deleteLater()

    def test_assumed_race_keeps_its_effective_bonus_without_a_calendar_date(self):
        from ui_qt.diagnostic_sections import RacePlanSection
        plan = {'races': [{
            'name': 'Unlisted Trial',
            'affinity_bonus': 6,
            'effective_affinity_bonus': 3,
            'planning_status': 'assumed_eligible_missing_mdb_metadata',
            'planned_slot': None,
        }]}
        page = RacePlanSection(SimpleNamespace(t=lambda text: text), plan)
        self.assertEqual(page.table.item(0, 1).text(), '—')
        self.assertEqual(page.table.item(0, 3).text(), '+3')
        self.assertEqual(page.table.item(0, 4).text(), 'Retenue sans données calendrier')
        self.assertIn('Bonus potentiel : 6', page.table.item(0, 3).toolTip())
        self.assertIn('Bonus retenu : 3', page.table.item(0, 3).toolTip())
        page.close()
        page.deleteLater()

    def test_affinity_and_score_remain_readable_without_raw_component_keys(self):
        from ui_qt.presentation import result_detail_html
        self.row['affinity'].update(base=100, g1_bonus=44, parent_parent_base=20)
        self.row['score_breakdown']['components'] = {
            'surface_aptitude': {'component_score': 80, 'weight': .1, 'points': 8},
            'blue': {'component_score': 75, 'weight': .2, 'points': 15},
        }
        html = result_detail_html(self.row, 'pair', 'fr')
        self.assertIn('Aptitude terrain', html)
        self.assertIn('Total des contributions', html)
        self.assertIn('23.00', html)
        self.assertIn('Base', html)
        self.assertNotIn('Facteurs principaux', html)
        self.assertNotIn('Préparation Distance', html)
