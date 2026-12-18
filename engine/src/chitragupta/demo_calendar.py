"""A canned calendar for demos and marketing screenshots: when CHITRAGUPTA_DEMO=1 and <home>/demo-calendar.json
exists, the calendar commands read it instead of Google. Never used otherwise.

demo-calendar.json: {"accounts": ["ananya@example.com"],
                     "calendars": {"<account>": [{"id", "name", "color", "primary", "enabled"}]},
                     "events": [<the same shape as gcal.parse_event plus account/calendar/calendar_name/color,
                                 and optionally project_path to pin the project>]}
"""

import datetime as dt
import json
import os
from pathlib import Path

DEMO_FILE = "demo-calendar.json"


def active(home: Path) -> dict | None:
    if os.environ.get("CHITRAGUPTA_DEMO") != "1" or not (home / DEMO_FILE).exists():
        return None
    return json.loads((home / DEMO_FILE).read_text(encoding="utf-8"))


def status(demo: dict) -> dict:
    accounts = demo.get("accounts", [])
    return {"client": True, "connected": bool(accounts), "account": accounts[0] if accounts else None, "accounts": accounts}


def calendar_list(demo: dict) -> list[dict]:
    return [{"account": a, "calendars": demo.get("calendars", {}).get(a, []), "error": None} for a in demo.get("accounts", [])]


def _start(event: dict) -> dt.datetime:
    value = dt.datetime.fromisoformat(event["start"])
    return value if value.tzinfo else value.astimezone()


def between(demo: dict, start: dt.datetime, end: dt.datetime) -> list[dict]:
    return sorted((e for e in demo.get("events", []) if start <= _start(e) < end), key=_start)


def with_pinned_projects(home: Path, events: list[dict]) -> list[dict]:
    """The usual project guess, except where the demo pins a project."""
    from chitragupta import gcal
    from chitragupta.home import load_registry

    names = {str(p.path): p.name for p in load_registry(home)}
    out = []
    for event in gcal.with_projects(home, events):
        pinned = event.get("pin_project")
        if pinned and pinned in names:
            event = {**event, "project_path": pinned, "project": names[pinned], "match": "series", "ignored": False}
        out.append(event)
    return out
