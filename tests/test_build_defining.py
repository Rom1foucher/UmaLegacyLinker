from __future__ import annotations

import copy
import json

import pytest

from uma_legacy_linker.application import default_scoring_path
from uma_legacy_linker.parent_optimizer import (
    _future_grandparent_white_score,
    _white_score,
    build_defining_skill_keys,
)
from uma_legacy_linker.scoring_config import ScoringConfigError, validate_scoring_config
from uma_legacy_linker.solver_pairs import PairPreparation

ROLES = ("parent", "grandparent_1", "grandparent_2")


def _config(flags: dict | None = None) -> dict:
    config = json.loads(default_scoring_path().read_text(encoding="utf-8"))
    if flags is not None:
        config["white_inheritance"]["build_defining_skills"] = flags
    return config


def _member(*whites: tuple[str, int]) -> dict:
    return {
        "factors": {
            "by_type": {
                "white_skill": [{"name": name, "stars": stars} for name, stars in whites]
            }
        }
    }


def _lineage(groundwork_copies: int) -> list[tuple[dict, str, str]]:
    members = []
    for index, role in enumerate(ROLES):
        whites = [("Groundwork", 3)] if index < groundwork_copies else []
        whites.append(("Corner Adept", 2))
        members.append((_member(*whites), role, role))
    return members


def _weights(key: str) -> float:
    return {"groundwork": 0.6, "corner_adept": 0.3}.get(key, 0.0)


AFFINITIES = {role: 120.0 for role in ROLES}


def _white(copies: int, config: dict, style: str | None = "front_runner") -> float:
    score, _detail = _white_score(
        _lineage(copies), _weights, config, "parent_branch",
        inheritance_affinities=AFFINITIES, style=style,
    )
    return score


def test_flag_resolves_by_style() -> None:
    config = _config({"groundwork": ["front_runner"], "corner_adept": []})
    assert build_defining_skill_keys(config, "front_runner") == {"groundwork", "corner_adept"}
    assert build_defining_skill_keys(config, "end_closer") == {"corner_adept"}
    assert build_defining_skill_keys(config, None) == {"corner_adept"}
    assert build_defining_skill_keys(_config(), "front_runner") == frozenset()


def test_unflagged_copies_lose_value_flagged_copies_do_not() -> None:
    plain = _config()
    flagged = _config({"groundwork": ["front_runner"]})
    plain_gains = [_white(n + 1, plain) - _white(n, plain) for n in range(3)]
    flagged_gains = [_white(n + 1, flagged) - _white(n, flagged) for n in range(3)]
    # Today: each extra Groundwork copy is worth clearly less than the previous one.
    assert plain_gains[2] < 0.75 * plain_gains[0]
    # Flagged: every copy is worth the same (same stars, same affinity).
    assert flagged_gains == pytest.approx([flagged_gains[0]] * 3)
    assert flagged_gains[2] > plain_gains[2]
    # Another style is not affected by a Front-only flag.
    assert _white(3, flagged, "end_closer") == pytest.approx(_white(3, plain, "end_closer"))


def test_flag_changes_nothing_when_unused() -> None:
    assert _white(2, _config({})) == _white(2, _config())


def test_optimized_solver_matches_canonical_score() -> None:
    config = _config({"groundwork": ["front_runner"]})
    preparation = PairPreparation(None, {}, config, _weights, {}, "front_runner")
    for copies in range(4):
        fast, _ = preparation.white_score(
            _lineage(copies), AFFINITIES, "parent_branch", lambda: None
        )
        assert fast == pytest.approx(_white(copies, config), rel=1e-12)


def test_future_grandparent_flag_is_linear() -> None:
    config = _config({"groundwork": []})
    one = [(_member(("Groundwork", 3)), "grandparent", "candidate")]
    two = one + [(_member(("Groundwork", 3)), "grandparent", "candidate")]
    single, _ = _future_grandparent_white_score(one, _weights, config, style="pace_chaser")
    double, _ = _future_grandparent_white_score(two, _weights, config, style="pace_chaser")
    assert double == pytest.approx(2 * single)


def test_validation_rejects_unknown_styles() -> None:
    config = _config({"groundwork": ["front_runner"]})
    validate_scoring_config(config)
    bad = copy.deepcopy(config)
    bad["white_inheritance"]["build_defining_skills"] = {"groundwork": ["front"]}
    with pytest.raises(ScoringConfigError):
        validate_scoring_config(bad)
