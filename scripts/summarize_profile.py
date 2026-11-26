"""Rank the events of an ``ULL_PROFILE`` log (see ui_qt/profiling.py).

Usage: python scripts/summarize_profile.py [path/to/ull_profile.log]
"""

from __future__ import annotations

import os
import sys
from collections import defaultdict
from pathlib import Path

BUDGETS_MS = {
    "page": 300.0,
    "ui": 150.0,
    "freeze": 150.0,
}


def default_log() -> Path:
    root = Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming"))
    return root / "UmaLegacyLinker" / "ull_profile.log"


def parse(path: Path):
    sessions: list[list[dict[str, object]]] = []
    for raw in path.read_text(encoding="utf-8").splitlines():
        parts = raw.split("\t")
        if len(parts) < 3:
            continue
        category, name = parts[1].strip(), parts[2]
        if category == "session" and name == "start":
            sessions.append([])
        if not sessions:
            sessions.append([])
        elapsed = None
        fields: dict[str, str] = {}
        for part in parts[3:]:
            if elapsed is None and part.endswith("ms") and "=" not in part:
                try:
                    elapsed = float(part[:-2])
                    continue
                except ValueError:
                    pass
            key, _, value = part.partition("=")
            fields[key] = value
        sessions[-1].append(
            {"category": category, "name": name, "ms": elapsed, "fields": fields}
        )
    return sessions


def main() -> int:
    path = Path(sys.argv[1]) if len(sys.argv) > 1 else default_log()
    if not path.is_file():
        print(f"No profile log at {path}")
        return 1
    for index, events in enumerate(parse(path), 1):
        header = next((e for e in events if e["name"] == "start"), None)
        fields = header["fields"] if header else {}
        print(
            f"\n=== Session {index} · frozen={fields.get('frozen', '?')} "
            f"· python={fields.get('python', '?')} · qpa={fields.get('qpa', '') or 'default'}"
        )
        startup = [e for e in events if e["category"] == "startup" and e["ms"] is not None]
        if startup:
            print("Startup phases:")
            for event in startup:
                print(f"  {event['ms']:8.1f} ms  {event['name']}")
        slow: dict[str, list[float]] = defaultdict(list)
        for event in events:
            budget = BUDGETS_MS.get(str(event["category"]))
            if budget is None or event["ms"] is None or event["ms"] < budget:
                continue
            slow[f"{event['category']}: {event['name']}"].append(float(event["ms"]))
        if slow:
            print("Over budget (page 300 ms, ui/freeze 150 ms), worst first:")
            for label, values in sorted(slow.items(), key=lambda item: -max(item[1])):
                print(f"  {max(values):8.1f} ms  x{len(values):<3} {label}")
        freezes = [e for e in events if e["category"] == "freeze"]
        if freezes:
            print("Freeze stacks:")
            for event in sorted(freezes, key=lambda e: -float(e["ms"] or 0))[:15]:
                print(f"  {event['ms']:8.1f} ms  [{event['name']}]")
                for stack in str(event["fields"].get("stacks", "")).split(" || "):
                    print(f"      {stack}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
