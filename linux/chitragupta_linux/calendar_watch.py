"""Which calendar meetings to offer to record, and when: the same rule as the Mac app's CalendarWatcher.swift.

A meeting with a Meet link (not all-day, not one you declined or said "don't ask" about) is offered once, from a
minute before it starts until ten minutes after. A rescheduled meeting (same id, new start) is offered again.
"""

import datetime as dt

LEAD_S = 60
LATE_S = 10 * 60
REFRESH_S = 5 * 60


def _start(event: dict) -> dt.datetime | None:
    try:
        return dt.datetime.fromisoformat(event["start"]) if event.get("start") and not event.get("all_day") else None
    except ValueError:
        return None


def key(event: dict) -> str:
    return f"{event['id']}@{event.get('start')}"


def due_prompts(events: list[dict], now: dt.datetime, prompted: set[str]) -> list[dict]:
    """Events to offer now (marks them prompted so each is offered once)."""
    out = []
    for event in events:
        start = _start(event)
        if (start is None or not event.get("meet_code") or event.get("ignored")
                or event.get("my_response") == "declined" or key(event) in prompted):
            continue
        until = (start - now).total_seconds()
        if -LATE_S <= until <= LEAD_S:
            prompted.add(key(event))
            out.append(event)
    return out


def notification_text(event: dict) -> tuple[str, str]:
    """Title and body for the desktop notification."""
    people = ", ".join(event.get("attendees", [])[:3])
    where = f"In {event['project']}" if event.get("project") else "You'll pick the project"
    return f"Record “{event['title']}”?", " · ".join(x for x in (where, f"with {people}" if people else "") if x)
