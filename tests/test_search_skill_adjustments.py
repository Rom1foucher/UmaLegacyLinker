from __future__ import annotations

import copy
import dataclasses
import json
import sqlite3
from pathlib import Path

import pytest

from tests.solver_fixtures import real_file_fixture
from uma_legacy_linker.application import TransferRequest, default_scoring_path
from uma_legacy_linker.parent_optimizer import (
    ace_kit_weight_lookup,
    ace_kit_white_skills,
    optimize_parents,
)
from uma_legacy_linker.search_skill_adjustments import (
    config_with_search_skill_adjustments,
    detect_full_priority_copy,
    dump_stored_skill_adjustments,
    normalize_skill_adjustments_map,
    parse_stored_skill_adjustments,
    search_skill_adjustments_weight_lookup,
)
from uma_legacy_linker.solver_runtime import SolverRuntime, solver_scope
from uma_legacy_linker.uma_moe import generate_auto_uql


def test_normalize_parse_and_migrate_skill_adjustments() -> None:
    normalized = normalize_skill_adjustments_map(
        {
            " groundwork ": "build_defining",
            "uma_stan": "priority",
            "ignored_default": "default",
            "unknown_mode": "mystery",
            " ": "boost",
        }
    )
    assert normalized == (("groundwork", "build_defining"), ("uma_stan", "priority"))
    assert (
        parse_stored_skill_adjustments(dump_stored_skill_adjustments(normalized))
        == normalized
    )

    migrated = parse_stored_skill_adjustments(
        "",
        legacy_boosted='["groundwork", "uma_stan"]',
        legacy_reduced='["uma_stan", "slick_surge"]',
    )
    assert migrated == (
        ("groundwork", "boost"),
        ("slick_surge", "reduce"),
        ("uma_stan", "boost"),
    )
    assert parse_stored_skill_adjustments("not-json") == ()


def test_weight_lookup_applies_all_five_modes() -> None:
    base_weights = {
        "ignored_skill": 1.15,
        "reduced_low": 0.40,
        "reduced_high": 2.00,
        "boost_low": 0.20,
        "boost_mid": 0.85,
        "boost_high": 1.20,
        "prio_low": 0.30,
        "prio_mid": 0.90,
        "prio_high": 1.30,
        "bd_low": 0.30,
        "bd_high": 1.35,
        "untouched": 0.55,
    }
    identity, diag = search_skill_adjustments_weight_lookup(
        lambda key: base_weights.get(key, 0.0), ()
    )
    assert diag == {"skills": {}}
    assert identity("untouched") == pytest.approx(0.55)

    lookup, diag = search_skill_adjustments_weight_lookup(
        lambda key: base_weights.get(key, 0.0),
        {
            "ignored_skill": "ignore",
            "reduced_low": "reduce",
            "reduced_high": "reduce",
            "boost_low": "boost",
            "boost_mid": "boost",
            "boost_high": "boost",
            "prio_low": "priority",
            "prio_mid": "priority",
            "prio_high": "priority",
            "bd_low": "build_defining",
            "bd_high": "build_defining",
        },
    )
    assert lookup("ignored_skill") == pytest.approx(0.0)
    assert lookup("reduced_low") == pytest.approx(0.06)  # 0.40 * 0.15
    assert lookup("reduced_high") == pytest.approx(0.15)  # cap 0.15
    assert lookup("boost_low") == pytest.approx(0.95)  # floor 0.95
    assert lookup("boost_mid") == pytest.approx(0.85 * 1.35)
    assert lookup("boost_high") == pytest.approx(1.45)  # cap 1.45
    assert lookup("prio_low") == pytest.approx(1.25)  # floor 1.25
    assert lookup("prio_mid") == pytest.approx(0.90 * 1.70)
    assert lookup("prio_high") == pytest.approx(1.75)  # cap 1.75
    assert lookup("bd_low") == pytest.approx(1.10)  # floor 1.10
    assert lookup("bd_high") == pytest.approx(1.35)
    assert lookup("untouched") == pytest.approx(0.55)
    assert diag["counts"]["build_defining"] == 2
    assert diag["counts"]["ignore"] == 1


