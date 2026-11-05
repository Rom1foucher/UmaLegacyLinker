"""Decision-facing Transfer Helper data. No widgets or painting live here."""
from __future__ import annotations

from dataclasses import dataclass, field
from math import isfinite
import re
from typing import Any, Callable

from ui_qt.transfer_explanation import spark_duel
from ui_qt.transfer_reason_text import format_reason_label
from uma_legacy_linker.i18n import profile_label
from uma_legacy_linker.transfer_comparison import factor_inventory
from uma_legacy_linker.veteran_identity import format_rank_score

TRANSFER = {"safe_transfer", "recommended_transfer"}
Record = dict[str, Any]


@dataclass(frozen=True)
class SparkDifference:
    key: tuple
    name: str
    kind: str
    left: tuple[int, ...]
    right: tuple[int, ...]
    importance: float = 0
    pinned: bool = False
    presence: bool = False
    own: bool = False
    remaining_sources: tuple[str, ...] = ()

    @property
    def delta(self) -> int:
        return sum(self.right) - sum(self.left)


@dataclass
class Opponent:
    record: Record
    reason: str
    roles: list[Record] = field(default_factory=list)
    rows: list[SparkDifference] = field(default_factory=list)
    identical: int = 0
    omitted: list[SparkDifference] = field(default_factory=list)
    favorable_count: int = 0
    boundary: bool = False
    subtitle: str = ""
    mode: str = "parent"


@dataclass
class VersusModel:
    candidate: Record
    code: str
    title: str
    subtitle: str
    opponents: list[Opponent]
    extra_opponents: int = 0
    transferred: bool = False


def _number(value) -> float | None:
    try:
        number = float(value)
        return number if isfinite(number) else None
    except (TypeError, ValueError):
        return None


def _id(record) -> str:
    return str((record or {}).get("trained_chara_id") or "")


def _same_costume(a, b) -> bool:
    group = a.get("comparison_group")
    if group:
        return group == b.get("comparison_group")
    return bool(a.get("card_id")) and a.get("card_id") == b.get("card_id")


def _normal(value) -> str:
    return re.sub(r"[^a-z0-9]+", "", str(value).casefold())


def _groups(item, mode, own=False, presence=False) -> tuple[int, ...]:
    if mode == "grandparent" or own:
        values = [int(item.get("direct_stars") or 0)]
    else:
        values = [0, 0, 0]
        positions = {"self": 0, "candidate": 0, "parent": 0,
                     "grandparent_1": 1, "grandparent_2": 2}
        for name, stars in item.get("carriers") or []:
            if name in positions:
                values[positions[name]] += int(stars or 0)
    return tuple(int(value > 0) if presence else value for value in values)


def _primary(roles, reason):
    primary = reason.get("gap_role") or {}
    return sorted(roles, key=lambda row: (
        not (row.get("role") == primary.get("role")
             and primary.get("context_key") in
             [row.get("context_key"), *(row.get("contexts") or [])]),
        not row.get("held", False),
        _number(row.get("gap")) or 0,
    ))


def _cases(candidate, target, model, reason):
    """Use saved role evidence; strict replacements can predate roles serialization."""
    roles = list(reason.get("roles") or [])
    direct = (candidate.get("dominated_by") or {}).get("context_deltas") or []
    if direct and (reason.get("code") == "replaced_by" or reason.get("model_status") == "safe_transfer"):
        roles = []
        for row in direct:
            role, key = row.get("role"), row.get("context_key")
            left = candidate.get("comparison_profiles", {}).get(role, {}).get(key) or []
            right = target.get("comparison_profiles", {}).get(role, {}).get(key) or []
            allowed = (model.get("relevant_aces", {}).get(
                str(candidate.get("comparison_group") or ""), {}).get(role, {}).get(key))
            if allowed is None:
                allowed = range(min(len(left), len(right))) if "relevant_aces" not in model else []
            valid = [(float(right[i]) - float(left[i]), i)
                     for i in allowed if isinstance(i, int) and 0 <= i < min(len(left), len(right))
                     and _number(left[i]) is not None and _number(right[i]) is not None]
            if valid:
                _, index = min(valid)
                roles.append({**model.get("contexts", {}).get(key, {}), **row,
                              "ace_index": index, "contexts": [key]})
    elif reason.get("code") == "covered_by":
        matched = [row for row in roles if _id(row.get("holder")) == _id(target)]
        if not matched and roles:
            case, _ = _fallback_case(candidate, [target], model)
            matched = [case] if case else []
        roles = matched
    elif reason.get("code") in {"holds_role", "loop_carrier"}:
        roles = [row for row in roles if _id(
            row.get("other_holder") or row.get("challenger")) == _id(target)]
    return _primary(roles, reason)


