"""What the Linux app shows and changes, without any GTK: the counterpart of the Mac app's Library/EngineClient.

Reads come straight from the files (projects.json, each meeting's meta.toml, transcript.md, summary.md and the
project's ledger.json), like the Mac app. Changes go through the same `chitragupta …` commands the Mac app runs, so
both platforms behave identically (locking, regenerated LEDGER.md, validation).
"""

import datetime as dt
import json
import os
import subprocess
import sys
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterator

BUSY = {"recording", "processing"}


@dataclass(frozen=True)
class Project:
    name: str
    path: Path

    @property
    def sakshi(self) -> Path:
        return self.path / ".sakshi"


@dataclass(frozen=True)
class Meeting:
    folder: Path
    project_path: Path
    title: str
    description: str
    attendees: tuple[str, ...]
    started_at: dt.datetime | None
    duration_s: float
    mode: str
    status: str
    engine: str
    progress: float | None
    ledger_status: str
    meet_code: str | None
    calendar_event_id: str | None

    @property
    def name(self) -> str:
        return self.folder.name

    @property
    def busy(self) -> bool:
        return self.status in BUSY

    @property
    def transcript(self) -> str:
        path = self.folder / "transcript.md"
        partial = self.folder / "transcript.partial.md"
        for p in (path, partial):
            if p.exists():
                return p.read_text(encoding="utf-8")
        return ""

    @property
    def summary(self) -> str:
        path = self.folder / "summary.md"
        return path.read_text(encoding="utf-8") if path.exists() else ""


@dataclass(frozen=True)
class LedgerEntry:
    id: str
    type: str
    statement: str
    who: str
    meeting: str
    timestamp: str
    quote: str
    status: str
    owner: str | None = None
    due: str | None = None

    @property
    def is_open(self) -> bool:
        return self.status in {"active", "open", "parked"}


@dataclass
class Ledger:
    entries: list[LedgerEntry] = field(default_factory=list)
    pending_reviews: list[dict] = field(default_factory=list)


def _toml(path: Path) -> dict:
    try:
        return tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError):
        return {}


def _time(value) -> dt.datetime | None:
    if not value:
        return None
    try:
        return dt.datetime.fromisoformat(str(value))
    except ValueError:
        return None


def load_meeting(folder: Path, project_path: Path) -> Meeting | None:
    meta = _toml(folder / "meta.toml")
    if not meta:
        return None
    return Meeting(
        folder=folder, project_path=project_path, title=meta.get("title") or folder.name,
        description=meta.get("description", ""), attendees=tuple(meta.get("attendees", [])),
        started_at=_time(meta.get("started_at")), duration_s=float(meta.get("duration_s") or 0),
        mode=meta.get("mode", ""), status=meta.get("status", ""), engine=meta.get("engine", ""),
        progress=meta.get("progress"), ledger_status=meta.get("ledger_status", ""),
        meet_code=meta.get("meet_code"), calendar_event_id=meta.get("calendar_event_id"),
    )


def load_ledger(project: Project) -> Ledger:
    path = project.sakshi / "ledger.json"
    if not path.exists():
        return Ledger()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except ValueError:
        return Ledger()
    fields = set(LedgerEntry.__dataclass_fields__)
    return Ledger([LedgerEntry(**{k: v for k, v in e.items() if k in fields}) for e in data.get("entries", [])],
                  data.get("pending_reviews", []))


class Library:
    """Everything the window shows, read from disk on demand."""

    def __init__(self, home: Path):
        self.home = home

    def projects(self) -> list[Project]:
        path = self.home / "projects.json"
        if not path.exists():
            return []
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except ValueError:
            return []
        return [Project(p["name"], Path(p["path"]).expanduser()) for p in data.get("projects", [])]

    def meetings(self, project: Project) -> list[Meeting]:
        base = project.sakshi / "meetings"
        if not base.exists():
            return []
        found = [m for f in base.iterdir() if f.is_dir() and (m := load_meeting(f, project.path))]
        return sorted(found, key=lambda m: m.started_at or dt.datetime.min.replace(tzinfo=dt.timezone.utc), reverse=True)

    def ledger(self, project: Project) -> Ledger:
        return load_ledger(project)

    def recording_state(self) -> dict | None:
        path = self.home / "recording.json"
        try:
            return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None
        except ValueError:
            return None


