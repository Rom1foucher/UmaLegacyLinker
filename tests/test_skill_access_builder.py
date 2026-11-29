import pytest

from scripts.build_skill_access import PARAMETERS, build, card_sources, combine, residual


def _catalog():
    def skill(skill_id, rarity, key):
        return {"skill_id": skill_id, "rarity": rarity, "white_spark": {"catalog_key": key}}
    return {"skills": [skill(1, 1, "corner_adept"), skill(2, 2, "corner_adept"),
                       skill(3, 1, "uma_stan"), skill(4, 1, "focus")]}


def _keys():
    return {1: ("corner_adept", False), 2: ("corner_adept", True), 3: ("uma_stan", False), 4: ("focus", False)}


def test_residual_falls_with_the_hint_level():
    assert residual(0) == pytest.approx(PARAMETERS["residual_unhinted"])
    assert residual(0) > residual(1) > residual(3) > residual(5) == 0.0


def test_combine_keeps_the_best_source_first():
    assert combine([]) == 1.0
    assert combine([(1.0, 0.1, "outing")]) == pytest.approx(0.1)
    # 50 % chance of a Lv1-like source, then nothing: half of the value is kept for sure
    assert combine([(0.5, 0.4, "event")]) == pytest.approx(0.5 * 0.4 + 0.5)
    assert combine([(0.5, 0.4, "event"), (1.0, 0.1, "outing")]) == pytest.approx(0.1)


def test_card_sources_count_golds_for_their_white_and_outings_strongly():
    card = {"name": "Card", "hints": [1, 4], "others": True, "eff": [[17, 2], [18, 50]],
            "events": [{"kind": "arrows", "choices": [[[[2, "+1"]]]]},
                       {"kind": "dates_random", "choices": [[[[3, "+1"]]]]}]}
    sources = card_sources(card, _keys())
    kinds = {kind for _p, _r, kind in sources["corner_adept"]}
    assert kinds == {"hint", "event via gold"}
    assert sources["uma_stan"] == [(1.0, PARAMETERS["residual_outing"], "outing")]
    hint_p = sources["focus"][0][0]
    assert hint_p == pytest.approx(1 - (1 - 1 / 3) ** (PARAMETERS["hints_per_card"] * 1.5))


def test_build_averages_decks_per_style_and_omits_untouched_skills():
    cards = {"1": {"name": "Group", "hints": [], "others": False, "eff": [],
                   "events": [{"kind": "dates_random", "choices": [[[[3, "+1"]]]]}]}}
    decks = {"CM #1": {"decks": {"STANDARD - FRONT": ["Group"], "STANDARD - PACE": ["Other"]},
                       "extra_decks": [], "mentions": {}, "new_cards": []}}
    result = build(cards, decks, _catalog())
    assert result["skills"]["uma_stan"]["multiplier"]["front_runner"] == pytest.approx(0.1)
    assert result["skills"]["uma_stan"]["multiplier"]["pace_chaser"] == 1.0
    assert "focus" not in result["skills"]
    assert result["unknown_cards"] == ["Other"]