def test_boost_overrides_ace_kit_discount() -> None:
    connection = sqlite3.connect(":memory:")
    connection.execute(
        "CREATE TABLE card_data (id INTEGER, available_skill_set_id INTEGER)"
    )
    connection.execute(
        "CREATE TABLE available_skill_set (available_skill_set_id INTEGER, skill_id INTEGER, need_rank INTEGER)"
    )
    connection.execute("INSERT INTO card_data VALUES (100101, 7)")
    connection.execute("INSERT INTO available_skill_set VALUES (7, 1, 0)")
    catalog = {
        "skills": [
            {
                "skill_id": 1,
                "name": "Groundwork",
                "rarity": 1,
                "white_spark": {"catalog_key": "groundwork"},
            }
        ]
    }
    kit = ace_kit_white_skills(connection, 100101, catalog)
    ace_lookup, _ = ace_kit_weight_lookup(
        lambda key: {"groundwork": 1.0}.get(key, 0.0),
        kit,
        {"ace_kit": {"enabled": True, "kit_multiplier": 0.4}},
    )
    assert ace_lookup("groundwork") == pytest.approx(0.4)
    adjusted, _ = search_skill_adjustments_weight_lookup(
        ace_lookup, {"groundwork": "priority"}
    )
    assert adjusted("groundwork") == pytest.approx(1.25)


def test_config_with_search_skill_adjustments_does_not_mutate_source() -> None:
    original = {
        "white_inheritance": {
            "build_defining_skills": {
                "groundwork": ["front_runner"],
                "straightaway_spurt": ["end_closer"],
            }
        }
    }
    snapshot = copy.deepcopy(original)
    updated = config_with_search_skill_adjustments(
        original,
        {
            "groundwork": "ignore",
            "straightaway_spurt": "reduce",
            "uma_stan": "build_defining",
        },
    )
    assert original == snapshot
    assert updated["white_inheritance"]["build_defining_skills"] == {
        "uma_stan": []
    }


def test_detect_full_priority_copy(tmp_path: Path) -> None:
    default_path = tmp_path / "default.json"
    default_path.write_text(
        json.dumps(
            {
                "generator": {"snapshot_version": "snap-new"},
                "skills": {f"skill_{i}": {"base": 0.5} for i in range(10)},
            }
        ),
        encoding="utf-8",
    )

    partial = tmp_path / "partial.json"
    partial.write_text(
        json.dumps({"skills": {"skill_0": {"base": 0.9}}}),
        encoding="utf-8",
    )
    assert detect_full_priority_copy(partial, default_path) is None

    stale_copy = tmp_path / "stale.json"
    stale_copy.write_text(
        json.dumps(
            {
                "generator": {"snapshot_version": "snap-old"},
                "skills": {f"skill_{i}": {"base": 0.5} for i in range(10)},
            }
        ),
        encoding="utf-8",
    )
    status = detect_full_priority_copy(stale_copy, default_path)
    assert status is not None
    assert status["stale"] is True
    assert status["skill_count"] == 10

    assert detect_full_priority_copy(tmp_path / "missing.json", default_path) is None


