"""Native, flowing sections for dense diagnostic data."""
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView, QFrame, QGridLayout, QHBoxLayout, QHeaderView,
    QLabel, QLineEdit, QScrollArea, QTableWidget, QTableWidgetItem,
    QVBoxLayout, QWidget,
)
from ui_qt.components import ThemedComboBox, section_label, muted_label
from ui_qt.identity_portrait import IdentityPortrait
from ui_qt.theme import COLORS
from ui_qt.typography import FONT_FAMILY_MONO, css_point_size
from ui_qt.table_typography import enable_tabular_numbers


class ParentSparkSummaryContent(QWidget):
    def __init__(self, context, branches, identities, parent=None):
        super().__init__(parent)
        # Import at construction time: the inspector also opens the dialog.
        from ui_qt.result_inspector import _FlowLayout, SparkChip
        self.setAccessibleName(context.t('Résumé des Sparks par parent'))
        root = QVBoxLayout(self)
        root.setContentsMargins(12, 12, 12, 12)
        root.setSpacing(16)
        self.parent_groups = []
        for index, (name, families) in enumerate(branches):
            panel = QFrame()
            panel.setObjectName('panel')
            panel.setAccessibleName(f'P{index + 1} : {name}')
            layout = QVBoxLayout(panel)
            layout.setContentsMargins(12, 12, 12, 12)
            heading = QHBoxLayout()
            if index < len(identities):
                heading.addWidget(IdentityPortrait(context, identities[index]))
            title = section_label(f'P{index + 1} — {name}')
            title.setWordWrap(True)
            heading.addWidget(title, 1)
            layout.addLayout(heading)
            layout.addWidget(muted_label(context.t('Parent + ses deux parents')))
            groups = [('Bleues', families.get('blue', []), 'blue'),
                      ('Roses', families.get('pink', []), 'pink'),
                      ('Vertes', families.get('green', []), 'green')]
            other = families.get('other', [])
            for factor_type, label in (('white_skill', 'Whites courantes'),
                                       ('white_race', 'Whites de course'),
                                       ('scenario', 'Scénario')):
                groups.append((label, [e for e in other if e.get('type') == factor_type], 'border'))
            remaining = [e for e in other if e.get('type') not in {'white_skill', 'white_race', 'scenario'}]
            groups.append(('Autres Sparks', remaining, 'border'))
            for label, entries, color in groups:
                if not entries:
                    continue
                layout.addWidget(muted_label(f'{context.t(label).upper()}  {len(entries)}'))
                frame = QFrame()
                frame.setStyleSheet(f'QFrame {{border:0;border-left:2px solid {COLORS[color]};}}')
                flow = _FlowLayout(frame)
                for source in entries:
                    entry = dict(source)
                    # Each branch keeps its own stars, probability and copies.
                    entry['parent_tag'] = f'P{index + 1}' if entry.get('is_direct') else ''
                    flow.addWidget(SparkChip(entry, context))
                layout.addWidget(frame)
            root.addWidget(panel)
            self.parent_groups.append(panel)
        root.addStretch(1)

    def _matching_chips(self, text):
        from ui_qt.result_inspector import SparkChip
        query = text.casefold()
        return [chip for chip in self.findChildren(SparkChip)
                if query in (chip.name + ' ' + chip.meta).casefold()]

    def has_text(self, text):
        return bool(self._matching_chips(text))

    def find_text(self, text, *, backward=False):
        matches = self._matching_chips(text)
        if not matches:
            return False
        query = text.casefold()
        if getattr(self, '_last_query', '') != query:
            self._match_index = -1 if not backward else 0
        self._last_query = query
        self._match_index = (getattr(self, '_match_index', -1) + (-1 if backward else 1)) % len(matches)
        target = matches[self._match_index]
        target.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        target.setFocus()
        ancestor = self.parentWidget()
        while ancestor is not None and not isinstance(ancestor, QScrollArea):
            ancestor = ancestor.parentWidget()
        if ancestor is not None:
            ancestor.ensureWidgetVisible(target)
        return True


