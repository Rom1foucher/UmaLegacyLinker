from __future__ import annotations

import unittest

from ui_qt.presentation import PANEL, _spark_card
from ui_qt.theme import (
    COLORS,
    SPARK_COLORS,
    SPARK_SEMANTIC_LABELS,
    application_stylesheet,
    configure_theme,
)
from ui_qt.presentation import refresh_theme_palette


def _channel(value: int) -> float:
    normalized = value / 255.0
    if normalized <= 0.04045:
        return normalized / 12.92
    return ((normalized + 0.055) / 1.055) ** 2.4


def _luminance(colour: str) -> float:
    red, green, blue = (
        int(colour[index:index + 2], 16)
        for index in (1, 3, 5)
    )
    return (
        0.2126 * _channel(red)
        + 0.7152 * _channel(green)
        + 0.0722 * _channel(blue)
    )


def _contrast(first: str, second: str) -> float:
    high, low = sorted((_luminance(first), _luminance(second)), reverse=True)
    return (high + 0.05) / (low + 0.05)


class ThemeAccessibilityTests(unittest.TestCase):
    def test_light_and_dark_palettes_use_v05_tokens_without_effects(self) -> None:
        try:
            light = application_stylesheet("light", "olive")
            self.assertEqual(COLORS["background"], "#dcdfdf")
            self.assertEqual(COLORS["accent"], "#b8bd3f")
            self.assertIn("#eef0ef", light)
            dark = application_stylesheet("dark", "olive")
            self.assertEqual(COLORS["background"], "#0e1012")
            self.assertEqual(COLORS["surface"], "#171a1d")
            self.assertIn("#1f2327", dark)
            for stylesheet in (light, dark):
                self.assertNotIn("box-shadow", stylesheet)
                self.assertNotIn("gradient", stylesheet)
                self.assertIn("border-radius: 0px", stylesheet)
        finally:
            configure_theme("light", "olive")
            refresh_theme_palette()

    def test_accent_presets_keep_readable_foregrounds_in_both_themes(self) -> None:
        try:
            for scheme in ("light", "dark"):
                for accent in ("olive", "violet", "cyan", "pink", "red", "blue"):
                    with self.subTest(scheme=scheme, accent=accent):
                        configure_theme(scheme, accent)
                        self.assertGreaterEqual(
                            _contrast(COLORS["on_accent"], COLORS["accent"]),
                            4.5,
                        )
                        self.assertEqual(
                            COLORS["accent"],
                            {
                                "olive": "#b8bd3f",
                                "violet": "#c88ef1",
                                "cyan": "#3ebfc6",
                                "blue": "#5b93ee",
                                "pink": "#ff2e93",
                                "red": "#c43d30",
                            }[accent],
                        )
                        self.assertGreaterEqual(
                            _contrast(COLORS["text"], COLORS["selection"]), 4.5
                        )
        finally:
            configure_theme("light", "olive")
            refresh_theme_palette()

    def test_accent_is_fixed_while_only_the_selection_changes_with_theme(self) -> None:
        from ui_qt.theme import ACCENT_PRESETS, accent_color_for, accent_tokens

        for name, value in ACCENT_PRESETS.items():
            with self.subTest(accent=name):
                light = accent_tokens(value, "light")
                dark = accent_tokens(value, "dark")
                self.assertEqual(light["accent"], dark["accent"])
                self.assertEqual(light["on_accent"], dark["on_accent"])
                self.assertNotEqual(light["selection"], dark["selection"])
                self.assertEqual(accent_color_for(name, "light"), value)
                self.assertEqual(accent_color_for(name, "dark"), value)
        self.assertEqual(accent_tokens("#c88ef1", "light")["selection"], "#f1e7f8")
        self.assertEqual(accent_tokens("#c88ef1", "dark")["selection"], "#3d364b")

    def test_inaccessible_accent_is_rejected(self) -> None:
        from ui_qt.theme import accent_tokens

        with self.assertRaisesRegex(ValueError, "4.5:1"):
            accent_tokens("#777777", "light")

    def test_status_and_factor_colours_are_independent_of_user_accent(self) -> None:
        from ui_qt.theme import ACCENT_PRESETS

        try:
            for scheme in ("light", "dark"):
                configure_theme(scheme, "olive")
                expected = {key: COLORS[key] for key in ("danger", "info", "blue", "pink", "green")}
                for accent in ACCENT_PRESETS:
                    configure_theme(scheme, accent)
                    self.assertEqual({key: COLORS[key] for key in expected}, expected)
                for accent in ("red", "blue"):
                    configure_theme(scheme, accent)
                    self.assertNotIn(COLORS["accent"], expected.values())
        finally:
            configure_theme("light", "olive")
            refresh_theme_palette()

    def test_system_theme_resolution_handles_qt_color_scheme(self) -> None:
        from PySide6.QtCore import Qt

        from ui_qt.theme import resolve_theme_scheme

        self.assertEqual(resolve_theme_scheme("system", Qt.ColorScheme.Dark), "dark")
        self.assertEqual(resolve_theme_scheme("system", Qt.ColorScheme.Light), "light")
        self.assertEqual(resolve_theme_scheme("dark", Qt.ColorScheme.Light), "dark")

    def test_structural_boundaries_meet_non_text_contrast(self) -> None:
        for surface in ("background", "sidebar", "surface", "surface_alt"):
            with self.subTest(surface=surface):
                self.assertGreaterEqual(
                    _contrast(COLORS["border"], COLORS[surface]),
                    3.0,
                )
        self.assertGreaterEqual(_contrast(COLORS["focus"], COLORS["border"]), 3.0)
        for surface in ("background", "sidebar", "surface", "surface_alt"):
            with self.subTest(focus_surface=surface):
                self.assertGreaterEqual(
                    _contrast(COLORS["focus"], COLORS[surface]),
                    3.0,
                )
        for surface in ("surface", "surface_alt"):
            self.assertGreaterEqual(
                _contrast(PANEL["border"], PANEL[surface]),
                3.0,
            )

    def test_every_spark_boundary_meets_non_text_contrast(self) -> None:
        for kind, (background, border, _foreground) in SPARK_COLORS.items():
            with self.subTest(kind=kind, adjacent="chip"):
                self.assertGreaterEqual(_contrast(border, background), 3.0)
            for surface in ("surface", "surface_alt"):
                with self.subTest(kind=kind, adjacent=surface):
                    self.assertGreaterEqual(
                        _contrast(border, COLORS[surface]),
                        3.0,
                    )
            for surface in (PANEL["surface"], PANEL["surface_alt"]):
                with self.subTest(kind=kind, adjacent=surface):
                    self.assertGreaterEqual(_contrast(border, surface), 3.0)

    def test_spark_meaning_is_exposed_as_text_not_only_colour(self) -> None:
        self.assertEqual(set(SPARK_SEMANTIC_LABELS), set(SPARK_COLORS))
        self.assertEqual(
            len(set(SPARK_SEMANTIC_LABELS.values())),
            len(SPARK_SEMANTIC_LABELS),
        )
        fixtures = {
            "[Stat]": {
                "type": "blue_stat",
                "name": "Speed",
                "stars": 3,
            },
            "[Priority]": {
                "type": "white_skill",
                "name": "Corner Adept",
                "stars": 2,
                "is_score_priority": True,
            },
            "[Useful]": {
                "type": "white_skill",
                "name": "Slipstream",
                "stars": 2,
                "is_score_useful": True,
            },
        }
        for expected, factor in fixtures.items():
            with self.subTest(expected=expected):
                rendered = _spark_card(factor, "en")
                self.assertIn("class='spark-kind'", rendered)
                self.assertIn(expected, rendered)

    def test_result_family_tabs_have_dedicated_tab_affordance(self) -> None:
        stylesheet = application_stylesheet()
        self.assertIn("QTabBar#resultFamilyTabs::tab {", stylesheet)
        self.assertIn("QTabBar#resultFamilyTabs::tab:hover", stylesheet)
        self.assertIn("QTabBar#resultFamilyTabs::tab:selected", stylesheet)

    def test_focus_is_explicit_on_every_audited_widget_family(self) -> None:
        stylesheet = application_stylesheet()
        for selector in (
            "QCheckBox:focus",
            "QTabBar::tab:selected:focus",
            "QTableView:focus",
            "QTextBrowser:focus",
            "QSlider:focus",
        ):
            with self.subTest(selector=selector):
                self.assertIn(selector, stylesheet)


if __name__ == "__main__":
    unittest.main()
