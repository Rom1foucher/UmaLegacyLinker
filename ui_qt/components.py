from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Sequence

from PySide6.QtCore import QEvent, QRect, QSize, Qt, Signal
from PySide6.QtGui import QColor, QPalette, QPixmap, QPainter
from PySide6.QtWidgets import (
    QAbstractItemView,
    QAbstractScrollArea,
    QAbstractSpinBox,
    QApplication,
    QComboBox,
    QCompleter,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLayout,
    QLineEdit,
    QPushButton,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from ui_qt.accessibility import describe_control
from ui_qt.theme import COLORS


class FlowLayout(QLayout):
    """Lay widgets out left to right and wrap them when the row is full.

    Used for action bars: a horizontal box squeezes buttons below their text
    width at narrow sizes or large text scales, and Qt then clips the label on
    both sides ("e-rank JSON", "Output folde"). Hidden widgets take no space.
    """

    def __init__(
        self, parent=None, *, spacing: int = 8, pin_last_right: bool = False
    ) -> None:
        super().__init__(parent)
        self._pin_last_right = pin_last_right
        self._items = []
        self.setContentsMargins(0, 0, 0, 0)
        self.setSpacing(spacing)

    def addItem(self, item) -> None:  # noqa: N802
        self._items.append(item)

    def count(self) -> int:
        return len(self._items)

    def itemAt(self, index):  # noqa: N802
        return self._items[index] if 0 <= index < len(self._items) else None

    def takeAt(self, index):  # noqa: N802
        return self._items.pop(index) if 0 <= index < len(self._items) else None

    def expandingDirections(self):  # noqa: N802
        return Qt.Orientation(0)

    def hasHeightForWidth(self) -> bool:  # noqa: N802
        return True

    def heightForWidth(self, width: int) -> int:  # noqa: N802
        return self._arrange(QRect(0, 0, width, 0), measure=True)

    def minimumSize(self) -> QSize:  # noqa: N802
        widest, tallest = 0, 0
        for item in self._items:
            if item.isEmpty():
                continue
            hint = item.sizeHint()
            widest = max(widest, hint.width())
            tallest = max(tallest, hint.height())
        left, top, right, bottom = self.getContentsMargins()
        return QSize(widest + left + right, tallest + top + bottom)

    def sizeHint(self) -> QSize:  # noqa: N802
        width = sum(
            item.sizeHint().width() + self.spacing()
            for item in self._items
            if not item.isEmpty()
        )
        return QSize(width, self.minimumSize().height())

    def setGeometry(self, rect) -> None:  # noqa: N802
        super().setGeometry(rect)
        self._arrange(rect)

    def _arrange(self, rect, *, measure: bool = False) -> int:
        left, top, right, bottom = self.getContentsMargins()
        width = max(1, rect.width() - left - right)
        # First split into rows, then centre each item vertically in its row:
        # a tool button beside push buttons otherwise sits on the top edge.
        rows: list[list[tuple[object, QSize]]] = [[]]
        x = 0
        for item in self._items:
            if item.isEmpty():
                continue
            size = item.sizeHint()
            size = QSize(min(width, size.width()), size.height())
            if x and x + size.width() > width:
                rows.append([])
                x = 0
            rows[-1].append((item, size))
            x += size.width() + self.spacing()
        y = top
        for row in rows:
            if not row:
                continue
            row_height = max(size.height() for _item, size in row)
            if not measure:
                x = 0
                for index, (item, size) in enumerate(row):
                    if (
                        self._pin_last_right
                        and index == len(row) - 1
                        and index > 0
                        and row is rows[-1]
                    ):
                        x = width - size.width()
                    offset = (row_height - size.height()) // 2
                    item.setGeometry(
                        QRect(rect.x() + left + x, rect.y() + y + offset, size.width(), size.height())
                    )
                    x += size.width() + self.spacing()
            y += row_height + self.spacing()
        return max(top, y - self.spacing()) + bottom


class InfoBadge(QLabel):
    """State label with a geometric square independent of font fallback."""
    def paintEvent(self, event):  # noqa: N802
        super().paintEvent(event)
        painter = QPainter(self)
        key = "warning" if self.objectName() == "pillWarning" else "info"
        painter.fillRect(6, self.height() // 2 - 3, 7, 7, QColor(COLORS[key]))
        painter.end()


class StatusPlate(QFrame):
    """Compact code/value plate; retain the original status for accessibility."""
    def __init__(self, code: str, parent=None):
        super().__init__(parent)
        self.code = code
        self._text = ""
        self.setObjectName("statusPlate")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self.code_label = QLabel(code)
        self.code_label.setObjectName("statusPlateCode")
        self.value_label = QLabel()
        self.value_label.setObjectName("statusPlateValue")
        layout.addWidget(self.code_label)
        divider = QFrame(self)
        divider.setObjectName("statusPlateSeparator")
        divider.setFixedWidth(1)
        layout.addWidget(divider)
        layout.addWidget(self.value_label)

    def setText(self, text: str):  # noqa: N802
        self._text = text
        parts = text.split(" · ")
        value = parts[0] if self.code == "source" else parts[-1]
        if self.code == "màj":
            from datetime import datetime
            try:
                value = datetime.fromisoformat(value).strftime("%d/%m %H:%M")
            except ValueError:
                pass
        self.value_label.setText(value)
        self.setAccessibleName(f"{self.code}: {text}")
        self.setToolTip(text)

    def text(self):
        return self._text


def _forward_wheel_to_scroll_area(widget: QWidget, event: QEvent) -> None:
    """Scroll the nearest scrollable ancestor instead of changing the value."""
    parent = widget.parentWidget()
    while parent is not None:
        if isinstance(parent, QAbstractScrollArea):
            QApplication.sendEvent(parent.viewport(), event)
            break
        parent = parent.parentWidget()
    event.accept()


def run_modal(dialog: QWidget) -> int:
    """Run a parented modal dialog, then destroy it.

    A dialog created with a parent and only ``exec()``-ed stays alive, hidden,
    as long as that parent: every comparison or lineage view opened used to
    accumulate in memory, and each one slowed down every later theme change
    (a global stylesheet re-polishes hidden widgets too).
    """
    try:
        return dialog.exec()
    finally:
        dialog.deleteLater()


def install_no_wheel_filter(application: QApplication | None = None) -> None:
    """Block accidental value changes from mouse-wheel scrolling.

    ``QComboBox`` and every spin box respond to wheel events even without
    focus, so scrolling a long page silently changes whatever dropdown or
    number field the cursor happens to pass over. Their ``wheelEvent`` is
    replaced once, at class level, for every instance created from Python:
    the scroll goes to the nearest scrollable ancestor so the page keeps
    scrolling normally instead of the value changing.

    Focus alone cannot gate this: Qt keeps keyboard focus on a combo or spin
    box after it is clicked, so a focus-based check would still let the wheel
    change that widget the next time the cursor passes back over it. An open
    combo-box dropdown is a separate widget, so scrolling a long open list is
    unaffected.

    This used to be an event filter on ``QApplication``. That filter ran in
    Python for every event of every widget (128 000 calls, 0.75 s, during a
    single theme change), for the sake of one event type on two widget
    families.
    """
    del application  # kept for call-site compatibility
    for widget_class in (QComboBox, QAbstractSpinBox):
        if getattr(widget_class, "_ull_wheel_guarded", False):
            continue
        widget_class.wheelEvent = _forward_wheel_to_scroll_area  # type: ignore[method-assign]
        widget_class._ull_wheel_guarded = True  # type: ignore[attr-defined]


def _apply_combo_popup_palette(view: QAbstractItemView) -> None:
    """Keep detached/native combo popups readable on every Qt platform.

    On Windows, a combo or completer popup can be promoted to a top-level
    native window.  In that case it does not always inherit the application's
    descendant stylesheet, which previously produced white text on the native
    white background for a subset of selectors.
    """

    view.setObjectName("comboPopup")
    palette = view.palette()
    palette.setColor(QPalette.ColorRole.Base, QColor(COLORS["surface_alt"]))
    palette.setColor(QPalette.ColorRole.Window, QColor(COLORS["surface_alt"]))
    palette.setColor(QPalette.ColorRole.Text, QColor(COLORS["text"]))
    palette.setColor(QPalette.ColorRole.WindowText, QColor(COLORS["text"]))
    palette.setColor(QPalette.ColorRole.Highlight, QColor(COLORS["selection"]))
    palette.setColor(QPalette.ColorRole.HighlightedText, QColor(COLORS["text"]))
    view.setPalette(palette)


class ThemedComboBox(QComboBox):
    """QComboBox with a platform-independent dark popup palette."""

    def __init__(self, parent=None):
        super().__init__(parent)
        _apply_combo_popup_palette(self.view())
        self.currentIndexChanged.connect(self._update_identity_tooltip)

    def _update_identity_tooltip(self, _index):
        tooltip = self.currentData(Qt.ItemDataRole.ToolTipRole)
        self.setToolTip(str(tooltip or ""))

    def showPopup(self) -> None:
        # Some platform styles rebuild/repolish the popup just before display.
        _apply_combo_popup_palette(self.view())
        super().showPopup()


class SearchableComboBox(ThemedComboBox):
    """Editable combo box whose displayed text and selected data stay in sync.

    Qt normally keeps the previous ``currentIndex`` while the user types in an
    editable combo.  That makes a form look as if a new item was selected while
    ``currentData()`` still returns the old one.  This component invalidates the
    stale index, accepts contains-based completions and resolves an exact or
    unique partial match before the value is consumed.
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setEditable(True)
        self.currentIndexChanged.connect(self._show_name_start)
        # Setting an item's icon (avatars arrive after the list is filled)
        # refreshes the line edit and moves its cursor to the end, which
        # scrolls a long name so that its beginning is cut off.
        self.model().dataChanged.connect(self._item_data_changed)
        self.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self.setMinimumContentsLength(14)
        if self.lineEdit() is not None:
            self.lineEdit().setClearButtonEnabled(True)
            self.lineEdit().textEdited.connect(self._text_edited)
            self.lineEdit().editingFinished.connect(self.resolve_current_text)

        completer = self.completer()
        completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        completer.setFilterMode(Qt.MatchFlag.MatchContains)
        completer.setCompletionMode(QCompleter.CompletionMode.PopupCompletion)
        completer.setMaxVisibleItems(16)
        completer.activated[str].connect(self._completion_activated)
        _apply_combo_popup_palette(completer.popup())

    def _show_name_start(self, index):
        if index >= 0 and self.lineEdit() is not None:
            self.lineEdit().setCursorPosition(0)

    def _item_data_changed(self, top_left, bottom_right, _roles=None) -> None:
        line_edit = self.lineEdit()
        current = self.currentIndex()
        if (
            line_edit is None
            or not top_left.row() <= current <= bottom_right.row()
            # Text that differs from the item is a search being typed.
            or line_edit.text() != self.itemText(current)
        ):
            return
        line_edit.setCursorPosition(0)

    @staticmethod
    def _normalise(value: str) -> str:
        return " ".join(value.strip().casefold().split())

    def _matching_indexes(self, text: str) -> tuple[list[int], list[int]]:
        query = self._normalise(text)
        exact: list[int] = []
        partial: list[int] = []
        for index in range(self.count()):
            candidate = self._normalise(self.itemText(index))
            if candidate == query:
                exact.append(index)
            elif query and query in candidate:
                partial.append(index)
        return exact, partial

    def _text_edited(self, text: str) -> None:
        index = self.currentIndex()
        if index >= 0 and self._normalise(text) != self._normalise(self.itemText(index)):
            # Preserve what was typed while invalidating stale item data.
            self.setCurrentIndex(-1)
            if self.lineEdit() is not None and self.lineEdit().text() != text:
                self.lineEdit().setText(text)
        completer = self.completer()
        completer.setCompletionPrefix(text)
        if text.strip() and self.isVisible():
            _apply_combo_popup_palette(completer.popup())
            completer.complete()

    def _completion_activated(self, text: str) -> None:
        exact, _partial = self._matching_indexes(text)
        if exact:
            self.setCurrentIndex(exact[0])

    def resolve_current_text(self) -> bool:
        """Resolve typed text to an item and return whether it is valid."""

        if self.lineEdit() is None:
            return self.currentIndex() >= 0
        text = self.lineEdit().text()
        exact, partial = self._matching_indexes(text)
        match = exact[0] if exact else (partial[0] if len(partial) == 1 else -1)
        if match >= 0:
            self.setCurrentIndex(match)
            return True
        self.setCurrentIndex(-1)
        self.lineEdit().setText(text)
        return False


class PageHeader(QWidget):
    def __init__(self, title: str, subtitle: str, parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 4)
        layout.setSpacing(4)
        self.title_label = QLabel(title)
        self.title_label.setObjectName("pageTitle")
        self.subtitle_label = QLabel(subtitle)
        self.subtitle_label.setObjectName("pageSubtitle")
        self.subtitle_label.setWordWrap(True)
        layout.addWidget(self.title_label)
        layout.addWidget(self.subtitle_label)

    def set_text(self, title: str, subtitle: str) -> None:
        self.title_label.setText(title)
        self.subtitle_label.setText(subtitle)


class StatusCard(QFrame):
    def __init__(self, title: str, value: str, detail: str, parent=None):
        super().__init__(parent)
        self.setObjectName("card")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(5)
        self.title_label = QLabel(title)
        self.title_label.setObjectName("muted")
        self.value_label = QLabel(value)
        self.value_label.setObjectName("metric")
        self.value_label.setWordWrap(True)
        self.detail_label = QLabel(detail)
        self.detail_label.setObjectName("cardDetail")
        self.detail_label.setWordWrap(True)
        layout.addWidget(self.title_label)
        layout.addWidget(self.value_label)
        layout.addWidget(self.detail_label)
        layout.addStretch(1)
        describe_control(
            self,
            " · ".join(part for part in (title, value) if part),
            detail,
        )

    def set_content(self, title: str, value: str, detail: str, state: str = "neutral") -> None:
        self.title_label.setText(title)
        self.value_label.setText(value)
        self.detail_label.setText(detail)
        describe_control(
            self,
            " · ".join(part for part in (title, value) if part),
            detail,
        )
        color = {
            "ok": COLORS["success"],
            "warning": COLORS["warning"],
            "error": COLORS["danger"],
            "info": COLORS["info"],
            "neutral": COLORS["text"],
        }.get(state, COLORS["text"])
        self.value_label.setStyleSheet(f"color: {color};")


class PathPicker(QWidget):
    path_changed = Signal(str)

    def __init__(
        self,
        value: str = "",
        *,
        mode: str = "file",
        title: str = "",
        file_filter: str = "Tous les fichiers (*)",
        parent=None,
    ):
        super().__init__(parent)
        self.mode = mode
        self.dialog_title = title
        self.file_filter = file_filter
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(7)
        self.edit = QLineEdit(value)
        self.button = QPushButton("Parcourir…")
        self.button.setFixedWidth(112)
        layout.addWidget(self.edit, 1)
        layout.addWidget(self.button)
        self.button.clicked.connect(self.browse)
        self.edit.editingFinished.connect(lambda: self.path_changed.emit(self.text()))

    def text(self) -> str:
        return self.edit.text().strip()

    def set_text(self, value: str) -> None:
        if self.edit.text() != value:
            self.edit.setText(value)

    def set_button_text(self, text: str) -> None:
        self.button.setText(text)

    def set_accessible_label(self, name: str, description: str = "") -> None:
        """Name the composite picker and both of its interactive children."""

        describe_control(self, name, description)
        describe_control(self.edit, name, description)
        describe_control(
            self.button,
            f"{self.button.text()} · {name}",
            description,
        )

    def browse(self) -> None:
        current = Path(self.text()).expanduser() if self.text() else Path.home()
        try:
            current_is_directory = current.is_dir()
        except OSError:
            current_is_directory = False
        start = current if current_is_directory else current.parent
        selected = ""
        if self.mode == "directory":
            selected = QFileDialog.getExistingDirectory(self, self.dialog_title, str(start))
        elif self.mode == "save":
            selected, _ = QFileDialog.getSaveFileName(
                self, self.dialog_title, str(current), self.file_filter
            )
        else:
            selected, _ = QFileDialog.getOpenFileName(
                self, self.dialog_title, str(start), self.file_filter
            )
        if selected:
            self.edit.setText(selected)
            self.path_changed.emit(selected)


class CollapsibleSection(QFrame):
    def __init__(self, title: str, parent=None):
        super().__init__(parent)
        self.setObjectName("panel")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 8, 10, 10)
        layout.setSpacing(8)
        self.toggle = QToolButton()
        self.toggle.setText(title)
        self.toggle.setCheckable(True)
        self.toggle.setChecked(False)
        self.toggle.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.toggle.setArrowType(Qt.ArrowType.RightArrow)
        self.toggle.setStyleSheet("QToolButton { border:none; font-weight:650; padding:4px; }")
        self.header_layout = QHBoxLayout()
        self.header_layout.setContentsMargins(0, 0, 0, 0)
        self.header_layout.setSpacing(6)
        self.header_layout.addWidget(self.toggle)
        self.header_layout.addStretch(1)
        self.content = QWidget()
        self.content.setVisible(False)
        self.content_layout = QVBoxLayout(self.content)
        self.content_layout.setContentsMargins(4, 2, 4, 2)
        layout.addLayout(self.header_layout)
        layout.addWidget(self.content)
        self.toggle.toggled.connect(self._toggle)

    def _toggle(self, expanded: bool) -> None:
        self.toggle.setArrowType(
            Qt.ArrowType.DownArrow if expanded else Qt.ArrowType.RightArrow
        )
        self.content.setVisible(expanded)

    def set_title(self, title: str) -> None:
        self.toggle.setText(title)
        describe_control(self.toggle, title, self.toggle.accessibleDescription())


@dataclass(frozen=True)
class SummaryVisualRow:
    """One readable summary line with optional leading visual badges.

    ``SummarySection`` keeps a plain-text mirror for accessibility and tests,
    while these rows let compact rails surface the same character/domain
    visuals already used by the underlying controls.
    """

    text: str
    icons: tuple[QPixmap, ...] = ()


class SummarySection(CollapsibleSection):
    """Collapsible section whose header keeps stating its effective value.

    Collapsing trades content visibility for space, so a plain accordion turns
    every closed panel into state the user has to reopen to recall. That cost
    is unacceptable for settings that change a calculation: a non-default
    condition hidden inside a closed section is indistinguishable from an
    unset one.

    This section therefore hides the *controls*, never the *state*. The header
    keeps a plain-language summary of the effective values, an explicit
    modified marker when they differ from the defaults, and the reset action
    beside them, so a collapsed rail still answers "what will this calculation
    actually use?" at a glance. It reuses the modified/reset vocabulary
    already established by the scoring editor.
    """

    reset_requested = Signal()

    def __init__(self, title: str, parent=None, *, resettable: bool = False):
        super().__init__(title, parent)
        self.modified = InfoBadge("")
        self.modified.setProperty("squareBadge", True)
        self.modified.setObjectName("pillInfo")
        self.modified.setVisible(False)
        # Visibility is configured before layout insertion. A parentless
        # visible widget becomes a native top-level window during construction.
        self.reset_button = QToolButton(self)
        self.reset_button.setAutoRaise(True)
        self.reset_button.setVisible(resettable)
        self.reset_button.clicked.connect(self.reset_requested.emit)
        self.header_layout.insertWidget(1, self.modified)
        self.header_layout.addWidget(self.reset_button)

        # The summary sits on its own row rather than beside the title: a
        # narrow rail would otherwise elide exactly the values this section
        # exists to keep readable.
        self.summary = QLabel("")
        self.summary.setObjectName("settingSummary")
        self.summary.setWordWrap(True)

        # Some summaries benefit from the same compact visual language as the
        # controls they summarize (character portraits, Turf/Dirt, season,
        # weather, running style). Keep this as a separate row container rather
        # than rich-text <img> tags so async QPixmaps can be updated safely.
        self.summary_visual = QWidget()
        self.summary_visual_layout = QVBoxLayout(self.summary_visual)
        self.summary_visual_layout.setContentsMargins(0, 0, 0, 0)
        self.summary_visual_layout.setSpacing(4)
        self.summary_visual.setVisible(False)

        layout = self.layout()
        layout.insertWidget(1, self.summary)
        layout.insertWidget(2, self.summary_visual)
        self._has_visual_summary = False
        self.toggle.toggled.connect(self._sync_summary_visibility)

    def _sync_summary_visibility(self, *_args) -> None:
        collapsed = not self.toggle.isChecked()
        self.summary.setVisible(collapsed and not self._has_visual_summary)
        self.summary_visual.setVisible(collapsed and self._has_visual_summary)

    def _clear_summary_visual(self) -> None:
        while self.summary_visual_layout.count():
            item = self.summary_visual_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.hide()
                widget.deleteLater()

    def set_summary(self, text: str) -> None:
        self._clear_summary_visual()
        self.summary_visual.setVisible(False)
        self._has_visual_summary = False
        self._sync_summary_visibility()
        self.summary.setText(text)
        describe_control(self.toggle, self.toggle.text(), text)

    def set_visual_summary(
        self, rows: Sequence[SummaryVisualRow], *, plain_text: str | None = None
    ) -> None:
        """Show icon-aware rows while retaining an equivalent text summary.

        The hidden ``summary`` QLabel intentionally keeps the plain text. This
        preserves accessibility, existing runtime contracts and callers that
        inspect ``section.summary.text()`` without forcing them to understand
        the visual row implementation.
        """

        self._clear_summary_visual()
        text = plain_text if plain_text is not None else "\n".join(row.text for row in rows)
        self.summary.setText(text)
        self.summary.setVisible(False)

        def logical(pixmap: QPixmap) -> QSize:
            ratio = max(1.0, pixmap.devicePixelRatio())
            return QSize(round(pixmap.width() / ratio), round(pixmap.height() / ratio))

        icon_spacing = 4
        row_icons = [
            [pixmap for pixmap in row.icons if not pixmap.isNull()] for row in rows
        ]
        # One icon gutter for the whole section: every text starts on the same
        # left edge, whether its row has badges, several, or none.
        gutter_width = max(
            (
                sum(logical(pixmap).width() for pixmap in icons)
                + icon_spacing * (len(icons) - 1)
                for icons in row_icons
                if icons
            ),
            default=0,
        )
        for row, icons in zip(rows, row_icons):
            row_widget = QWidget(self.summary_visual)
            row_widget.setObjectName("settingSummaryRow")
            row_layout = QHBoxLayout(row_widget)
            row_layout.setContentsMargins(0, 0, 0, 0)
            row_layout.setSpacing(8 if gutter_width else 0)

            text_label = QLabel(row.text, row_widget)
            text_label.setObjectName("settingSummary")
            text_label.setWordWrap(True)
            text_label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
            text_label.ensurePolished()
            # The label's stylesheet adds 2 px above the text. Badges are
            # centred on the first text line, whichever of the two is taller,
            # so a wrapped value keeps them beside its first line.
            # Centre on the capitals of the first line, which is where the eye
            # reads the text: the centre of the line box sits a few pixels
            # higher because of the font's descent.
            text_top = 2
            metrics = text_label.fontMetrics()
            text_centre = text_top + metrics.ascent() - metrics.capHeight() / 2.0
            icon_height = max((logical(pixmap).height() for pixmap in icons), default=0)
            text_offset = max(0, round(icon_height / 2.0 - text_centre))
            icon_top = max(0, round(text_centre + text_offset - icon_height / 2.0))

            if gutter_width:
                gutter = QWidget(row_widget)
                gutter.setFixedSize(gutter_width, icon_top + icon_height)
                gutter_layout = QHBoxLayout(gutter)
                gutter_layout.setContentsMargins(0, icon_top, 0, 0)
                gutter_layout.setSpacing(icon_spacing)
                for pixmap in icons:
                    icon_label = QLabel(gutter)
                    icon_label.setObjectName("settingSummaryIcon")
                    icon_label.setPixmap(pixmap)
                    icon_label.setFixedSize(logical(pixmap))
                    gutter_layout.addWidget(icon_label, 0, Qt.AlignmentFlag.AlignVCenter)
                gutter_layout.addStretch(1)
                row_layout.addWidget(gutter, 0, Qt.AlignmentFlag.AlignTop)

            text_column = QVBoxLayout()
            text_column.setContentsMargins(0, text_offset, 0, 0)
            text_column.setSpacing(0)
            text_column.addWidget(text_label)
            row_layout.addLayout(text_column, 1)
            self.summary_visual_layout.addWidget(row_widget)

        self._has_visual_summary = bool(rows)
        self._sync_summary_visibility()
        describe_control(self.toggle, self.toggle.text(), text)

    def set_modified(
        self, modified: bool, label: str = "", *, warning: bool = False
    ) -> None:
        """Mark the header, optionally as a problem rather than a mere edit.

        A validation error placed only inside the panel disappears the moment
        the section is collapsed, which is exactly the state this widget exists
        to prevent.
        """
        self.modified.setText(label)
        self.modified.setVisible(bool(modified and label))
        object_name = "pillWarning" if warning else "pillInfo"
        if self.modified.objectName() != object_name:
            self.modified.setObjectName(object_name)
            self.modified.style().unpolish(self.modified)
            self.modified.style().polish(self.modified)

    def set_reset_text(self, text: str, tooltip: str = "") -> None:
        self.reset_button.setText(text)
        self.reset_button.setToolTip(tooltip or text)
        describe_control(self.reset_button, text, tooltip or text)


def section_label(text: str) -> QLabel:
    label = QLabel(text)
    label.setObjectName("sectionTitle")
    label.setWordWrap(True)
    return label


def muted_label(text: str, *, wrap: bool = True) -> QLabel:
    label = QLabel(text)
    label.setObjectName("muted")
    label.setWordWrap(wrap)
    return label
