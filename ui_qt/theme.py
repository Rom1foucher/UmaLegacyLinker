"""UmaLegacyLinker Qt theme built from the shared v0.5 design tokens."""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from functools import lru_cache

from PySide6.QtGui import QColor, QPalette

from ui_qt.typography import FONT_FAMILY_QSS, FONT_FAMILY_MONO_QSS, css_point_size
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


INK, WHITE = "#14171a", "#ffffff"

# User accents are fixed liveries, independent of theme and semantic tokens.
_ACCENT_CANDIDATES = {
    "olive": "#b8bd3f",
    "violet": "#c88ef1",
    "cyan": "#3ebfc6",
    "pink": "#ff2e93",
    "red": "#c43d30",
    "blue": "#5b93ee",
}


def _relative_luminance(colour: str) -> float:
    linear = []
    for index in (1, 3, 5):
        channel = int(colour[index:index + 2], 16) / 255
        linear.append(
            channel / 12.92
            if channel <= 0.04045
            else ((channel + 0.055) / 1.055) ** 2.4
        )
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]


def _contrast(first: str, second: str) -> float:
    high, low = sorted(
        (_relative_luminance(first), _relative_luminance(second)), reverse=True
    )
    return (high + 0.05) / (low + 0.05)


ACCENT_PRESETS = {
    name: colour for name, colour in _ACCENT_CANDIDATES.items()
    if max(_contrast(INK, colour), _contrast(WHITE, colour)) >= 4.5
}


def _mix(first: str, second: str, weight: float) -> str:
    return "#" + "".join(
        f"{round(int(first[index:index + 2], 16) * weight + int(second[index:index + 2], 16) * (1 - weight)):02x}"
        for index in (1, 3, 5)
    )


def accent_tokens(accent: str, theme: str) -> dict[str, str]:
    """Derive a readable accent foreground and a theme-aware row selection."""
    if not re.fullmatch(r"#[0-9a-fA-F]{6}", accent):
        raise ValueError("Accent must be a six-digit hex colour.")
    if theme not in {"light", "dark"}:
        raise ValueError("Theme must be 'light' or 'dark'.")
    accent = accent.lower()
    on_accent = max((INK, WHITE), key=lambda colour: _contrast(colour, accent))
    if _contrast(on_accent, accent) < 4.5:
        raise ValueError("Accent must reach 4.5:1 against ink or white.")
    return {
        "accent": accent,
        "on_accent": on_accent,
        "selection": _mix(accent, _token_value("raised", theme), 0.18),
    }


def _theme_colors(scheme: str, accent: str = "olive") -> dict[str, str]:
    if scheme not in {"light", "dark"}:
        raise ValueError("Theme must be 'light' or 'dark'.")
    if accent not in ACCENT_PRESETS:
        accent = "olive"
    ink = _token_value("ink", scheme)
    surface = _token_value("surface", scheme)
    raised = _token_value("raised", scheme)
    accents = accent_tokens(ACCENT_PRESETS[accent], scheme)
    return {
        "background": _token_value("bg", scheme),
        "sidebar": surface,
        "surface": surface,
        "surface_alt": raised,
        "raised": raised,
        "surface_hover": _mix(ink, surface, 0.08),
        "surface_pressed": _mix(ink, surface, 0.16),
        "border": _token_value("line-strong", scheme),
        "line": _token_value("line", scheme),
        "focus": _token_value("focus", scheme),
        "text": ink,
        "muted": _token_value("ink-2", scheme),
        "subtle": _token_value("ink-3", scheme),
        **accents,
        "accent_hover": accents["accent"],
        "accent_dark": accents["accent"],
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
        "inactive": (raised, colors["border"], colors["muted"]),
        "scenario": (raised, colors["warning"], colors["warning"]),
        "other": (colors["surface"], colors["border"], colors["muted"]),
    }


CURRENT_SCHEME = "light"
CURRENT_ACCENT = "olive"
COLORS = _theme_colors(CURRENT_SCHEME, CURRENT_ACCENT)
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
    "inactive": "Inactif",
    "scenario": "Scénario",
    "other": "Autre",
}