class ParentSparkSummary(QScrollArea):
    """Scrollable wrapper retained by the sectioned diagnostic dialog."""

    def __init__(self, context, branches, identities, parent=None):
        super().__init__(parent)
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setAccessibleName(context.t('Résumé des Sparks par parent'))
        self.content = ParentSparkSummaryContent(context, branches, identities)
        self.parent_groups = self.content.parent_groups
        self.setWidget(self.content)

    def has_text(self, text):
        return self.content.has_text(text)

    def find_text(self, text, *, backward=False):
        return self.content.find_text(text, backward=backward)


class RacePlanSection(QWidget):
    def __init__(self, context, plan, parent=None, *, flat=False):
        super().__init__(parent)
        self.context, self.plan = context, plan
        self.flat = bool(flat)
        self.setAccessibleName(context.t('Planning G1 d’affinité'))
        root = QVBoxLayout(self)
        root.setContentsMargins(12, 12, 12, 12)
        root.setSpacing(12)
        root.addWidget(section_label(context.t('Planning G1 d’affinité')))
        controls = QHBoxLayout()
        self.variant = ThemedComboBox()
        self.variant.setAccessibleName(context.t('Variante du planning'))
        self.variant.addItem(context.t('Standard avec objectifs'), 'standard')
        if (plan.get('schedule_variants') or {}).get('trackblazer'):
            self.variant.addItem('Trackblazer', 'trackblazer')
        self.filter = QLineEdit()
        self.filter.setPlaceholderText(context.t('Filtrer les courses'))
        self.filter.setAccessibleName(self.filter.placeholderText())
        controls.addWidget(self.variant)
        controls.addWidget(self.filter, 1)
        root.addLayout(controls)
        self.summary = QGridLayout()
        self.summary.setSpacing(8)
        root.addLayout(self.summary)
        self.note = muted_label('')
        root.addWidget(self.note)
        self.table = QTableWidget(0, 5)
        headers = ('Course', 'Date', 'Groupe', 'Bonus', 'Statut')
        self.table.setHorizontalHeaderLabels([context.t(title) for title in headers])
        self.table.horizontalHeaderItem(1).setToolTip(context.t('Année · mois / quinzaine'))
        self.table.horizontalHeader().setDefaultAlignment(
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        )
        self.table.horizontalHeaderItem(3).setTextAlignment(
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        )
        enable_tabular_numbers(self.table)
        self.table.verticalHeader().hide()
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setWordWrap(False)
        self.table.setAccessibleName(context.t('Courses du planning'))
        self.table.verticalHeader().setDefaultSectionSize(42)
        if self.flat:
            self.table.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        for column, width in enumerate((270, 130, 150, 75, 185)):
            self.table.setColumnWidth(column, width)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        root.addWidget(self.table, 1)
        self.variant.currentIndexChanged.connect(self.refresh)
        self.filter.textChanged.connect(self._filter_rows)
        self.refresh()

    def refresh(self, *_args):
        t = self.context.t
        key = self.variant.currentData()
        variants = self.plan.get('schedule_variants') or {}
        selected = variants.get(key) or self.plan
        self.races = list(selected.get('races') or [])
        conflicts = sum(
            race.get('planning_status') in {'objective_conflict', 'calendar_conflict'}
            for race in self.races
        )
        while self.summary.count():
            item = self.summary.takeAt(0)
            if item.widget():
                item.widget().hide()
                item.widget().deleteLater()
        affinity_count = selected.get('optimal_affinity_race_count')
        if affinity_count is None:
            affinity_count = selected.get('optimal_race_count')
        metrics = [
            (
                t('Bonus optimal avec objectifs')
                if key == 'standard'
                else t('Bonus optimal Trackblazer'),
                selected.get('optimal_bonus'),
            ),
            (
                t('G1 d’affinité planifiées'),
                affinity_count,
            ),
            (t('Courses d’objectif planifiées'), selected.get('scheduled_objective_race_count')),
            (t('Conflits'), conflicts),
        ]
        for index, (label, value) in enumerate(metrics):
            card = QFrame()
            card.setObjectName('subtlePanel')
            layout = QVBoxLayout(card)
            layout.setContentsMargins(10, 8, 10, 8)
            caption = muted_label(label)
            layout.addWidget(caption)
            number = QLabel(str(value) if value is not None else '—')
            color = COLORS['warning'] if index == 3 and conflicts else COLORS['text']
            number.setStyleSheet(
                f'color:{color};font-family:"{FONT_FAMILY_MONO}";'
                f'font-size:{css_point_size("heading")};font-weight:700;'
            )
            layout.addWidget(number)
            self.summary.addWidget(card, index // 2, index % 2)
        streak = (selected.get('streaks') or {}).get('max_consecutive')
        self.note.setText(t('Série maximale') + f' : {streak if streak is not None else "—"}')
        status_labels = {
            'scheduled': 'Planifiée',
            'assumed_eligible_missing_mdb_metadata': 'Retenue sans données calendrier',
            'objective_conflict': 'Conflit objectif',
            'calendar_conflict': 'Conflit calendrier',
            'below_win_cutoff': 'Sous le seuil',
            'missing_calendar': 'Date indisponible',
            'capacity_limit': 'Limite de courses',
        }
        self.table.setRowCount(len(self.races))
        for row, race in enumerate(sorted(self.races, key=self._date_key)):
            name = str(race.get('name') or '—')
            slot = race.get('planned_slot') or {}
            date = (
                f"Y{slot.get('year', '—')} · "
                f"{slot.get('month', '—')}/{slot.get('half', '—')}"
                if slot
                else '—'
            )
            status = race.get('planning_status') or ('scheduled' if slot else '')
            sources = race.get('source_sides') or []
            if race.get('mandatory_objective'):
                group = t('Course d’objectif')
            elif race.get('shared') or name in self.plan.get('common_g1_names', []):
                group = t('Communes')
            elif 'left' in sources or name in self.plan.get('left_only_g1_names', []):
                group = 'P1'
            elif 'right' in sources or name in self.plan.get('right_only_g1_names', []):
                group = 'P2'
            else:
                group = '—'
            potential = race.get('affinity_bonus')
            if status == 'assumed_eligible_missing_mdb_metadata':
                bonus = race.get('effective_affinity_bonus', potential)
            elif status == 'scheduled':
                bonus = potential
            else:
                bonus = 0 if potential is not None else None
            values = (
                name,
                date,
                group,
                f'+{bonus}' if bonus is not None else '—',
                t(status_labels.get(status, status or 'Donnée indisponible')),
            )
            for column, value in enumerate(values):
                item = QTableWidgetItem(str(value))
                details = [name, group, values[-1]]
                if race.get('sources'):
                    details.append(' / '.join(str(source) for source in race['sources']))
                if potential is not None:
                    details.append(f'{t("Bonus potentiel")} : {potential}')
                if bonus is not None and bonus != potential:
                    details.append(f'{t("Bonus retenu")} : {bonus}')
                item.setToolTip('\n'.join(details))
                if column == 3:
                    item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                if status in {
                    'assumed_eligible_missing_mdb_metadata',
                    'objective_conflict',
                    'calendar_conflict',
                    'missing_calendar',
                }:
                    item.setForeground(QColor(COLORS['warning']))
                self.table.setItem(row, column, item)
        self._filter_rows()
        self._sync_table_height()

    @staticmethod
    def _date_key(race):
        slot = race.get('planned_slot') or {}
        return (slot.get('year', 99), slot.get('month', 99), slot.get('half', 99), str(race.get('name', '')))

    def _filter_rows(self, *_args):
        query = self.filter.text().strip().casefold()
        for row in range(self.table.rowCount()):
            text = ' '.join(
                item.text()
                for col in range(self.table.columnCount())
                if (item := self.table.item(row, col)) is not None
            )
            self.table.setRowHidden(row, query not in text.casefold())
        self._sync_table_height()

    def _sync_table_height(self):
        if not self.flat:
            return
        header_height = self.table.horizontalHeader().height()
        if header_height <= 0:
            header_height = self.table.horizontalHeader().sizeHint().height()
        row_height = self.table.verticalHeader().defaultSectionSize()
        visible_rows = sum(
            not self.table.isRowHidden(row)
            for row in range(self.table.rowCount())
        )
        frame = self.table.frameWidth() * 2
        self.table.setFixedHeight(max(34, header_height + visible_rows * row_height + frame + 2))
