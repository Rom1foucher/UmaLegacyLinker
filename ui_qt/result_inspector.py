"""Compact, flowing Spark summary for the result side panel."""
from __future__ import annotations

from math import cos, pi, sin
from typing import Callable

from PySide6.QtCore import QPointF, QRect, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPolygonF
from PySide6.QtWidgets import (
    QApplication, QFrame, QGridLayout, QHBoxLayout, QLabel, QLayout,
    QScrollArea, QSizePolicy, QToolButton,
    QVBoxLayout, QWidget, QPushButton,
)
from ui_qt.diagnostic_dialog import DiagnosticDialog
from ui_qt.identity_portrait import IdentityPortrait
from uma_legacy_linker.veteran_identity import veteran_name, technical_veteran_tooltip
from ui_qt.lineage_nodes import build_result_lineage_nodes
from ui_qt.presentation import (
    _g1_plan, _spark_branch_entries, _spark_probability_text,
    _spark_recap_branches, extract_parent_training_aptitudes, profile_summary,
)
from ui_qt.theme import COLORS
from ui_qt.typography import (
    FONT_FAMILY_MONO, FONT_FAMILY_SANS, point_size, css_point_size,
    apply_text_rendering, enable_text_antialiasing,
)
from ui_qt.rank_badges import rank_pixmap
from uma_legacy_linker.i18n import profile_label


def _number(value):
    try:
        return float(value or 0)
    except (ValueError, TypeError):
        return 0.0


def _label(text, *, color=None, role='caption', bold=False):
    label = QLabel(str(text))
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setWordWrap(True)
    label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    label.setStyleSheet(
        f"background:transparent;border:0;color:{color or COLORS['text']};"
        f"font-size:{css_point_size(role)};font-weight:{700 if bold else 400};"
    )
    return label


class _FlowLayout(QLayout):
    """Wrap badges at the actual panel width, with correct scroll-area height."""
    def __init__(self, parent=None):
        super().__init__(parent)
        self.items = []
        self.setContentsMargins(7, 2, 0, 2)
        self.setSpacing(4)

    def addItem(self, item):
        self.items.append(item)

    def count(self):
        return len(self.items)

    def itemAt(self, index):
        return self.items[index] if 0 <= index < len(self.items) else None

    def takeAt(self, index):
        return self.items.pop(index) if 0 <= index < len(self.items) else None

    def expandingDirections(self):
        return Qt.Orientation(0)

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, width):
        return self._arrange(QRect(0, 0, width, 0), measure=True)

    def minimumSize(self):
        return QSize(0, 26 if self.items else 0)

    def sizeHint(self):
        return self.minimumSize()

    def setGeometry(self, rect):
        super().setGeometry(rect)
        self._arrange(rect)

    def _arrange(self, rect, *, measure=False):
        left, top, right, bottom = self.getContentsMargins()
        width = max(1, rect.width() - left - right)
        x, y, row_height = 0, top, 0
        for item in self.items:
            size = item.sizeHint()
            chip_width = min(width, size.width())
            if x and x + chip_width > width:
                x = 0
                y += row_height + self.spacing()
                row_height = 0
            if not measure:
                item.setGeometry(QRect(rect.x() + left + x, rect.y() + y, chip_width, size.height()))
            x += chip_width + self.spacing()
            row_height = max(row_height, size.height())
        return y + row_height + bottom


