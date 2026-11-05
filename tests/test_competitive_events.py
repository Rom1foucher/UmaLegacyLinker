from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3

import pytest

from uma_legacy_linker.competitive_events import upcoming_competitive_presets
from uma_legacy_linker.transfer_helper import _build_profile_contexts

NOW = datetime(2026, 11, 5, tzinfo=timezone.utc)
ROOT = Path(__file__).resolve().parents[1]


def event(kind, sequence, start, end, *, distance="medium", surface="turf"):
    return {"category": kind + "_upcoming", "sequence": sequence,
        "label": f"{kind} {sequence}", "profile": {"surface": surface, "distance": distance},
        "global_event_window": {"start": start, "end": end,
            "status": "estimated", "source": "https://uma.moe/timeline"},
        "conditions": {"rotation": 2, "season": 1}}


def mixed():
    return {"courses": {
        "cm23_tokyo_2400_turf": event("champions_meeting", 23,
            "2027-01-01T22:00:00Z", "2027-01-07T21:59:59Z"),
        "loh1_tokyo_2400_turf": event("league_of_heroes", 1,
            "2027-01-22T22:00:00Z", "2027-01-28T21:59:59Z"),
        "cm24_tokyo_2400_turf": event("champions_meeting", 24,
            "2027-02-01T22:00:00Z", "2027-02-07T21:59:59Z"),
    }}


def test_limit_is_shared_and_applied_after_chronological_merge():
    selected, audit = upcoming_competitive_presets(mixed(), as_of=NOW, limit=2)
    assert [key for key, _ in selected] == ["cm23_tokyo_2400_turf", "loh1_tokyo_2400_turf"]
    assert [item["kind"] for item in audit["selected"]] == ["cm", "loh"]
    assert audit["estimated_date_count"] == 2
    assert audit["unknown_date_count"] == 0
    assert audit["next_transition_utc"] == "2027-01-01T22:00:00+00:00"
    assert upcoming_competitive_presets(mixed(), as_of=NOW, limit=0)[0] == []


def test_same_race_profile_keeps_separate_cm_and_loh_contexts():
    contexts = _build_profile_contexts(mixed(), analysis_mode="exhaustive",
        include_permanent_archetypes=False, include_upcoming_cm_context=True,
        upcoming_cm_limit=2, as_of=NOW)
    assert len(contexts) == len({context.key for context in contexts}) == 8
    assert sum(context.scope == "upcoming_loh" for context in contexts) == 4
    assert {context.style for context in contexts} == {
        "front_runner", "pace_chaser", "late_surger", "end_closer"}


def test_disabled_event_scope_keeps_only_permanent_baseline():
    contexts = _build_profile_contexts(mixed(), analysis_mode="exhaustive",
        include_upcoming_cm_context=False, as_of=NOW)
    assert len(contexts) == 24
    assert {context.scope for context in contexts} == {"permanent"}


def test_loh_global_mdb_dates_take_priority_and_expire(tmp_path):
    master = tmp_path / "master.mdb"
    with sqlite3.connect(master) as connection:
        connection.execute("CREATE TABLE heroes_data(heroes_id INTEGER, start_date INTEGER, end_date INTEGER)")
        connection.execute("INSERT INTO heroes_data VALUES(1,?,?)", (
            datetime(2026, 11, 1, tzinfo=timezone.utc).timestamp(),
            datetime(2026, 11, 6, tzinfo=timezone.utc).timestamp()))
    selected, audit = upcoming_competitive_presets(mixed(), master, as_of=NOW, limit=1)
    assert selected[0][0] == "loh1_tokyo_2400_turf"
    assert selected[0][1]["calendar_status"] == "current"
    assert audit["selected"][0]["source"] == "master.heroes_data"
    assert audit["estimated_date_count"] == 0
    selected, _ = upcoming_competitive_presets(mixed(), master,
        as_of=datetime(2026, 11, 6, 0, 0, 1, tzinfo=timezone.utc), limit=1)
    assert selected[0][0] == "cm23_tokyo_2400_turf"


@pytest.mark.parametrize("with_table", [False, True])
def test_missing_or_empty_loh_tables_use_explicit_forecast(tmp_path, with_table):
    master = tmp_path / "master.mdb"
    with sqlite3.connect(master) as connection:
        if with_table:
            connection.execute("CREATE TABLE heroes_data(heroes_id INTEGER, start_date INTEGER, end_date INTEGER)")
    selected, _ = upcoming_competitive_presets(mixed(), master, as_of=NOW)
    loh = next(course for key, course in selected if key.startswith("loh"))
    assert loh["calendar_status"] == "estimated_scheduled"
    assert loh["calendar_source"] == "https://uma.moe/timeline"


def test_bundled_loh_conditions_are_variable_and_event_only():
    payload = json.loads((ROOT / "resources/default_course_overrides.json").read_text(encoding="utf-8"))
    lohs = {key: course for key, course in payload["courses"].items() if key.startswith("loh")}
    assert len(lohs) == 15
    for course in lohs.values():
        assert "weather" not in course["conditions"]
        assert "ground_condition" not in course["conditions"]
        assert course["race_format"] == {"stage": "main", "runner_count": 12, "npc_count": 6}
        assert course["global_event_window"]["status"] == "estimated"
    assert lohs["loh5_kawasaki_2100_dirt"]["profile"]["distance"] == "medium"
    selected, _ = upcoming_competitive_presets(payload, as_of=NOW, limit=5)
    assert [key for key, _ in selected] == ["cm21_chukyo_1200_turf", "cm22_tokyo_1600_dirt",
        "cm23_nakayama_2000_turf", "cm24_kyoto_3200_turf", "loh1_tokyo_2400_turf"]


def test_generated_course_weights_keep_loh_dates_and_variable_conditions(tmp_path):
    from uma_legacy_linker.manual_weights import generate_manual_skill_weights
    catalog = tmp_path / "skills.json"
    priorities = tmp_path / "priorities.json"
    catalog.write_text('{"skills": []}', encoding="utf-8")
    priorities.write_text('{"skills": {}, "default_weight": 0}', encoding="utf-8")
    result = generate_manual_skill_weights(catalog, priorities, tmp_path / "output",
        ROOT / "resources/default_course_overrides.json")
    generated = json.loads(result.course_weights_path.read_text(encoding="utf-8"))
    loh = generated["courses"]["loh1_tokyo_2400_turf"]
    assert loh["race_format"]["runner_count"] == 12
    contexts = _build_profile_contexts(generated, analysis_mode="exhaustive",
        include_upcoming_cm_context=True, upcoming_cm_limit=5, as_of=NOW)
    assert len(contexts) == 44
    loh_contexts = [context for context in contexts if context.scope == "upcoming_loh"]
    assert len(loh_contexts) == 4
    assert all("weather" not in context.course_conditions
               and "ground_condition" not in context.course_conditions for context in loh_contexts)
