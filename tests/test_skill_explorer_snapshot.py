from datetime import datetime, timezone
import gzip
import json

import pytest

from scripts.snapshot_skill_explorer import (
    COMPACT_FIELDS, SnapshotFormatError, build_snapshot, course_path, decode_row,
    decode_scope, fetch_all, group_paths, load_payload, write_snapshot,
)

FETCHED = datetime(2026, 11, 27, 17, 50, tzinfo=timezone.utc)
SECTIONS = [0] * 16 + [43, 52, 45, 34, 23, 16, 14, 33]
# Rows copied from the 2d31174d59824aa1 all/all and turf/sprint/10101 files.
ROW_9 = [100011, 7.98, 0.001, 0.261, 0.806, 119, SECTIONS, 1.735, 0]
ROW_7 = [200014, 4.0, 1.5, 0.5, 0.42, 1, SECTIONS]
GATE = {"forced": [9.013, 4.227, 0.469, 0.324],
        "setup": {"feeders": [200382, 200771, 202391], "sp": 670, "at": 0.25},
        "points": [{"at": 0.25, "win": 1.8785, "rate": 0.438, "mean": 0.2933, "raced": True}]}


def course_file():
    return {"courses": 1,
            "styles": {"1": [ROW_9, [110011, 2.0, 1.0, 0.4, 0.3, 1, SECTIONS, 0.8, 1]],
                       "2": [ROW_7], "3": [], "4": []},
            "margins": {"1": 0.272, "2": 0.488, "3": 0.287, "4": 0.517},
            "builds": {"1": [100151, 200014], "2": [], "3": [], "4": []},
            "partners": {"1": {"100011": [[200014, 0.5]]}},
            "gated": {"1": {"110011": GATE}}}


def index_file():
    return {"buildSize": 20, "model": {"variant": "v5b-wide.v5", "checkpoint": "dcf6a5783e2e"},
            "skills": {"100011": ["acceleration", 100101], "200014": ["speed", 200011]},
            "courses": [{"course_id": 10101, "distance": 1200, "distance_type": 1,
                         "surface": 1, "track_id": 10001}]}


def test_row_with_expected_and_forced_columns():
    row = decode_row(ROW_9)
    assert row["skill_id"] == 100011 and row["win"] == 7.98 and row["win_alone"] == 0.001
    assert row["rate"] == 0.261 and row["mean"] == 0.806 and row["courses"] == 119
    assert row["expected"] == 1.735 and row["forced_courses"] == 0
    assert row["sections"][16] == pytest.approx(0.043) and len(row["sections"]) == 24


def test_short_row_derives_expected_from_rate():
    row = decode_row(ROW_7)
    assert row["expected"] == pytest.approx(2.0) and row["forced_courses"] == 0


@pytest.mark.parametrize("bad", [
    [1, 2, 3], [100011, "7.98", 0, 0, 0, 1, SECTIONS], [100011, 1, 0, 0, 0, 1, [0] * 23],
    [100011, True, 0, 0, 0, 1, SECTIONS],
])
def test_format_changes_fail_loudly(bad):
    with pytest.raises(SnapshotFormatError):
        decode_row(bad)


def test_scope_maps_style_codes_and_attaches_gated_values():
    scope = decode_scope(course_file())
    assert set(scope["styles"]) == {"front_runner", "pace_chaser", "late_surger", "end_closer"}
    gated = scope["styles"]["front_runner"]["110011"]["gated"]
    assert gated["forced"] == {"win": 9.013, "expected": 4.227, "rate": 0.469, "mean": 0.324}
    assert gated["setup"]["sp"] == 670
    assert scope["reference_builds"]["front_runner"] == [100151, 200014]
    assert scope["margins"]["end_closer"] == 0.517


def test_paths_follow_explorer_scheme():
    assert course_path(index_file()["courses"][0]) == "turf/sprint/10101.json.gz"
    assert course_path({"course_id": 10901, "surface": 2, "distance_type": 2}) == \
        "dirt/mile/10901.json.gz"
    assert "all/all.json.gz" in group_paths() and "dirt/long.json.gz" in group_paths()
    with pytest.raises(SnapshotFormatError):
        course_path({"course_id": 1, "surface": 3, "distance_type": 1})


def test_snapshot_is_compact_dated_and_reproducible(tmp_path):
    raw = {"index.json.gz": index_file(), "turf/sprint/10101.json.gz": course_file(),
           "all/all.json.gz": course_file(),
           "umas.json.gz": {"generated": "2026-10-27T01:40:57.185Z", "globalMaster": "1.35.2",
                            "cards": [{"card": 100101, "skills": [200014], "unique": 900011}]}}
    snapshot = build_snapshot(raw, fetched_at=FETCHED, version="2d31174d59824aa1")
    meta = snapshot["metadata"]
    assert meta["data_version"] == "2d31174d59824aa1" and meta["fetched_at_utc"].startswith("2026-11-27")
    assert meta["record_fields"] == COMPACT_FIELDS and meta["model"]["variant"] == "v5b-wide.v5"
    course = snapshot["courses"][0]
    assert (course["surface"], course["distance_category"], course["distance"]) == ("turf", "sprint", 1200)
    assert course["styles"]["front_runner"]["100011"] == [7.98, 0.001, 0.261, 0.806, 1.735, 119, 0]
    assert "110011" in course["gated"]["front_runner"]
    assert snapshot["groups"]["all/all"]["course_count"] == 1
    assert snapshot["skills"]["200014"] == {"category": "speed", "icon_id": 200011}
    assert snapshot["skill_sources"][0]["unique"] == 900011

    first, second = tmp_path / "a.json.gz", tmp_path / "b.json.gz"
    write_snapshot(snapshot, first)
    write_snapshot(snapshot, second)
    assert first.read_bytes() == second.read_bytes()
    assert json.loads(gzip.decompress(first.read_bytes())) == snapshot


def test_missing_course_file_is_an_error():
    with pytest.raises(SnapshotFormatError, match="missing course file"):
        build_snapshot({"index.json.gz": index_file()}, fetched_at=FETCHED, version="v")


def test_fetch_uses_etag_version_and_requests_every_file(monkeypatch):
    monkeypatch.setattr("scripts.snapshot_skill_explorer.time.sleep", lambda _s: None)
    requested = []
    index = gzip.compress(json.dumps(index_file()).encode())

    def read(url):
        requested.append(url)
        if url.endswith("/index.json.gz"):
            return index, {"etag": 'W/"abc123"'}
        return b"{}", {}

    files, version = fetch_all(read, log=lambda _m: None)
    assert version == "abc123"
    assert any(url.endswith("/turf/sprint/10101.json.gz?v=abc123") for url in requested)
    assert requested[-1] == "https://uma.moe/skill-explorer/umas.json.gz"
    assert set(files) == {"index.json.gz", "statlines.json.gz", "umas.json.gz",
                          "turf/sprint/10101.json.gz", *group_paths()}
    assert load_payload(files["index.json.gz"])["buildSize"] == 20