def configure_theme(scheme: str, accent: str = "olive") -> str:
    """Select one token palette before constructing application widgets."""
    global CURRENT_SCHEME, CURRENT_ACCENT
    selected = scheme if scheme in {"light", "dark"} else "light"
    selected_accent = accent if accent in ACCENT_PRESETS else "olive"
    COLORS.clear()
    COLORS.update(_theme_colors(selected, selected_accent))
    SPARK_COLORS.clear()
    SPARK_COLORS.update(_spark_colors(COLORS))
    CURRENT_SCHEME = selected
    CURRENT_ACCENT = selected_accent
    return selected


def resolve_theme_scheme(mode: str, system_scheme: object) -> str:
    """Resolve a saved appearance mode against the operating system setting."""
    if mode in {"light", "dark"}:
        return mode
    value = getattr(system_scheme, "value", system_scheme)
    return "dark" if str(value).lower() in {"dark", "2"} else "light"


def accent_color_for(preset: str, scheme: str | None = None) -> str:
    """Return the fixed swatch colour; scheme is kept for API compatibility."""
    selected = preset if preset in ACCENT_PRESETS else "olive"
    return ACCENT_PRESETS[selected]


def application_palette() -> QPalette:
    """Provide semantic palette roles to Qt controls outside the QSS rules."""
    c = COLORS
    palette = QPalette()
    for role, key in (
        (QPalette.ColorRole.Window, "background"),
        (QPalette.ColorRole.WindowText, "text"),
        (QPalette.ColorRole.Base, "raised"),
        (QPalette.ColorRole.AlternateBase, "surface"),
        (QPalette.ColorRole.ToolTipBase, "raised"),
        (QPalette.ColorRole.ToolTipText, "text"),
        (QPalette.ColorRole.Text, "text"),
        (QPalette.ColorRole.Button, "surface"),
        (QPalette.ColorRole.ButtonText, "text"),
        (QPalette.ColorRole.Highlight, "selection"),
        (QPalette.ColorRole.HighlightedText, "text"),
        (QPalette.ColorRole.PlaceholderText, "muted"),
    ):
        palette.setColor(role, QColor(c[key]))
    return palette


def apply_application_theme(
    app,
    mode: str,
    accent: str,
    system_scheme: object,
) -> str:
    """Apply a saved appearance and accent to the live Qt application."""
    scheme = resolve_theme_scheme(mode, system_scheme)
    configure_theme(scheme, accent)
    app.setPalette(application_palette())
    app.setStyleSheet(application_stylesheet())
    return scheme


@lru_cache(maxsize=1)
def load_application_fonts() -> tuple[str, ...]:
    """Register real static faces so Qt selects genuine weight outlines.

    Qt 6.8 can report the requested weight of a variable face while rendering
    its default outlines. QSS and rich text do not set explicit variable axes,
    so use baked instances consistently across widgets, HTML and painters.
    """
    from PySide6.QtGui import QFontDatabase

    font_root = resource_base_dir() / "charte-v0.5" / "fonts"
    loaded: list[str] = []
    paths = sorted(font_root.glob("archivo-[0-9]*.ttf"))
    paths += sorted(font_root.glob("martian-mono-[0-9]*.ttf"))
    for path in paths:
        font_id = QFontDatabase.addApplicationFont(str(path))
        if font_id >= 0:
            loaded.extend(QFontDatabase.applicationFontFamilies(font_id))
    return tuple(dict.fromkeys(loaded))


def spark_style_key(factor: Mapping[str, object]) -> str:
    if factor.get("is_inactive"):
        return "inactive"
    if factor.get("is_score_priority"):
        return "white_priority"
    if factor.get("is_score_useful"):
        return "white_useful"
    factor_type = str(factor.get("type") or "other")
    return factor_type if factor_type in SPARK_COLORS else "other"


def spark_semantic_label(factor: Mapping[str, object]) -> str:
    if factor.get("is_inactive"):
        return "Inactif"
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