class SparkChip(QWidget):
    """Badge with stars, skill name, probability and carrier markers."""
    def __init__(self, entry, context, parent=None):
        super().__init__(parent)
        self.entry = entry
        self.name = str(entry.get('name') or '—')
        self.circle = self.name.endswith('○')
        self.display_name = self.name[:-1].rstrip() if self.circle else self.name
        self.chance = _spark_probability_text(entry)
        copies = int(entry.get('copy_count') or 0)
        direct = '/'.join(entry.get('direct_parents') or []) or entry.get('parent_tag') or ('P' if entry.get('is_direct') else '')
        self.meta = ' · '.join(part for part in (
            self.chance, direct, f'×{copies}' if copies > 1 else '',
        ) if part)
        self.text_font = apply_text_rendering(QFont(FONT_FAMILY_SANS))
        self.text_font.setPointSizeF(point_size('caption'))
        self.text_font.setWeight(QFont.Weight.DemiBold)
        self.meta_font = apply_text_rendering(QFont(FONT_FAMILY_SANS))
        self.meta_font.setPointSizeF(point_size('micro'))
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        self.setFixedHeight(max(24, QFontMetrics(self.text_font).height() + 8))
        star_count = int(entry.get('stars') or 0)
        star_label = context.t('Étoile' if star_count == 1 else 'Étoiles').lower()
        description = f"{star_count} {star_label} · {self.name}"
        tooltip = [description]
        if self.chance:
            tooltip.append(f"{context.t('Probabilité d’héritage sur la run')} : {self.chance}")
        if entry.get('is_direct'):
            tooltip.append(context.t('présent sur le parent direct'))
        if entry.get('direct_parents'):
            tooltip.append(' / '.join(entry['direct_parents']))
        if entry.get('parent_tag'):
            tooltip.append(entry['parent_tag'])
        if copies > 1:
            tooltip.append(f"×{copies} · {context.t('Parent + ses deux parents')}")
        if entry.get('is_score_priority'):
            tooltip.append(context.t('priorité majeure'))
        elif entry.get('is_score_useful'):
            tooltip.append(context.t('white utile au profil'))
        self.setToolTip('\n'.join(tooltip))
        self.setAccessibleName(description)
        self.setAccessibleDescription('\n'.join(tooltip[1:]))

    def sizeHint(self):
        fm = QFontMetrics(self.text_font)
        width = fm.horizontalAdvance(str(self.entry.get('stars') or 0)) + 18
        width += fm.horizontalAdvance(self.display_name) + (11 if self.circle else 0) + 14
        if self.meta:
            width += QFontMetrics(self.meta_font).horizontalAdvance(self.meta) + 12
        return QSize(width, self.height())

    def paintEvent(self, event):
        entry = self.entry
        key = {'blue_stat': 'blue', 'red_aptitude': 'pink', 'unique': 'green',
               'scenario': None}.get(entry.get('type'))
        color = QColor(COLORS[key or 'text'])
        border = QColor(COLORS[key or 'border'])
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        enable_text_antialiasing(painter)
        painter.setBrush(QColor(COLORS['raised']))
        painter.setPen(border)
        painter.drawRect(self.rect().adjusted(0, 0, -1, -1))
        painter.setFont(self.text_font)
        painter.setPen(color)
        fm = QFontMetrics(self.text_font)
        baseline = (self.height() + fm.ascent() - fm.descent()) // 2
        stars = str(int(entry.get('stars') or 0))
        painter.drawText(6, baseline, stars)
        x = 8 + fm.horizontalAdvance(stars)
        painter.setBrush(color)
        painter.setPen(Qt.PenStyle.NoPen)
        cy = self.height() / 2
        painter.drawPolygon(QPolygonF([
            QPointF(x + 4 + (4 if i % 2 == 0 else 1.8) * cos(-pi / 2 + i * pi / 5),
                    cy + (4 if i % 2 == 0 else 1.8) * sin(-pi / 2 + i * pi / 5))
            for i in range(10)
        ]))
        x += 13
        meta_width = QFontMetrics(self.meta_font).horizontalAdvance(self.meta) + 10 if self.meta else 0
        available = max(0, self.width() - x - meta_width - 7 - (11 if self.circle else 0))
        display = fm.elidedText(self.display_name, Qt.TextElideMode.ElideRight, available)
        painter.setPen(color)
        painter.drawText(x, baseline, display)
        if self.circle and display == self.display_name:
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawEllipse(QPointF(x + fm.horizontalAdvance(display) + 6, cy), 3, 3)
        if self.meta:
            painter.setFont(self.meta_font)
            painter.setPen(QColor(COLORS['muted']))
            painter.drawText(self.rect().adjusted(0, 0, -6, 0),
                             Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, self.meta)
        if self.hasFocus():
            painter.setBrush(Qt.BrushStyle.NoBrush)
            pen = painter.pen()
            pen.setColor(QColor(COLORS['focus']))
            pen.setWidth(2)
            painter.setPen(pen)
            painter.drawRect(self.rect().adjusted(1, 1, -2, -2))


