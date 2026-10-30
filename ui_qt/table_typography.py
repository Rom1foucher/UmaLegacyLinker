"""Typography helpers for dense numeric Qt views."""

from __future__ import annotations

from PySide6.QtGui import QFont
from PySide6.QtWidgets import QWidget
from ui_qt.typography import FONT_FAMILY_MONO, FONT_FAMILY_MONO_STRETCH


# PySide6 6.8 advertises ``str`` as an accepted setFeature() overload, but the
# binding rejects it at runtime. Construct the strongly typed OpenType tag once
# so every table works in both source and packaged Windows builds.
TABULAR_NUMBERS_FEATURE = QFont.Tag("tnum")


def enable_tabular_numbers(widget: QWidget) -> None:
    """Use the brand's mono face and equal-width figures for tabular data."""
    font = widget.font()
    font.setFamily(FONT_FAMILY_MONO)
    font.setStretch(FONT_FAMILY_MONO_STRETCH)
    font.setFeature(TABULAR_NUMBERS_FEATURE, 1)
    widget.setFont(font)