def _fallback_case(candidate, peers, model):
    """Find the closest verified saved role, without making a case from rank score."""
    choices = []
    relevant = model.get("relevant_aces", {}).get(str(candidate.get("comparison_group") or ""), {})
    for role, contexts in (candidate.get("comparison_profiles") or {}).items():
        for key, scores in contexts.items():
            allowed = relevant.get(role, {}).get(key)
            if allowed is None:
                allowed = range(len(scores)) if "relevant_aces" not in model else []
            for index in allowed:
                if not isinstance(index, int) or not 0 <= index < len(scores):
                    continue
                left = _number(scores[index])
                if left is None:
                    continue
                for peer in peers:
                    values = peer.get("comparison_profiles", {}).get(role, {}).get(key) or []
                    right = _number(values[index]) if index < len(values) else None
                    if right is not None:
                        row = {**model.get("contexts", {}).get(key, {}),
                               "role": role, "context_key": key, "contexts": [key],
                               "ace_index": index, "score": left, "best": max(left, right),
                               "gap": max(0, right-left), "other_holder": peer, "holder": peer}
                        choices.append((max(0, right-left), -left, _id(peer), row, peer))
    return min(choices, key=lambda item: item[:3])[3:] if choices else (None, None)



def _peer_case(candidate, target, records, model, reason, tolerance=1.0, portfolio=False):
    """Choose one recorded case shared by the sentence and the Spark comparison."""
    group = [r for r in records if _same_costume(candidate, r)]
    retained = [r for r in group if _id(r) != _id(candidate) and r.get("status") not in TRANSFER]
    primary = reason.get("gap_role") or {}
    relevant = model.get("relevant_aces", {}).get(str(candidate.get("comparison_group") or ""), {})
    choices = []
    for role, contexts in (candidate.get("comparison_profiles") or {}).items():
        for key, scores in contexts.items():
            allowed = relevant.get(role, {}).get(key)
            if allowed is None:
                allowed = range(len(scores)) if "relevant_aces" not in model else []
            for index in allowed:
                if not isinstance(index, int) or not 0 <= index < len(scores):
                    continue
                left = _number(scores[index])
                if left is None:
                    continue
                def value(record):
                    values = record.get("comparison_profiles", {}).get(role, {}).get(key) or []
                    return _number(values[index]) if index < len(values) else None
                available = [(value(r), r) for r in retained if value(r) is not None]
                if portfolio:
                    if not available:
                        continue
                    right, peer = max(available, key=lambda pair: pair[0])
                else:
                    peer, right = target, value(target)
                    if right is None:
                        continue
                best = max((value(r) for r in group if value(r) is not None), default=left)
                if not portfolio and reason.get("code") == "covered_by":
                    if left < best-tolerance-1e-6 or right < best-tolerance-1e-6:
                        continue
                row = {**model.get("contexts", {}).get(key, {}),
                       "role": role, "context_key": key, "contexts": [key],
                       "ace_index": index, "score": left, "best": best,
                       "gap": max(0, best-left), "counterpart_score": right,
                       "holder": peer, "other_holder": peer}
                preferred = not (role == primary.get("role") and key == primary.get("context_key"))
                order = ((right-left, -left) if portfolio
                         else (right-left, preferred, -left))
                choices.append((order, row, peer))
    if not choices:
        return None, None
    _, case, peer = min(choices, key=lambda item: item[0])
    return case, peer


def _recorded_case(candidate, target, case, model):
    role, key, index = case.get("role"), case.get("context_key"), case.get("ace_index")
    left = candidate.get("comparison_profiles", {}).get(role, {}).get(key) or []
    right = target.get("comparison_profiles", {}).get(role, {}).get(key) or []
    if not isinstance(index, int) or not 0 <= index < min(len(left), len(right)):
        return None
    l, r = _number(left[index]), _number(right[index])
    if l is None or r is None:
        return None
    return {**model.get("contexts", {}).get(key, {}), **case,
            "score": l, "counterpart_score": r}

