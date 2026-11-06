from __future__ import annotations

import json
import re
import sqlite3
import unicodedata
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping

COURSE_CATEGORY_ORDER = {
    "champions_meeting_upcoming": 0,
    "league_of_heroes_upcoming": 0,
    "team_trials": 1,
    "champions_meeting_archive": 2,
    "league_of_heroes_archive": 2,
    "other": 3,
}


RACECOURSE_ALIASES = {
    # The Global MDB currently uses "Ohi" while several community datasets
    # and historical CM references use "Ooi". They designate the same track.
    "ooi": "ohi",
    "oi": "ohi",
}


def normalize_racecourse_name(value: object) -> str:
    """Return a comparison-friendly racecourse name.

    Track combobox labels include a numeric MDB id (for example
    ``Ohi (10009)``), while preset files usually contain only the venue name.
    The normalisation also handles the common Ooi/Ohi romanisation mismatch.
    """

    text = unicodedata.normalize("NFKD", str(value or ""))
    text = "".join(character for character in text if not unicodedata.combining(character))
    text = text.lower().strip()
    text = re.sub(r"\s*\(\d+\)\s*$", "", text)
    text = re.sub(r"\b(?:racecourse|racetrack|track)\b", "", text)
    normalized = re.sub(r"[^a-z0-9]+", "", text)
    return RACECOURSE_ALIASES.get(normalized, normalized)


def racecourse_names_match(left: object, right: object) -> bool:
    left_name = normalize_racecourse_name(left)
    right_name = normalize_racecourse_name(right)
    if not left_name or not right_name:
        return False
    return (
        left_name == right_name
        or left_name.startswith(right_name)
        or right_name.startswith(left_name)
    )


def resolve_course_overrides_path(
    configured_path: str | Path | None,
    bundled_path: str | Path | None,
) -> Path | None:
    """Resolve the active preset file, falling back from a stale saved path.

    Older versions persisted an absolute path to the bundled JSON. Moving or
    replacing the application made that path stale and left the preset list
    empty. A valid user-selected file still takes priority; otherwise the
    current bundled file is used.
    """

    if configured_path:
        configured = Path(configured_path).expanduser()
        try:
            if configured.is_file():
                return configured.resolve()
        except OSError:
            # A stale override on an unavailable volume must not block startup;
            # the bundled preset remains a valid fallback.
            pass
    if bundled_path:
        bundled = Path(bundled_path).expanduser()
        try:
            if bundled.is_file():
                return bundled.resolve()
        except OSError:
            pass
    return None


def load_course_preset_payload(path: str | Path | None) -> dict[str, Any]:
    if path is None:
        return {"metadata": {}, "courses": {}}
    preset_path = Path(path).expanduser()
    try:
        if not preset_path.is_file():
            return {"metadata": {}, "courses": {}}
        payload = json.loads(preset_path.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError):
        return {"metadata": {}, "courses": {}}
    if not isinstance(payload, dict):
        return {"metadata": {}, "courses": {}}
    courses = payload.get("courses")
    if not isinstance(courses, dict):
        payload["courses"] = {}
    return payload


def _cm_number(course_key: str, course: Mapping[str, Any]) -> int | None:
    sequence = course.get("sequence")
    try:
        if sequence is not None:
            return int(sequence)
    except (TypeError, ValueError):
        pass
    match = re.search(r"(?:^|_)cm(\d+)(?:_|$)", course_key.lower())
    return int(match.group(1)) if match else None


