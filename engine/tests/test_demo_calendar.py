import datetime as dt
import json

from chitragupta import demo_calendar
from chitragupta.home import register_project

IST = dt.timezone(dt.timedelta(hours=5, minutes=30))


def write_demo(home, events):
    (home / demo_calendar.DEMO_FILE).write_text(json.dumps({
        "accounts": ["ananya@example.com"],
        "calendars": {"ananya@example.com": [{"id": "primary", "name": "Work", "color": "#4285f4", "primary": True, "enabled": True}]},
        "events": events}))


def test_demo_calendar_only_with_the_flag(tmp_path, monkeypatch):
    write_demo(tmp_path, [])
    monkeypatch.delenv("CHITRAGUPTA_DEMO", raising=False)
    assert demo_calendar.active(tmp_path) is None
    monkeypatch.setenv("CHITRAGUPTA_DEMO", "1")
    demo = demo_calendar.active(tmp_path)
    assert demo_calendar.status(demo)["account"] == "ananya@example.com"
    assert demo_calendar.calendar_list(demo)[0]["calendars"][0]["name"] == "Work"


def test_demo_events_filter_by_window_and_pin_projects(tmp_path, monkeypatch):
    folder = tmp_path / "atlas"
    folder.mkdir()
    register_project(tmp_path, folder, "Atlas Launch")
    base = {"series": "s", "description": "", "all_day": False, "meet_url": None, "meet_code": None,
            "attendees": [], "attendee_emails": [], "my_response": "accepted"}
    write_demo(tmp_path, [
        {**base, "id": "a", "title": "Sync", "start": "2026-11-23T10:00:00+05:30", "end": "2026-11-23T10:30:00+05:30",
         "pin_project": str(folder)},
        {**base, "id": "b", "title": "Later", "start": "2026-12-23T10:00:00+05:30", "end": "2026-12-23T10:30:00+05:30"},
    ])
    monkeypatch.setenv("CHITRAGUPTA_DEMO", "1")
    demo = demo_calendar.active(tmp_path)
    start = dt.datetime(2026, 11, 23, tzinfo=IST)
    events = demo_calendar.with_pinned_projects(tmp_path, demo_calendar.between(demo, start, start + dt.timedelta(days=7)))
    assert [(e["id"], e["project"]) for e in events] == [("a", "Atlas Launch")]
