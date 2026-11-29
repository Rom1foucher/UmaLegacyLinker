"""Build data/skill_access.json: how much a White Spark is still worth when its skill is reachable anyway.

Developer tool (not shipped). It implements section 7 of docs/WHITE_PRIORITIES_GENERATOR_SPEC.md.
For each typical deck of a style, the multiplier of a white skill is

    m = sum over states P(state) * r(state),   r(not reachable without the Spark) = 1

with independent sources and the best one winning. Sources are the deck cards'
training hints and events (GameTora data), the hints and events of a gold skill
counting for its white. The result is the mean over the decks of each style.

Inputs stay out of the repository (build/skill_access_inputs/):
- support_cards_gametora.json: {card_id: {name, rarity, hints, others, eff, events}},
  taken from GameTora's support-card data and each card page's eventData;
- typical_decks.json: {block: {decks: {"TIER - STYLE": [names]}, extra_decks, mentions, new_cards}},
  taken from community deck guides for the scenario.

Usage::

    py scripts/build_skill_access.py
    py scripts/build_skill_access.py --out build/skill_access.json
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
INPUTS = ROOT / "build" / "skill_access_inputs"
DEFAULT_CARDS = INPUTS / "support_cards_gametora.json"
DEFAULT_DECKS = INPUTS / "typical_decks.json"
DEFAULT_CATALOG = ROOT / "output" / "skill_condition_catalog.json"
DEFAULT_OUT = ROOT / "data" / "skill_access.json"

STYLE_KEYS = {"FRONT": "front_runner", "PACE": "pace_chaser", "LATE": "late_surger", "END": "end_closer"}
TIERS = ("BEGINNER", "STANDARD", "WHALE")
OUTING_KINDS = ("dates", "dates_random")
OMIT_ABOVE = 0.97  # a multiplier this close to 1 is left out of the file

PARAMETERS: dict[str, Any] = {
    # Hint SP discount per hint level (index = level).
    "hint_discount": [0.0, 0.10, 0.20, 0.30, 0.35, 0.40],
    # Residual of a Spark on a skill buyable without any hint (the Ace-kit case).
    "residual_unhinted": 0.45,
    # Residual of a Spark on a skill given by an outing: outings are reached with effort.
    "residual_outing": 0.10,
    # Training hints received per card and per career before Hint Frequency (~6.5 % x ~50 trainings).
    "hints_per_card": 3.2,
    # Occurrence of a card event that can give the skill, by event kind.
    "event_probability": {"random": 0.5, "arrows": 0.88, "special": 1.0},
    # Weight of a card that is only an honorable mention or a newly added card of the period.
    "mention_weight": 0.2,
    "new_card_weight": 0.1,
}


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _discount(level: int) -> float:
    ladder = PARAMETERS["hint_discount"]
    return ladder[min(len(ladder) - 1, level)]


def _extra_discount(level: int) -> float:
    """Mean extra discount a Spark brings on top of ``level`` (it gives +1..+5 levels)."""
    return statistics.fmean(_discount(level + gain) - _discount(level) for gain in range(1, 6))


def residual(level: int) -> float:
    """What a Spark is still worth when the skill is already hinted at ``level``."""
    return PARAMETERS["residual_unhinted"] * _extra_discount(level) / _extra_discount(0)


def _level(value: str) -> int:
    return round(statistics.fmean(int(part) for part in value.replace("+", "").split("/")))


def white_keys(catalog: dict[str, Any]) -> dict[int, tuple[str, bool]]:
    """skill_id -> (white catalogue key, is gold) for every skill linked to a White Spark."""
    keys = {}
    for skill in catalog.get("skills") or []:
        key = (skill.get("white_spark") or {}).get("catalog_key")
        if key:
            keys[int(skill["skill_id"])] = (key, skill.get("rarity") == 2)
    return keys


def card_sources(card: dict[str, Any], keys: dict[int, tuple[str, bool]]) -> dict[str, list[tuple[float, float, str]]]:
    """White key -> [(probability, residual, source kind)] for one card at max limit break."""
    sources: dict[str, list[tuple[float, float, str]]] = defaultdict(list)
    effects = dict(card.get("eff") or [])
    options = len(card["hints"]) + (1 if card.get("others") else 0)
    if card["hints"]:
        draws = PARAMETERS["hints_per_card"] * (1 + effects.get(18, 0) / 100)
        p = 1 - (1 - 1 / options) ** draws
        res = residual(min(5, 1 + effects.get(17, 0)))
        for skill_id in card["hints"]:
            if skill_id in keys:
                key, gold = keys[skill_id]
                sources[key].append((p, res, "hint via gold" if gold else "hint"))
    occurrence = PARAMETERS["event_probability"]
    for event in card.get("events") or []:
        kind = event["kind"]
        for choice in event["choices"]:  # the player picks the choice that gives the skill
            for outcome in choice:        # random outcomes are equally likely
                for skill_id, value in outcome:
                    if skill_id not in keys:
                        continue
                    key, gold = keys[skill_id]
                    label = ("outing" if kind in OUTING_KINDS else "event") + (" via gold" if gold else "")
                    if kind in OUTING_KINDS:
                        sources[key].append((1.0, PARAMETERS["residual_outing"], label))
                    else:
                        sources[key].append((occurrence[kind] / len(choice), residual(_level(value)), label))
    return sources


def combine(sources: list[tuple[float, float, str]]) -> float:
    """Expected residual with independent sources, the best (lowest residual) one winning."""
    total, missing = 0.0, 1.0
    for p, res, _kind in sorted(sources, key=lambda s: s[1]):
        total += missing * p * res
        missing *= 1 - p
    return total + missing


def style_decks(decks_doc: dict[str, Any], style: str) -> list[tuple[str, list[str]]]:
    decks = []
    for block, data in decks_doc.items():
        for tier in TIERS:
            deck = (data.get("decks") or {}).get(f"{tier} - {style}")
            if deck:
                decks.append((block, deck))
        for extra in data.get("extra_decks") or []:
            if extra.get("style") == style and extra.get("cards"):
                decks.append((block, extra["cards"]))
    return decks


def build(cards: dict[str, Any], decks_doc: dict[str, Any], catalog: dict[str, Any]) -> dict[str, Any]:
    keys = white_keys(catalog)
    by_name = {card["name"]: card for card in cards.values()}
    sources_by_card = {card["name"]: card_sources(card, keys) for card in cards.values()}
    all_keys = sorted({key for key, _gold in keys.values()})
    unknown: set[str] = set()
    values: dict[str, dict[str, float]] = defaultdict(dict)
    origins: dict[str, dict[tuple[str, str], float]] = defaultdict(lambda: defaultdict(float))
    deck_counts = {}
    for style, style_key in STYLE_KEYS.items():
        decks = style_decks(decks_doc, style)
        deck_counts[style_key] = len(decks)
        if not decks:
            continue  # no typical deck for this style: the generator keeps 1.0
        per_key: dict[str, list[float]] = defaultdict(list)
        for block, deck in decks:
            data = decks_doc[block]
            weights = {}
            for name in deck:
                if name in by_name:
                    weights[name] = 1.0
                else:
                    unknown.add(name)
            for name in (data.get("mentions") or {}).get(style, []):
                if name in by_name:
                    weights.setdefault(name, PARAMETERS["mention_weight"])
            for name in data.get("new_cards") or []:
                if name in by_name:
                    weights.setdefault(name, PARAMETERS["new_card_weight"])
            merged: dict[str, list[tuple[float, float, str]]] = defaultdict(list)
            for name, weight in weights.items():
                for key, items in sources_by_card[name].items():
                    merged[key] += [(p * weight, res, kind) for p, res, kind in items]
                    for p, _res, kind in items:
                        origins[key][(name, kind)] += weight / len(decks)
            for key in all_keys:
                per_key[key].append(combine(merged.get(key, [])))
        for key in all_keys:
            values[key][style_key] = round(statistics.fmean(per_key[key]), 2)

    skills = {}
    for key in all_keys:
        multiplier = values[key]
        if not multiplier or min(multiplier.values()) >= OMIT_ABOVE:
            continue
        top = sorted(origins[key].items(), key=lambda item: -item[1])[:6]
        skills[key] = {"multiplier": multiplier,
                       "sources": [f"{name} ({kind})" for (name, kind), _share in top]}
    return {"skills": skills, "deck_counts": deck_counts, "unknown_cards": sorted(unknown)}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--cards", type=Path, default=DEFAULT_CARDS)
    parser.add_argument("--decks", type=Path, default=DEFAULT_DECKS)
    parser.add_argument("--catalog", type=Path, default=DEFAULT_CATALOG)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--scenario", default="grand_masters")
    args = parser.parse_args(argv)

    decks_doc = read_json(args.decks)
    result = build(read_json(args.cards), decks_doc, read_json(args.catalog))
    document = {
        "schema_version": 2,
        "description": (
            "How much a White Spark is still worth when its skill can be reached without it, per style. "
            "1.0 = the Spark is the only way to get the skill; lower = the typical deck usually hints it "
            "or its events give it, and the Spark mostly saves skill points. Mean over the typical decks "
            "of each style (community deck guides for the scenario, Beginner/Standard/Whale), with card "
            "hints and events from GameTora. Built by scripts/build_skill_access.py; see "
            "docs/WHITE_PRIORITIES_GENERATOR_SPEC.md section 7."
        ),
        "scenario": args.scenario,
        "deck_blocks": list(decks_doc),
        "deck_counts": result["deck_counts"],
        "parameters": PARAMETERS,
        "skills": result["skills"],
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(document, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(f"Wrote {args.out}: {len(result['skills'])} skills, decks per style {result['deck_counts']}")
    if result["unknown_cards"]:
        print("Deck names without card data (ignored): " + ", ".join(result["unknown_cards"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
