from __future__ import annotations

from uma_legacy_linker.transfer_report_diff import diff_reports, format_diff


def _record(trained_id, status, *, required=(), reason=True):
    return {
        "trained_chara_id": trained_id,
        "display_name": f"Copy {trained_id}",
        "status": status,
        "reason_code": "strictly_dominated_same_card" if reason else None,
        "transfer_reason": {"code": "replaced_by"} if reason else None,
        "portfolio_required_for": [
            {"key": key, "kind": kind, "label": key} for key, kind in required
        ],
    }


def _report(records, *, veterans_sha="a", loop=None):
    return {
        "metadata": {
            "source_veterans": {"sha256": veterans_sha},
            "loop_protection": loop or {},
        },
        "records": records,
    }


def test_identical_reports_have_no_change():
    report = _report([_record(1, "keep", required=[("loop:late:1", "loop_preset")])])
    diff = diff_reports(report, report)
    assert diff["comparable_inputs"]
    assert diff["changes"] == []
    assert diff["violations"] == []


def test_lost_loop_requirement_is_listed_even_without_verdict_change():
    before = _report([_record(1, "keep", required=[("loop:late:1", "loop_preset"), ("id", "identity")])])
    after = _report([_record(1, "keep", required=[("id", "identity")])])
    [change] = diff_reports(before, after)["changes"]
    assert [item["key"] for item in change["lost_requirements"]] == ["loop:late:1"]
    assert change["gained_requirements"] == []


def test_protected_copy_becoming_transferable_is_a_violation():
    before = _report([_record(1, "protected")])
    after = _report([_record(1, "safe_transfer")])
    [violation] = diff_reports(before, after)["violations"]
    assert violation["violation"] == "protected_copy_became_transferable"


def test_kept_copy_becoming_transferable_needs_a_displayed_reason():
    before = _report([_record(1, "keep"), _record(2, "keep")])
    after = _report([
        _record(1, "recommended_transfer"),
        _record(2, "recommended_transfer", reason=False),
    ])
    diff = diff_reports(before, after)
    assert len(diff["changes"]) == 2
    assert [(v["trained_chara_id"], v["violation"]) for v in diff["violations"]] == [
        (2, "transfer_without_displayed_reason")
    ]


def test_newly_kept_copy_is_a_change_not_a_violation():
    before = _report([_record(1, "safe_transfer")])
    after = _report([_record(1, "keep", required=[("loop_floor:pedal", "loop_floor")])])
    diff = diff_reports(before, after)
    assert diff["violations"] == []
    assert diff["changes"][0]["gained_requirements"][0]["kind"] == "loop_floor"


def test_different_inputs_and_collections_are_reported():
    before = _report([_record(1, "keep"), _record(2, "keep")], veterans_sha="a")
    after = _report([_record(1, "keep"), _record(3, "keep")], veterans_sha="b")
    diff = diff_reports(before, after)
    assert not diff["comparable_inputs"]
    assert diff["input_differences"] == ["source_veterans"]
    assert diff["removed_copies"] == [2]
    assert diff["added_copies"] == [3]
    assert "ATTENTION" in format_diff(diff)


def test_format_lists_violations_and_loop_counts():
    before = _report([_record(1, "protected")], loop={"retained_copy_count": 4,
                                                      "additional_retained_copy_count": 0})
    after = _report([_record(1, "safe_transfer")], loop={"retained_copy_count": 2,
                                                         "additional_retained_copy_count": 0})
    text = format_diff(diff_reports(before, after))
    assert "copies retenues 4 → 2" in text
    assert "VIOLATIONS : 1" in text