def application_stylesheet(
    scheme: str | None = None,
    accent: str | None = None,
) -> str:
    if scheme is not None:
        configure_theme(scheme, accent or CURRENT_ACCENT)
    elif accent is not None:
        configure_theme(CURRENT_SCHEME, accent)
    icons = resource_base_dir() / "control-icons"
    up_arrow = (icons / f"control-up-{CURRENT_SCHEME}.svg").as_posix()
    down_arrow = (icons / f"control-down-{CURRENT_SCHEME}.svg").as_posix()
    up_disabled = (icons / f"control-up-{CURRENT_SCHEME}-disabled.svg").as_posix()
    down_disabled = (icons / f"control-down-{CURRENT_SCHEME}-disabled.svg").as_posix()
    step_up = (icons / f"stepper-up-{CURRENT_SCHEME}.svg").as_posix()
    step_down = (icons / f"stepper-down-{CURRENT_SCHEME}.svg").as_posix()
    step_up_hover = (icons / f"stepper-up-{CURRENT_ACCENT}.svg").as_posix()
    step_down_hover = (icons / f"stepper-down-{CURRENT_ACCENT}.svg").as_posix()
    c = COLORS
    radius_control = _RADIUS["radius-1"]
    radius_panel = _RADIUS["radius-0"]
    compact_height = int(_SIZES["control-h-s"].removesuffix("px"))
    space_1 = _SPACING["space-1"]
    return f"""
    * {{
        font-family: {FONT_FAMILY_QSS};
        font-size: {css_point_size("body")};
        color: {c['text']};
    }}
    QMainWindow, QWidget#root {{ background: {c['background']}; }}
    QWidget#transferResultsStage {{ background: {c['background']}; }}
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
    QLabel#pill, QLabel#pillAccent, QLabel#pillWarning, QLabel#pillInfo {{
        background: {c['raised']};
        border: 1px solid {c['border']};
        border-radius: {radius_panel};
        padding: 3px 8px;
        font-size: {css_point_size("caption")};
        font-weight: 650;
    }}
    QLabel#pill {{ color: {c['muted']}; }}
    QFrame#statusPlate {{ background: {c['raised']}; border: 1px solid {c['border']}; }}
    QLabel#statusPlateCode, QLabel#statusPlateValue {{ padding: 3px 6px; font-size: {css_point_size('micro')}; }}
    QLabel#statusPlateCode {{ color: {c['muted']}; }}
    QFrame#statusPlateSeparator {{ background: {c['border']}; border: 0; }}
    QLabel#statusPlateValue {{ color: {c['text']}; font-family: {FONT_FAMILY_MONO_QSS}; }}
    QLabel#pillAccent {{ color: {c['text']}; }}
    QLabel#pillInfo {{ color: {c['info']}; border: 1px solid {c['border']}; padding: 3px 7px 3px 18px; }}
    QLabel#pillWarning {{ color: {c['warning']}; }}
    QFrame#versusIdentity {{
        background: {c['raised']}; border: 1px solid {c['border']}; border-radius: 0;
    }}
    QFrame#versusIdentity[studied="true"] {{ border-color: {c['text']}; }}
    QFrame#versusLivery {{ background: {c['accent']}; border: 0; }}
    QFrame#versusSpacer {{ background: transparent; border: 0; }}
    QLabel#versusPortrait {{ background: {c['surface']}; border: 1px solid {c['line']}; }}
    QLabel#versusScore {{ color: {c['text']}; font-family: {FONT_FAMILY_MONO_QSS}; font-size: {css_point_size('brand')}; font-weight: 750; }}
    QLabel#versusWinner {{ color: {c['text']}; font-weight: 700; }}
    QFrame#versusRows {{ background: {c['raised']}; border: 1px solid {c['line']}; }}
    QFrame#versusCard, QFrame#versusCardLeaving {{ background: {c['raised']}; border: 1px solid {c['line']}; border-radius: 0; }}
    QFrame#versusCardLeaving {{ border-color: {c['border']}; }}
    QLabel#liveryTag {{ background: {c['accent']}; color: {c['on_accent']}; padding: 4px 8px; font-size: {css_point_size('caption')}; font-weight: 700; letter-spacing: 1px; }}
    QLabel#etiquette, QLabel#sparkTag {{ color: {c['muted']}; font-size: {css_point_size('micro')}; font-weight: 650; letter-spacing: 0.06em; }}
    QWidget#sparkNameBox {{ background: transparent; }}
    QFrame#versusSegmented {{ background: {c['surface']}; border: 1px solid {c['line']}; border-radius: 0; }}
    QPushButton#versusSegmentedOption {{ background: transparent; color: {c['muted']}; border: 0; border-radius: 0; padding: 4px 7px; }}
    QPushButton#versusSegmentedOption:checked {{ background: {c['text']}; color: {c['surface']}; font-weight: 700; }}
    QPushButton#versusSegmentedOption:hover:!checked {{ background: {c['surface_hover']}; color: {c['text']}; }}
    QLabel#lineageTitle {{ font-size: {css_point_size('heading')}; font-weight: 700; }}
    QFrame#lineageRoleBar {{ background: {c['surface']}; border: 1px solid {c['line']}; border-left: 3px solid {c['blue']}; }}
    QLabel#lineageRoleBadge {{ color: {c['blue']}; background: {c['surface_alt']}; border: 1px solid {c['blue']}; border-radius: 3px; padding: 4px 8px; font-weight: 750; }}
    QLabel#lineageRoleAxes {{ color: {c['text']}; font-size: {css_point_size('body')}; font-weight: 650; padding: 2px 4px; }}
    QLabel#lineageContext {{ background: {c['surface_hover']}; padding: 6px 10px; }}
    QLabel#lineageContextChip {{ color: {c['muted']}; background: {c['surface']}; border: 1px solid {c['line']}; border-radius: 9px; padding: 3px 8px; }}
    QPushButton#resultFilterToggle {{ padding: 4px 10px; }}
    QPushButton#resultFilterToggle[active="true"] {{ background: {c['selection']}; border-color: {c['accent']}; font-weight: 700; }}
    QFrame#resultFilterChip {{ background: {c['surface_alt']}; border: 1px solid {c['border']}; border-radius: 10px; }}
    QFrame#resultFilterChip[sparkType="blue_stat"] {{ border-color: {c['blue']}; }}
    QFrame#resultFilterChip[sparkType="red_aptitude"] {{ border-color: {c['pink']}; }}
    QFrame#resultFilterChip[sparkType="unique"] {{ border-color: {c['green']}; }}
    QFrame#resultFilterChip[sparkType="white_skill"], QFrame#resultFilterChip[sparkType="white_race"] {{ border-color: {c['border']}; }}
    QFrame#resultFilterChip[sparkType="costume"] {{ border-color: {c['accent']}; }}
    QFrame#resultFilterChip[exclude="true"] {{ border: 1px dashed {c['danger']}; }}
    QToolButton#resultFilterChipMain {{ color: {c['text']}; background: transparent; border: 0; padding: 2px 4px 2px 8px; font-weight: 650; }}
    QToolButton#resultFilterChipMain:hover {{ color: {c['text']}; background: {c['surface_hover']}; }}
    QToolButton#resultFilterChipClose {{ color: {c['muted']}; background: transparent; border: 0; padding: 2px 7px 2px 3px; font-weight: 700; }}
    QToolButton#resultFilterChipClose:hover {{ color: {c['text']}; background: {c['surface_hover']}; }}
    QFrame#resultFilterPanel {{ background: {c['raised']}; border: 1px solid {c['border']}; border-radius: {radius_panel}; }}
    QFrame#resultFilterSection {{ background: {c['surface']}; border: 1px solid {c['line']}; border-left: 3px solid {c['border']}; border-radius: {radius_panel}; }}
    QFrame#resultFilterSection[sparkType="blue_stat"] {{ border-left-color: {c['blue']}; }}
    QFrame#resultFilterSection[sparkType="red_aptitude"] {{ border-left-color: {c['pink']}; }}
    QFrame#resultFilterSection[sparkType="white_skill"] {{ border-left-color: {c['text']}; }}
    QFrame#resultFilterSection[sparkType="costume"] {{ border-left-color: {c['accent']}; }}
    QLabel#resultFilterSectionTitle {{ font-size: {css_point_size('micro')}; font-weight: 750; letter-spacing: 0.04em; color: {c['text']}; }}
    QLabel#resultFilterSectionTitle[sparkType="blue_stat"] {{ color: {c['blue']}; }}
    QLabel#resultFilterSectionTitle[sparkType="red_aptitude"] {{ color: {c['pink']}; }}
    QToolButton#filterSparkPill {{ color: {c['text']}; background: {c['raised']}; border: 1px solid {c['border']}; border-radius: {radius_control}; padding: 3px 9px; font-weight: 600; }}
    QToolButton#filterSparkPill:hover:!disabled {{ background: {c['surface_hover']}; border-color: {c['text']}; }}
    QToolButton#filterSparkPill[sparkType="blue_stat"]:checked {{ background: {_mix(c['blue'], c['raised'], 0.22)}; border: 2px solid {c['blue']}; font-weight: 700; }}
    QToolButton#filterSparkPill[sparkType="red_aptitude"]:checked {{ background: {_mix(c['pink'], c['raised'], 0.22)}; border: 2px solid {c['pink']}; font-weight: 700; }}
    QToolButton#filterSparkPill:disabled {{ color: {c['subtle']}; background: {c['surface']}; border-color: {c['line']}; }}
    QFrame#resultFilterActiveRow {{ background: {c['raised']}; border: 1px solid {c['line']}; border-radius: {radius_control}; }}
    QFrame#resultFilterActiveRow[sparkType="blue_stat"] {{ border-left: 3px solid {c['blue']}; }}
    QFrame#resultFilterActiveRow[sparkType="red_aptitude"] {{ border-left: 3px solid {c['pink']}; }}
    QFrame#resultFilterActiveRow[sparkType="unique"] {{ border-left: 3px solid {c['green']}; }}
    QFrame#resultFilterActiveRow[sparkType="costume"] {{ border-left: 3px solid {c['accent']}; }}
    QFrame#resultFilterActiveRow[sparkType="costume"][exclude="true"] {{ border-left: 3px solid {c['danger']}; }}
    QLabel#filterRowName {{ color: {c['text']}; font-weight: 650; }}
    QLabel#filterTypeBadge {{ font-size: {css_point_size('micro')}; font-weight: 700; padding: 1px 6px; border: 1px solid {c['border']}; border-radius: {radius_control}; background: {c['surface']}; color: {c['text']}; }}
    QLabel#filterTypeBadge[sparkType="unique"] {{ border-color: {c['green']}; color: {c['green']}; }}
    QToolButton#filterStarPreset {{ color: {c['muted']}; background: {c['surface']}; border: 1px solid {c['line']}; border-radius: {radius_control}; padding: 2px 6px; font-weight: 650; }}
    QToolButton#filterStarPreset:hover:!disabled {{ color: {c['text']}; border-color: {c['border']}; }}
    QToolButton#filterStarPreset:checked {{ color: {c['on_accent']}; background: {c['accent']}; border-color: {c['accent']}; }}
    QToolButton#filterStarPreset:disabled {{ color: {c['subtle']}; border-color: {c['line']}; }}
    QToolButton#filterCostumeMode {{ color: {c['on_accent']}; background: {c['accent']}; border: 1px solid {c['accent']}; border-radius: {radius_control}; padding: 2px 8px; font-weight: 700; }}
    QToolButton#filterCostumeMode[exclude="true"] {{ color: {c['on_danger']}; background: {c['danger']}; border-color: {c['danger']}; }}
    QToolButton#resultFilterRowRemove {{ color: {c['muted']}; background: transparent; border: 0; padding: 2px 6px; font-weight: 700; }}
    QToolButton#resultFilterRowRemove:hover {{ color: {c['text']}; background: {c['surface_hover']}; }}
    QFrame#searchSkillChip {{ background: {c['surface_alt']}; border: 1px solid {c['border']}; border-radius: 10px; }}
    QFrame#searchSkillChip[mode="build_defining"] {{ background: {c['selection']}; border: 1px solid {c['accent']}; }}
    QFrame#searchSkillChip[mode="priority"] {{ border: 2px solid {c['success']}; }}
    QFrame#searchSkillChip[mode="boost"] {{ border: 1px solid {c['success']}; }}
    QFrame#searchSkillChip[mode="reduce"] {{ border: 1px dashed {c['warning']}; }}
    QFrame#searchSkillChip[mode="ignore"] {{ border: 1px dashed {c['danger']}; }}
    QToolButton#searchSkillChipMain {{ color: {c['text']}; background: transparent; border: 0; padding: 2px 4px 2px 8px; font-weight: 650; }}
    QToolButton#searchSkillChipMain:hover {{ color: {c['text']}; background: {c['surface_hover']}; }}
    QToolButton#searchSkillChipClose {{ color: {c['muted']}; background: transparent; border: 0; padding: 2px 7px 2px 3px; font-weight: 700; }}
    QToolButton#searchSkillChipClose:hover {{ color: {c['text']}; background: {c['surface_hover']}; }}
    QLabel#resultFilterCount {{ color: {c['muted']}; font-weight: 650; padding: 0 4px; }}
    QLabel#resultFilterCount[narrowed="true"] {{ color: {c['blue']}; }}
    QLabel#resultFilterCount[empty="true"] {{ color: {c['danger']}; }}
    QCheckBox#lineageDetailsToggle {{ color: {c['muted']}; spacing: 6px; padding: 2px 4px; }}
    QCheckBox#lineageDetailsToggle::indicator {{ width: 14px; height: 14px; border: 1px solid {c['border']}; background: {c['surface']}; }}
    QCheckBox#lineageDetailsToggle::indicator:checked {{ background: {c['blue']}; border-color: {c['blue']}; }}
    QLabel#lineageKeptReason {{ font-size: {css_point_size('micro')}; padding: 2px 4px; }}
    QWidget#versusStudied {{ border-bottom: 2px solid {c['accent']}; }}
    QWidget#versusKept {{ border-bottom: 2px solid {c['blue']}; }}
    QWidget#mutedPanel {{ border-bottom: 1px solid {c['line']}; }}
    QLabel#lineageSideTitle {{ font-weight: 750; letter-spacing: 1px; }}
    QWidget#lineageMember {{ background: {c['surface']}; border: 1px solid {c['line']}; }}
    QWidget#lineageMemberCompact {{ background: transparent; border: 0; }}
    QFrame#lineageGrandparentGroup {{ background: {c['surface']}; border: 1px solid {c['line']}; }}
    QFrame#lineageGrandparentPips {{ background: {c['surface']}; border: 1px solid {c['line']}; }}
    QFrame#lineageSparkGroup {{ background: {c['surface']}; border: 1px solid {c['line']}; }}
    QWidget#lineageMember[inactive="true"] {{ background: {c['background']}; }}
    QLabel#lineagePosition {{ color: {c['muted']}; font-size: {css_point_size('micro')}; }}
    QLabel#lineageName {{ font-size: {css_point_size('micro')}; font-weight: 600; }}
    QLabel#lineageSpark {{ background: {c['surface']}; border: 1px solid {c['line']}; padding: 3px; }}
    QLabel#lineageInactive {{ color: {c['subtle']}; background: {c['background']}; border: 1px solid {c['line']}; padding: 3px; }}
    QLabel#lineageCategory {{ color: {c['muted']}; font-size: {css_point_size('micro')}; font-weight: 700; letter-spacing: 1px; }}
    QLabel#lineageSourceTag {{ color: {c['muted']}; min-width: 32px; font-size: {css_point_size('micro')}; font-weight: 650; }}
    QLabel#lineageSourceTag[lineageParent="true"] {{ color: {c['text']}; font-weight: 750; }}
    QLabel#lineageSection {{ color: {c['text']}; font-size: {css_point_size('micro')}; font-weight: 750; letter-spacing: 1px; padding-top: 8px; }}
    QWidget#lineageWhiteRow {{ background: {c['surface']}; border-bottom: 1px solid {c['line']}; }}
    QLabel#lineageSparkTotal {{ color: {c['text']}; min-width: 28px; }}
    QLabel#lineageSparkName, QLabel#lineageSparkNameMedium, QLabel#lineageSparkNameHigh {{
        background: transparent; border: 0; padding: 3px 6px; font-size: {css_point_size('body')};
    }}
    QLabel#lineageSparkNameMedium {{ color: {c['text']}; background: {c['surface_hover']}; border-left: 2px solid {c['blue']}; font-weight: 700; }}
    QLabel#lineageSparkNameHigh {{ color: {c['text']}; background: {c['surface_hover']}; border: 1px solid {c['blue']}; border-left: 4px solid {c['blue']}; font-weight: 800; padding-left: 8px; }}
    QFrame#versusAggregate {{ border: 0; border-top: 1px solid {c['line']}; }}
    QLabel#pillWarning[squareBadge="true"] {{ padding-left: 18px; }}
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
    QPushButton::menu-indicator {{
        image: url("{down_arrow}"); width: 12px; height: 12px;
        subcontrol-origin: padding; subcontrol-position: center right; right: 2px;
    }}
    QPushButton[menuButton="true"] {{ padding-right: 26px; }}
    QPushButton#primary {{
        color: {c['on_accent']};
        background: {c['accent']};
        border: 1px solid {c['text']};
        min-height: {compact_height}px;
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
    QPushButton#nav[filtertype="all"]:checked {{
        color: {c['text']}; background: {c['surface_alt']};
        border-color: {c['border']}; font-weight: 700;
    }}
    QPushButton#nav[filtertype="transfer"]:checked {{
        color: {c['on_accent']}; background: {c['accent']};
        border-color: {c['text']}; font-weight: 700;
    }}
    QPushButton#nav[filtertype="keep"]:checked {{
        color: {c['text']}; background: {c['surface_alt']};
        border-color: {c['border']}; font-weight: 700;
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
    QSpinBox, QDoubleSpinBox {{
        padding: 5px 8px; min-height: {compact_height}px;
        font-family: {FONT_FAMILY_MONO_QSS}; font-size: {css_point_size("body")};
    }}
    QSpinBox QLineEdit, QDoubleSpinBox QLineEdit {{
        border: none; background: transparent; padding: 0; min-height: 0;
        font-family: {FONT_FAMILY_MONO_QSS};
    }}
    QSpinBox::up-button, QDoubleSpinBox::up-button {{
        subcontrol-origin: padding; subcontrol-position: top right; width: 24px;
        background: {c['surface']}; border: none; border-left: 1px solid {c['border']};
    }}
    QSpinBox::down-button, QDoubleSpinBox::down-button {{
        subcontrol-origin: padding; subcontrol-position: bottom right; width: 24px;
        background: {c['surface']}; border: none; border-left: 1px solid {c['border']};
    }}
    QSpinBox::up-button:hover, QSpinBox::down-button:hover,
    QDoubleSpinBox::up-button:hover, QDoubleSpinBox::down-button:hover {{ background: {c['raised']}; }}
    QSpinBox::up-button:pressed, QSpinBox::down-button:pressed,
    QDoubleSpinBox::up-button:pressed, QDoubleSpinBox::down-button:pressed {{ background: {c['surface_pressed']}; }}
    QSpinBox::up-arrow, QDoubleSpinBox::up-arrow {{ image: url("{step_up}"); width: 16px; height: 16px; }}
    QSpinBox::down-arrow, QDoubleSpinBox::down-arrow {{ image: url("{step_down}"); width: 16px; height: 16px; }}
    QSpinBox::up-arrow:hover, QDoubleSpinBox::up-arrow:hover {{ image: url("{step_up_hover}"); }}
    QSpinBox::down-arrow:hover, QDoubleSpinBox::down-arrow:hover {{ image: url("{step_down_hover}"); }}
    QSpinBox::up-arrow:disabled, QSpinBox::up-arrow:off,
    QDoubleSpinBox::up-arrow:disabled, QDoubleSpinBox::up-arrow:off {{ image: url("{up_disabled}"); }}
    QSpinBox::down-arrow:disabled, QSpinBox::down-arrow:off,
    QDoubleSpinBox::down-arrow:disabled, QDoubleSpinBox::down-arrow:off {{ image: url("{down_disabled}"); }}
    QHeaderView::up-arrow, QHeaderView::down-arrow {{
        subcontrol-origin: border; subcontrol-position: top center;
        width: 10px; height: 10px; top: 1px;
    }}
    QHeaderView::up-arrow {{ image: url("{up_arrow}"); }}
    QHeaderView::down-arrow {{ image: url("{down_arrow}"); }}
    QComboBox::down-arrow {{ image: url("{down_arrow}"); width: 16px; height: 16px; }}
    QComboBox {{ padding-right: 48px; }}
    QComboBox::drop-down {{
        subcontrol-origin: padding; subcontrol-position: center right; width: 42px;
        background: {c['surface']}; border: none; border-left: 1px solid {c['line']};
    }}
    QComboBox::drop-down:hover {{ background: {c['surface_hover']}; }}
    QComboBox::drop-down:disabled {{ background: transparent; }}
    QComboBox QAbstractItemView, QAbstractItemView#comboPopup {{
        background: {c['raised']}; color: {c['text']};
        border: 1px solid {c['border']}; selection-background-color: {c['selection']};
        selection-color: {c['text']}; outline: none;
    }}
    QComboBox QAbstractItemView::item, QAbstractItemView#comboPopup::item {{
        min-height: 25px; padding: 4px 7px; background: {c['raised']}; color: {c['text']};
    }}
    QComboBox QAbstractItemView::item:selected, QAbstractItemView#comboPopup::item:selected {{
        background: {c['selection']}; color: {c['text']};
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
    QListWidget::item:selected {{ background: {c['selection']}; color: {c['text']}; }}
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
        border-bottom: 3px solid {c['text']}; font-weight: 700;
    }}
    QTabBar#resultFamilyTabs::tab:selected:focus {{ border: 2px solid {c['focus']}; border-bottom: 3px solid {c['text']}; }}
    QTableView {{
        color: {c['text']}; background: {c['raised']}; alternate-background-color: {c['surface']};
        border: 1px solid {c['border']}; gridline-color: {c['line']};
        selection-background-color: {c['selection']}; selection-color: {c['text']}; outline: none;
    }}
    QTableView::item {{ padding: 5px 7px; border-bottom: 1px solid {c['line']}; }}
    QTableView:focus {{ border: 2px solid {c['focus']}; }}
    QTreeWidget#weightsTree {{
        color: {c['text']}; background: {c['raised']}; alternate-background-color: {c['surface']};
        border: 1px solid {c['border']}; border-radius: {radius_panel}; outline: none; padding: 3px;
    }}
    QTreeWidget#weightsTree::item {{ min-height: 25px; padding: 2px 5px; border-bottom: 1px solid {c['line']}; }}
    QTreeWidget#weightsTree::item:hover {{ background: {c['surface']}; }}
    QTreeWidget#weightsTree::item:selected {{ background: {c['selection']}; color: {c['text']}; }}
    QTreeWidget#weightsTree::branch {{ background: transparent; }}
    QTreeWidget#weightsTree:focus {{ border: 2px solid {c['focus']}; }}
    QFrame#weightsToolbar {{ background: {c['surface']}; border: 1px solid {c['line']}; border-radius: {radius_panel}; }}
    QFrame#weightsNavigationPanel, QFrame#weightsEditorPanel {{
        background: {c['surface']}; border: 1px solid {c['line']}; border-radius: {radius_panel};
    }}
    QHeaderView {{ background: {c["surface"]}; }}
    QHeaderView::section {{
        font-size: {css_point_size("micro")};
        background: {c['surface']}; color: {c['text']}; border: none;
        border-right: 1px solid {c['line']}; border-bottom: 2px solid {c['text']};
        padding: 10px 9px 7px 9px; font-weight: 600;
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
    QMenu::item:selected {{ background: {c['selection']}; color: {c['text']}; }}
    QProgressBar {{
        background: {c['raised']}; border: 1px solid {c['border']}; border-radius: {radius_panel};
        text-align: center; min-height: 8px; max-height: 8px;
    }}
    QProgressBar::chunk {{ background: {c['accent']}; }}
    QScrollBar:vertical {{ background: {c['surface']}; width: 12px; margin: 0; border: none; border-left: 1px solid {c['line']}; }}
    QScrollBar:horizontal {{ background: {c['surface']}; height: 12px; margin: 0; border: none; border-top: 1px solid {c['line']}; }}
    QScrollBar::handle {{ background: {c['border']}; border-radius: 0; margin: 2px; }}
    QScrollBar::handle:vertical {{ min-height: 32px; }}
    QScrollBar::handle:horizontal {{ min-width: 32px; }}
    QScrollBar::handle:hover {{ background: {c['muted']}; }}
    QScrollBar::handle:pressed {{ background: {c['text']}; }}
    QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; border: none; background: none; }}
    QScrollBar::add-page, QScrollBar::sub-page {{ background: none; }}
    QSplitter::handle {{ background: {c['line']}; width: 1px; height: 1px; }}
    QToolTip {{
        color: {c['text']}; background: {c['raised']}; border: 1px solid {c['border']}; padding: 5px;
    }}
    """
