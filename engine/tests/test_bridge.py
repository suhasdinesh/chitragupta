import datetime as dt
import io
import json
import stat

from chitragupta import bridge, gcal
from chitragupta.home import register_project
from chitragupta.speakerlog import read_message, serve_host, write_message

IST = dt.timezone(dt.timedelta(hours=5, minutes=30))


def project(home, name="acme"):
    folder = home / name
    folder.mkdir()
    register_project(home, folder)
    return str(folder)


def test_projects_and_status(tmp_path):
    path = project(tmp_path)
    assert bridge.handle(tmp_path, {"type": "projects"}) == {"ok": True, "projects": [{"name": "acme", "path": path}]}
    assert bridge.handle(tmp_path, {"type": "status"}) == {"ok": True, "recording": None}
    (tmp_path / bridge.STATE_FILE).write_text(json.dumps({"project": "acme", "title": "Sync"}))
    assert bridge.handle(tmp_path, {"type": "status"})["recording"]["title"] == "Sync"


def test_record_request_is_validated_and_private(tmp_path):
    path = project(tmp_path)
    reply = bridge.handle(tmp_path, {"type": "record", "project_path": path, "title": "  ORB\n sync ",
                                     "attendees": ["Alex"] * 100, "meet_code": "abc-defg-hij"})
    assert reply == {"ok": True}
    [file] = (tmp_path / bridge.REQUESTS_DIR).glob("*.json")
    body = json.loads(file.read_text())
    assert (body["action"], body["title"], body["meet_code"], len(body["attendees"])) == \
        ("record", "ORB sync", "abc-defg-hij", bridge.MAX_ATTENDEES)
    assert stat.S_IMODE(file.stat().st_mode) == 0o600
    assert bridge.handle(tmp_path, {"type": "record", "project_path": "/etc"})["ok"] is False
    assert bridge.handle(tmp_path, {"type": "stop"}) == {"ok": True}
    assert bridge.handle(tmp_path, {"type": "format-disk"})["ok"] is False


def test_meeting_lookup_by_meet_code(tmp_path):
    path = project(tmp_path)
    (tmp_path / gcal.CLIENT_FILE).write_text("{}")
    (tmp_path / gcal.TOKEN_FILE).write_text('{"refresh_token": "rt"}')
    events = [{"id": "e1", "series": "s1", "title": "acme weekly", "description": "Agenda", "attendees": ["Alex"],
               "attendee_emails": [], "meet_code": "abc-defg-hij", "start": "x", "end": "y", "all_day": False}]
    found = bridge.meeting(tmp_path, "abc-defg-hij", dt.datetime(2026, 11, 21, tzinfo=IST), lookup=lambda *a, **k: events)
    assert (found["title"], found["project_path"], found["id"]) == ("acme weekly", path, "e1")
    assert bridge.meeting(tmp_path, "zzz-zzzz-zzz", lookup=lambda *a, **k: events) is None

    def offline(*a, **k):
        raise RuntimeError("no network")

    assert bridge.meeting(tmp_path, "abc-defg-hij", lookup=offline) is None


def test_host_routes_commands_and_batches(tmp_path):
    project(tmp_path)
    stdin = io.BytesIO()
    write_message(stdin, {"type": "projects"})
    write_message(stdin, {"session": "s", "frame": "top", "url": "u", "events": [{"t": 1, "k": "start"}]})
    stdin.seek(0)
    stdout = io.BytesIO()
    serve_host(tmp_path, stdin, stdout)
    stdout.seek(0)
    first, second = read_message(stdout), read_message(stdout)
    assert first["projects"][0]["name"] == "acme"
    assert second["ok"] is True and "stored" in second
