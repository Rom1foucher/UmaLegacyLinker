"""UmaLegacyLinker Qt theme built from the shared v0.5 design tokens."""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from functools import lru_cache
from pathlib import Path

from ui_qt.typography import FONT_FAMILY_QSS, css_point_size
from uma_legacy_linker.paths import resource_base_dir


_TOKEN_PATH = resource_base_dir() / "charte-v0.5" / "tokens.json"
_TOKEN_DOCUMENT = json.loads(_TOKEN_PATH.read_text(encoding="utf-8"))
_TOKEN_LOOKUP = {
    str(item["name"]): item["value"]
    for item in _TOKEN_DOCUMENT.get("color", {}).get("tokens", [])
}


def _token_value(name: str, scheme: str, seen: frozenset[str] = frozenset()) -> str:
    if name in seen:
        raise ValueError(f"Circular colour token: {name}")
    value = _TOKEN_LOOKUP[name]
    if isinstance(value, Mapping):
        value = value[scheme]
    if isinstance(value, str):
        reference = re.fullmatch(r"\{([^{}]+)\}", value)
        if reference:
            return _token_value(reference.group(1), scheme, seen | {name})
    return str(value)


def _tokens_in(section: str) -> dict[str, str]:
    return {
        str(item["name"]): str(item["value"])
        for item in _TOKEN_DOCUMENT.get(section, {}).get("tokens", [])
    }


_SPACING = _tokens_in("spacing")
_RADIUS = _tokens_in("radius")
_SIZES = _tokens_in("size")


def _theme_colors(scheme: str) -> dict[str, str]:
    if scheme not in {"light", "dark"}:
        raise ValueError("Theme must be 'light' or 'dark'.")
    ink = _token_value("ink", scheme)
    surface = _token_value("surface", scheme)
    raised = _token_value("raised", scheme)
    return {
        "background": _token_value("bg", scheme),
        "sidebar": surface,
        "surface": surface,
        "surface_alt": raised,
        "raised": raised,
        "border": _token_value("line-strong", scheme),
        "line": _token_value("line", scheme),
        "focus": _token_value("focus", scheme),
        "text": ink,
        "muted": _token_value("ink-2", scheme),
        "subtle": _token_value("ink-3", scheme),
        "accent": _token_value("livery-ull", scheme),
        "accent_hover": _token_value("livery-ull", scheme),
        "accent_dark": _token_value("livery-ull", scheme),
        "on_accent": _token_value("on-livery", scheme),
        "blue": _token_value("fac-blue", scheme),
        "pink": _token_value("fac-pink", scheme),
        "green": _token_value("fac-green", scheme),
        "success": _token_value("ok", scheme),
        "warning": _token_value("warn", scheme),
        "danger": _token_value("err", scheme),
        "on_danger": _token_value("on-err", scheme),
        "info": _token_value("info", scheme),
    }


def _spark_colors(colors: Mapping[str, str]) -> dict[str, tuple[str, str, str]]:
    raised = colors["raised"]
    return {
        "blue_stat": (raised, colors["blue"], colors["blue"]),
        "red_aptitude": (raised, colors["pink"], colors["pink"]),
        "unique": (raised, colors["green"], colors["success"]),
        "white_skill": (raised, colors["border"], colors["text"]),
        "white_race": (raised, colors["border"], colors["text"]),
        "white_useful": (raised, colors["info"], colors["info"]),
        "white_priority": (colors["accent"], colors["on_accent"], colors["on_accent"]),
        "scenario": (raised, colors["warning"], colors["warning"]),
        "other": (colors["surface"], colors["border"], colors["muted"]),
    }


CURRENT_SCHEME = "light"
COLORS = _theme_colors(CURRENT_SCHEME)
SPARK_COLORS = _spark_colors(COLORS)

# Text labels make Spark semantics independent from colour perception.  The
# source strings are translated at the rendering boundary so this module stays
# usable by contrast tests without importing the Qt runtime.
SPARK_SEMANTIC_LABELS = {
    "blue_stat": "Stat",
    "red_aptitude": "Aptitude",
    "unique": "Unique",
    "white_skill": "White",
    "white_race": "Course",
    "white_useful": "Utile",
    "white_priority": "Priorité",
    "scenario": "Scénario",
    "other": "Autre",
}


