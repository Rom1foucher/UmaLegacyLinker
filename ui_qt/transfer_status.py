"""Shared semantic colours for Transfer Helper outcomes."""

from PySide6.QtGui import QColor

from ui_qt.theme import COLORS


_STATUS_COLOR_KEYS = {
    "safe_transfer": "accent",
    "recommended_transfer": "accent",
    "review": "warning",
    "protected": "muted",
    "keep": "muted",
}


def transfer_status_tone(status: str | None) -> str:
    """Return a theme semantic tone for a Transfer Helper outcome."""
    return _STATUS_COLOR_KEYS.get(str(status or ""), "muted")


def transfer_status_color(status: str | None) -> QColor:
    """Return the same theme colour for a status in tables, cards, and badges."""
    return QColor(COLORS[transfer_status_tone(status)])
