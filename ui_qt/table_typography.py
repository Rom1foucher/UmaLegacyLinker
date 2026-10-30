"""Typography helpers for dense numeric Qt views."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont, QColor
from PySide6.QtWidgets import QWidget, QStyledItemDelegate, QStyle
from ui_qt.theme import COLORS
from ui_qt.typography import FONT_FAMILY_MONO, apply_text_rendering


# PySide6 6.8 advertises ``str`` as an accepted setFeature() overload, but the
# binding rejects it at runtime. Construct the strongly typed OpenType tag once
# so every table works in both source and packaged Windows builds.
TABULAR_NUMBERS_FEATURE = QFont.Tag("tnum")


def enable_tabular_numbers(widget: QWidget) -> None:
    """Use the charter's static mono outlines at their baked native width."""
    font = widget.font()
    font.setFamily(FONT_FAMILY_MONO)
    apply_text_rendering(font)
    font.setFeature(TABULAR_NUMBERS_FEATURE, 1)
    widget.setFont(font)
    if hasattr(widget, "setItemDelegate"):
        widget.setItemDelegate(NumericDelegate(widget))


class NumericDelegate(QStyledItemDelegate):
    def initStyleOption(self, option, index):  # noqa: N802
        super().initStyleOption(option, index)
        font = index.data(Qt.ItemDataRole.FontRole)
        if font is not None:
            option.font = font
        else:
            # QTableWidget (curve/comparison editors) stores formatted strings.
            value = str(index.data(Qt.ItemDataRole.DisplayRole) or "")
            try:
                float(value.strip().rstrip("%").replace(" ", "").replace(",", "."))
            except ValueError:
                return
            font = QFont(option.font)
            font.setFamily(FONT_FAMILY_MONO)
            apply_text_rendering(font)
            option.font = font

    def paint(self, painter, option, index):
        super().paint(painter, option, index)
        if (index.column() == 0 and option.state & QStyle.StateFlag.State_Selected
                and str(index.model().headerData(0, Qt.Orientation.Horizontal)) == "#"):
            painter.save()
            painter.fillRect(option.rect.left(), option.rect.top(),
                             3, option.rect.height(), QColor(COLORS["accent"]))
            painter.restore()
