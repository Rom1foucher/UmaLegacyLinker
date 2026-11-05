from __future__ import annotations

from functools import lru_cache
from typing import Any

from PySide6.QtCore import QPointF, QRect, QSize, Qt, Signal
from PySide6.QtGui import (
    QColor, QFont, QFontMetrics, QPainter, QPainterPath, QPen, QStaticText, QTransform,
)
from PySide6.QtWidgets import (
    QAbstractItemView, QListView, QListWidget, QStyledItemDelegate, QStyle,
    QStyleOptionViewItem,
)

from ui_qt.avatar import AsyncAvatarProvider
from ui_qt.theme import COLORS
from ui_qt.transfer_status import transfer_status_color
from ui_qt.typography import FONT_FAMILY_MONO, FONT_FAMILY_SANS, apply_text_rendering, point_size
from uma_legacy_linker.veteran_identity import format_rank_score, game_rank_label


CARD_SIZE = QSize(186, 204)
MAX_CARD_WIDTH = 172
PORTRAIT_SIZE = 100
PORTRAIT_RENDER_SIZE = 87
TRANSFER_TEXT_SCALE = 1.05


@lru_cache(maxsize=None)
def _painter_font(role: str, weight: QFont.Weight) -> QFont:
    font = QFont(FONT_FAMILY_MONO if role == "body_large" else FONT_FAMILY_SANS)
    font.setPointSizeF(point_size(role) * TRANSFER_TEXT_SCALE)
    font.setWeight(weight)
    return apply_text_rendering(font)


@lru_cache(maxsize=2048)
def _static_label(text: str, role: str, weight: QFont.Weight, width: int, elide: bool) -> QStaticText:
    font = _painter_font(role, weight)
    rendered = QFontMetrics(font).elidedText(
        text,
        Qt.TextElideMode.ElideRight,
        max(0, width),
    ) if elide else text
    label = QStaticText(rendered)
    label.prepare(QTransform(), font)
    return label


def _draw_centered_label(
    painter: QPainter,
    rect: QRect,
    text: str,
    role: str,
    weight: QFont.Weight,
    *,
    elide: bool = False,
) -> None:
    font = _painter_font(role, weight)
    label = _static_label(text, role, weight, rect.width(), elide)
    size = label.size()
    painter.setFont(font)
    painter.drawStaticText(
        QPointF(
            rect.left() + max(0.0, (rect.width() - size.width()) / 2),
            rect.top() + max(0.0, (rect.height() - size.height()) / 2),
        ),
        label,
    )


def refresh_text_scale() -> None:
    """Drop cached painter text metrics after the application scale changes."""
    _painter_font.cache_clear()
    _static_label.cache_clear()