def _pins(candidate, reason, settings):
    code = reason.get("code")
    loop = code == "loop_carrier"
    requirements = (candidate.get("portfolio_required_for") or []) if code in {
        "carries_asset", "loop_carrier"} else reason.get("covered_requirements") or []
    names = []
    packages = reason.get("loop_packages") or []
    preset = packages[0].get("preset") if packages else None
    for item in requirements:
        kind = str(item.get("kind") or "")
        if kind in {"identity", "performance"} or (loop and not kind.startswith("loop_")):
            continue
        if loop and kind == "loop_preset" and preset and item.get("preset_key") != preset:
            continue
        names.append(item.get("skill_name") or item.get("skill_key") or item.get("label") or "")
        for skill in item.get("package_skills") or []:
            names.append((skill.get("name") or skill.get("key") or "")
                         if isinstance(skill, dict) else skill)
    if loop and not packages:
        names.extend(item.get("label", "") for key in ("loop_skills", "loop_floors")
                     for item in reason.get(key) or [])
    if code == "carries_asset":
        names.append(reason.get("subject") or "")
    clean = []
    for name in names:
        name = re.sub(r"^\d+\s*[★☆]\s*", "", str(name))
        name = re.sub(r"^(?:skill|white|blue|pink|loop|boucle|seule source|meilleur porteur)\s*[:·]?\s+",
                      "", name, flags=re.I)
        name = re.sub(r"\s*\(\d/3\)$", "", name)
        if _normal(name):
            clean.append(_normal(name))
    return clean, loop


def _differences(candidate, target, cases, model, reason, settings):
    names, loop = _pins(candidate, reason, settings)
    unscoped_lineage = (
        not cases and not reason.get("roles")
        and reason.get("code") in {"covered_by", "outclassed"}
    )
    mode = ("parent" if loop or unscoped_lineage
            or any(row.get("role") == "parent" for row in cases) else "grandparent")
    asset_only = bool(names) and not loop and (
        reason.get("code") == "carries_asset" or not cases)
    inventories = [factor_inventory(record, mode) for record in (candidate, target)]
    if unscoped_lineage:
        # There is no role model to assign value to Whites. Show the raw
        # lineage inventory so the user can inspect what differs themselves.
        rows, identical = [], 0
        for key in sorted(set(inventories[0]) | set(inventories[1])):
            left, right = [inventory.get(key, {}) for inventory in inventories]
            name = str(left.get("name") or right.get("name") or key[1])
            pinned = _normal(name) in names
            if key[0] not in {"white_skill", "white_race", "scenario"} and not pinned:
                continue
            l, r = [_groups(item, mode, own=pinned) for item in (left, right)]
            if l == r:
                if pinned:
                    rows.append(SparkDifference(key, name, str(key[0]), l, r,
                                                pinned=True, own=True))
                    continue
                identical += 1
                continue
            rows.append(SparkDifference(key, name, str(key[0]), l, r,
                                        pinned=pinned, own=pinned))
        return rows, identical, mode
    weighted = {}
    seen_cases = set()
    for case in cases:
        role, key, index = case.get("role"), case.get("context_key"), case.get("ace_index")
        signature = (role, key)
        if signature in seen_cases or index is None:
            continue
        seen_cases.add(signature)
        result = spark_duel(candidate, target, model, key, index, role)
        if not result.get("available"):
            continue
        for item in result.get("all_factors") or result.get("factors") or []:
            if item.get("is_inactive") or not (_number(item.get("priority")) or 0) > 0:
                continue
            identity = tuple(item["key"])
            weight = float(item["priority"]) / max(
                1, int(item.get("left_stars") or 0), int(item.get("right_stars") or 0))
            weighted[identity] = max(weighted.get(identity, 0), weight)
    rows, identical = [], 0
    for key in sorted(set(inventories[0]) | set(inventories[1])):
        left, right = [inventory.get(key, {}) for inventory in inventories]
        name = str(left.get("name") or right.get("name") or key[1])
        normalized = _normal(name)
        pinned = normalized in names
        if loop and key[0] != "white_skill":
            continue
        if asset_only or loop:
            if not pinned:
                continue
        elif key not in weighted and not pinned:
            continue
        own = asset_only or (pinned and not loop and reason.get("code") == "carries_asset")
        l, r = [_groups(item, mode, own, loop) for item in (left, right)]
        if sum(l) == sum(r) and not pinned:
            identical += 1
            continue
        rows.append(SparkDifference(
            key, name, str(key[0]), l, r, weighted.get(key, 0) * abs(sum(r)-sum(l)),
            pinned, loop, own))
    return rows, identical, mode


