from copy import deepcopy
from datetime import datetime, timezone

import pytest

from scripts.update_cm_calendar import update_calendar

NOW = datetime(2026, 11, 5, tzinfo=timezone.utc)


def fixture():
    presets = {"courses": {"cm23_test": {
        "category": "champions_meeting_upcoming", "sequence": 23,
        "event_window": {"start": "14 Mar 2023, 04:00", "end": "20 Mar 2023, 03:59"},
        "profile": {"surface": "turf", "distance": "medium"},
        "conditions": {"season": 1}, "skills": {"test": {"rules": []}},
    }}}
    timeline = {"version": 38, "events": [{
        "type": "champions_meeting", "id": "champions-meeting-22",
        "jp_release_date": "2023-03-14T03:00:00Z",
        "global_release_date": "2026-12-08T22:00:00Z",
        "estimated_end_date": "2026-12-18T22:00:00Z", "is_confirmed": False,
    }]}
    return presets, timeline


def test_update_preserves_race_data_and_records_estimate_provenance():
    presets, timeline = fixture()
    original = deepcopy(presets)
    result, count = update_calendar(presets, timeline, as_of=NOW)
    course = result["courses"]["cm23_test"]
    assert count == 1
    assert presets == original
    for key in ("profile", "conditions", "skills", "event_window"):
        assert course[key] == presets["courses"]["cm23_test"][key]
    assert course["global_event_window"]["status"] == "estimated"
    assert course["global_event_window"]["source_event_id"] == "champions-meeting-22"
    assert course["global_event_window"]["end"] == "2026-12-18T21:59:59+00:00"
    assert result["metadata"]["global_calendar"]["timeline_version"] == 38


def test_duplicate_or_missing_source_edition_is_rejected():
    presets, timeline = fixture()
    with pytest.raises(ValueError, match="found 0"):
        update_calendar(presets, {"events": []}, as_of=NOW)
    timeline["events"] *= 2
    with pytest.raises(ValueError, match="found 2"):
        update_calendar(presets, timeline, as_of=NOW)


def test_jp_date_prevents_confusing_repeated_cup_names():
    presets, timeline = fixture()
    other = dict(timeline["events"][0], id="champions-meeting-10",
                 jp_release_date="2022-03-22T03:00:00Z", title="Pisces Cup")
    timeline["events"].insert(0, other)
    result, _ = update_calendar(presets, timeline, as_of=NOW)
    assert result["courses"]["cm23_test"]["global_event_window"]["source_event_id"] == "champions-meeting-22"


def test_confirmed_past_edition_becomes_archive():
    presets, timeline = fixture()
    timeline["events"][0].update(global_release_date="2026-09-01T22:00:00Z",
        estimated_end_date="2026-09-10T22:00:00Z", is_confirmed=True)
    result, _ = update_calendar(presets, timeline, as_of=NOW)
    assert result["courses"]["cm23_test"]["category"] == "champions_meeting_archive"
    assert result["courses"]["cm23_test"]["global_event_window"]["status"] == "confirmed"


def test_loh_window_updates_by_stable_timeline_identity():
    presets, timeline = fixture()
    presets["courses"]["loh1_tokyo_2400_turf"] = {
        "category": "league_of_heroes_upcoming", "sequence": 1,
        "timeline_event_id": "news-event-league-of-heroes-2023-05-12",
        "conditions": {"rotation": 2, "season": 1},
    }
    timeline["events"].append(dict(timeline["events"][0], type="league_of_heroes",
        id="news-event-league-of-heroes-2023-05-12", jp_release_date="2023-05-12T03:00:00Z"))
    result, count = update_calendar(presets, timeline, as_of=NOW)
    assert count == 2
    assert result["metadata"]["global_calendar"]["updated_loh_count"] == 1
    assert result["courses"]["loh1_tokyo_2400_turf"]["global_event_window"]["status"] == "estimated"
    assert "weather" not in result["courses"]["loh1_tokyo_2400_turf"]["conditions"]
