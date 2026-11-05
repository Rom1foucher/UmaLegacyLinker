from __future__ import annotations

from PySide6.QtGui import QFont, QPainter


BASE_POINT_SIZE = 10.0
TEXT_SCALE = 1.0
TEXT_SCALE_OPTIONS = (0.9, 1.0, 1.1, 1.2)

# One closed scale shared by QSS, Qt painter code and rich-text diagnostics.
# Keeping the factors explicit makes a future application-level text scale a
# single multiplication instead of another round of per-widget adjustments.
TYPE_SCALE_FACTORS = {
    "micro": 0.8,
    "caption": 0.9,
    "body": 1.0,
    "body_large": 1.1,
    "section": 1.2,
    "heading": 1.4,
    "brand": 1.8,
    "display": 2.2,
}

TYPE_SCALE_PT = {
    role: BASE_POINT_SIZE * factor
    for role, factor in TYPE_SCALE_FACTORS.items()
}


def set_text_scale(scale: float) -> float:
    """Set the app-wide text scale to one of the supported UI settings."""
    global TEXT_SCALE
    selected = min(TEXT_SCALE_OPTIONS, key=lambda option: abs(option - float(scale)))
    TEXT_SCALE = selected
    return selected

FONT_FAMILY_SANS = "Archivo"
FONT_FAMILY_MONO = "Martian Mono"
FONT_FAMILY_QSS = '"Archivo", "Segoe UI", sans-serif'
FONT_FAMILY_MONO_QSS = '"Martian Mono", "Cascadia Mono", monospace'
# Baked into the static Martian Mono assets, as prescribed by the charter.
FONT_FAMILY_MONO_WIDTH = 87.5


def point_size(role: str) -> float:
    """Return the point size for a named typography role."""
    try:
        return TYPE_SCALE_PT[role] * TEXT_SCALE
    except KeyError as error:
        raise ValueError(f"Unknown typography role: {role}") from error


def css_point_size(role: str) -> str:
    """Return a compact CSS/QSS point-size token for a named role."""
    return f"{point_size(role):g}pt"


def application_font() -> QFont:
    """Build the shared font with smooth grayscale rasterization."""
    font = QFont(FONT_FAMILY_SANS)
    font.setWeight(QFont.Weight.Normal)
    font.setPointSizeF(point_size("body"))
    return apply_text_rendering(font)


def apply_text_rendering(font: QFont) -> QFont:
    """Avoid coloured subpixel fringes and horizontal grid snapping."""
    font.setStyleStrategy(
        QFont.StyleStrategy.PreferAntialias
        | QFont.StyleStrategy.PreferQuality
        | QFont.StyleStrategy.NoSubpixelAntialias
    )
    font.setHintingPreference(QFont.HintingPreference.PreferVerticalHinting)
    return font


def enable_text_antialiasing(painter: QPainter) -> None:
    """Ensure text drawn by custom canvas widgets uses the same smooth raster path."""
    painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
