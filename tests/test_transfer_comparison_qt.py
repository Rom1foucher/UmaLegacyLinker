from __future__ import annotations

import os
import json
from datetime import datetime, timedelta, timezone

import pytest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
pytest.importorskip('PySide6')
from PySide6.QtWidgets import QApplication

from ui_qt.context import AppContext
from ui_qt.pages_transfer import STATE_LOADED, STATE_STALE, TransferPage
from uma_legacy_linker.application import SettingsStore


@pytest.fixture
def app_context(tmp_path):
    application = QApplication.instance() or QApplication([])
    store = SettingsStore(tmp_path / 'config.json')
    store.update({'output_dir': str(tmp_path / 'output'), 'ui_language': 'fr', 'online_images_enabled': 0})
    return application, AppContext(store)


def test_protected_copies_stay_on_the_keep_side(app_context):
    _, context = app_context
    page = TransferPage(context)
    records = [
        {'trained_chara_id': 1, 'card_name': 'Copy', 'rank_score': 13000,
         'status': 'protected', 'manual_protection_reasons': ['locked_in_game'],
         'transfer_reason': {'code': 'protected', 'subject': 'locked_in_game', 'refs': []}},
        {'trained_chara_id': 2, 'card_name': 'Copy', 'rank_score': 12000,
         'status': 'recommended_transfer', 'transfer_reason': {'code': 'outclassed', 'refs': []}},
        {'trained_chara_id': 3, 'card_name': 'Copy', 'rank_score': 11000,
         'status': 'keep', 'transfer_reason': {'code': 'holds_role', 'subject': 'Parent Turf', 'refs': []}},
    ]
    page.set_records(records)
    page.filter_buttons['transfer'].click()
    assert [page.model.row(i)['trained_chara_id'] for i in range(page.model.rowCount())] == [2]
    page.filter_buttons['keep'].click()
    assert {page.model.row(i)['trained_chara_id'] for i in range(page.model.rowCount())} == {1, 3}
    assert page._reason_label(records[0]) == 'Verrouillée'
    page.close()
def test_transfer_filter_keeps_game_score_order(app_context):
    _, context = app_context
    page = TransferPage(context)
    records = [
        {'trained_chara_id': 1, 'rank_score': 24426, 'status': 'keep'},
        {'trained_chara_id': 2, 'rank_score': 24312, 'status': 'protected'},
        {'trained_chara_id': 3, 'rank_score': 23595, 'status': 'recommended_transfer'},
        {'trained_chara_id': 4, 'rank_score': '23801', 'status': 'safe_transfer'},
        {'trained_chara_id': 5, 'rank_score': 25000, 'status': 'review'},
        {'trained_chara_id': 6, 'rank_score': None, 'status': 'recommended_transfer'},
        {'trained_chara_id': 7, 'rank_score': 'unknown', 'status': 'recommended_transfer'},
        {'trained_chara_id': 8, 'rank_score': 26000, 'status': 'protected'},
        {'trained_chara_id': 9, 'rank_score': 27000, 'status': 'keep'},
    ]
    for record in records:
        record.update(card_name='Opera', uma_name='Opera', comparison_group='opera')
    page.set_records(records)
    page.search.setText('no match')
    page.filter_buttons['transfer'].click()
    assert page.search.text() == 'no match'
    page.search.clear()
    assert [page.model.row(i)['trained_chara_id'] for i in range(page.model.rowCount())] == [4, 3, 6, 7]
    assert page.model.columnCount() == 4
    assert not page.table.isSortingEnabled()
    assert page.filter_buttons['transfer'].isChecked()
    page.search.setText('23595')
    assert page.model.rowCount() == 1
    page.search.clear()
    page.retranslate()
    assert page.filter_buttons['transfer'].isChecked()
    page.close()

def test_clicking_a_cited_score_selects_the_retained_copy(app_context):
    application, context = app_context
    page = TransferPage(context)
    page.set_records([
        {'trained_chara_id': 1, 'card_name': 'Opera O', 'uma_name': 'Opera O',
         'rank_score': 9000, 'status': 'recommended_transfer',
         'transfer_reason': {'code': 'covered_by', 'refs': [
             {'trained_chara_id': 2, 'rank_score': 11240, 'uma_name': 'Opera O'}]}},
        {'trained_chara_id': 2, 'card_name': 'Opera O', 'uma_name': 'Opera O',
         'rank_score': 11240, 'status': 'keep',
         'transfer_reason': {'code': 'holds_role', 'subject': 'Turf Medium Late', 'refs': []}},
    ])
    page.filter_buttons['transfer'].click()
    assert page.model.rowCount() == 1
    page._reason_cell_clicked(page.model.index(0, 3))
    assert page.filter_buttons['all'].isChecked()
    assert page.selected_row()['trained_chara_id'] == 2
    page.close()


