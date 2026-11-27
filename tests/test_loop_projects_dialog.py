from __future__ import annotations

import json
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

from uma_legacy_linker.application import default_scoring_path
from ui_qt.loop_projects_dialog import (
    LoopProjectsEditor,
    effective_projects,
    load_overrides,
    new_project_key,
    overrides_from,
    protected_signature,
    protected_summary,
)

BASE = json.loads(default_scoring_path().read_text(encoding="utf-8"))[
    "transfer_helper"]["loop_protection"]["projects"]


def test_default_projects_are_the_four_unprotected_umaladder_presets():
    assert sorted(BASE) == ["umaladder_end", "umaladder_front", "umaladder_late", "umaladder_pace"]
    assert all(project["builtin"] and not project["protect"] for project in BASE.values())
    assert protected_signature(BASE) == {}


def test_legacy_checkboxes_migrate_to_protect_flags():
    overrides = load_overrides({"transfer_loop_protection_presets": '["late", "end"]'})
    assert overrides == {
        "umaladder_front": {"protect": False}, "umaladder_pace": {"protect": False},
        "umaladder_late": {"protect": True}, "umaladder_end": {"protect": True},
    }
    assert sorted(protected_signature(effective_projects(BASE, overrides))) == [
        "umaladder_end", "umaladder_late"]


def test_stored_overrides_win_over_the_legacy_key():
    store = {
        "transfer_loop_projects": json.dumps({"umaladder_pace": {"protect": True}}),
        "transfer_loop_protection_presets": '["late"]',
    }
    assert load_overrides(store) == {"umaladder_pace": {"protect": True}}
    assert load_overrides({}) == {}


def test_overrides_keep_only_differences_for_presets_and_whole_user_projects():
    projects = effective_projects(BASE, {})
    projects["umaladder_late"]["protect"] = True
    projects["umaladder_late"]["nice"] = ["slipstream"]
    projects["user_mine"] = {"label": "Mine", "protect": True, "needed": ["outer_swell"]}
    overrides = overrides_from(BASE, projects)
    assert overrides == {
        "umaladder_late": {"protect": True, "nice": ["slipstream"]},
        "user_mine": {"label": "Mine", "protect": True, "needed": ["outer_swell"],
                      "nice": [], "builtin": False},
    }
    assert effective_projects(BASE, overrides) == {
        **projects, "user_mine": overrides["user_mine"],
    }


def test_new_project_keys_are_unique_slugs():
    existing = {"user_late_slop": {}}
    assert new_project_key("Late slop", existing) == "user_late_slop_2"
    assert new_project_key("  !!  ", {}) == "user_project"


def test_summary_lists_protected_project_short_names():
    projects = effective_projects(BASE, {"umaladder_late": {"protect": True}})
    assert protected_summary(projects, lambda text: text) == "Loop protégés : Late"


@pytest.fixture
def qapp():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def test_editor_toggles_protection_and_refuses_to_delete_presets(qapp):
    from PySide6.QtCore import Qt

    editor = LoopProjectsEditor(BASE, {}, [], lambda text: text)
    assert editor.list.count() == 4
    item = editor.list.item(0)
    item.setCheckState(Qt.CheckState.Checked)
    key = item.data(Qt.ItemDataRole.UserRole)
    assert editor.overrides() == {key: {"protect": True}}
    editor.list.setCurrentRow(0)
    assert not editor.delete_button.isEnabled()
    editor._delete()
    assert editor.list.count() == 4
    editor.deleteLater()


def test_defaults_strict_racing_floor_and_per_character_carriers():
    from ui_qt.pages_transfer import (
        DEFAULT_SKILL_SCOPE, DEFAULT_UTILITY_FLOOR, SKILL_SCOPE_CHOICES, UTILITY_FLOOR_CHOICES,
    )

    helper = json.loads(default_scoring_path().read_text(encoding="utf-8"))["transfer_helper"]
    # Strict racing floor (Romain's review of the 12 freed copies, 2026-11-27).
    assert helper["competitive_utility_floor"] == DEFAULT_UTILITY_FLOOR == max(UTILITY_FLOOR_CHOICES)
    assert helper["loop_protection"]["skill_carrier_scope"] == DEFAULT_SKILL_SCOPE == "character"
    assert set(SKILL_SCOPE_CHOICES) == {"box", "character"}


@pytest.mark.parametrize("language", ["fr", "en"])
def test_event_contexts_name_the_race_first_in_english_game_terms(language):
    from uma_legacy_linker.i18n import context_display_label

    event = {"profile": "CM24 — Aries Cup — Kyoto Turf 3200 m · late_surger", "course_key": "cm24_kyoto_3200_turf",
             "surface": "turf", "distance": "long", "style": "late_surger"}
    assert context_display_label(event, language) == "Turf · Long · Late Surger · CM24 Aries Cup (Kyoto Turf 3200 m)"
    loh = {"profile": "LoH1 — Tokyo Turf 2400 m · late_surger", "course_key": "loh1",
           "surface": "turf", "distance": "medium", "style": "late_surger"}
    assert context_display_label(loh, language) == "Turf · Medium · Late Surger · LoH1 (Tokyo Turf 2400 m)"
    permanent = {"surface": "dirt", "distance": "mile", "style": "pace_chaser", "course_key": None}
    assert context_display_label(permanent, language).startswith("Dirt · Mile · Pace Chaser · ")