def course_preset_sort_key(item: tuple[str, Mapping[str, Any]]) -> tuple[int, int, str]:
    key, course = item
    explicit_order = course.get("display_order")
    try:
        if explicit_order is not None:
            return (-1, int(explicit_order), key.lower())
    except (TypeError, ValueError):
        pass

    category = str(course.get("category") or "other")
    category_order = COURSE_CATEGORY_ORDER.get(category, COURSE_CATEGORY_ORDER["other"])
    sequence = _cm_number(key, course)
    if category in {"champions_meeting_upcoming", "league_of_heroes_upcoming"}:
        try:
            moment = datetime.fromisoformat(str((course.get("global_event_window") or {})["start"]).replace("Z", "+00:00"))
            sequence_order = int(moment.timestamp()) if moment.tzinfo else 10**12
        except (ValueError, KeyError, TypeError):
            sequence_order = 10**12 + (sequence if sequence is not None else 9999)
    elif category == "champions_meeting_archive":
        # Most recent archived CM first.
        sequence_order = -(sequence if sequence is not None else 0)
    else:
        try:
            sequence_order = int(course.get("sequence") or 0)
        except (TypeError, ValueError):
            sequence_order = 0
    return (category_order, sequence_order, key.lower())


def ordered_course_presets(payload: Mapping[str, Any]) -> list[tuple[str, dict[str, Any]]]:
    courses = payload.get("courses") or {}
    if not isinstance(courses, Mapping):
        return []
    normalized = [
        (str(key), dict(value))
        for key, value in courses.items()
        if isinstance(value, Mapping)
    ]
    return sorted(normalized, key=course_preset_sort_key)


