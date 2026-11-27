from __future__ import annotations

from PySide6.QtCore import QEvent, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QPainter, QPen
from PySide6.QtWidgets import QSizePolicy, QWidget

from ui_qt.theme import COLORS
from ui_qt.typography import enable_text_antialiasing, point_size


def _segment_colors() -> tuple[str, ...]:
    return (
        COLORS["blue"],
        COLORS["pink"],
        COLORS["green"],
        COLORS["warning"],
        COLORS["info"],
        COLORS["danger"],
        COLORS["success"],
        COLORS["muted"],
    )


class DistributionDonut(QWidget):
    """Small dependency-free donut chart with an elided, accessible legend."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._items: list[tuple[str, float]] = []
        self._selected_index = -1
        self._center_caption = ""
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setMinimumHeight(156)

    def _row_height(self) -> float:
        # Sized from the font, not a fixed 23 px: at 110-120 % text size the
        # legend rows used to overlap and push percentages out of the widget.
        return float(max(23, self.fontMetrics().height() + 7))

    def _fixed_height(self) -> int:
        return int(max(156.0, 22.0 + len(self._items) * self._row_height()))

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(360, self._fixed_height())

    def set_distribution(
        self,
        items: list[tuple[str, float]],
        selected_index: int,
        center_caption: str,
    ) -> None:
        total = sum(max(0.0, float(value)) for _label, value in items)
        if total > 0:
            self._items = [
                (label, max(0.0, float(value)) / total) for label, value in items
            ]
        else:
            self._items = list(items)
        self._selected_index = selected_index
        self._center_caption = center_caption
        self.setFixedHeight(self._fixed_height())
        self.setToolTip(
            "\n".join(f"{label} : {value * 100:.1f} %" for label, value in self._items)
        )
        self.setAccessibleDescription(self.toolTip())
        self.updateGeometry()
        self.update()

    def changeEvent(self, event) -> None:  # noqa: N802
        super().changeEvent(event)
        if event.type() == QEvent.Type.FontChange and self._items:
            self.setFixedHeight(self._fixed_height())

    @staticmethod
    def _fitted_font(base: QFont, text: str, max_width: float, max_points: float) -> QFont:
        font = QFont(base)
        size = max_points
        while size > 6.0:
            font.setPointSizeF(size)
            if QFontMetricsF(font).horizontalAdvance(text) <= max_width:
                break
            size -= 0.5
        return font

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        enable_text_antialiasing(painter)
        segment_colors = _segment_colors()
        if not self._items:
            return

        diameter = min(124.0, max(92.0, float(self.width()) * 0.34))
        chart_x = 4.0
        chart_y = max(6.0, (self.height() - diameter) / 2.0)
        chart_rect = QRectF(chart_x, chart_y, diameter, diameter)
        start_angle = 90 * 16
        for index, (_label, share) in enumerate(self._items):
            span = int(round(max(0.0, share) * 360.0 * 16.0))
            painter.setBrush(QColor(segment_colors[index % len(segment_colors)]))
            painter.setPen(
                QPen(QColor(COLORS["text"]), 2.0)
                if index == self._selected_index
                else QPen(QColor(COLORS["raised"]), 1.0)
            )
            painter.drawPie(chart_rect, start_angle, -span)
            start_angle -= span

        # A thinner ring leaves a hole wide enough for the percentage.
        inner_margin = diameter * 0.17
        inner_rect = chart_rect.adjusted(
            inner_margin, inner_margin, -inner_margin, -inner_margin
        )
        painter.setBrush(QColor(COLORS["raised"]))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawEllipse(inner_rect)

        selected_share = (
            self._items[self._selected_index][1]
            if 0 <= self._selected_index < len(self._items)
            else 0.0
        )
        # Text must stay inside the hole: fit it to the chord near the centre.
        usable_width = inner_rect.width() * 0.84
        value_text = f"{selected_share * 100:.1f}%"
        bold = QFont(self.font())
        bold.setBold(True)
        center_font = self._fitted_font(bold, value_text, usable_width, point_size("section"))
        caption_font = self._fitted_font(
            QFont(self.font()), self._center_caption, usable_width, point_size("micro")
        )
        value_height = QFontMetricsF(center_font).height()
        caption_height = QFontMetricsF(caption_font).height() if self._center_caption else 0.0
        block_top = inner_rect.center().y() - (value_height + caption_height) / 2.0
        painter.setFont(center_font)
        painter.setPen(QColor(COLORS["text"]))
        painter.drawText(
            QRectF(inner_rect.left(), block_top, inner_rect.width(), value_height),
            Qt.AlignmentFlag.AlignCenter,
            value_text,
        )
        if self._center_caption:
            painter.setFont(caption_font)
            painter.setPen(QColor(COLORS["muted"]))
            painter.drawText(
                QRectF(inner_rect.left(), block_top + value_height, inner_rect.width(), caption_height),
                Qt.AlignmentFlag.AlignCenter,
                self._center_caption,
            )

        legend_x = chart_rect.right() + 16.0
        legend_width = max(80.0, self.width() - legend_x - 4.0)
        row_height = self._row_height()
        legend_y = max(4.0, (self.height() - len(self._items) * row_height) / 2.0)
        normal_font = QFont(self.font())
        selected_font = QFont(normal_font)
        selected_font.setBold(True)
        percentage_width = QFontMetricsF(selected_font).horizontalAdvance("100.0%") + 6.0
        swatch = max(10.0, round(QFontMetricsF(normal_font).height() * 0.45))
        for index, (label, share) in enumerate(self._items):
            y = legend_y + index * row_height
            painter.setBrush(QColor(segment_colors[index % len(segment_colors)]))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawRect(QRectF(legend_x, y + (row_height - swatch) / 2.0, swatch, swatch))

            painter.setFont(selected_font if index == self._selected_index else normal_font)
            painter.setPen(QColor(COLORS["text"]) if index == self._selected_index else QColor(COLORS["muted"]))
            label_left = legend_x + swatch + 7.0
            label_rect = QRectF(
                label_left,
                y,
                max(20.0, legend_x + legend_width - percentage_width - label_left - 6.0),
                row_height,
            )
            metrics = painter.fontMetrics()
            visible_label = metrics.elidedText(
                label, Qt.TextElideMode.ElideRight, int(label_rect.width())
            )
            painter.drawText(label_rect, Qt.AlignmentFlag.AlignVCenter, visible_label)
            percentage_rect = QRectF(
                legend_x + legend_width - percentage_width,
                y,
                percentage_width,
                row_height,
            )
            painter.drawText(
                percentage_rect,
                Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight,
                f"{share * 100:.1f}%",
            )