def configure_theme(scheme: str) -> str:
    """Select one token palette before constructing application widgets."""
    global CURRENT_SCHEME
    selected = scheme if scheme in {"light", "dark"} else "light"
    COLORS.clear()
    COLORS.update(_theme_colors(selected))
    SPARK_COLORS.clear()
    SPARK_COLORS.update(_spark_colors(COLORS))
    CURRENT_SCHEME = selected
    return selected


@lru_cache(maxsize=1)
def load_application_fonts() -> tuple[str, ...]:
    """Register the bundled Archivo and Martian Mono variable fonts."""
    from PySide6.QtGui import QFontDatabase

    font_root = resource_base_dir() / "charte-v0.5" / "fonts"
    loaded: list[str] = []
    for filename in ("archivo.ttf", "martian-mono.ttf"):
        path = font_root / filename
        if not path.is_file():
            continue
        font_id = QFontDatabase.addApplicationFont(str(path))
        if font_id >= 0:
            loaded.extend(QFontDatabase.applicationFontFamilies(font_id))
    return tuple(loaded)


def spark_style_key(factor: Mapping[str, object]) -> str:
    if factor.get("is_score_priority"):
        return "white_priority"
    if factor.get("is_score_useful"):
        return "white_useful"
    factor_type = str(factor.get("type") or "other")
    return factor_type if factor_type in SPARK_COLORS else "other"


def spark_semantic_label(factor: Mapping[str, object]) -> str:
    return SPARK_SEMANTIC_LABELS[spark_style_key(factor)]


APTITUDE_COLORS = {
    "header_background": "#347f1b",
    "header_foreground": "#f5fff0",
    "cell_background": "#f4f0de",
    "cell_foreground": "#4a3424",
    "name": "#5a3b27",
    "S": "#9a6500",
    "A": "#b3470d",
    "B": "#a92e62",
    "C": "#387527",
    "D": "#27689d",
    "other": "#6c6870",
}

# Rank badges are game data, not application chrome.  They keep their familiar
# rank colours while the surrounding panels follow the selected theme.
RANK_BADGE_COLORS = {
    "S": ("#e6b72c", "#7a5200", "#2b1b00"),
    "A": ("#b84b17", "#74300e", "#fff7ec"),
    "B": ("#9b2b59", "#661a39", "#fff4f8"),
    "C": ("#39772b", "#23551a", "#f6fff1"),
    "D": ("#2d6f9f", "#1b4c72", "#f2f9ff"),
    "E": ("#5c4b99", "#3d326d", "#faf7ff"),
    "F": ("#4b426e", "#302947", "#f8f6ff"),
    "G": ("#555d68", "#343a42", "#ffffff"),
    "unknown": ("#59616d", "#363d46", "#ffffff"),
}


