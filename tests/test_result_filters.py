from __future__ import annotations

from uma_legacy_linker.result_filters import (
    CostumeCriterion,
    SparkCriterion,
    criteria_from_payload,
    criteria_to_payload,
    filter_options,
    filter_rows,
    result_slots,
)


def _member(card_id: int, name: str, *sparks: tuple[str, str, int], online=None, parents=()):
    member = {
        "card_id": card_id,
        "card_name": name,
        "factors": {
            "all": [
                {"type": factor_type, "name": spark, "stars": stars}
                for factor_type, spark, stars in sparks
            ]
        },
    }
    if online is not None:
        member["online"] = online
    if parents:
        member["when_used_as_parent"] = {
            "grandparent_1": parents[0],
            "grandparent_2": parents[1],
        }
    return member


def _pair_row(rank_score: float, left: dict, right: dict) -> dict:
    return {"score": rank_score, "parent_1": left, "parent_2": right}


TAIKI = 101002
OGURI = 100601


def _rows():
    strong_left = _member(
        100101, "Spe",
        ("blue_stat", "Stamina", 3),
        parents=(
            _member(TAIKI, "Taiki", ("blue_stat", "Stamina", 2)),
            _member(102001, "Gold", ("white_skill", "Groundwork", 1)),
        ),
    )
    weak_right = _member(
        100201, "Maruzensky",
        ("blue_stat", "Speed", 3),
        parents=(
            _member(OGURI, "Oguri", ("blue_stat", "Stamina", 1)),
            _member(103001, "Vodka"),
        ),
    )
    plain = _member(104001, "Rice", ("blue_stat", "Power", 3))
    return [
        _pair_row(90, strong_left, weak_right),  # Stamina: 5 on p1 branch, 1 on p2
        _pair_row(80, plain, weak_right),  # Stamina: 1
    ]


def test_slots_cover_both_parents_and_their_parents() -> None:
    slots = result_slots(_rows()[0], "pair")
    assert [slot.position for slot in slots] == ["p1", "p1-1", "p1-2", "p2", "p2-1", "p2-2"]
    assert {slot.generation for slot in slots[1:3]} == {"ancestor"}
    assert all(slot.origin == "local" for slot in slots)


def test_spark_minimum_by_scope() -> None:
    rows = _rows()
    assert len(filter_rows(rows, "pair", [SparkCriterion("blue_stat", "Stamina", 6)])) == 1
    assert len(filter_rows(rows, "pair", [SparkCriterion("blue_stat", "stamina", 5, "branch")])) == 1
    assert len(filter_rows(rows, "pair", [SparkCriterion("blue_stat", "Stamina", 6, "branch")])) == 0
    assert len(filter_rows(rows, "pair", [SparkCriterion("blue_stat", "Stamina", 3, "member")])) == 1
    # Without criteria every row is kept, in order.
    assert filter_rows(rows, "pair", []) == rows


def test_costume_required_or_excluded_by_generation() -> None:
    rows = _rows()
    assert len(filter_rows(rows, "pair", [CostumeCriterion(TAIKI)])) == 1
    assert len(filter_rows(rows, "pair", [CostumeCriterion(TAIKI, generation="direct")])) == 0
    assert len(filter_rows(rows, "pair", [CostumeCriterion(OGURI, generation="ancestor")])) == 2
    assert len(filter_rows(rows, "pair", [CostumeCriterion(TAIKI, exclude=True)])) == 1


def test_online_origin_follows_the_branch() -> None:
    local = _member(TAIKI, "Taiki", parents=(_member(1, "A"), _member(2, "B")))
    remote = _member(
        OGURI, "Oguri", online={"friend_code": "1"},
        parents=(_member(TAIKI, "Taiki", online={"friend_code": "1"}), _member(3, "C")),
    )
    row = {"fixed_parent": local, "candidate": remote}
    slots = {slot.position: slot.origin for slot in result_slots(row, "online_parent")}
    assert slots == {
        "p1": "local", "p1-1": "local", "p1-2": "local",
        "p2": "remote", "p2-1": "remote", "p2-2": "remote",
    }
    assert filter_rows([row], "online_parent", [CostumeCriterion(TAIKI, origin="remote", generation="ancestor")])
    assert not filter_rows([row], "online_parent", [CostumeCriterion(TAIKI, origin="remote", generation="direct")])


def test_lineage_preview_wins_over_embedded_members() -> None:
    row = {
        "parent_1": _member(1, "Raw"),
        "lineage_preview": {
            "p1": {"card_id": 1, "card_name": "Raw", "sparks": [
                {"type": "blue_stat", "name": "Stamina", "stars": 3}
            ]},
            "p1-1": {"card_id": TAIKI, "card_name": "Taiki", "sparks": []},
        },
    }
    assert filter_rows([row], "branch", [SparkCriterion("blue_stat", "Stamina", 3)])
    assert filter_rows([row], "branch", [CostumeCriterion(TAIKI, generation="ancestor")])


def test_options_and_payload_round_trip() -> None:
    options = filter_options(_rows(), "pair")
    assert options.sparks[("blue_stat", "Stamina")] == 6
    assert options.costumes[0][2] == 2  # Maruzensky and its parents appear in both rows
    criteria = (
        SparkCriterion("blue_stat", "Stamina", 5, "branch"),
        CostumeCriterion(TAIKI, "Taiki", "ancestor", "remote", True),
    )
    assert criteria_from_payload(criteria_to_payload(criteria)) == criteria
    assert criteria_from_payload([{"kind": "spark", "factor_type": "bogus", "name": "x"}, 3]) == ()


def test_white_plus_sparks_merge_with_base_name() -> None:
    plus_only = {
        "lineage_preview": {
            "p1": {
                "card_id": 100101,
                "card_name": "Spe",
                "sparks": [{"type": "white_skill", "name": "Groundwork+", "stars": 2}],
            },
            "p1-1": {
                "card_id": TAIKI,
                "card_name": "Taiki",
                "sparks": [{"type": "white_skill", "name": "Groundwork", "stars": 1}],
            },
        }
    }
    opts = filter_options([plus_only], "branch")
    assert opts.sparks[("white_skill", "Groundwork")] == 3
    assert ("white_skill", "Groundwork+") not in opts.sparks
    assert filter_rows([plus_only], "branch", [SparkCriterion("white_skill", "Groundwork", 3)]) == [plus_only]
    loaded = criteria_from_payload([{"kind": "spark", "factor_type": "white_skill", "name": "Groundwork+", "min_stars": 2}])
    assert loaded == (SparkCriterion("white_skill", "Groundwork", 2, "total"),)