def upcoming_cm_presets(
    payload: Mapping[str, Any],
    master_path: str | Path | None = None,
    *,
    as_of: datetime | None = None,
    limit: int = 5,
) -> tuple[list[tuple[str, dict[str, Any]]], dict[str, Any]]:
    """Select the current and next CMs using the Global calendar, never JP dates.

    A fresh Global MDB often knows only the current event. Later numbered
    presets may provide sourced Global estimates or explicitly unknown dates. The legacy
    ``event_window`` field contains historical Japanese dates and is ignored.
    """
    moment = as_of or datetime.now(timezone.utc)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    now = moment.timestamp()
    schedule: dict[int, tuple[float, float]] = {}
    preparation_cutoffs: dict[int, float] = {}
    source = "unavailable"
    if master_path is not None:
        path = Path(master_path).expanduser().resolve()
        if path.is_file():
            with sqlite3.connect(path.as_uri() + "?mode=ro", uri=True) as connection:
                if connection.execute(
                    "SELECT 1 FROM sqlite_master WHERE type='table' AND name='champions_schedule'"
                ).fetchone():
                    schedule = {
                        int(number): (float(start), float(end))
                        for number, start, end in connection.execute(
                            "SELECT id, start_date, end_date FROM champions_schedule"
                        )
                        if float(end or 0) > 0
                    }
                    if schedule:
                        source = "master.champions_schedule"
                    if connection.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='champions_round_schedule'").fetchone():
                        columns = {row[1] for row in connection.execute('PRAGMA table_info(champions_round_schedule)')}
                        if {'champions_id', 'round', 'round_detail', 'end_date'} <= columns:
                            preparation_cutoffs = {
                                int(number): float(end) for number, end in connection.execute(
                                    'SELECT champions_id, end_date FROM champions_round_schedule WHERE round=3 AND round_detail=1')
                                if int(number) in schedule and schedule[int(number)][0] <= float(end or 0) <= schedule[int(number)][1]
                            }
    courses = [
        (key, course) for key, course in ordered_course_presets(payload)
        if str(course.get("category") or "").startswith("champions_meeting")
    ]
    schedule_details = {
        number: {"source": "master.champions_schedule", "status": "confirmed"}
        for number in schedule
    }
    # Explicit Global windows can be confirmed or estimated; the MDB wins.
    for key, course in courses:
        number = _cm_number(key, course)
        window = course.get("global_event_window") or {}
        if number is None or number in schedule or not isinstance(window, Mapping):
            continue
        try:
            start = datetime.fromisoformat(str(window["start"]).replace("Z", "+00:00"))
            end = datetime.fromisoformat(str(window["end"]).replace("Z", "+00:00"))
            if start.tzinfo is None or end.tzinfo is None or end < start:
                continue
            schedule[number] = (start.timestamp(), end.timestamp())
            schedule_details[number] = {
                "source": str(window.get("source") or "global_event_window"),
                "status": "estimated" if window.get("status") == "estimated" else "confirmed",
            }
            if source == "unavailable":
                source = "global_event_window"
        except (ValueError, TypeError, KeyError):
            continue
    latest_known = max(schedule, default=None)
    candidates: list[tuple[str, dict[str, Any]]] = []
    for key, course in sorted(courses, key=lambda item: (_cm_number(*item) or 9999, item[0])):
        number = _cm_number(key, course)
        window = schedule.get(number) if number is not None else None
        if window is not None:
            if preparation_cutoffs.get(number, window[1]) < now:
                continue
            state = "current" if window[0] <= now else "scheduled"
            if schedule_details[number]["status"] == "estimated":
                state = "estimated_" + state
        elif latest_known is not None:
            if number is None or number <= latest_known:
                continue
            state = "undated_after_latest_known"
        elif course.get("category") == "champions_meeting_upcoming":
            state = "legacy_category_unverified"
        else:
            continue
        selected = dict(course)
        selected["calendar_status"] = state
        selected["calendar_source"] = (schedule_details.get(number) or {}).get("source", "unavailable")
        if window is not None:
            selected["global_event_window"] = {
                "start": datetime.fromtimestamp(window[0], timezone.utc).isoformat(),
                "end": datetime.fromtimestamp(window[1], timezone.utc).isoformat(),
                **schedule_details[number],
            }
        if number in preparation_cutoffs:
            selected['preparation_cutoff_utc'] = datetime.fromtimestamp(preparation_cutoffs[number], timezone.utc).isoformat()
        candidates.append((key, selected))
    selected = candidates[:max(0, int(limit))]
    transitions = [value for start, end in schedule.values()
                   for value in (start, end + 1) if value > now]
    transitions += [value + 1 for value in preparation_cutoffs.values() if value + 1 > now]
    audit = {
        "as_of_utc": moment.astimezone(timezone.utc).isoformat(),
        "source": source,
        "latest_known_cm": max(
            (number for number, detail in schedule_details.items() if detail["status"] == "confirmed"),
            default=None,
        ),
        "latest_dated_cm": latest_known,
        "next_transition_utc": datetime.fromtimestamp(min(transitions), timezone.utc).isoformat()
            if selected and transitions else None,
        "selected": [
            {"key": key, "sequence": _cm_number(key, course),
             "status": course["calendar_status"],
             "source": course["calendar_source"],
             "global_event_window": course.get("global_event_window"),
             "preparation_cutoff_utc": course.get("preparation_cutoff_utc")}
            for key, course in selected
        ],
        "estimated_date_count": sum(
            course["calendar_status"].startswith("estimated_") for _, course in selected
        ),
        "unknown_date_count": sum(
            course["calendar_status"] in {"undated_after_latest_known", "legacy_category_unverified"}
            for _, course in selected
        ),
    }
    return selected, audit


def course_preset_label(course_key: str, course: Mapping[str, Any], language: str = "en") -> str:
    localized = course.get(f"label_{language}")
    if localized:
        return str(localized)
    label = course.get("label")
    return str(label or course_key)


def course_preset_conditions(course: Mapping[str, Any]) -> dict[str, Any]:
    """Return canonical static race conditions declared by a preset."""

    raw = course.get("conditions") or {}
    if not isinstance(raw, Mapping):
        return {}
    result: dict[str, Any] = {}
    for key in ("rotation", "season", "weather", "ground_condition", "track_id"):
        value = raw.get(key)
        if value is None or value == "":
            continue
        if isinstance(value, list):
            result[key] = [int(item) for item in value]
        else:
            result[key] = int(value)
    return result
