"""Display filters over already ranked results (no recomputation).

Every Search family stores, per ranked row, the members of its lineage with
their costume (``card_id``) and all their Sparks.  This module normalises the
five row shapes into the same list of *slots* and filters a loaded top N in
memory, so narrowing a top 200 to "at least 5★ Stamina" is instantaneous.

Slots are described relative to the row, not to the Ace:

- ``direct``: the members the row ranks (both parents of a pair, the parent of
  a branch, the candidate of a future-GP row, the local + remote member of an
  uma.moe row);
- ``ancestor``: the two parents of each direct member.

See ``docs/RESULT_FILTERS_SPEC.md``.  Qt-free so it can be tested headless.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Iterable

FAMILIES = ("pair", "branch", "future", "online_parent", "online_grandparent")
ONLINE_FAMILIES = frozenset({"online_parent", "online_grandparent"})

SPARK_TYPES = ("blue_stat", "red_aptitude", "white_skill", "white_race", "unique")
SPARK_SCOPES = ("total", "branch", "member")
GENERATIONS = ("any", "direct", "ancestor")
ORIGINS = ("any", "local", "remote")


def _normalize_factor_name(factor_type: str, name: str) -> str:
    cleaned = str(name or "").strip()
    if factor_type == "white_skill":
        cleaned = cleaned.rstrip("+").strip()
    return cleaned


@dataclass(frozen=True)
class Slot:
    position: str
    generation: str
    origin: str
    card_id: int | None
    label: str
    stars_by_factor: dict[tuple[str, str], int] = field(default_factory=dict)
    factor_names: dict[tuple[str, str], str] = field(default_factory=dict)

    @property
    def branch(self) -> str:
        return self.position.split("-", 1)[0]

    def stars(self, factor_type: str, name: str) -> int:
        normalized = _normalize_factor_name(factor_type, name)
        return self.stars_by_factor.get((factor_type, normalized.casefold()), 0)


@dataclass(frozen=True)
class SparkCriterion:
    """At least ``min_stars`` of one named Spark.

    ``scope`` says where the stars are counted:
    ``total`` sums every slot of the row; ``branch`` requires one branch
    (a direct member + its two parents, like uma.moe's lineage sliders) to
    reach the minimum on its own; ``member`` requires one single copy to.
    """

    factor_type: str
    name: str
    min_stars: int
    scope: str = "total"
    kind: str = field(default="spark", init=False)

    def matches(self, slots: list[Slot]) -> bool:
        minimum = max(1, int(self.min_stars))
        if self.scope == "member":
            return any(slot.stars(self.factor_type, self.name) >= minimum for slot in slots)
        if self.scope == "branch":
            sums: dict[str, int] = {}
            for slot in slots:
                sums[slot.branch] = sums.get(slot.branch, 0) + slot.stars(
                    self.factor_type, self.name
                )
            return any(total >= minimum for total in sums.values())
        return sum(slot.stars(self.factor_type, self.name) for slot in slots) >= minimum

    def to_payload(self) -> dict[str, Any]:
        return {
            "kind": "spark",
            "factor_type": self.factor_type,
            "name": self.name,
            "min_stars": int(self.min_stars),
            "scope": self.scope,
        }


@dataclass(frozen=True)
class CostumeCriterion:
    """A costume required (or excluded) somewhere in the row's lineage."""

    card_id: int
    label: str = ""
    generation: str = "any"
    origin: str = "any"
    exclude: bool = False
    kind: str = field(default="costume", init=False)

    def _present(self, slots: list[Slot]) -> bool:
        for slot in slots:
            if slot.card_id != self.card_id:
                continue
            if self.generation != "any" and slot.generation != self.generation:
                continue
            if self.origin != "any" and slot.origin != self.origin:
                continue
            return True
        return False

    def matches(self, slots: list[Slot]) -> bool:
        present = self._present(slots)
        return not present if self.exclude else present

    def to_payload(self) -> dict[str, Any]:
        return {
            "kind": "costume",
            "card_id": int(self.card_id),
            "label": self.label,
            "generation": self.generation,
            "origin": self.origin,
            "exclude": bool(self.exclude),
        }


Criterion = SparkCriterion | CostumeCriterion


def criterion_from_payload(payload: object) -> Criterion | None:
    """Rebuild one criterion; unknown or malformed entries are dropped."""

    if not isinstance(payload, dict):
        return None
    try:
        if payload.get("kind") == "spark":
            factor_type = str(payload.get("factor_type") or "")
            name = _normalize_factor_name(factor_type, str(payload.get("name") or ""))
            scope = str(payload.get("scope") or "total")
            if factor_type not in SPARK_TYPES or not name or scope not in SPARK_SCOPES:
                return None
            return SparkCriterion(
                factor_type, name, max(1, int(payload.get("min_stars") or 1)), scope
            )
        if payload.get("kind") == "costume":
            card_id = int(payload.get("card_id") or 0)
            generation = str(payload.get("generation") or "any")
            origin = str(payload.get("origin") or "any")
            if card_id <= 0 or generation not in GENERATIONS or origin not in ORIGINS:
                return None
            return CostumeCriterion(
                card_id,
                str(payload.get("label") or ""),
                generation,
                origin,
                bool(payload.get("exclude")),
            )
    except (TypeError, ValueError):
        return None
    return None


def criteria_from_payload(payload: object) -> tuple[Criterion, ...]:
    if not isinstance(payload, list):
        return ()
    result = []
    for item in payload:
        criterion = criterion_from_payload(item)
        if criterion is not None and criterion not in result:
            result.append(criterion)
    return tuple(result)


def criteria_to_payload(criteria: Iterable[Criterion]) -> list[dict[str, Any]]:
    return [criterion.to_payload() for criterion in criteria]


# --------------------------------------------------------------------------
# Row normalisation
# --------------------------------------------------------------------------


def _integer(value: object) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _factors(member: dict[str, Any]) -> list[dict[str, Any]]:
    raw = member.get("sparks")
    if not isinstance(raw, list):
        raw = list(((member.get("factors") or {}).get("all") or []))
    return [factor for factor in raw if isinstance(factor, dict)]


def _stars_by_factor(
    member: dict[str, Any],
) -> tuple[dict[tuple[str, str], int], dict[tuple[str, str], str]]:
    stars: dict[tuple[str, str], int] = {}
    names: dict[tuple[str, str], str] = {}
    for factor in _factors(member):
        factor_type = str(factor.get("type") or "other")
        name = _normalize_factor_name(factor_type, str(factor.get("name") or ""))
        if not name:
            continue
        key = (factor_type, name.casefold())
        stars[key] = stars.get(key, 0) + max(0, _integer(factor.get("stars")) or 0)
        names.setdefault(key, name)
    return stars, names


def _is_remote(member: dict[str, Any]) -> bool:
    return isinstance(member.get("online"), dict) and bool(member.get("online"))


def _label(member: dict[str, Any]) -> str:
    return str(member.get("card_name") or member.get("uma_name") or "").strip()


def _direct_members(row: dict[str, Any], family: str) -> list[tuple[str, dict[str, Any]]]:
    if family == "pair":
        pairs = (("p1", row.get("parent_1")), ("p2", row.get("parent_2")))
    elif family == "online_parent":
        pairs = (("p1", row.get("fixed_parent")), ("p2", row.get("candidate")))
    elif family == "online_grandparent":
        pairs = (("p1", row.get("fixed_grandparent")), ("p2", row.get("candidate")))
    else:
        pairs = (("p1", row),)
    return [(position, member if isinstance(member, dict) else {}) for position, member in pairs]


def result_slots(row: dict[str, Any], family: str) -> list[Slot]:
    """Every lineage member of a ranked row, with costume, origin and Sparks.

    The compact ``lineage_preview`` written with local results wins; otherwise
    the members embedded in the row (uma.moe) and their ``when_used_as_parent``
    lineage are used.  Ancestors take the origin of their branch.
    """

    preview = row.get("lineage_preview")
    preview = preview if isinstance(preview, dict) else {}
    slots: list[Slot] = []
    for position, member in _direct_members(row, family):
        direct = preview.get(position)
        direct = direct if isinstance(direct, dict) and direct else member
        if not direct:
            continue
        origin = "remote" if _is_remote(member) or _is_remote(direct) else "local"
        slots.append(
            Slot(
                position,
                "direct",
                origin,
                _integer(direct.get("card_id")),
                _label(direct),
                *_stars_by_factor(direct),
            )
        )
        lineage = member.get("when_used_as_parent")
        lineage = lineage if isinstance(lineage, dict) else {}
        for index, key in ((1, "grandparent_1"), (2, "grandparent_2")):
            ancestor = preview.get(f"{position}-{index}")
            if not isinstance(ancestor, dict) or not ancestor:
                ancestor = lineage.get(key)
            if not isinstance(ancestor, dict) or not ancestor:
                ancestor = member.get(key)
            if not isinstance(ancestor, dict) or not ancestor:
                continue
            slots.append(
                Slot(
                    f"{position}-{index}",
                    "ancestor",
                    origin,
                    _integer(ancestor.get("card_id")),
                    _label(ancestor),
                    *_stars_by_factor(ancestor),
                )
            )
    return slots


def filter_rows(
    rows: Iterable[dict[str, Any]],
    family: str,
    criteria: Iterable[Criterion],
) -> list[dict[str, Any]]:
    """Rows matching every criterion (AND), in their original order."""

    active = tuple(criteria)
    rows = list(rows)
    if not active:
        return rows
    kept = []
    for row in rows:
        slots = result_slots(row, family)
        if all(criterion.matches(slots) for criterion in active):
            kept.append(row)
    return kept


@dataclass(frozen=True)
class FilterOptions:
    """Choices worth offering for the loaded rows.

    ``sparks`` maps ``(factor_type, name)`` to the best total reached by one
    row, so the dialog can suggest a sensible maximum.  ``costumes`` lists
    ``(card_id, label, row_count)`` by decreasing frequency.
    """

    sparks: dict[tuple[str, str], int]
    costumes: list[tuple[int, str, int]]


def filter_options(rows: Iterable[dict[str, Any]], family: str) -> FilterOptions:
    best: dict[tuple[str, str], int] = {}
    display_name: dict[tuple[str, str], str] = {}
    costume_rows: dict[int, int] = {}
    costume_label: dict[int, str] = {}
    for row in rows:
        totals: dict[tuple[str, str], int] = {}
        seen_cards: set[int] = set()
        for slot in result_slots(row, family):
            for key, stars in slot.stars_by_factor.items():
                totals[key] = totals.get(key, 0) + stars
            for key, name in slot.factor_names.items():
                display_name.setdefault(key, name)
            if slot.card_id:
                seen_cards.add(slot.card_id)
                if slot.label:
                    costume_label.setdefault(slot.card_id, slot.label)
        for key, total in totals.items():
            if key[0] in SPARK_TYPES:
                best[key] = max(best.get(key, 0), total)
        for card_id in seen_cards:
            costume_rows[card_id] = costume_rows.get(card_id, 0) + 1
    sparks = {
        (key[0], display_name.get(key, key[1])): stars for key, stars in best.items()
    }
    costumes = sorted(
        (
            (card_id, costume_label.get(card_id, f"#{card_id}"), count)
            for card_id, count in costume_rows.items()
        ),
        key=lambda item: (-item[2], item[1].casefold()),
    )
    return FilterOptions(sparks, costumes)
