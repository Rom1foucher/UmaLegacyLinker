"""Refresh bundled Global CM and LoH dates from uma.moe's public timeline artifact."""
from __future__ import annotations

import argparse
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import gzip
import json
from pathlib import Path
import re
import urllib.request

TIMELINE_URL = "https://uma.moe/timeline"
MANIFEST_URL = "https://uma.moe/resources/manifest.json"
ROOT = Path(__file__).resolve().parents[1]


def _instant(value: str) -> datetime:
    result = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if result.tzinfo is None:
        raise ValueError("Calendar dates must include a timezone")
    return result.astimezone(timezone.utc)


def _jp_date(course: dict) -> str | None:
    value = (course.get("event_window") or {}).get("start")
    if not value:
        return None
    return datetime.strptime(value.replace("Sept", "Sep"), "%d %b %Y, %H:%M").date().isoformat()


def update_calendar(payload: dict, timeline: dict, *, as_of: datetime) -> tuple[dict, int]:
    """Match editions by source identity/JP date, never by repeated cup name."""
    result = deepcopy(payload)
    updated = 0
    counts = {"champions_meeting": 0, "league_of_heroes": 0}
    for key, course in result["courses"].items():
        category = str(course.get("category", ""))
        family = next((kind for kind in counts if category.startswith(kind)), None)
        if family is None:
            continue
        events = [event for event in timeline["events"] if event.get("type") == family]
        number = int(course["sequence"])
        jp_date = _jp_date(course)
        if course.get("timeline_event_id"):
            matches = [event for event in events if event["id"] == course["timeline_event_id"]]
        elif jp_date:
            matches = [event for event in events
                       if _instant(event["jp_release_date"]).date().isoformat() == jp_date]
        else:
            matches = [event for event in events if event["id"] == f"champions-meeting-{number - 1}"]
        if len(matches) != 1:
            raise ValueError(f"{key}: expected one timeline match, found {len(matches)}")
        event = matches[0]
        numbered = re.fullmatch(r"champions-meeting-(\d+)", event["id"])
        if numbered and int(numbered.group(1)) + 1 != number:
            raise ValueError(f"{key}: timeline edition does not match")
        start = _instant(event["global_release_date"])
        end_exclusive = _instant(event["estimated_end_date"])
        if end_exclusive <= start:
            raise ValueError(f"{key}: invalid event window")
        # The timeline's end is exclusive; the calendar reader uses inclusive ends.
        end = end_exclusive - timedelta(seconds=1)
        course["global_event_window"] = {
            "start": start.isoformat(), "end": end.isoformat(),
            "status": "confirmed" if event.get("is_confirmed") is True else "estimated",
            "source": TIMELINE_URL, "source_event_id": event["id"],
            "source_jp_start": event["jp_release_date"],
            "source_end_exclusive": end_exclusive.isoformat(),
            "checked_at_utc": as_of.astimezone(timezone.utc).isoformat(),
        }
        course["category"] = family + ("_archive" if end < as_of else "_upcoming")
        counts[family] += 1
        updated += 1
    result.setdefault("metadata", {})["global_calendar"] = {
        "source": TIMELINE_URL, "timeline_version": timeline.get("version"),
        "checked_at_utc": as_of.astimezone(timezone.utc).isoformat(),
        "updated_cm_count": counts["champions_meeting"],
        "updated_loh_count": counts["league_of_heroes"],
        "note": "Global MDB dates take precedence. Future uma.moe dates remain estimates; event_window retains historical JP dates.",
    }
    archives = sorted(int(course["sequence"]) for course in result["courses"].values()
                      if course.get("category") == "champions_meeting_archive")
    result["metadata"]["display_order"] = [
        "Current and next Global CM and LoH events (date order)",
        "Team Trials generic profiles",
        f"CM{archives[0]}-CM{archives[-1]} archive" if archives else "No archived CM",
    ]
    return result, updated


def download_timeline() -> dict:
    def read(url: str) -> bytes:
        request = urllib.request.Request(url, headers={"User-Agent": "UmaLegacyLinker calendar research"})
        with urllib.request.urlopen(request, timeout=30) as response:
            return response.read()
    manifest = json.loads(read(MANIFEST_URL))
    artifact = next(item for item in manifest["artifacts"] if item["name"] == "banner_timeline.json")
    path = artifact["path"]
    if not path.startswith("/resources/") or path.startswith("//"):
        raise ValueError("Unexpected timeline artifact path")
    data = read("https://uma.moe" + path)
    return json.loads(gzip.decompress(data) if data[:2] == b"\x1f\x8b" else data)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--timeline", type=Path, help="Use a previously downloaded timeline JSON")
    parser.add_argument("--presets", type=Path, default=ROOT / "resources/default_course_overrides.json")
    args = parser.parse_args()
    timeline = (json.loads(args.timeline.read_text(encoding="utf-8-sig"))
                if args.timeline else download_timeline())
    original = json.loads(args.presets.read_text(encoding="utf-8-sig"))
    updated, count = update_calendar(original, timeline, as_of=datetime.now(timezone.utc))
    args.presets.write_text(json.dumps(updated, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Updated {count} competitive event Global windows from {TIMELINE_URL}")


if __name__ == "__main__":
    main()