class TransferRosterDelegate(QStyledItemDelegate):
    """Paint a compact game-roster card for each Transfer Helper veteran."""

    def __init__(self, context, avatars: AsyncAvatarProvider, parent=None):
        super().__init__(parent)
        self.context = context
        self.avatars = avatars
        self.card_size = QSize(CARD_SIZE)
        self.rows: list[dict[str, Any]] = []

    def set_rows(self, rows: list[dict[str, Any]]) -> None:
        self.rows = rows

    def set_card_size(self, size: QSize) -> None:
        self.card_size = QSize(size)

    def sizeHint(self, option: QStyleOptionViewItem, index) -> QSize:  # noqa: N802
        return self.card_size

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index) -> None:
        row_index = index.data(Qt.ItemDataRole.UserRole)
        if not isinstance(row_index, int) or not 0 <= row_index < len(self.rows):
            return
        row = self.rows[row_index]
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        cell = option.rect
        card_width = min(MAX_CARD_WIDTH, max(64, cell.width() - 12))
        card_height = min(CARD_SIZE.height(), max(1, cell.height() - 8))
        card = QRect(
            cell.center().x() - card_width // 2,
            cell.top() + max(4, (cell.height() - card_height) // 2),
            card_width,
            card_height,
        )
        rect = card.adjusted(5, 1, -5, -1)
        status = str(row.get("status") or "")
        status_color = transfer_status_color(status)
        transfer_only = status in {"safe_transfer", "recommended_transfer"}
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        if not transfer_only:
            painter.setOpacity(0.65 if selected else 0.42)
        border = QColor(
            COLORS["focus"] if selected
            else status_color if transfer_only
            else COLORS["line"]
        )
        border.setAlpha(240 if selected or transfer_only else 190)
        painter.setPen(QPen(border, 2.2 if selected else 1.8 if transfer_only else 1.0))
        painter.setBrush(QColor(COLORS["surface_alt"]))
        painter.drawRect(rect)

        portrait_size = min(PORTRAIT_SIZE, max(44, int(rect.width() * 0.58)))
        portrait_rect = QRect(
            rect.center().x() - portrait_size // 2,
            rect.top() + 6,
            portrait_size,
            portrait_size,
        )
        image_rect = portrait_rect.adjusted(3, 3, -3, -3)
        painter.setPen(QPen(QColor(COLORS["border"]), 1.5))
        painter.setBrush(QColor(COLORS["raised"]))
        painter.drawEllipse(portrait_rect)
        portrait = self.avatars.avatar(row.get("card_id"))
        if portrait is not None and not portrait.isNull():
            painter.drawPixmap(image_rect, portrait)
        else:
            painter.setBrush(QColor(COLORS["surface"]))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawEllipse(image_rect)
            initials = str(row.get("uma_name") or row.get("card_name") or "?")[:1].upper()
            painter.setPen(QColor(COLORS["muted"]))
            _draw_centered_label(
                painter, image_rect, initials, "display", QFont.Weight.DemiBold
            )

        painter.setOpacity(1)
        rank = game_rank_label(row.get("rank"))
        badge = QRect(portrait_rect.right() - 17, portrait_rect.top() + 3, 46, 24)
        painter.setPen(QPen(QColor(COLORS["border"]), 1))
        painter.setBrush(QColor(COLORS["raised"]))
        painter.drawRoundedRect(badge, 2, 2)
        painter.setPen(QColor(COLORS["text"]))
        _draw_centered_label(painter, badge, rank, "caption", QFont.Weight.Bold)

        name = str(row.get("uma_name") or row.get("card_name") or "—")
        painter.setPen(QColor(COLORS["text"] if transfer_only else COLORS["muted"]))
        name_rect = QRect(rect.left() + 7, portrait_rect.bottom() + 4, rect.width() - 14, 18)
        _draw_centered_label(
            painter, name_rect, name, "caption", QFont.Weight.DemiBold, elide=True
        )

        score_rect = QRect(rect.left() + 8, name_rect.bottom() + 3, rect.width() - 16, 24)
        painter.setPen(QColor(COLORS["text"] if transfer_only else COLORS["muted"]))
        painter.setFont(_painter_font("body_large", QFont.Weight.Bold))
        painter.drawText(score_rect, Qt.AlignmentFlag.AlignCenter, format_rank_score(row.get("rank_score")))

        if transfer_only:
            check = QRect(rect.right() - 26, rect.bottom() - 26, 20, 20)
            painter.setPen(QPen(QColor(COLORS["text"]), 1))
            painter.setBrush(QColor(COLORS["accent"]))
            painter.drawRect(check)
            painter.setPen(QPen(QColor(COLORS["on_accent"]), 2))
            tick = QPainterPath()
            tick.moveTo(check.left() + 4, check.center().y())
            tick.lineTo(check.left() + 8, check.bottom() - 5)
            tick.lineTo(check.right() - 4, check.top() + 5)
            painter.drawPath(tick)
        elif row.get("is_locked") or status == "protected":
            lock = QRect(rect.right() - 24, rect.bottom() - 22, 14, 11)
            painter.setPen(QPen(QColor(COLORS["text"]), 1.5))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawArc(lock.adjusted(3, -7, -3, -4), 0, 180 * 16)
            painter.drawRect(lock)
        painter.restore()


class TransferRosterView(QListWidget):
    """Flowing roster that keeps the configured number of columns on resize."""

    columns_changed = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.fixed_columns = 5
        self._cell_size = QSize(CARD_SIZE.width(), CARD_SIZE.height() + 8)
        self._updating_cell_size = False
        self.setSpacing(0)
        # Finish the inexpensive fixed-size layout before scrolling, so Qt
        # does not pause to lay out another batch midway through the roster.
        self.setLayoutMode(QListView.LayoutMode.SinglePass)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)

    def set_fixed_columns(self, columns: int) -> None:
        columns = max(1, int(columns))
        if columns == self.fixed_columns:
            self._update_cell_size()
            return
        self.fixed_columns = columns
        self._update_cell_size()
        self.columns_changed.emit(columns)

    def cell_size(self) -> QSize:
        return QSize(self._cell_size)

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._update_cell_size()

    def _update_cell_size(self) -> None:
        if self._updating_cell_size:
            return
        self._updating_cell_size = True
        try:
            columns = max(1, self.fixed_columns)
            scrollbar_width = self.verticalScrollBar().sizeHint().width()
            available = max(1, self.width() - 2 * self.frameWidth() - scrollbar_width)
            gutter = 12
            card_width = min(
                MAX_CARD_WIDTH,
                max(64, (available - gutter * (columns - 1)) // columns - gutter),
            )
            cell_width = card_width + gutter
            content_width = columns * cell_width + 4
            side_margin = max(0, (available - content_width) // 2)
            if side_margin:
                self.setViewportMargins(side_margin, 0, side_margin, 0)
            else:
                self.setViewportMargins(0, 0, 0, 0)
                cell_width = max(76, self.viewport().width() // columns - 4)

            self._cell_size = QSize(cell_width, CARD_SIZE.height() + 8)
            self.setGridSize(self._cell_size)
            delegate = self.itemDelegate()
            if isinstance(delegate, TransferRosterDelegate):
                delegate.set_card_size(self._cell_size)
            # gridSize and uniformItemSizes define one shared card size;
            # updating each QListWidgetItem here made every resize O(n).
        finally:
            self._updating_cell_size = False
