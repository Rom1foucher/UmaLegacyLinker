"""Shared, human-readable explanations for Transfer Helper rows and dialogs."""
from __future__ import annotations

import re
from typing import Any, Callable

from uma_legacy_linker.i18n import profile_label
from uma_legacy_linker.veteran_identity import format_rank_score

Translator = Callable[[str], str]


def format_role_label(role: dict[str, Any], t: Translator, language: str,
                      comparison_model: dict[str, Any] | None = None) -> str:
    """Render structured role axes and scope without leaking internal keys."""
    label = t("Parent") if role.get("role") == "parent" else t("Futur grand-parent")
    axes = [profile_label(axis, str(role[axis]), language)
            for axis in ("surface", "distance", "style") if role.get(axis)]
    parts = [label, *axes]
    scopes = {str(scope) for scope in (role.get("scopes") or []) if scope}
    contexts = (comparison_model or {}).get("contexts") or {}
    context_rows = [contexts.get(str(key), {}) for key in role.get("contexts") or []]
    scopes.update(str(item.get("scope")) for item in context_rows if item.get("scope"))
    course_keys = list(role.get("courses") or [])
    course_keys.extend(str(item.get("course_key")) for item in context_rows if item.get("course_key"))
    scope_labels = []
    if "permanent" in scopes:
        scope_labels.append(t("Permanent"))
    if "generic" in scopes:
        scope_labels.append(t("Générique"))
    if "upcoming_cm" in scopes:
        years = sorted({match.group(1) for value in course_keys
                        if (match := re.search(r"(?:cm|champions[_-]?meeting)[_-]?(20\d{2})", value, re.I))})
        scope_labels.append(t("CM") + (f" {years[-1]}" if years else ""))
    if "team_trials" in scopes:
        scope_labels.append(t("Team Trials"))
    parts.extend(scope for scope in scope_labels if scope not in parts)
    return " · ".join(parts)


def format_reason_label(row: dict[str, Any], t: Translator, language: str,
                        comparison_model: dict[str, Any] | None = None) -> str:
    """Return the same concise, localized rationale in lists and diagnostics."""
    reason = row.get("transfer_reason") or {}
    code = str(reason.get("code") or "")
    refs = list(reason.get("refs") or [])
    if code != "protected" and row.get("status") == "keep" and str(row.get("same_card_copy_count")) == "1":
        return t("Dernière copie")
    if code == "replaced_by":
        score = format_rank_score(refs[0].get("rank_score")) if refs else "—"
        return t("Remplacée par {score}").replace("{score}", score)
    if code == "covered_by":
        requirements = list(reason.get("covered_requirements") or [])
        if requirements and not reason.get("roles"):
            return t("{asset} aussi chez {score}").replace(
                "{asset}", str(requirements[0].get("label") or t("Atout"))).replace(
                "{score}", format_rank_score(refs[0].get("rank_score")) if refs else "—")
        scores = [format_rank_score(item.get("rank_score")) for item in refs[:2]]
        if scores:
            return t("Couverte par {score}").replace("{score}", " + ".join(scores))
        return t("Couverte")
    if code == "outclassed":
        return t("Jamais dans le top")
    if code == "holds_role":
        roles = reason.get("roles") or []
        if roles:
            role = roles[0]
            axes = [t("parent") if role.get("role") == "parent" else t("futur GP")]
            axes.extend(profile_label(axis, str(role[axis]), language)
                        for axis in ("surface", "distance") if role.get(axis))
            return t("Tient {subject}").replace("{subject}", " ".join(axes))
        return t("Tient un rôle")
    if code == "carries_asset":
        subject = str(reason.get("subject") or "")
        return (t("Porte {subject}").replace("{subject}", subject)
                if subject and len(subject.split()) <= 4 else t("Porte un atout"))
    if code == "loop_carrier":
        projects = reason.get("loop_projects") or []
        if projects:
            return loop_project_label(projects[0], t)
        return t("Porte une boucle")
    if code == "last_copy":
        return t("Dernière copie")
    if code == "protected":
        subject = str(reason.get("subject") or "")
        if subject == "locked_in_game":
            return t("Verrouillée")
        if subject == "memo_present":
            return t("Mémo en jeu")
        return t("Protégée")
    if code == "insufficient":
        return t("À vérifier — couverture insuffisante")
    return ""


def role_tooltip(role: dict[str, Any], t: Translator, language: str,
                 comparison_model: dict[str, Any] | None = None) -> str:
    """Show full course context labels without exposing opaque course keys."""
    contexts = (comparison_model or {}).get("contexts") or {}
    details = [str(contexts.get(str(key), {}).get("label") or "")
               for key in role.get("contexts") or []]
    details = list(dict.fromkeys(value for value in details if value))
    return chr(10).join([format_role_label(role, t, language, comparison_model), *details])


def loop_project_short_name(entry: dict[str, Any]) -> str:
    """"Late" from "Late · Late Surger"; user project names are kept whole."""
    return str(entry.get("project_label") or entry.get("project") or "").split(" · ")[0]


def loop_project_label(entry: dict[str, Any], t: Translator) -> str:
    """Short list label for a loop-project retention reason."""
    project = loop_project_short_name(entry)
    rule = entry.get("rule")
    if rule in {"skill", "rare"} and entry.get("skill_name"):
        return t("Loop {project} : {skill}").replace("{project}", project).replace(
            "{skill}", str(entry.get("skill_name")))
    return t("Loop {project} {looped}/{direct}").replace("{project}", project).replace(
        "{looped}", str(entry.get("looped") or 0)).replace("{direct}", str(entry.get("direct") or 0))


def loop_project_sentence(entry: dict[str, Any], t: Translator) -> str:
    """One explanatory sentence for the comparison panel."""
    project = loop_project_short_name(entry)
    looped, direct = entry.get("looped") or 0, entry.get("direct") or 0
    rule = entry.get("rule")
    if rule == "frontier":
        return t("Loop {project} : {ordinal}ᵉ meilleure lignée de la box ({looped} loopés, {direct} en propre).").format(
            project=project, ordinal=entry.get("ordinal") or 1, looped=looped, direct=direct)
    if rule == "character":
        return t("Loop {project} : meilleure lignée de ce personnage ({looped} loopés, {direct} en propre).").format(
            project=project, looped=looped, direct=direct)
    if rule == "skill":
        return t("Loop {project} : {ordinal}ᵉ meilleur porteur de {skill} de la box ({carriers}/3 porteurs).").format(
            project=project, ordinal=entry.get("ordinal") or 1, skill=entry.get("skill_name") or "",
            carriers=entry.get("carriers") or 0)
    if rule == "rare":
        return t("Loop {project} : {skill} n’est porté en propre que par {count} copie(s).").format(
            project=project, skill=entry.get("skill_name") or "", count=entry.get("direct_carrier_count") or 0)
    return loop_project_label(entry, t)


def loop_coverage_sentence(coverage: dict[str, Any] | None, t: Translator) -> str:
    """Who keeps this copy's loop when it is transferred, or what is lost."""
    if not coverage:
        return ""
    losses = coverage.get("losses") or []
    if losses:
        parts = [
            f"{loss.get('skill_name') or loss.get('skill_key')} {loss.get('before')}/3 → {loss.get('after')}/3"
            for loss in losses
        ]
        return t("Perte loop : {skills}.").format(skills=", ".join(parts))
    refs = coverage.get("covered_by") or []
    if refs:
        scores = " + ".join(format_rank_score(ref.get("rank_score")) for ref in refs)
        return t("Loop couvert par {scores}.").format(scores=scores)
    return ""
