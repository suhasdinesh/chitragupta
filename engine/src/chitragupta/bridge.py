"""What the browser extension can ask Chitragupta, through the same native-messaging host as the speaker probe.

Messages with a "type" are commands; anything else is a speaker-probe batch (speakerlog.append_batch).
- projects: registered projects, for the picker.
- meeting {meet_code}: the calendar event with that Meet code (title, attendees, agenda, project guess), if any.
- status: what the app is recording right now (the app keeps recording.json up to date).
- record {project_path, title, attendees, description, meet_code, event_id} / stop: a request file the app picks
  up within a second. The app does the recording; the extension never touches audio.

Only the extension can reach the host (Chrome checks allowed_origins), and record only accepts registered projects.
"""

import datetime as dt
import json
import os
import time
from pathlib import Path

from chitragupta.home import load_registry

REQUESTS_DIR = "requests"
STATE_FILE = "recording.json"
SEEN_FILE = "extension-seen"
MAX_TEXT = 300
MAX_DESCRIPTION = 1000
MAX_ATTENDEES = 40


def projects(home: Path) -> list[dict]:
    return [{"name": p.name, "path": str(p.path)} for p in load_registry(home)]


def meeting(home: Path, meet_code: str, now: dt.datetime | None = None, lookup=None) -> dict | None:
    """The calendar event for this Meet code (today ± a few hours), with its project guess. None when the calendar
    isn't connected, can't be reached, or has no such event."""
    from chitragupta import gcal

    if not meet_code or not gcal.status(home)["connected"]:
        return None
    now = now or dt.datetime.now().astimezone()
    try:
        events = (lookup or gcal.upcoming)(home, now - dt.timedelta(hours=2), hours=14)
    except Exception:  # offline, token revoked: the card still works without the invite's details
        return None
    match = next((e for e in gcal.with_projects(home, events) if e.get("meet_code") == meet_code), None)
    if match is None:
        return None
    return {k: match.get(k) for k in ("id", "series", "title", "description", "attendees", "attendee_emails",
                                      "project", "project_path", "start", "end")}


def status(home: Path) -> dict | None:
    path = home / STATE_FILE
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except ValueError:
        return None


def _clip(value, limit: int) -> str:
    return " ".join(str(value or "").split())[:limit]


def request(home: Path, action: str, message: dict) -> Path:
    """Write a record/stop request for the app (atomically, 0600)."""
    body: dict = {"action": action, "at": dt.datetime.now().astimezone().isoformat(timespec="seconds")}
    if action == "record":
        path = str(message.get("project_path") or "")
        if path not in {p["path"] for p in projects(home)}:
            raise ValueError("pick one of your projects")
        body.update({
            "project_path": path,
            "title": _clip(message.get("title"), MAX_TEXT) or "Meeting",
            "description": str(message.get("description") or "")[:MAX_DESCRIPTION],
            "attendees": [_clip(a, 80) for a in (message.get("attendees") or [])][:MAX_ATTENDEES],
            "meet_code": _clip(message.get("meet_code"), 40) or None,
            "event_id": _clip(message.get("event_id"), 200) or None,
            "remember": bool(message.get("remember")),
        })
    elif action != "stop":
        raise ValueError(f"unknown request {action!r}")
    folder = home / REQUESTS_DIR
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / f"{time.time_ns()}-{action}.json"
    tmp = target.with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(body, f)
    tmp.replace(target)
    return target


def handle(home: Path, message: dict) -> dict:
    """One command from the extension → its reply."""
    kind = message.get("type")
    try:
        (home / SEEN_FILE).touch()  # the app then leaves browser meetings to the extension's card
    except OSError:
        pass
    try:
        if kind == "projects":
            return {"ok": True, "projects": projects(home)}
        if kind == "meeting":
            return {"ok": True, "event": meeting(home, str(message.get("meet_code") or ""))}
        if kind == "status":
            return {"ok": True, "recording": status(home)}
        if kind == "mute":
            from chitragupta.mutes import append

            append(home, message)
            return {"ok": True}
        if kind in {"record", "stop"}:
            request(home, kind, message)
            return {"ok": True}
        return {"ok": False, "error": f"unknown message type {kind!r}"}
    except ValueError as error:
        return {"ok": False, "error": str(error)}
