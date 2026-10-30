"""Navigable diagnostic report, with native search and a readable report area."""
from __future__ import annotations

import re
import base64
from functools import lru_cache
from math import cos, sin, pi
from html import unescape

from PySide6.QtCore import Qt, QBuffer, QByteArray, QIODevice, QPointF, QTimer
from PySide6.QtGui import QColor, QImage, QPainter, QPen, QPolygonF, QKeySequence, QShortcut, QTextDocument
from PySide6.QtWidgets import (
    QDialog, QDialogButtonBox, QFrame, QHBoxLayout, QLineEdit, QListWidget,
    QPushButton, QScrollArea, QSizePolicy, QSplitter, QStackedWidget,
    QTextBrowser, QVBoxLayout, QWidget,
)

from ui_qt.components import PageHeader
from ui_qt.theme import COLORS


class _AutoHeightReport(QTextBrowser):
    """A rich-text report block that leaves vertical scrolling to its parent."""

    def __init__(self, html: str, parent=None):
        super().__init__(parent)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setLineWrapMode(QTextBrowser.LineWrapMode.WidgetWidth)
        self.setOpenExternalLinks(True)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setMinimumSize(0, 0)
        self._height_timer = QTimer(self)
        self._height_timer.setSingleShot(True)
        self._height_timer.timeout.connect(self._fit_document)
        self.setHtml(DiagnosticDialog._format_report(html))
        self.document().documentLayout().documentSizeChanged.connect(
            self._schedule_height_update
        )
        self._schedule_height_update()

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._schedule_height_update()

    def _schedule_height_update(self, *_args) -> None:
        if not self._height_timer.isActive():
            self._height_timer.start(0)

    def _fit_document(self) -> None:
        width = self.viewport().width()
        if width <= 0:
            return
        self.document().setTextWidth(width)
        height = int(self.document().size().height() + self.frameWidth() * 2 + 2)
        if height > 0 and self.height() != height:
            self.setFixedHeight(height)


class FlatDiagnosticView(QWidget):
    """The complete diagnostic report in one continuous vertical scroll."""

    SPARK_TITLES = (
        'Résumé des Sparks par parent',
        'Récap des Sparks directs',
    )
    PLAN_TITLE = 'Planning G1 d’affinité'

    def __init__(
        self,
        context,
        html: str,
        *,
        branches=None,
        identities=None,
        row=None,
        mode=None,
        parent=None,
    ):
        super().__init__(parent)
        self.context = context
        self.html = html or ''
        self.branches = list(branches or [])
        self.identities = list(identities or [])
        self.row = dict(row or {})
        self.mode = mode
        self.setAccessibleName(context.t('Diagnostic'))
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.content = QWidget()
        self.content_layout = QVBoxLayout(self.content)
        self.content_layout.setContentsMargins(10, 8, 10, 12)
        self.content_layout.setSpacing(6)
        self.scroll.setWidget(self.content)
        root.addWidget(self.scroll)
        self.rebuild()

    def rebuild(self) -> None:
        while self.content_layout.count():
            item = self.content_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.hide()
                widget.deleteLater()

        from ui_qt.diagnostic_sections import ParentSparkSummaryContent, RacePlanSection
        from ui_qt.presentation import (
            _g1_plan,
            _spark_branch_entries,
            _spark_recap_branches,
        )

        styles = ''.join(re.findall(r'<style>.*?</style>', self.html, flags=re.S))
        headings = list(re.finditer(
            r"<table class='section-head'.*?<td class='section-title'[^>]*>(.*?)</td>.*?</table>",
            self.html,
            flags=re.S,
        ))
        plan = _g1_plan(self.row) if self.row else {}
        has_plan = bool(plan.get('races'))
        spark_inserted = False
        plan_inserted = False

        def append_html(fragment: str) -> None:
            if fragment.strip():
                self.content_layout.addWidget(_AutoHeightReport(fragment, self.content))

        def append_sparks() -> None:
            nonlocal spark_inserted
            if spark_inserted or not self.branches:
                return
            self.content_layout.addWidget(
                ParentSparkSummaryContent(
                    self.context, self.branches, self.identities, self.content
                )
            )
            spark_inserted = True

        def append_plan() -> None:
            nonlocal plan_inserted
            if plan_inserted or not has_plan:
                return
            self.content_layout.addWidget(
                RacePlanSection(self.context, plan, self.content, flat=True)
            )
            plan_inserted = True

        if headings:
            append_html(self.html[:headings[0].start()])
            for index, heading in enumerate(headings):
                end = headings[index + 1].start() if index + 1 < len(headings) else len(self.html)
                title = unescape(re.sub('<[^>]+>', '', heading.group(1))).strip()
                chunk = self.html[heading.start():end]
                if title in {self.context.t(value) for value in self.SPARK_TITLES}:
                    if self.branches:
                        append_sparks()
                    else:
                        append_html(styles + chunk)
                elif title == self.context.t(self.PLAN_TITLE) and has_plan:
                    append_plan()
                else:
                    append_html(styles + chunk)
        else:
            append_html(self.html)

        # The sectioned diagnostic dialog exposes these native views whenever
        # the data exists, even when an older report omitted its heading.
        append_sparks()
        append_plan()
        if self.content_layout.count() == 0:
            empty = QTextBrowser()
            empty.setFrameShape(QFrame.Shape.NoFrame)
            empty.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            empty.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            empty.setPlainText(self.context.t('Aucun diagnostic disponible.'))
            empty.setFixedHeight(40)
            self.content_layout.addWidget(empty)
        self.content_layout.addStretch(1)
        self.content.adjustSize()



