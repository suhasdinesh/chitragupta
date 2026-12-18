import datetime as dt
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from chitragupta_linux.calendar_watch import due_prompts, notification_text  # noqa: E402

IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
NOW = dt.datetime(2026, 11, 27, 10, 0, tzinfo=IST)


def event(id_, minutes, **over):
    start = (NOW + dt.timedelta(minutes=minutes)).isoformat()
    return {"id": id_, "title": "Sync", "start": start, "meet_code": "abc-defg-hij", "attendees": ["Alex", "Sam"],
            "project": "acme", **over}


def test_offers_meet_meetings_around_their_start_once():
    events = [event("soon", 0.5), event("later", 30), event("started", -5), event("long-ago", -20),
              event("no-meet", 0, meet_code=None), event("declined", 0, my_response="declined"),
              event("ignored", 0, ignored=True), event("allday", 0, all_day=True)]
    prompted: set = set()
    assert [e["id"] for e in due_prompts(events, NOW, prompted)] == ["soon", "started"]
    assert due_prompts(events, NOW, prompted) == []  # once each


def test_a_rescheduled_meeting_is_offered_again():
    prompted: set = set()
    due_prompts([event("m", 0)], NOW, prompted)
    assert [e["id"] for e in due_prompts([event("m", 0.5)], NOW, prompted)] == ["m"]


def test_notification_text():
    assert notification_text(event("m", 0)) == ("Record “Sync”?", "In acme · with Alex, Sam")
    assert notification_text(event("m", 0, project=None, attendees=[]))[1] == "You'll pick the project"