def test_optimize_parents_applies_five_modes_and_build_defining_with_solver_parity(
    tmp_path: Path,
) -> None:
    kwargs = real_file_fixture(tmp_path, count=6)
    course_weights = tmp_path / "course_weights.json"
    course_weights.write_text(
        json.dumps(
            {
                "courses": {
                    "cm_test": {
                        "label": "CM Test",
                        "profile": {"surface": "turf", "distance": "medium"},
                        "style_weights": {
                            "pace_chaser": {
                                "skills": {
                                    "skill_a": {"weight": 1.1, "course_adjustments": []},
                                    "skill_b": {"weight": 0.0, "course_adjustments": []},
                                }
                            }
                        },
                    }
                }
            }
        ),
        encoding="utf-8",
    )
    scoring_path = tmp_path / "scoring.json"
    scoring = json.loads(default_scoring_path().read_text(encoding="utf-8"))
    scoring["white_inheritance"]["build_defining_skills"] = {
        "skill_a": ["pace_chaser"]
    }
    scoring_path.write_text(json.dumps(scoring), encoding="utf-8")

    baseline = optimize_parents(
        **kwargs,
        course_weights_path=course_weights,
        course_key="cm_test",
        scoring_config_path=scoring_path,
    )
    base_white = baseline.top_parent_pairs[0]["components"]["white_skill"]

    boosted = optimize_parents(
        **kwargs,
        course_weights_path=course_weights,
        course_key="cm_test",
        scoring_config_path=scoring_path,
        skill_adjustments={"skill_b": "boost"},
    )
    prioritized = optimize_parents(
        **kwargs,
        course_weights_path=course_weights,
        course_key="cm_test",
        scoring_config_path=scoring_path,
        skill_adjustments={"skill_b": "priority"},
    )
    build_defining = optimize_parents(
        **kwargs,
        course_weights_path=course_weights,
        course_key="cm_test",
        scoring_config_path=scoring_path,
        skill_adjustments={"skill_b": "build_defining"},
    )
    assert base_white < boosted.top_parent_pairs[0]["components"]["white_skill"]
    assert (
        boosted.top_parent_pairs[0]["components"]["white_skill"]
        < prioritized.top_parent_pairs[0]["components"]["white_skill"]
    )
    assert (
        build_defining.top_parent_pairs[0]["components"]["white_skill"] > base_white
    )

    # Canonical vs optimized solver parity for per-search build_defining & ignore.
    for adjustments in (
        {"skill_b": "build_defining"},
        {"skill_a": "ignore"},
        {"skill_a": "reduce"},
    ):
        with solver_scope(SolverRuntime(False)):
            canonical = optimize_parents(
                **kwargs,
                course_weights_path=course_weights,
                course_key="cm_test",
                scoring_config_path=scoring_path,
                skill_adjustments=adjustments,
            )
        with solver_scope(SolverRuntime(True)):
            fast = optimize_parents(
                **kwargs,
                course_weights_path=course_weights,
                course_key="cm_test",
                scoring_config_path=scoring_path,
                skill_adjustments=adjustments,
            )
        assert fast.top_parent_pairs[0]["components"]["white_skill"] == pytest.approx(
            canonical.top_parent_pairs[0]["components"]["white_skill"], rel=1e-12
        )

    ignored = optimize_parents(
        **kwargs,
        course_weights_path=course_weights,
        course_key="cm_test",
        scoring_config_path=scoring_path,
        skill_adjustments={"skill_a": "ignore"},
    )
    reduced = optimize_parents(
        **kwargs,
        course_weights_path=course_weights,
        course_key="cm_test",
        scoring_config_path=scoring_path,
        skill_adjustments={"skill_a": "reduce"},
    )
    assert ignored.top_parent_pairs[0]["components"]["white_skill"] == pytest.approx(0.0)
    assert (
        ignored.top_parent_pairs[0]["components"]["white_skill"]
        < reduced.top_parent_pairs[0]["components"]["white_skill"]
        < base_white
    )


def test_generate_auto_uql_honors_five_mode_adjustments(tmp_path: Path) -> None:
    weights_path = tmp_path / "weights.json"
    weights_path.write_text(
        json.dumps(
            {
                "skills": {
                    "skill_a": {
                        "spark_name": "Skill A",
                        "weight_matrix": {"turf": {"medium": {"pace_chaser": {"weight": 0.90}}}},
                    },
                    "skill_b": {
                        "spark_name": "Skill B",
                        "weight_matrix": {"turf": {"medium": {"pace_chaser": {"weight": 0.10}}}},
                    },
                    "skill_c": {
                        "spark_name": "Skill C",
                        "weight_matrix": {"turf": {"medium": {"pace_chaser": {"weight": 0.95}}}},
                    },
                }
            }
        ),
        encoding="utf-8",
    )
    catalog_path = tmp_path / "catalog.json"
    catalog_path.write_text(json.dumps({"skills": []}), encoding="utf-8")

    _uql, meta = generate_auto_uql(
        weights_path,
        catalog_path,
        surface="turf",
        distance="medium",
        style="pace_chaser",
        skill_adjustments={
            "skill_b": "priority",
            "skill_a": "reduce",
            "skill_c": "ignore",
        },
    )
    ranked_by_key = {row["catalog_key"]: row for row in meta["optional_skills"]}
    assert "skill_c" not in ranked_by_key
    assert ranked_by_key["skill_b"]["profile_weight"] == pytest.approx(1.25)
    assert ranked_by_key["skill_a"]["profile_weight"] == pytest.approx(0.135)
    assert [row["catalog_key"] for row in meta["optional_skills"]] == [
        "skill_b",
        "skill_a",
    ]


def test_transfer_request_remains_isolated_from_search_adjustments() -> None:
    field_names = {field.name for field in dataclasses.fields(TransferRequest)}
    assert "skill_adjustments" not in field_names
    assert "boosted_skills" not in field_names
    assert "reduced_skills" not in field_names
