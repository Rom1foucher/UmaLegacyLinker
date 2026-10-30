from __future__ import annotations

from pathlib import Path


PROJECT_DIR = Path(__file__).resolve().parents[1]


def test_every_dense_numeric_table_enables_tabular_figures() -> None:
    expected_calls = {
        "ui_qt/pages_transfer.py": 1,
        "ui_qt/result_panes.py": 2,
        "ui_qt/curve_editor.py": 1,
    }
    for relative_path, expected_count in expected_calls.items():
        source = (PROJECT_DIR / relative_path).read_text(encoding="utf-8")
        assert source.count("enable_tabular_numbers(self.table)") == expected_count


def test_tabular_figures_use_the_charte_mono_typeface() -> None:
    source = (PROJECT_DIR / "ui_qt/table_typography.py").read_text(
        encoding="utf-8"
    )
    assert 'TABULAR_NUMBERS_FEATURE = QFont.Tag("tnum")' in source
    assert "font.setFamily(FONT_FAMILY_MONO)" in source
    assert "setVariableAxis(" not in source
    assert "setStretch(" not in source
    assert "apply_text_rendering(font)" in source
    assert "font.setFeature(TABULAR_NUMBERS_FEATURE, 1)" in source
    assert "widget.setFont(font)" in source
    assert "setFixedPitch(" not in source