def test_calendar_expiry_marks_an_open_report_stale_on_the_same_day(app_context):
    _, context = app_context
    page = TransferPage(context)
    now = datetime.now(timezone.utc)
    page._result_origin_state = STATE_LOADED
    page._reason_schema_supported = True
    page._result_fingerprint = page._current_fingerprint()
    page._capture_report_context({'settings': {'cm_calendar': {
        'as_of_utc': now.isoformat(),
        'next_transition_utc': (now - timedelta(seconds=1)).isoformat(),
    }}})
    page._refresh_freshness()
    assert page._result_state == STATE_STALE
    page._capture_report_context({'settings': {'cm_calendar': {
        'as_of_utc': now.isoformat(),
        'next_transition_utc': (now + timedelta(hours=1)).isoformat(),
    }}})
    page._refresh_freshness()
    assert page._result_state == STATE_LOADED
    page.close()


def test_empty_search_can_be_cleared_without_losing_records(app_context):
    _, context = app_context
    page = TransferPage(context)
    page.set_records([{'trained_chara_id': 1, 'card_name': 'Opera O',
                       'uma_name': 'Opera O', 'rank_score': 12345,
                       'rank': 12, 'status': 'keep'}])
    assert '12 345' in page._columns()[0].getter(page._records[0])
    page.search.setText('no matching veteran')
    assert page.model.rowCount() == 0
    page.search.clear()
    assert page.model.rowCount() == 1
    page.close()


@pytest.mark.parametrize("changed", [None, "analysis_mode", "include_upcoming_cm_context",
    "upcoming_cm_limit", "include_team_trials", "include_generic_profiles",
    "loop_protection_skills", "loop_protection_projects"])
def test_loaded_report_keeps_its_saved_scope(app_context, changed):
    _, context = app_context
    page = TransferPage(context)
    scope = page._scope_values()
    saved = dict(scope)
    if changed == "analysis_mode":
        saved[changed] = "fast" if scope[changed] == "exhaustive" else "exhaustive"
    elif changed == "upcoming_cm_limit":
        saved[changed] = int(scope[changed]) + 1
    elif changed == "loop_protection_skills":
        saved[changed] = ["groundwork"]
    elif changed == "loop_protection_projects":
        saved[changed] = {"mine": {"needed": ["groundwork"], "nice": []}}
    elif changed:
        saved[changed] = not scope[changed]
    settings = {key: value for key, value in saved.items() if not key.startswith("loop_")}
    settings["competitive_calendar"] = {"scope_version": 1}
    settings["loop_protection"] = {
        "skills": saved["loop_protection_skills"],
        "projects": {
            key: {"label": key, "protect": True, **lists}
            for key, lists in saved["loop_protection_projects"].items()
        },
    }
    payload = {"metadata": {"format_version": 15}, "settings": settings, "records": [{
        "trained_chara_id": 1, "status": "keep",
        "transfer_reason": {"code": "last_copy", "roles": []},
    }]}
    path = page._report_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload), encoding="utf-8")
    page.load_latest(show_errors=False)
    assert page._result_state == (STATE_STALE if changed else STATE_LOADED)
    page.close()


def test_loaded_scope_with_duplicate_generic_profiles_requires_rerun(app_context):
    _, context = app_context
    page = TransferPage(context)
    scope = page._scope_values()
    settings = {key: value for key, value in scope.items() if not key.startswith("loop_")}
    settings["competitive_calendar"] = {"scope_version": 1}
    settings["loop_protection"] = {"skills": [], "projects": {}}
    profile = {"surface": "turf", "distance": "mile", "style": "front_runner"}
    assert page._loaded_scope_fingerprint({"settings": settings, "contexts": [
        {**profile, "scope": "permanent"}, {**profile, "scope": "generic"},
    ]}) == ""
    assert page._loaded_scope_fingerprint({"settings": settings, "contexts": [
        {**profile, "scope": "permanent"}, {**profile, "course_key": "cm_test"},
    ]}) == page._current_fingerprint()
    page.close()


@pytest.mark.parametrize("distance", ["medium", "long"])
def test_loaded_unconditional_dirt_event_distance_requires_rerun(app_context, distance):
    _, context = app_context
    page = TransferPage(context)
    scope = page._scope_values()
    settings = {key: value for key, value in scope.items() if not key.startswith("loop_")}
    settings["competitive_calendar"] = {"scope_version": 1}
    settings["loop_protection"] = {"skills": [], "projects": {}}
    profile = {"surface": "dirt", "distance": distance, "style": "front_runner"}
    assert page._loaded_scope_fingerprint({"settings": settings, "contexts": [profile]}) == ""
    assert page._loaded_scope_fingerprint({"settings": settings, "contexts": [
        {**profile, "course_key": "cm_event"},
    ]}) == page._current_fingerprint()
    page.close()


def test_cm_only_report_requires_rerun_when_competitive_events_are_enabled(app_context):
    _, context = app_context
    page = TransferPage(context)
    settings = dict(page._scope_values())
    settings["include_upcoming_cm_context"] = True
    settings["loop_protection"] = {"skills": [], "projects": {}}
    assert page._loaded_scope_fingerprint({"settings": settings}) == ""
    page.close()


def test_saved_team_trials_setting_is_ignored_in_transfer_scope(app_context):
    _, context = app_context
    context.store.update({"transfer_include_team_trials": 1})
    page = TransferPage(context)
    assert page._scope_values()["include_team_trials"] is False
    page.close()