@lru_cache(maxsize=12)
def _report_symbol(symbol: str, color: str) -> str:
    """Small geometric symbols stay legible without a system-font fallback."""
    image = QImage(48, 48, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    painter.scale(3, 3)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    pen = QPen(QColor(color), 1.5)
    pen.setCapStyle(Qt.PenCapStyle.SquareCap)
    painter.setPen(pen)
    if symbol in ('&rarr;', '→'):
        painter.drawLine(3, 8, 12, 8)
        painter.drawLine(8, 4, 12, 8)
        painter.drawLine(12, 8, 8, 12)
        size = 16
    else:
        painter.setBrush(QColor(color) if symbol == '★' else Qt.BrushStyle.NoBrush)
        points = [QPointF(8 + (6 if i % 2 == 0 else 2.7) * cos(-pi / 2 + i * pi / 5),
                         8 + (6 if i % 2 == 0 else 2.7) * sin(-pi / 2 + i * pi / 5))
                  for i in range(10)]
        painter.drawPolygon(QPolygonF(points))
        size = 12
    painter.end()
    data = QByteArray()
    buffer = QBuffer(data)
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    image.save(buffer, 'PNG')
    encoded = base64.b64encode(bytes(data)).decode('ascii')
    return f'<img src="data:image/png;base64,{encoded}" width="{size}" height="{size}">'


class DiagnosticDialog(QDialog):
    def __init__(self, context, html: str, subject: str, parent=None, *,
                 branches=None, identities=None, row=None, mode=None):
        super().__init__(parent)
        self.setWindowTitle(context.t('Diagnostic'))
        self.setWindowFlag(Qt.WindowType.WindowMaximizeButtonHint, True)
        self.resize(1120, 820)
        self.setMinimumSize(640, 480)
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 16, 20, 16)
        root.setSpacing(12)
        root.addWidget(PageHeader(context.t('Diagnostic'), subject))
        toolbar = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText(context.t('Rechercher dans le diagnostic'))
        self.search.setAccessibleName(self.search.placeholderText())
        previous = QPushButton(context.t('Précédent'))
        following = QPushButton(context.t('Suivant'))
        toolbar.addWidget(self.search, 1)
        toolbar.addWidget(previous)
        toolbar.addWidget(following)
        root.addLayout(toolbar)
        self.sections = QListWidget()
        self.sections.setAccessibleName(context.t('Sections du diagnostic'))
        self.sections.setMinimumWidth(150)
        self.report = QTextBrowser()
        self.report.setAccessibleName(context.t('Diagnostic'))
        self.report.setOpenExternalLinks(True)
        self.report.setLineWrapMode(QTextBrowser.LineWrapMode.WidgetWidth)
        self.content_stack = QStackedWidget()
        self.content_stack.addWidget(self.report)
        self.native_pages = {}
        self._report_pages = {}
        if row is not None:
            from ui_qt.presentation import _g1_plan
            from ui_qt.diagnostic_sections import ParentSparkSummary, RacePlanSection
            if branches:
                spark_page = ParentSparkSummary(context, branches, identities or [])
                for title in ('Résumé des Sparks par parent', 'Récap des Sparks directs'):
                    self.native_pages[context.t(title)] = spark_page
                self.content_stack.addWidget(spark_page)
            plan = _g1_plan(row)
            if plan.get('races'):
                plan_page = RacePlanSection(context, plan)
                self.native_pages[context.t('Planning G1 d’affinité')] = plan_page
                self.content_stack.addWidget(plan_page)
            headings = list(re.finditer(
                r"<table class='section-head'.*?<td class='section-title'[^>]*>(.*?)</td>.*?</table>",
                html, flags=re.S))
            if headings:
                prefix = html[:headings[0].start()]
                styles = ''.join(re.findall(r'<style>.*?</style>', html, flags=re.S))
                self._report_pages[context.t('Vue d’ensemble')] = prefix
                revised = [prefix]
                for index, heading in enumerate(headings):
                    end = headings[index + 1].start() if index + 1 < len(headings) else len(html)
                    title = unescape(re.sub('<[^>]+>', '', heading.group(1)))
                    if title in self.native_pages:
                        revised.append(heading.group(0))
                    else:
                        chunk = html[heading.start():end]
                        self._report_pages[title] = styles + chunk
                        revised.append(chunk)
                html = ''.join(revised)
        names = [context.t('Vue d’ensemble')]
        self.anchors = ['diagnostic-overview']

        def anchor(match):
            name = f'diagnostic-section-{len(self.anchors)}'
            self.anchors.append(name)
            names.append(unescape(re.sub('<[^>]+>', '', match.group(2))))
            return f'<a name="{name}"></a>' + ('' if names[-1] in self.native_pages else match.group(0))

        html = re.sub(
            r"(<table class='section-head'.*?<td class='section-title'[^>]*>)(.*?)(</td>)",
            anchor, html, flags=re.S,
        )
        self.report.setHtml(self._format_report(
            self._report_pages.get(context.t('Vue d’ensemble'),
                                   '<a name="diagnostic-overview"></a>' + html)))
        self.section_names = names
        self.sections.addItems(names)
        self.report.setOpenLinks(False)
        self.report.anchorClicked.connect(self._open_link)
        split = QSplitter(Qt.Orientation.Horizontal)
        split.addWidget(self.sections)
        split.addWidget(self.content_stack)
        split.setChildrenCollapsible(False)
        split.setStretchFactor(1, 1)
        split.setSizes([220, 840])
        root.addWidget(split, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)
        self.sections.currentRowChanged.connect(self._jump)
        following.clicked.connect(self.find_next)
        previous.clicked.connect(lambda: self.find_next(backward=True))
        self.search.returnPressed.connect(self.find_next)
        self._shortcuts = []
        for sequence, callback in (
            ('Ctrl+F', self.search.setFocus),
            ('F3', self.find_next),
            ('Shift+F3', lambda: self.find_next(backward=True)),
        ):
            shortcut = QShortcut(QKeySequence(sequence), self)
            shortcut.activated.connect(callback)
            self._shortcuts.append(shortcut)

    def _jump(self, index):
        if 0 <= index < len(self.anchors):
            page = self.native_pages.get(self.section_names[index], self.report)
            self.content_stack.setCurrentWidget(page)
            if page is self.report:
                title = self.section_names[index]
                if title in self._report_pages:
                    self.report.setHtml(self._format_report(self._report_pages[title]))
                else:
                    self.report.scrollToAnchor(self.anchors[index])

    @staticmethod
    def _format_report(html):
        html = re.sub(r'<h2>.*?</h2>', '', html, count=1, flags=re.S)
        # Preserve literal arrows and hollow stars in character names so text
        # remains searchable; only generated arrows and star-count markers
        # need the geometric fallback.
        return re.sub(r'&rarr;|★',
                      lambda match: _report_symbol(match.group(0), COLORS['muted']), html)

    def _open_link(self, url):
        if url.fragment():
            self.report.scrollToAnchor(url.fragment())
        elif url.scheme() in {'https', 'http'}:
            from PySide6.QtGui import QDesktopServices
            QDesktopServices.openUrl(url)

    def find_next(self, _checked=False, *, backward=False):
        text = self.search.text().strip()
        if not text:
            return
        page = self.content_stack.currentWidget()
        if page is not self.report:
            if hasattr(page, 'find_text') and page.find_text(text, backward=backward):
                return
            if hasattr(page, 'filter'):
                page.filter.setText(text)
                if any(not page.table.isRowHidden(row)
                       for row in range(page.table.rowCount())):
                    return
                page.filter.clear()
        flags = (QTextDocument.FindFlag.FindBackward if backward
                 else QTextDocument.FindFlag(0))
        if page is self.report:
            if self.report.find(text, flags):
                return
            cursor = self.report.textCursor()
            cursor.movePosition(cursor.MoveOperation.End if backward else cursor.MoveOperation.Start)
            self.report.setTextCursor(cursor)
            if self.report.find(text, flags):
                return
        for title, html in self._report_pages.items():
            probe = QTextDocument()
            probe.setHtml(html)
            if text.casefold() in probe.toPlainText().casefold():
                index = self.section_names.index(title)
                self.sections.setCurrentRow(index)
                self._jump(index)
                cursor = self.report.textCursor()
                cursor.movePosition(cursor.MoveOperation.End if backward else cursor.MoveOperation.Start)
                self.report.setTextCursor(cursor)
                self.report.find(text, flags)
                return
        for title, native in self.native_pages.items():
            if title not in self.section_names:
                continue
            has_text = getattr(native, 'has_text', None)
            if callable(has_text) and has_text(text):
                self.sections.setCurrentRow(self.section_names.index(title))
                native.find_text(text, backward=backward)
                return
            if hasattr(native, 'table'):
                table = native.table
                if any(text.casefold() in table.item(row, col).text().casefold()
                       for row in range(table.rowCount()) for col in range(table.columnCount())):
                    self.sections.setCurrentRow(self.section_names.index(title))
                    native.filter.setText(text)
                    return
