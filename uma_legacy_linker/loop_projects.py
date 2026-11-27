"""Loop projects: lineage levels and copy protection rules.

See docs/LOOP_PROTECTION_SPEC.md. A loop project lists the White Sparks a
player wants to pass down run after run (``needed``) and optional ones
(``nice``). A copy's loop level is read from its own lineage only: the copy
and its two parents, the three ancestors it brings when used as a parent.

Level components, compared lexicographically:

* ``looped``: needed skills carried by all three members;
* ``direct``: needed skills carried by the copy itself;
* ``carriers``: members carrying each needed skill, summed;
* ``nice``: nice skills carried by the copy itself;
* ``stars``: the copy's own stars on needed skills.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Iterable, Mapping

from uma_legacy_linker.skill_catalog import slugify
from uma_legacy_linker.spark_protection import _factor_list, _lineage_members

LINEAGE_ROLES = ("parent", "grandparent_1", "grandparent_2")
MAX_NEEDED_SKILLS = 10
MAX_NICE_SKILLS = 10

# Skill -> {lineage role -> stars}. Role "parent" is the copy itself.
Presence = Mapping[str, Mapping[str, int]]


@dataclass(frozen=True)
class LoopProject:
    key: str
    label: str
    needed: tuple[str, ...]
    nice: tuple[str, ...] = ()


@dataclass(frozen=True, order=True)
class LoopLevel:
    looped: int
    direct: int
    carriers: int
    nice: int
    stars: int

    def as_dict(self, maximum: int) -> dict[str, int]:
        return {
            "looped": self.looped,
            "direct": self.direct,
            "carriers": self.carriers,
            "nice": self.nice,
            "stars": self.stars,
            "maximum": maximum,
        }


def protected_projects(loop_config: Mapping[str, Any] | None) -> list[LoopProject]:
    """Projects whose ``protect`` flag is set, in configuration order."""
    projects = (loop_config or {}).get("projects") or {}
    result: list[LoopProject] = []
    for key, project in projects.items():
        if not isinstance(project, Mapping) or not project.get("protect"):
            continue
        needed = tuple(dict.fromkeys(
            str(skill).strip() for skill in project.get("needed") or [] if str(skill).strip()
        ))
        if not needed:
            continue
        nice = tuple(
            skill for skill in dict.fromkeys(
                str(skill).strip() for skill in project.get("nice") or [] if str(skill).strip()
            )
            if skill not in needed
        )
        result.append(LoopProject(str(key), str(project.get("label") or key), needed, nice))
    return result


def lineage_presence(veteran: Mapping[str, Any]) -> tuple[dict[str, dict[str, int]], dict[str, str]]:
    """White Spark presence per lineage member, and the game names seen.

    "+" variants are ignored: they share the base skill's catalogue key but
    do not raise the chance of generating its Spark.
    """
    presence: dict[str, dict[str, int]] = {}
    names: dict[str, str] = {}
    for member, _position, role in _lineage_members(dict(veteran)):
        for factor in _factor_list(member, "white_skill"):
            name = str(factor.get("name") or "").strip()
            if factor.get("is_plus") or name.endswith("+"):
                # A "+" Racing Spirit still gives the skill hint, but it does
                # not count as a carrier when the Spark is generated.
                continue
            key = slugify(name)
            if not key:
                continue
            names.setdefault(key, name)
            stars = max(0, int(factor.get("stars") or 0))
            roles = presence.setdefault(key, {})
            roles[role] = max(roles.get(role, 0), stars)
    return presence, names


def carrier_count(presence: Presence, skill: str) -> int:
    return sum(1 for role in LINEAGE_ROLES if role in (presence.get(skill) or {}))


def own_stars(presence: Presence, skill: str) -> int:
    return int((presence.get(skill) or {}).get("parent", 0))


def is_direct(presence: Presence, skill: str) -> bool:
    return "parent" in (presence.get(skill) or {})


def loop_level(presence: Presence, project: LoopProject) -> LoopLevel:
    return LoopLevel(
        looped=sum(carrier_count(presence, skill) == len(LINEAGE_ROLES) for skill in project.needed),
        direct=sum(is_direct(presence, skill) for skill in project.needed),
        carriers=sum(carrier_count(presence, skill) for skill in project.needed),
        nice=sum(is_direct(presence, skill) for skill in project.nice),
        stars=sum(own_stars(presence, skill) for skill in project.needed),
    )


def _skill_name(skill: str, names: Mapping[str, str]) -> str:
    return names.get(skill) or skill.replace("_", " ").title()


def _record_order(record: Mapping[str, Any]) -> tuple[int, int]:
    """Higher in-game score first, then the smaller trained id."""
    try:
        trained_id = int(record.get("trained_chara_id") or 0)
    except (TypeError, ValueError):
        trained_id = 0
    return int(record.get("rank_score") or 0), -trained_id


def loop_requirements(
    records: list[dict[str, Any]],
    presences: list[Presence],
    candidate_indices: Iterable[int],
    projects: list[LoopProject],
    names: Mapping[str, str],
    *,
    frontier_copies: int = 2,
    skill_carriers: int = 2,
    skill_carrier_scope: str = "character",
    rare_direct_carriers: int = 2,
) -> list[dict[str, Any]]:
    """Singleton portfolio requirements created by rules R1 to R3.

    R1 keeps each project's best lineages across the collection, R2 each
    character's best lineage and the best carriers of every needed skill, and
    R3 every direct carrier of a needed skill that few copies carry directly.

    ``skill_carrier_scope`` chooses where skill carriers are ranked:
    ``"character"`` (default, safest) keeps each character's best carrier,
    UmaLadder's approach; ``"box"`` keeps only the ``skill_carriers`` best of
    the whole collection and frees more copies.
    """
    indices = sorted(set(candidate_indices))
    requirements: list[dict[str, Any]] = []
    for project in projects:
        levels = {index: loop_level(presences[index], project) for index in indices}
        maximum = len(project.needed)

        def requirement(key: str, index: int, rule: str, label: str, **extra: Any) -> None:
            requirements.append({
                "key": f"loop:{project.key}:{key}",
                "kind": "loop_project",
                "rule": rule,
                "project_key": project.key,
                "project_label": project.label,
                "label": label,
                "level": levels[index].as_dict(maximum),
                "covered_by": {index},
                **extra,
            })

        eligible = [index for index in indices if levels[index].direct >= 1]
        project_skills = [_skill_name(skill, names) for skill in project.needed]

        def by_level(index: int) -> tuple:
            return (levels[index], _record_order(records[index]))

        # R1: best lineages of the whole collection.
        for ordinal, index in enumerate(
            sorted(eligible, key=by_level, reverse=True)[:max(0, frontier_copies)], 1
        ):
            level = levels[index]
            requirement(
                f"frontier:{ordinal}", index, "frontier",
                f"{project.label} · #{ordinal} {level.looped}/{level.direct}",
                ordinal=ordinal,
                project_skills=project_skills,
            )

        # R2: each character's best lineage (loop partners must be different
        # characters) and the collection's best carriers of every needed skill.
        by_character: dict[Any, list[int]] = {}
        for index in eligible:
            by_character.setdefault(records[index].get("chara_id"), []).append(index)
        for character, members in by_character.items():
            if character is None:
                continue
            best = max(members, key=by_level)
            level = levels[best]
            requirement(
                f"character:{character}", best, "character",
                f"{project.label} · {level.looped}/{level.direct}",
                chara_id=character,
                project_skills=project_skills,
            )
        if skill_carrier_scope == "character":
            # Each character with a loop lineage keeps its best carrier.
            pools = [
                (f"{character}:", [
                    index for index in indices
                    if records[index].get("chara_id") == character
                ], 1)
                for character in by_character if character is not None
            ]
        else:
            pools = [("", indices, max(0, skill_carriers))]
        for skill in project.needed:
            name = _skill_name(skill, names)
            for prefix, pool, limit in pools:
                carriers = sorted(
                    (index for index in pool if carrier_count(presences[index], skill) > 0),
                    key=lambda index: (
                        carrier_count(presences[index], skill),
                        own_stars(presences[index], skill),
                        by_level(index),
                    ),
                    reverse=True,
                )
                for ordinal, index in enumerate(carriers[:limit], 1):
                    requirement(
                        f"skill:{prefix}{skill}:{ordinal}", index, "skill",
                        f"{project.label} · {name} {carrier_count(presences[index], skill)}/3",
                        skill_key=skill,
                        skill_name=name,
                        carriers=carrier_count(presences[index], skill),
                        ordinal=ordinal,
                        scope=skill_carrier_scope,
                    )

        # R3: rare direct carriers.
        for skill in project.needed:
            direct_carriers = [index for index in indices if is_direct(presences[index], skill)]
            if not 0 < len(direct_carriers) <= rare_direct_carriers:
                continue
            name = _skill_name(skill, names)
            for index in direct_carriers:
                requirement(
                    f"rare:{skill}:{records[index].get('trained_chara_id')}", index, "rare",
                    f"{project.label} · {name} ({len(direct_carriers)})",
                    skill_key=skill,
                    skill_name=name,
                    direct_carrier_count=len(direct_carriers),
                )
    return requirements


def protected_skills(projects: Iterable[LoopProject]) -> list[str]:
    return list(dict.fromkeys(skill for project in projects for skill in project.needed))


def loop_deficits(
    candidate: Presence,
    replacement: Presence,
    skills: Iterable[str],
) -> list[dict[str, Any]]:
    """Needed skills where the replacement has fewer lineage carriers."""
    deficits = []
    for skill in skills:
        before = carrier_count(candidate, skill)
        after = carrier_count(replacement, skill)
        if before > after:
            deficits.append({"skill_key": skill, "before": before, "after": after})
    return deficits