def application_stylesheet(scheme: str | None = None) -> str:
    if scheme is not None:
        configure_theme(scheme)
    c = COLORS
    radius_control = _RADIUS["radius-1"]
    radius_panel = _RADIUS["radius-0"]
    control_height = int(_SIZES["control-h"].removesuffix("px"))
    compact_height = int(_SIZES["control-h-s"].removesuffix("px"))
    space_1 = _SPACING["space-1"]
    space_2 = _SPACING["space-2"]
    space_3 = _SPACING["space-3"]
    return f"""
    * {{
        font-family: {FONT_FAMILY_QSS};
        font-size: {css_point_size("body")};
        color: {c['text']};
    }}
    QMainWindow, QWidget#root {{ background: {c['background']}; }}
    QDialog, QMessageBox {{ background: {c['surface']}; }}
    QScrollArea, QScrollArea > QWidget > QWidget {{ background: transparent; }}
    QFrame#sidebar {{
        background: {c['sidebar']};
        border-right: 1px solid {c['line']};
    }}
    QLabel#brand {{
        font-size: {css_point_size("brand")};
        font-weight: 700;
        color: {c['text']};
    }}
    QLabel#navSection {{
        color: {c['muted']};
        font-size: {css_point_size("micro")};
        font-weight: 700;
        padding: {space_1} 10px 0 10px;
    }}
    QLabel#versionBadge {{
        background: {c['raised']};
        color: {c['muted']};
        border: 1px solid {c['border']};
        border-radius: {radius_control};
        padding: 3px 8px;
        font-size: {css_point_size("caption")};
        font-weight: 600;
    }}
    QLabel#pageTitle {{ font-size: {css_point_size("display")}; font-weight: 750; }}
    QLabel#pageSubtitle, QLabel#muted, QLabel#cardDetail {{ color: {c['muted']}; }}
    QLabel#sectionTitle {{ font-size: {css_point_size("section")}; font-weight: 700; }}
    QLabel#settingSummary {{
        color: {c['text']};
        font-size: {css_point_size("body_large")};
        padding: 2px 1px 5px 1px;
    }}
    QLabel#pill, QLabel#pillAccent, QLabel#pillWarning {{
        background: {c['raised']};
        border: 1px solid {c['border']};
        border-radius: {radius_panel};
        padding: 3px 8px;
        font-size: {css_point_size("caption")};
        font-weight: 650;
    }}
    QLabel#pill {{ color: {c['muted']}; }}
    QLabel#pillAccent {{ color: {c['success']}; }}
    QLabel#pillWarning {{ color: {c['warning']}; }}
    QLabel#metric {{ font-size: {css_point_size("brand")}; font-weight: 700; }}
    QFrame#card, QFrame#panel, QGroupBox {{
        background: {c['surface']};
        border: 1px solid {c['line']};
        border-radius: {radius_panel};
    }}
    QFrame#subtlePanel {{
        background: {c['raised']};
        border: 1px solid {c['line']};
        border-radius: {radius_panel};
    }}
    QFrame#infoCallout {{
        background: {c['surface']};
        border: 1px solid {c['line']};
        border-left: 3px solid {c['info']};
        border-radius: {radius_panel};
    }}
    QLabel#calloutTitle {{ color: {c['info']}; font-weight: 700; }}
    QGroupBox {{ margin-top: 13px; padding: 16px 12px 12px 12px; font-weight: 650; }}
    QGroupBox::title {{ subcontrol-origin: margin; left: 12px; padding: 0 5px; }}
    QPushButton {{
        background: {c['raised']};
        border: 1px solid {c['border']};
        border-radius: {radius_control};
        min-height: {compact_height}px;
        padding: 5px 12px;
        font-weight: 600;
    }}
    QPushButton:hover {{ background: {c['surface']}; border-color: {c['text']}; }}
    QPushButton:pressed {{ background: {c['line']}; }}
    QPushButton:focus {{ border: 2px solid {c['focus']}; }}
    QPushButton:disabled {{ color: {c['subtle']}; background: {c['surface']}; border-color: {c['line']}; }}
    QPushButton#primary {{
        color: {c['on_accent']};
        background: {c['accent']};
        border: 1px solid {c['text']};
        min-height: {control_height}px;
        font-weight: 700;
    }}
    QPushButton#primary:hover {{ background: {c['accent_hover']}; border: 2px solid {c['text']}; }}
    QPushButton#primary:focus {{ border: 2px solid {c['focus']}; }}
    QPushButton#primary:disabled {{ color: {c['muted']}; background: {c['line']}; border-color: {c['border']}; }}
    QPushButton#nav {{
        background: transparent;
        border: 1px solid transparent;
        border-radius: {radius_control};
        min-height: {compact_height}px;
        padding: 5px 10px;
        text-align: left;
        color: {c['muted']};
        font-weight: 550;
    }}
    QPushButton#nav:hover {{ color: {c['text']}; background: {c['raised']}; border-color: {c['line']}; }}
    QPushButton#nav:checked {{
        color: {c['on_accent']};
        background: {c['accent']};
        border-color: {c['text']};
        font-weight: 700;
    }}
    QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox {{
        color: {c['text']};
        background: {c['raised']};
        border: 1px solid {c['border']};
        border-radius: {radius_control};
        min-height: {compact_height}px;
        padding: 4px 8px;
        selection-background-color: {c['accent']};
        selection-color: {c['on_accent']};
    }}
    QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus {{ border: 2px solid {c['focus']}; }}
    QLineEdit:disabled, QComboBox:disabled, QSpinBox:disabled, QDoubleSpinBox:disabled {{
        color: {c['subtle']}; background: {c['surface']}; border-color: {c['line']};
    }}
    QComboBox::drop-down {{ border: none; width: 24px; }}
    QComboBox QAbstractItemView, QAbstractItemView#comboPopup {{
        background: {c['raised']}; color: {c['text']};
        border: 1px solid {c['border']}; selection-background-color: {c['accent']};
        selection-color: {c['on_accent']}; outline: none;
    }}
    QComboBox QAbstractItemView::item, QAbstractItemView#comboPopup::item {{
        min-height: 25px; padding: 4px 7px; background: {c['raised']}; color: {c['text']};
    }}
    QComboBox QAbstractItemView::item:selected, QAbstractItemView#comboPopup::item:selected {{
        background: {c['accent']}; color: {c['on_accent']};
    }}
    QCheckBox, QRadioButton {{
        spacing: 7px; color: {c['text']}; border: 1px solid transparent;
        border-radius: {radius_control}; padding: 2px;
    }}
    QCheckBox:focus, QRadioButton:focus {{ border: 2px solid {c['focus']}; }}
    QCheckBox::indicator, QRadioButton::indicator {{
        width: 17px; height: 17px; border: 1px solid {c['border']};
        border-radius: {radius_control}; background: {c['raised']};
    }}
    QCheckBox::indicator:checked, QRadioButton::indicator:checked {{
        background: {c['accent']}; border: 1px solid {c['text']};
    }}
    QSlider {{ border: 1px solid transparent; border-radius: {radius_control}; }}
    QSlider:focus {{ border: 2px solid {c['focus']}; }}
    QSlider::groove:horizontal {{ height: 4px; background: {c['line']}; }}
    QSlider::sub-page:horizontal {{ background: {c['accent']}; }}
    QSlider::handle:horizontal {{
        width: 16px; height: 16px; margin: -7px 0; background: {c['accent']};
        border: 2px solid {c['text']}; border-radius: {radius_control};
    }}
    QSlider::handle:horizontal:hover {{ border-color: {c['focus']}; }}
    QSlider:disabled {{ background: transparent; }}
    QListWidget {{
        color: {c['text']}; background: {c['raised']}; alternate-background-color: {c['surface']};
        border: 1px solid {c['border']}; border-radius: {radius_panel}; padding: 4px;
    }}
    QListWidget::item {{ padding: 7px; border-bottom: 1px solid {c['line']}; }}
    QListWidget::item:selected {{ background: {c['accent']}; color: {c['on_accent']}; }}
    QListWidget:focus {{ border: 2px solid {c['focus']}; }}
    QTabWidget::pane {{ border: 1px solid {c['line']}; background: {c['surface']}; top: -1px; }}
    QTabBar::tab {{
        color: {c['muted']}; background: transparent; min-height: {compact_height}px;
        padding: 4px 12px; border-bottom: 2px solid transparent;
    }}
    QTabBar::tab:selected {{ color: {c['on_accent']}; background: {c['accent']}; border-bottom: 2px solid {c['text']}; }}
    QTabBar::tab:selected:focus {{ border: 2px solid {c['focus']}; border-bottom: 2px solid {c['focus']}; }}
    QTabBar#resultFamilyTabs {{ background: transparent; border-bottom: 1px solid {c['line']}; }}
    QTabBar#resultFamilyTabs::tab {{
        color: {c['muted']}; background: {c['surface']}; border: 1px solid {c['line']};
        border-bottom: 2px solid {c['line']}; padding: 7px 11px; margin-right: 3px;
    }}
    QTabBar#resultFamilyTabs::tab:hover {{ color: {c['text']}; background: {c['raised']}; border-color: {c['border']}; }}
    QTabBar#resultFamilyTabs::tab:selected {{
        color: {c['on_accent']}; background: {c['accent']}; border-color: {c['text']};
        border-bottom: 2px solid {c['text']}; font-weight: 700;
    }}
    QTabBar#resultFamilyTabs::tab:selected:focus {{ border: 2px solid {c['focus']}; border-bottom: 2px solid {c['focus']}; }}
    QTableView {{
        color: {c['text']}; background: {c['raised']}; alternate-background-color: {c['surface']};
        border: 1px solid {c['border']}; gridline-color: {c['line']};
        selection-background-color: {c['accent']}; selection-color: {c['on_accent']}; outline: none;
    }}
    QTableView::item {{ padding: 5px 7px; border-bottom: 1px solid {c['line']}; }}
    QTableView:focus {{ border: 2px solid {c['focus']}; }}
    QTreeWidget#weightsTree {{
        color: {c['text']}; background: {c['raised']}; alternate-background-color: {c['surface']};
        border: 1px solid {c['border']}; border-radius: {radius_panel}; outline: none; padding: 3px;
    }}
    QTreeWidget#weightsTree::item {{ min-height: 25px; padding: 2px 5px; border-bottom: 1px solid {c['line']}; }}
    QTreeWidget#weightsTree::item:hover {{ background: {c['surface']}; }}
    QTreeWidget#weightsTree::item:selected {{ background: {c['accent']}; color: {c['on_accent']}; }}
    QTreeWidget#weightsTree::branch {{ background: transparent; }}
    QTreeWidget#weightsTree:focus {{ border: 2px solid {c['focus']}; }}
    QFrame#weightsToolbar {{ background: {c['surface']}; border: 1px solid {c['line']}; border-radius: {radius_panel}; }}
    QFrame#weightsNavigationPanel, QFrame#weightsEditorPanel {{
        background: {c['surface']}; border: 1px solid {c['line']}; border-radius: {radius_panel};
    }}
    QHeaderView::section {{
        background: {c['surface']}; color: {c['text']}; border: none;
        border-right: 1px solid {c['line']}; border-bottom: 2px solid {c['text']};
        padding: 8px 7px; font-weight: 650;
    }}
    QTableCornerButton::section {{ background: {c['surface']}; border: none; border-bottom: 2px solid {c['text']}; }}
    QTextBrowser, QPlainTextEdit {{
        color: {c['text']}; background: {c['raised']}; border: 1px solid {c['border']};
        border-radius: {radius_panel}; padding: 8px;
    }}
    QTextBrowser:focus, QPlainTextEdit:focus {{ border: 2px solid {c['focus']}; }}
    QToolButton {{ color: {c['text']}; background: transparent; border: 1px solid transparent; }}
    QToolButton:hover {{ background: {c['surface']}; border-color: {c['line']}; }}
    QMenu {{ color: {c['text']}; background: {c['raised']}; border: 1px solid {c['border']}; padding: 3px; }}
    QMenu::item {{ padding: 5px 24px 5px 8px; }}
    QMenu::item:selected {{ background: {c['accent']}; color: {c['on_accent']}; }}
    QProgressBar {{
        background: {c['raised']}; border: 1px solid {c['border']}; border-radius: {radius_panel};
        text-align: center; min-height: 8px; max-height: 8px;
    }}
    QProgressBar::chunk {{ background: {c['accent']}; }}
    QScrollBar:vertical {{ background: transparent; width: 12px; margin: 1px; }}
    QScrollBar::handle:vertical {{ background: {c['border']}; min-height: 24px; }}
    QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
    QScrollBar:horizontal {{ background: transparent; height: 12px; margin: 1px; }}
    QScrollBar::handle:horizontal {{ background: {c['border']}; min-width: 24px; }}
    QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{ width: 0; }}
    QSplitter::handle {{ background: {c['line']}; width: 1px; height: 1px; }}
    QToolTip {{
        color: {c['text']}; background: {c['raised']}; border: 1px solid {c['border']}; padding: 5px;
    }}
    """