class _RankArrow(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(16, 24)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        pen = painter.pen()
        pen.setColor(QColor(COLORS['muted']))
        pen.setWidthF(1.5)
        painter.setPen(pen)
        y = self.height() / 2
        painter.drawLine(2, y, 13, y)
        painter.drawLine(9, y - 4, 13, y)
        painter.drawLine(9, y + 4, 13, y)


class ResultInspector(QWidget):
    lineage_requested = Signal()

    def __init__(self, context, row_provider: Callable, mode_provider: Callable,
                 profile_provider: Callable, parent=None):
        super().__init__(parent)
        self.context, self.row_provider = context, row_provider
        self.mode_provider, self.profile_provider = mode_provider, profile_provider
        self.setMinimumWidth(390)
        self.setObjectName('resultInspector')
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self._lineage_enabled = False
        self.lineage_button = None
        self.branches = []
        self._diagnostic_html = ''
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        self.header = QFrame()
        self.header.setObjectName('inspectorHeader')
        self.header_layout = QVBoxLayout(self.header)
        self.header_layout.setContentsMargins(12, 9, 12, 9)
        self.header_layout.setSpacing(7)
        root.addWidget(self.header)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.content = QWidget()
        self.body = QVBoxLayout(self.content)
        self.body.setContentsMargins(12, 10, 12, 12)
        self.body.setSpacing(8)
        self.scroll.setWidget(self.content)
        root.addWidget(self.scroll, 1)

    def set_lineage_enabled(self, enabled):
        self._lineage_enabled = enabled
        if self.lineage_button is not None:
            self.lineage_button.setEnabled(enabled)

    @staticmethod
    def _clear(layout):
        while layout.count():
            item = layout.takeAt(0)
            if item.widget():
                item.widget().hide()
                item.widget().deleteLater()
            elif item.layout():
                ResultInspector._clear(item.layout())
                item.layout().deleteLater()

    def setHtml(self, html):
        """Consume the result-update pipeline; retain its full report on demand."""
        self._diagnostic_html = html
        self.setStyleSheet(f"""
            QWidget#resultInspector {{ background:{COLORS['surface']}; }}
            QFrame#inspectorHeader {{ border-bottom:1px solid {COLORS['border']}; }}
            QFrame#inspectorBranch {{ border-top:1px solid {COLORS['line']}; }}
            QScrollArea {{ border:0; background:transparent; }}
            QToolButton {{ text-align:left; padding:3px 2px; border:0; background:transparent; color:{COLORS['muted']}; font-size:{css_point_size('micro')}; }}
            QToolButton:hover {{ color:{COLORS['text']}; background:{COLORS['raised']}; }}
            QPushButton#inspectorDiagnosticButton {{
                min-height:28px; padding:3px 10px; font-size:{css_point_size('caption')};
                background:{COLORS['raised']}; border:1px solid {COLORS['border']};
            }}
            QPushButton#inspectorDiagnosticButton:hover {{ border-color:{COLORS['text']}; }}
            QPushButton#inspectorDiagnosticButton:focus {{ border:2px solid {COLORS['focus']}; }}
            QToolButton:focus {{ border:1px solid {COLORS['focus']}; }}

        """)
        self._clear(self.header_layout)
        self._clear(self.body)
        self.lineage_button = None
        self.branches = []
        self._branch_identities = []
        row = self.row_provider()
        if not row:
            self.header_layout.addWidget(_label(self.context.t('Sélectionne une ligne pour afficher le diagnostic.'), color=COLORS['muted']))
            return
        t = self.context.t
        mode = self.mode_provider()
        nodes = build_result_lineage_nodes(None, row, mode)
        for position, positions in _spark_recap_branches(nodes, mode):
            node = nodes.get(position) or {}
            name = veteran_name(node)
            self.branches.append((name, _spark_branch_entries(nodes, position, positions)))
            self._branch_identities.append(node)
        families = self._combine_branches()
        toolbar = QHBoxLayout()
        rank = row.get('_rank')
        caption = t('Paire finale') if len(self.branches) == 2 else t('Futur grand-parent') if mode == 'future' else t('Lignée candidate')
        heading = _label(f"#{rank} · {caption}" if rank else caption,
                         color=COLORS['muted'], role='caption', bold=True)
        toolbar.addWidget(heading, 1)
        diagnostic = QPushButton(t('Diagnostic'))
        diagnostic.setObjectName('inspectorDiagnosticButton')
        diagnostic.setToolTip(t('Ouvrir le diagnostic détaillé'))
        diagnostic.clicked.connect(self._open_diagnostic)
        toolbar.addWidget(diagnostic)
        self.header_layout.addLayout(toolbar)
        self._diagnostic_subject = ' + '.join(name for name, _ in self.branches)
        if not self.branches and row.get('card_name'):
            self._diagnostic_subject = veteran_name(row)
            self.header_layout.addWidget(_label(self._diagnostic_subject, role='body_large', bold=True))
        for index, (name, _entries) in enumerate(self.branches, 1):
            identity_row = QHBoxLayout()
            identity_row.setSpacing(10)
            if len(self.branches) > 1:
                role = _label(f'P{index}', color=COLORS['muted'], role='micro', bold=True)
                role.setFixedWidth(22)
                identity_row.addWidget(role)
            identity_row.addWidget(IdentityPortrait(self.context, self._branch_identities[index - 1]))
            label = _label(name, role='body_large', bold=True)
            label.setToolTip(technical_veteran_tooltip(self._branch_identities[index - 1]))
            identity_row.addWidget(label, 1)
            self.header_layout.addLayout(identity_row)
        online = (row.get('candidate') or {}).get('online') or {}
        friend = str(online.get('friend_code') or '')
        if friend:
            remote = QHBoxLayout()
            remote.addWidget(_label(online.get('trainer_name') or '', color=COLORS['muted'], role='micro'), 1)
            copy = QToolButton()
            copy.setText(f'Friend ID {friend}')
            copy.setToolTip(t('Copier le Friend ID'))
            copy.setAccessibleName(t('Copier le Friend ID'))

            def copy_friend():
                QApplication.clipboard().setText(friend)
                copy.setText(t('Copié !'))
            copy.clicked.connect(copy_friend)
            remote.addWidget(copy)
            self.header_layout.addLayout(remote)
        affinity = row.get('affinity') or row.get('final_parent_affinity') or row.get('final_branch_affinity') or {}
        value = affinity.get('potential_total', affinity.get('total', row.get('affinity_raw')))
        distance_detail = row.get('distance_s_summary') or ((row.get('component_details') or {}).get('pink') or {}).get('distance_s') or {}
        probability = distance_detail.get('probability_reach_s')
        plan = _g1_plan(row)
        common_count = affinity.get('common_g1_count')
        if common_count is None:
            common_count = len(plan.get('common_g1_names') or [])
        white_count = sum(entry.get('type') in {'white_skill', 'white_race'} for entry in families['other'])
        affinity_label = t('Contribution affinité') if mode == 'future' else t('Potentiel final') if mode == 'online_grandparent' else t('Affinité')
        metrics = QHBoxLayout()
        metrics.setSpacing(6)
        for label, number, is_probability in (
            (t('Score de lignée'), f"{_number(row.get('score')):.2f}", False),
            (affinity_label, f'{_number(value):.0f}' if value is not None else '—', False),
            ('P(S)', self._probability_text(probability), True),
        ):
            card = QFrame()
            card.setObjectName('inspectorMetric')
            card.setStyleSheet(f'QFrame#inspectorMetric {{ background:{COLORS["raised"]};border:1px solid {COLORS["border"]}; }}')
            metric = QVBoxLayout(card)
            metric.setContentsMargins(9, 8, 9, 8)
            metric.setSpacing(4)
            metric.addWidget(_label(label.upper(), color=COLORS['muted'], role='micro'))
            values = QHBoxLayout()
            values.setSpacing(6)
            if is_probability:
                badge = QLabel()
                badge.setPixmap(rank_pixmap('S', 28, self.devicePixelRatioF()))
                badge.setFixedSize(28, 28)
                badge.setAccessibleName(t('Distance S'))
                values.addWidget(badge)
                card.setToolTip(self._distance_support_tooltip(row))
            numeric = _label(number, role='heading', bold=True)
            numeric.setWordWrap(False)
            numeric.setStyleSheet(numeric.styleSheet() + f'font-family:"{FONT_FAMILY_MONO}";')
            values.addWidget(numeric, 1)
            metric.addLayout(values)
            metrics.addWidget(card, 1)
        self.header_layout.addLayout(metrics)
        self.header_layout.addWidget(_label(
            f"{t('G1 communes')} : {common_count if common_count is not None else '—'}    "
            f"{t('Whites')} : {white_count}", color=COLORS['muted'], role='caption'))
        profile = profile_summary(self.profile_provider(), self.context.language)
        if profile and profile != '—':
            self.header_layout.addWidget(_label(profile, color=COLORS['muted'], role='micro'))
        self._render_aptitudes(row)
        if mode in {'online_grandparent', 'future'}:
            self._render_parent_training_aptitudes(row, mode=mode)
        self._render_plan(row)
        self._render_sparks(families)
        self.body.addWidget(_label(t('P1/P2 : Spark présente sur le parent direct · étoiles cumulées entre les deux branches'), color=COLORS['muted'], role='micro'))
        self.body.addStretch(1)

    @staticmethod
    def _probability_text(probability):
        return f'{100 * _number(probability):.1f}%' if probability is not None else '—'

    def _distance_support_tooltip(self, row):
        detail = row.get('distance_s_summary') or ((row.get('component_details') or {}).get('pink') or {}).get('distance_s') or {}
        parts = [self.context.t('Probabilité Distance S') + ': ' +
                 self._probability_text(detail.get('probability_reach_s'))]
        for key, title in (('total_stars', 'Étoiles'), ('carrier_count', 'Porteurs'),
                           ('parent_carrier_count', 'Parents directs'),
                           ('procs_required_for_s', 'Procs requis pour S')):
            if detail.get(key) is not None:
                parts.append(f'{self.context.t(title)} : {detail[key]}')
        return '\n'.join(parts)

    def _render_aptitudes(self, row):
        profile = self.profile_provider() or {}
        pink_details = (row.get('component_details') or {}).get('pink') or {}
        dimensions = row.get('aptitude_summaries') or pink_details.get('dimensions') or {}
        distance = row.get('distance_s_summary') or pink_details.get('distance_s') or {}
        sources = {'surface': dimensions.get('surface') or {},
                   'distance': distance,
                   'style': dimensions.get('style') or {}}
        labels = {'surface': 'Terrain', 'distance': 'Distance', 'style': 'Style'}
        rows = []
        for key in ('surface', 'distance', 'style'):
            detail = sources[key]
            if not detail:
                continue
            code = str(profile.get(key) or '')
            target = self.context.t(profile_label(key, code, self.context.language)) if code else ''
            base = str(detail.get('base_rank_label') or '—')
            initial = str(detail.get('initial_rank_label') or base)
            chance = detail.get('probability_reach_s')
            rows.append((labels[key], target or self.context.t(labels[key]), base, initial, chance))
        if not rows:
            return

        self.body.addWidget(_label(
            self.context.t('Aptitudes — héritage visé'), bold=True,
        ))
        table = QFrame()
        table.setObjectName('aptitudeTable')
        table.setStyleSheet(
            f"QFrame#aptitudeTable {{ border:1px solid {COLORS['border']}; }}"
        )
        grid = QGridLayout(table)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(0)
        headings = ('Aptitude', 'Cible', 'Départ', 'Chance S')
        for column, title in enumerate(headings):
            cell = _label(self.context.t(title).upper(), color=COLORS['muted'], role='micro', bold=True)
            cell.setStyleSheet(
                f"background:{COLORS['surface']};border-right:1px solid {COLORS['border']};"
                f"border-bottom:1px solid {COLORS['border']};padding:6px 8px;"
                f"color:{COLORS['muted']};font-size:{css_point_size('micro')};font-weight:600;"
            )
            cell.setMinimumWidth(0)
            cell.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            grid.addWidget(cell, 0, column)
        for column, stretch in enumerate((22, 34, 26, 18)):
            grid.setColumnStretch(column, stretch)
        for index, (label, target, base, initial, chance) in enumerate(rows, start=1):
            values = (
                self.context.t(label), target,
                self._rank_transition_widget(base, initial),
                self._aptitude_chance_label(chance),
            )
            for column, value in enumerate(values):
                if isinstance(value, QWidget):
                    cell = value
                else:
                    cell = _label(value, role='caption', bold=column == 1)
                    if column == 3:
                        cell.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                if column == 2:
                    cell.setObjectName('aptitudeRankCell')
                    cell.setStyleSheet(
                        f"QWidget#aptitudeRankCell {{ background:{COLORS['raised']};"
                        f"border-right:1px solid {COLORS['line']};"
                        f"border-bottom:1px solid {COLORS['line']};padding:0; }}"
                    )
                else:
                    cell.setStyleSheet(cell.styleSheet() +
                        f"background:{COLORS['raised']};border-right:1px solid {COLORS['line']};"
                        f"border-bottom:1px solid {COLORS['line']};padding:5px 8px;"
                    )
                if column != 2:
                    cell.setMinimumWidth(0)
                    cell.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
                grid.addWidget(cell, index, column)
        self.body.addWidget(table)

    def _render_parent_training_aptitudes(self, row, *, mode: str = 'online_grandparent'):
        summary = extract_parent_training_aptitudes(row, self.profile_provider())
        if not summary:
            return
        t = self.context.t
        title_key = (
            'Aptitudes du parent à entraîner (avec ce GP)'
            if mode == 'future'
            else 'Aptitudes du parent à entraîner — roll Pink'
        )
        self.body.addWidget(_label(t(title_key), bold=True))

        eligible_count = int(summary['eligible_count'])
        per_chance = self._probability_text(summary['per_eligible_probability']) if eligible_count else '—'
        meta_parts = [
            t('{count} aptitudes A · {chance} par Pink')
            .replace('{count}', str(eligible_count))
            .replace('{chance}', per_chance)
        ]
        if summary['promoted_count'] > 0:
            meta_parts.append(
                t('dont {promoted} passée(s) A').replace(
                    '{promoted}', str(summary['promoted_count'])
                )
            )
        if summary['has_ace_targets'] and eligible_count > 0:
            meta_parts.append(
                f"{t('Chance Pink cible Ace')} : {self._probability_text(summary['ace_target_roll_probability'])}"
            )
        meta_label = _label(' · '.join(meta_parts), color=COLORS['muted'], role='micro')
        meta_label.setMinimumWidth(0)
        meta_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.body.addWidget(meta_label)

        if summary['is_single_gp_preview']:
            preview_label = _label(
                t('Aperçu avec ce GP seul (GP2 non inclus)'),
                color=COLORS['muted'],
                role='micro',
            )
            preview_label.setMinimumWidth(0)
            preview_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            self.body.addWidget(preview_label)

        table = QFrame()
        table.setObjectName('parentAptitudeTable')
        table.setStyleSheet(
            f"QFrame#parentAptitudeTable {{ border:1px solid {COLORS['border']}; }}"
        )
        grid = QGridLayout(table)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(0)

        headings = (
            (t('Aptitude').upper(), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
            (t('Départ').upper(), Qt.AlignmentFlag.AlignCenter),
            ('★', Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter),
            (t('Roll Pink').upper(), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter),
        )
        for column, (text, alignment) in enumerate(headings):
            cell = _label(text, color=COLORS['muted'], role='micro', bold=True)
            cell.setAlignment(alignment)
            cell.setStyleSheet(
                f"background:{COLORS['surface']};border-right:1px solid {COLORS['border']};"
                f"border-bottom:1px solid {COLORS['border']};padding:5px 7px;"
                f"color:{COLORS['muted']};font-size:{css_point_size('micro')};font-weight:600;"
            )
            cell.setMinimumWidth(0)
            cell.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            grid.addWidget(cell, 0, column)
        for column, stretch in enumerate((40, 26, 12, 22)):
            grid.setColumnStretch(column, stretch)

        for row_index, item in enumerate(summary['rows'], start=1):
            is_ace = bool(item['is_ace_target'])
            is_promoted = bool(item['promoted_to_a'])
            is_a = bool(item['is_a'])
            row_bg = COLORS['surface'] if (is_ace or is_promoted) else COLORS['raised']
            top_border = (
                f"border-top:1px solid {COLORS['border']};"
                if item['group_start'] and row_index > 1
                else ""
            )

            name_cell = QWidget()
            name_cell.setObjectName('parentAptitudeNameCell')
            name_cell.setMinimumWidth(0)
            name_cell.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            left_accent = (
                f"border-left:3px solid {COLORS['pink']};"
                if is_ace
                else (f"border-left:3px solid {COLORS['accent']};" if is_promoted else "")
            )
            name_cell.setStyleSheet(
                f"QWidget#parentAptitudeNameCell {{ background:{row_bg};{left_accent}{top_border}"
                f"border-right:1px solid {COLORS['line']};"
                f"border-bottom:1px solid {COLORS['line']}; }}"
            )
            name_layout = QHBoxLayout(name_cell)
            name_layout.setContentsMargins(7, 4, 6, 4)
            name_layout.setSpacing(4)
            name_color = COLORS['text'] if (is_ace or is_promoted or is_a) else COLORS['muted']
            name_label = _label(
                item['factor_name'],
                color=name_color,
                role='caption',
                bold=(is_ace or is_promoted or is_a),
            )
            name_label.setWordWrap(False)
            name_label.setMinimumWidth(0)
            name_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            tip_parts = [
                f"{item['factor_name']} : {item['base_rank_label']} → {item['initial_rank_label']}"
            ]
            if is_ace:
                tip_parts.append(t('Cible Ace'))
            if is_promoted:
                tip_parts.append(t('Aptitude passée à A grâce aux GP'))
            if item['inherited_stars']:
                tip_parts.append(f"{t('Étoiles Pink héritées')} : {item['inherited_stars']}★")
            if is_a:
                tip_parts.append(f"{t('Roll Pink')} : {self._probability_text(item['pink_roll_probability'])}")
            row_tip = '\n'.join(tip_parts)
            name_cell.setToolTip(row_tip)
            name_layout.addWidget(name_label, 1)
            if is_ace:
                ace_badge = _label('Ace', color=COLORS['pink'], role='micro', bold=True)
                ace_badge.setWordWrap(False)
                name_layout.addWidget(ace_badge)
            if is_promoted:
                up_badge = _label('↑A', color=COLORS['accent'], role='micro', bold=True)
                up_badge.setWordWrap(False)
                name_layout.addWidget(up_badge)
            grid.addWidget(name_cell, row_index, 0)

            rank_cell = self._rank_transition_widget(
                item['base_rank_label'],
                item['initial_rank_label'],
                badge_size=20,
            )
            rank_cell.setObjectName('aptitudeRankCell')
            rank_cell.setToolTip(row_tip)
            rank_cell.setStyleSheet(
                f"QWidget#aptitudeRankCell {{ background:{row_bg};{top_border}"
                f"border-right:1px solid {COLORS['line']};"
                f"border-bottom:1px solid {COLORS['line']};padding:0; }}"
            )
            grid.addWidget(rank_cell, row_index, 1)

            stars = int(item['inherited_stars'])
            stars_text = f"{stars}★" if stars > 0 else '—'
            stars_color = (
                COLORS['pink']
                if is_promoted
                else (COLORS['text'] if stars > 0 else COLORS['subtle'])
            )
            stars_cell = _label(stars_text, color=stars_color, role='caption', bold=is_promoted)
            stars_cell.setWordWrap(False)
            stars_cell.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            stars_cell.setToolTip(row_tip)
            stars_cell.setMinimumWidth(0)
            stars_cell.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            stars_cell.setStyleSheet(
                stars_cell.styleSheet()
                + f'font-family:"{FONT_FAMILY_MONO}";background:{row_bg};{top_border}'
                + f"border-right:1px solid {COLORS['line']};"
                + f"border-bottom:1px solid {COLORS['line']};padding:4px 6px;"
            )
            grid.addWidget(stars_cell, row_index, 2)

            roll_text = self._probability_text(item['pink_roll_probability']) if is_a else '—'
            roll_color = (
                COLORS['pink']
                if (is_ace or is_promoted)
                else (COLORS['text'] if is_a else COLORS['subtle'])
            )
            roll_cell = _label(
                roll_text,
                color=roll_color,
                role='caption',
                bold=(is_ace or is_promoted),
            )
            roll_cell.setWordWrap(False)
            roll_cell.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            roll_cell.setToolTip(row_tip)
            roll_cell.setMinimumWidth(0)
            roll_cell.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            roll_cell.setStyleSheet(
                roll_cell.styleSheet()
                + f'font-family:"{FONT_FAMILY_MONO}";background:{row_bg};{top_border}'
                + f"border-right:1px solid {COLORS['line']};"
                + f"border-bottom:1px solid {COLORS['line']};padding:4px 7px;"
            )
            grid.addWidget(roll_cell, row_index, 3)

        self.body.addWidget(table)

    def _rank_transition_widget(self, base, initial, *, badge_size: int = 24):
        widget = QWidget()
        layout = QHBoxLayout(widget)
        layout.setContentsMargins(2, 2, 2, 2)
        layout.setSpacing(2 if badge_size < 24 else 3)
        layout.addStretch(1)
        for index, rank in enumerate((base,) if base == initial else (base, initial)):
            if index:
                arrow = _RankArrow()
                if badge_size < 24:
                    arrow.setFixedSize(12, badge_size)
                layout.addWidget(arrow)
            badge = QLabel()
            badge.setPixmap(rank_pixmap(rank, badge_size, self.devicePixelRatioF()))
            badge.setFixedSize(badge_size, badge_size)
            badge.setToolTip(self.context.t('Rang') + f': {rank}')
            badge.setAccessibleName(self.context.t('Rang') + f' {rank}')
            layout.addWidget(badge)
        layout.addStretch(1)
        return widget

    def _aptitude_chance_label(self, chance):
        value = _number(chance)
        text = self._probability_text(chance)
        label = _label(text, color=COLORS['text'] if value >= .35 else COLORS['muted'], role='body', bold=value >= .35)
        label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        return label

    def _combine_branches(self):
        combined = {family: [] for family in ('blue', 'pink', 'green', 'other')}
        indexed = {}
        for side, (_parent_name, families) in enumerate(self.branches, start=1):
            parent_tag = f'P{side}'
            for family, entries in families.items():
                for source in entries:
                    entry = dict(source)
                    key = (family, str(entry.get('type') or ''), str(entry.get('name') or '').casefold())
                    merged = indexed.get(key)
                    if merged is None:
                        merged = dict(entry)
                        merged['stars'] = 0
                        merged['copy_count'] = 0
                        merged['direct_parents'] = []
                        merged['failure_probability'] = 1.0
                        indexed[key] = merged
                        combined[family].append(merged)
                    merged['stars'] += int(entry.get('stars') or 0)
                    merged['copy_count'] += int(entry.get('copy_count') or 0)
                    merged['is_score_priority'] = bool(merged.get('is_score_priority') or entry.get('is_score_priority'))
                    merged['is_score_useful'] = bool(merged.get('is_score_useful') or entry.get('is_score_useful'))
                    if (family == 'green' or entry.get('is_direct')) and parent_tag not in merged['direct_parents']:
                        merged['direct_parents'].append(parent_tag)
                    merged['is_direct'] = bool(merged['direct_parents'])
                    merged['failure_probability'] *= float(entry.get('failure_probability', 1.0))
                    merged['has_probability'] = bool(merged.get('has_probability') or entry.get('has_probability'))
        for entries in combined.values():
            entries.sort(key=lambda e: (
                not bool(e.get('is_score_priority')),
                not bool(e.get('is_score_useful')),
                -int(e.get('stars') or 0),
                str(e.get('name') or '').casefold(),
            ))
        return combined

    def _render_sparks(self, families):
        groups = (
            ('blue', 'Bleues', 'blue'),
            ('pink', 'Roses', 'pink'),
            ('green', 'Vertes', 'green'),
            ('white_skill', 'Whites courantes', 'border'),
            ('white_race', 'Whites de course', 'border'),
            ('scenario', 'Scénario', 'warning'),
        )
        other = families['other']
        used = set()
        for factor_type, title, color in groups:
            entries = families[factor_type] if factor_type in {'blue', 'pink', 'green'} else [e for e in other if e.get('type') == factor_type]
            used.update(id(e) for e in entries or [])
            if entries:
                self._spark_group(title, entries, color)
        remaining = [e for e in other if id(e) not in used]
        if remaining:
            self._spark_group('Autres Sparks', remaining, 'border')

    def _spark_group(self, title, entries, color):
        section = QFrame()
        section.setObjectName('inspectorBranch')
        layout = QVBoxLayout(section)
        layout.setContentsMargins(0, 6, 0, 0)
        layout.setSpacing(3)
        header = QHBoxLayout()
        header.addWidget(_label(self.context.t(title).upper(), color=COLORS['muted'], role='micro', bold=True))
        header.addWidget(_label(str(len(entries)), color=COLORS['muted'], role='micro'), 1)
        layout.addLayout(header)
        layout.addWidget(self._chips(entries, color))
        self.body.addWidget(section)

    def _chips(self, entries, color):
        group = QFrame()
        group.setStyleSheet(f'QFrame {{ border:0; border-left:2px solid {COLORS[color]}; }}')
        flow = _FlowLayout(group)
        for entry in entries:
            flow.addWidget(SparkChip(entry, self.context))
        return group

    def _render_plan(self, row):
        plan = _g1_plan(row)
        if not plan or not plan.get('races'):
            return
        t = self.context.t
        variants = plan.get('schedule_variants') or {}
        standard = variants.get('standard') or plan
        track = variants.get('trackblazer') or {}
        races = standard.get('races') or []
        conflicts = [r.get('name', '—') for r in races if r.get('planning_status') == 'objective_conflict']
        count = standard.get('optimal_affinity_race_count', standard.get('optimal_race_count', 0))
        objective_count = standard.get('scheduled_objective_race_count', 0)
        bonus = f"G1 +{int(standard.get('optimal_bonus') or 0)}"
        if track:
            bonus += f"  ·  Trackblazer +{int(track.get('optimal_bonus') or 0)}"
        bonus_label = _label(bonus, bold=True)
        bonus_label.setToolTip(t('Bonus optimal avec objectifs'))
        self.body.addWidget(bonus_label)
        stats = f"{count} G1 · {objective_count} {t('Obj.').lower()}"
        streak = (standard.get('streaks') or {}).get('max_consecutive', 0)
        stats += f" · {t('Conflits').lower()} {len(conflicts)}" if conflicts else ''
        stats += f" · {t('Série').lower()} {streak}"
        info = _label(stats, color=COLORS['warning'] if conflicts else COLORS['muted'], role='micro')
        info.setToolTip(t('Courses d’objectif planifiées') + (('\n' + ' · '.join(conflicts)) if conflicts else ''))
        self.body.addWidget(info)

    def _create_diagnostic_dialog(self):
        return DiagnosticDialog(self.context, self._diagnostic_html,
                                getattr(self, '_diagnostic_subject', ''), self,
                                branches=self.branches, identities=self._branch_identities,
                                row=self.row_provider(), mode=self.mode_provider())

    def _open_diagnostic(self):
        dialog = self._create_diagnostic_dialog()
        dialog.exec()
        dialog.deleteLater()
