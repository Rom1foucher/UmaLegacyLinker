"""Select CM and LoH editions together, with explicit calendar provenance."""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
import sqlite3
from typing import Any, Mapping

from uma_legacy_linker.course_presets import ordered_course_presets, upcoming_cm_presets

COMPETITIVE_SCOPE_VERSION = 1


def _window(course: Mapping[str, Any]) -> tuple[float, float] | None:
    raw = course.get("global_event_window") or {}
    try:
        start = datetime.fromisoformat(str(raw["start"]).replace("Z", "+00:00"))
        end = datetime.fromisoformat(str(raw["end"]).replace("Z", "+00:00"))
        if start.tzinfo is None or end.tzinfo is None or end < start:
            return None
        return start.timestamp(), end.timestamp()
    except (ValueError, TypeError, KeyError):
        return None


def upcoming_loh_presets(
    payload: Mapping[str, Any], master_path: str | Path | None = None, *,
    as_of: datetime | None = None,
) -> tuple[list[tuple[str, dict[str, Any]]], dict[str, Any]]:
    moment = as_of or datetime.now(timezone.utc)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    now = moment.timestamp()
    schedule: dict[int, tuple[float, float]] = {}
    if master_path is not None:
        path = Path(master_path).expanduser().resolve()
        if path.is_file():
            with sqlite3.connect(path.as_uri() + "?mode=ro", uri=True) as connection:
                columns = {row[1] for row in connection.execute("PRAGMA table_info(heroes_data)")}
                if {"heroes_id", "start_date", "end_date"} <= columns:
                    schedule = {
                        int(number): (float(start), float(end))
                        for number, start, end in connection.execute(
                            "SELECT heroes_id, start_date, end_date FROM heroes_data"
                        ) if float(start or 0) > 0 and float(end or 0) >= float(start)
                    }
    selected = []
    transitions = []
    for key, original in ordered_course_presets(payload):
        if not str(original.get("category") or "").startswith("league_of_heroes"):
            continue
        course = dict(original)
        try:
            sequence = int(course.get("sequence"))
        except (ValueError, TypeError):
            sequence = None
        window = schedule.get(sequence)
        raw = course.get("global_event_window") or {}
        confirmed = window is not None
        source = "master.heroes_data" if confirmed else str(raw.get("source") or "unavailable")
        if window is None:
            window = _window(course)
            confirmed = raw.get("status") != "estimated"
        if window is None:
            if course.get("category") != "league_of_heroes_upcoming":
                continue
            state = "undated"
        else:
            transitions.extend(value for value in (window[0], window[1] + 1) if value > now)
            if window[1] < now:
                continue
            state = "current" if window[0] <= now else "scheduled"
            if not confirmed:
                state = "estimated_" + state
            course["global_event_window"] = {
                "start": datetime.fromtimestamp(window[0], timezone.utc).isoformat(),
                "end": datetime.fromtimestamp(window[1], timezone.utc).isoformat(),
                "status": "confirmed" if confirmed else "estimated", "source": source,
            }
        course["calendar_status"] = state
        course["calendar_source"] = source
        selected.append((key, course))
    return selected, {"transitions": transitions}


def upcoming_competitive_presets(
    payload: Mapping[str, Any], master_path: str | Path | None = None, *,
    as_of: datetime | None = None, limit: int = 5,
) -> tuple[list[tuple[str, dict[str, Any]]], dict[str, Any]]:
    """Apply one event limit after merging both families chronologically."""
    moment = as_of or datetime.now(timezone.utc)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    cms, cm_audit = upcoming_cm_presets(
        payload, master_path, as_of=moment, limit=len(payload.get("courses") or {}),
    )
    lohs, loh_audit = upcoming_loh_presets(payload, master_path, as_of=moment)
    def order(item):
        window = _window(item[1])
        return (window[0] if window else float("inf"), int(item[1].get("sequence") or 0), item[0])
    selected = sorted([*cms, *lohs], key=order)[:max(0, int(limit))]
    transitions = list(loh_audit["transitions"])
    if cm_audit.get("next_transition_utc"):
        transitions.append(datetime.fromisoformat(cm_audit["next_transition_utc"]).timestamp())
    audit = {
        "scope_version": COMPETITIVE_SCOPE_VERSION,
        "as_of_utc": moment.astimezone(timezone.utc).isoformat(),
        "source": "global_competitive_calendar",
        "next_transition_utc": datetime.fromtimestamp(min(transitions), timezone.utc).isoformat()
            if selected and transitions else None,
        "selected": [{
            "key": key, "sequence": course.get("sequence"),
            "kind": "loh" if str(course.get("category")).startswith("league_of_heroes") else "cm",
            "status": course["calendar_status"], "source": course["calendar_source"],
            "global_event_window": course.get("global_event_window"),
            "preparation_cutoff_utc": course.get("preparation_cutoff_utc"),
        } for key, course in selected],
        "estimated_date_count": sum(course["calendar_status"].startswith("estimated_") for _, course in selected),
        "unknown_date_count": sum(_window(course) is None for _, course in selected),
    }
    return selected, audit