class EngineError(RuntimeError):
    """A `chitragupta` command failed; the message is the engine's own one line."""


class Engine:
    """Runs `chitragupta …` in the engine's environment (the same Python this app runs in)."""

    def __init__(self, home: Path, python: str = sys.executable):
        self.home = home
        self.python = python

    def _command(self, args: list[str]) -> list[str]:
        return [self.python, "-m", "chitragupta.cli", *args]

    def _env(self) -> dict:
        return {**os.environ, "CHITRAGUPTA_HOME": str(self.home)}

    def run(self, args: list[str], stdin: str | None = None, timeout: float = 600) -> str:
        done = subprocess.run(self._command(args), input=stdin, capture_output=True, text=True, timeout=timeout,
                              env=self._env())
        if done.returncode != 0:
            lines = [line for line in done.stderr.splitlines() if line.strip()]
            message = next((l.removeprefix("chitragupta: ") for l in reversed(lines) if l.startswith("chitragupta: ")),
                           lines[-1] if lines else f"chitragupta {args[0]} failed")
            raise EngineError(message)
        return done.stdout

    def json(self, args: list[str]):
        return json.loads(self.run(args) or "null")

    def stream(self, args: list[str]) -> Iterator[str]:
        """Lines as the command prints them (Ask's streamed answer)."""
        process = subprocess.Popen(self._command(args), stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                   env=self._env())
        assert process.stdout is not None
        yield from (line.rstrip("\n") for line in process.stdout)
        if process.wait() != 0:
            raise EngineError((process.stderr.read() if process.stderr else "").strip().splitlines()[-1:] or "failed")

    def watch_command(self) -> list[str]:
        """The background worker the app keeps running (transcription, summaries, ledger)."""
        return self._command(["watch", "--interval", "20"])

    # The Mac app's commands, by name.
    def status(self) -> dict:
        return self.json(["status"])

    def commitments(self) -> list[dict]:
        return self.json(["commitments", "--waiting"])

    def set_status(self, sakshi: Path, entry_id: str, status: str) -> None:
        self.run(["set-status", str(sakshi), entry_id, status])

    def add_commitment(self, text: str, owner: str = "", due: str | None = None, sakshi: Path | None = None) -> None:
        place = ["--sakshi", str(sakshi)] if sakshi else ["--personal"]
        self.run(["add-commitment", *place, f"--owner={owner}", *([f"--due={due}"] if due else []), "--", text])

    def edit_commitment(self, sakshi: str, entry_id: str, text: str | None = None, owner: str | None = None,
                        due: str | None = None) -> None:
        changes = [f"--{k}={v}" for k, v in (("text", text), ("owner", owner), ("due", due)) if v is not None]
        if changes:
            self.run(["edit-commitment", sakshi, entry_id, *changes])

    def delete_meeting(self, meeting: Meeting) -> dict:
        return self.json(["delete-meeting", str(meeting.folder)])

    def requeue(self, meeting: Meeting, ledger_only: bool = False) -> None:
        self.run(["requeue", str(meeting.folder), *(["--ledger-only"] if ledger_only else [])])

    def set_config(self, key: str, value: str) -> None:
        self.run(["set-config", key, value])

    def set_project(self, project: Project, key: str, value: str) -> None:
        self.run(["set-project", str(project.sakshi), key, value])

    def set_secret(self, name: str, value: str) -> None:
        self.run(["set-secret", name], stdin=value.strip() + "\n")

    def add_project(self, folder: Path) -> None:
        self.run(["add-project", str(folder)])

    def calendar_events(self, start: dt.date, days: int = 7) -> list[dict]:
        return self.json(["calendar-events", "--from", start.isoformat(), "--days", str(days)])

    def vocabulary(self, project: Project) -> list[dict]:
        return self.json(["vocabulary", str(project.sakshi), "--json"])

    def forget_term(self, project: Project, term: str) -> None:
        self.run(["vocabulary", str(project.sakshi), f"--forget={term}"])