def role_summary(role, t, language):
    parts = [t("Parent") if role.get("role") == "parent" else t("Futur grand-parent")]
    parts.extend(profile_label(axis, str(role[axis]), language)
                 for axis in ("surface", "distance", "style") if role.get(axis))
    return ", ".join(parts)


def versus_model(candidate, records, comparison_model, settings, t: Callable, language):
    reason = candidate.get("transfer_reason") or {}
    code = str(reason.get("code") or "insufficient")
    transfer = candidate.get("status") in TRANSFER
    peers = [row for row in records if _id(row) != _id(candidate) and _same_costume(candidate, row)]
    retained = [row for row in peers if row.get("selected_in_portfolio")
                or row.get("status") in {"keep", "protected"}]
    roles = _primary(list(reason.get("roles") or []), reason)
    roleless_kept = (candidate.get("status") in {"keep", "protected"}
                     and code != "last_copy" and not roles and bool(peers))
    by_id = {_id(row): row for row in records}
    targets = []
    def add(reference):
        record = by_id.get(_id(reference))
        if record and _id(record) != _id(candidate) and all(_id(record) != _id(r) for r in targets):
            targets.append(record)
    for reference in reason.get("refs") or []:
        add(reference)
    if not targets:
        add(candidate.get("dominated_by"))
    if code in {"holds_role", "loop_carrier", "carries_asset"} and roles:
        targets = []
        add(roles[0].get("other_holder") or roles[0].get("challenger"))
    if not targets and code != "last_copy":
        for role in roles:
            add(role.get("holder"))
    if not targets and roleless_kept and peers:
        add(max(peers, key=lambda row: (
            bool(row.get("selected_in_portfolio")),
            _number(row.get("rank_score")) or 0,
        )))
    fallback = None
    if code == "outclassed":
        fallback, target = (_peer_case(candidate, None, records, comparison_model, reason, portfolio=True)
                            if roles else (None, None))
        targets = []
        add(target)
        if not targets and retained and not roles:
            # Role-less costumes still have a meaningful collection comparison.
            # Use the portfolio solver's kept copy rather than leaving the
            # dialog empty or inventing a role-score opponent.
            add(max(retained, key=lambda row: (
                bool(row.get("selected_in_portfolio")),
                _number(row.get("rank_score")) or 0,
            )))
    if not targets and code in {"carries_asset", "loop_carrier", "covered_by"} and retained:
        add(max(retained, key=lambda row: _number(row.get("rank_score")) or 0))
    if code in {"holds_role", "carries_asset", "loop_carrier"}:
        targets = targets[:1]
    title = format_reason_label(candidate, t, language, comparison_model)
    # A strict `replaced_by` verdict must keep its replacement title even if
    # the report has no role detail to display.
    no_role_transfer = transfer and not roles and not fallback and code != "replaced_by"
    no_role_kept = roleless_kept
    if no_role_transfer:
        title = t("Une copie de ce costume suffit")
    elif no_role_kept:
        title = t("Copie gardée pour le costume")
    if code == "outclassed" and fallback:
        tolerance_value = _number(settings.get("portfolio_regret_tolerance"))
        tolerance = max(0, tolerance_value if tolerance_value is not None else 1.0)
        if (_number(fallback.get("gap")) is not None
                and _number(fallback.get("gap")) <= tolerance):
            title = t("Couverture limite")
    subtitle = ""
    if code == "last_copy":
        subtitle = t("Dernière copie de ce costume.")
    elif code == "insufficient":
        subtitle = t("Couverture incomplète dans ce rapport.")
    elif code == "protected":
        subtitle = t("Cette copie est protégée en jeu.")
    elif code == "carries_asset":
        subtitle = t("Seule copie gardée avec {asset}.").format(asset=reason.get("subject") or t("cet atout"))
    if not peers and code not in {"protected", "insufficient"} and candidate.get("status") == "keep":
        subtitle = t("Seule copie de ce costume dans la collection.")
    opponents = []
    for target in targets[:3]:
        cases = _cases(candidate, target, comparison_model, reason)
        tolerance_value = _number(settings.get("portfolio_regret_tolerance"))
        tolerance = max(0, tolerance_value if tolerance_value is not None else 1.0)
        if fallback:
            cases = [fallback]
        elif code == "covered_by" and not reason.get("covered_requirements"):
            case, _ = _peer_case(candidate, target, records, comparison_model, reason, tolerance)
            cases = [case] if case else cases
        cases = [_recorded_case(candidate, target, case, comparison_model) for case in cases]
        cases = [case for case in cases if case is not None][:1]
        rows, identical, mode = _differences(candidate, target, cases, comparison_model, reason, settings)
        if transfer:
            completed_rows = []
            for row in rows:
                sources = []
                if row.kind in {"white_skill", "white_race", "scenario"}:
                    for other in records:
                        if (_id(other) == _id(candidate)
                                or other.get("status") in TRANSFER):
                            continue
                        if other.get("selected_in_portfolio") or other.get("status") in {"keep", "protected"}:
                            item = factor_inventory(other, "parent").get(row.key) or {}
                            if int(item.get("stars") or 0) > 0:
                                sources.append(format_rank_score(other.get("rank_score")))
                completed_rows.append(SparkDifference(
                    row.key, row.name, row.kind, row.left, row.right,
                    row.importance, row.pinned, row.presence, row.own,
                    tuple(dict.fromkeys(sources))))
            rows = completed_rows
        # Preserve an explicit view of a disappearing direct White Spark, even at zero profile weight.
        if transfer and cases:
            survivors = [r for r in records if r.get("status") not in TRANSFER]
            available_names = {_normal(item.get("name")) for record in survivors
                               for item in factor_inventory(record, "grandparent").values()
                               if item.get("type") == "white_skill" and item.get("stars", 0) > 0}
            target_own = factor_inventory(target, "grandparent")
            for identity, item in factor_inventory(candidate, "grandparent").items():
                if (item.get("type") != "white_skill" or item.get("stars", 0) < 3
                        or _normal(item.get("name")) in available_names):
                    continue
                rows = [row for row in rows if row.key != identity]
                rows.append(SparkDifference(identity, str(item["name"]), "white_skill",
                            (int(item["stars"]),),
                            (int(target_own.get(identity, {}).get("stars") or 0),),
                            pinned=True, own=True))
        # Explain the recommendation first, then show its concessions.
        sign = 1 if transfer or code == "protected" else -1
        order = lambda row: (not row.pinned, -row.importance, row.name.casefold())
        favorable = sorted([row for row in rows if row.delta * sign > 0 or (row.pinned and row.delta == 0)], key=order)
        concessions = sorted([row for row in rows if row.delta * sign < 0], key=order)
        # Keep a larger, still bounded set for the lineage comparison panel.
        # The panel presents the most valuable Whites first, then summarizes
        # the remainder instead of silently dropping them.
        shown_f, shown_c = favorable[:5], concessions[:3]
        visible = shown_f + shown_c
        omitted = [row for row in rows if row not in visible]
        pair_delta = (cases[0]["counterpart_score"] - cases[0]["score"]) if cases else None
        regret_tolerance = max(0, _number(settings.get("portfolio_regret_tolerance")) or 1.0)
        boundary = (code == "covered_by" and pair_delta is not None
                    and pair_delta < -1e-5 and abs(pair_delta) <= regret_tolerance)
        score = format_rank_score(target.get("rank_score"))
        sub = subtitle
        if code == "replaced_by":
            sub = t("{score} fait au moins aussi bien sur tous ses rôles. Le cas affiché est le plus serré.").format(score=score)
        elif code == "covered_by":
            sub = t("Chaque copie reprend une partie de ses rôles.")
            if reason.get("covered_requirements") and not cases:
                asset = reason["covered_requirements"][0].get("label") or t("cet atout")
                held_roles = [
                    role for role in (target.get("transfer_reason") or {}).get("roles") or []
                    if role.get("held", True)
                ]
                template = ("Son atout {asset} est aussi porté par {score}, qui tient en plus {count} rôle."
                            if len(held_roles) == 1 else
                            "Son atout {asset} est aussi porté par {score}, qui tient en plus {count} rôles.")
                detail = (t(template).format(asset=asset, score=score, count=len(held_roles))
                          if held_roles else t("Son atout {asset} est aussi porté par {score}.")
                          .format(asset=asset, score=score))
                sub = detail
            elif cases:
                sub = t("Chaque copie reprend une partie de ses rôles. Ici, {name} reprend : {role}.").format(
                    name=format_rank_score(target.get("rank_score")),
                    role=role_summary(cases[0], t, language))
            if boundary:
                value = f"{-pair_delta:.1f}"
                if language == "fr":
                    value = value.replace(".", ",")
                limit_value = max(0, _number(settings.get("portfolio_regret_tolerance")) or 1.0)
                limit = f"{limit_value:.1f}"
                if language == "fr":
                    limit = limit.replace(".", ",")
                sub = t("Quasi équivalentes ici ({gap} pts, tolérance {limit}). {score} reste pour ce rôle.").format(
                    gap=value, limit=limit, score=score)
                title = t("Couverte par {score} · limite").format(score=score)
        elif code == "outclassed":
            gap = pair_delta
            tolerance_value = _number(settings.get("portfolio_regret_tolerance"))
            tolerance = max(0, tolerance_value if tolerance_value is not None else 1.0)
            measured_gap = _number(cases[0].get("gap")) if cases else gap
            if measured_gap is not None and measured_gap <= tolerance:
                value = f"{measured_gap:.1f}".replace(".", ",") if language == "fr" else f"{measured_gap:.1f}"
                limit = f"{tolerance:.1f}".replace(".", ",") if language == "fr" else f"{tolerance:.1f}"
                sub = t("Écart de {gap} pt, dans la tolérance de {limit} pt pour le rôle montré.").format(
                    gap=value, limit=limit)
                title = t("Couverte par {score} · limite").format(score=score)
            elif gap is not None and gap >= 1:
                value = f"{gap:.1f}".replace(".", ",") if language == "fr" else f"{gap:.1f}"
                sub = t("À {gap} pts de {score} sur le rôle montré.").format(gap=value, score=score)
            else:
                sub = t("La copie gardée fait mieux sur son meilleur rôle.")
            if no_role_transfer and targets:
                kept = targets[0]
                costume = str(candidate.get("card_name") or candidate.get("uma_name") or t("ce costume"))
                match = re.match(r"\[([^\]]+)\]", costume)
                costume = match.group(1) if match else costume
                sub = t("{costume} n’est compétitive dans aucun rôle de ta collection : on garde {score} pour le costume.").format(
                    costume=costume, score=format_rank_score(kept.get("rank_score")))
        elif code == "holds_role" and cases:
            sub = t("Elle préserve un rôle que l’autre copie ne couvre pas.")
        elif code == "protected":
            sub = t("Sans la protection : remplacée par {score}.").format(score=score)
        elif code == "loop_carrier":
            sub = t("Les pastilles comptent les porteurs du skill dans chaque branche.")
            packages = reason.get("loop_packages") or []
            if packages:
                package = packages[0]
                sub = t("Branche {preset} : {count} présences sur {maximum}.").format(
                    preset=str(package.get("preset") or "").title(), count=package.get("score", 0),
                    maximum=package.get("maximum", 0))
            else:
                skills = reason.get("loop_floors") or reason.get("loop_skills") or []
                if skills:
                    skill = skills[0]
                    template = ("Seule source de {skill} dans la collection." if skill.get("sole_source")
                                else "Préserve {skill} dans sa branche.")
                    sub = t(template).format(skill=skill.get("label") or skill.get("skill_name") or "")
        if no_role_kept:
            costume = str(candidate.get("card_name") or candidate.get("uma_name") or t("Cette copie"))
            match = re.match(r"\[([^\]]+)\]", costume)
            costume = match.group(1) if match else costume
            sub = t("{costume} n’est compétitive dans aucun rôle de ta collection : une copie suffit, c’est celle-ci.").format(
                costume=costume)
        opponents.append(Opponent(target, format_reason_label(
            target, t, language, comparison_model), cases, visible, identical,
            omitted, len(shown_f), boundary, sub, mode))
    if not opponents and code not in {"last_copy", "protected", "insufficient", "carries_asset"}:
        subtitle = t("Aucun rôle compétitif retenu pour ce costume dans ce rapport.")
        if code == "outclassed":
            title = t("Aucun rôle compétitif retenu")
    return VersusModel(candidate, code, title, subtitle, opponents,
                       max(0, len(targets)-3), transfer)
