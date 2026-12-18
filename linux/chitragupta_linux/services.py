"""Background pieces the Linux app runs, without GTK (the window drives them from a timer):

- BrowserBridge: the Chrome extension's record card drops request files in <home>/requests/ (through the engine's
  native-messaging host); this picks them up and keeps <home>/recording.json in step with the recording, exactly like
  the Mac app's BrowserBridge.swift.
- WorkerSupervisor: keeps `chitragupta watch` (transcription, summaries, ledger) running, restarts it, and reports
  when it keeps dying right after starting (a missing model, say) instead of restarting silently forever.
"""

import json
import os
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

MAX_REQUEST_AGE_S = 120
RESTART_DELAY_S = 10
HEALTHY_AFTER_S = 60
FAILURES_BEFORE_PROBLEM = 2


@dataclass(frozen=True)
class RecordRequest:
    action: str
    project_path: str | None = None
    title: str | None = None
    description: str = ""
    attendees: tuple[str, ...] = ()
    meet_code: str | None = None
    event_id: str | None = None
    remember: bool = False


class BrowserBridge:
    def __init__(self, home: Path, clock: Callable[[], float] = time.time):
        self.requests = home / "requests"
        self.state_file = home / "recording.json"
        self.clock = clock
        self._written: object = object()  # nothing written yet

    def take_requests(self) -> list[RecordRequest]:
        """New requests, oldest first; each file is removed once read (handled or stale, never replayed)."""
        if not self.requests.exists():
            return []
        out = []
        for path in sorted(self.requests.glob("*.json")):
            try:
                fresh = self.clock() - path.stat().st_mtime < MAX_REQUEST_AGE_S
                body = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                fresh, body = False, {}
            finally:
                path.unlink(missing_ok=True)
            if fresh and body.get("action") in {"record", "stop"}:
                out.append(RecordRequest(
                    action=body["action"], project_path=body.get("project_path"), title=body.get("title"),
                    description=body.get("description") or "", attendees=tuple(body.get("attendees") or ()),
                    meet_code=body.get("meet_code"), event_id=body.get("event_id"), remember=bool(body.get("remember"))))
        return out

    def publish(self, state: dict | None) -> None:
        """What's recording now (None = nothing), written only when it changes."""
        if state == self._written:
            return
        self._written = state
        if state is None:
            self.state_file.unlink(missing_ok=True)
        else:
            tmp = self.state_file.with_suffix(".tmp")
            tmp.write_text(json.dumps(state), encoding="utf-8")
            tmp.replace(self.state_file)

    def extension_active(self) -> bool:
        seen = self.state_file.parent / "extension-seen"
        return seen.exists() and self.clock() - seen.stat().st_mtime < 7 * 24 * 3600


class WorkerSupervisor:
    """Call tick() every few seconds; it starts, watches and restarts the worker."""

    def __init__(self, command: list[str], log_path: Path, env: dict | None = None,
                 spawn: Callable[..., subprocess.Popen] = subprocess.Popen, clock: Callable[[], float] = time.monotonic):
        self.command = command
        self.log_path = log_path
        self.env = env
        self.spawn = spawn
        self.clock = clock
        self.process: subprocess.Popen | None = None
        self.started_at = 0.0
        self.restart_at = 0.0
        self.quick_failures = 0
        self.problem: str | None = None
        self.stopping = False

    def tick(self) -> None:
        if self.stopping:
            return
        if self.process is not None:
            if self.process.poll() is None:
                if self.clock() - self.started_at > HEALTHY_AFTER_S:
                    self.quick_failures = 0
                    self.problem = None
                return
            self._exited(self.process.returncode)
        if self.clock() >= self.restart_at:
            self._start()

    def _start(self) -> None:
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        log = self.log_path.open("a", encoding="utf-8")
        env = {**os.environ, **(self.env or {}), "CHITRAGUPTA_PARENT_PID": str(os.getpid())}
        self.process = self.spawn(self.command, stdout=log, stderr=log, env=env)
        self.started_at = self.clock()

    def _exited(self, code: int) -> None:
        self.process = None
        if self.clock() - self.started_at < HEALTHY_AFTER_S:
            self.quick_failures += 1
            if self.quick_failures >= FAILURES_BEFORE_PROBLEM:
                self.problem = last_engine_error(self.log_path) or f"The worker exits right after starting (status {code})."
        else:
            self.quick_failures = 0
        self.restart_at = self.clock() + RESTART_DELAY_S

    @property
    def needs_repair(self) -> bool:
        text = (self.problem or "").lower()
        return "model not found" in text or "model_path" in text

    def stop(self) -> None:
        self.stopping = True
        if self.process is not None and self.process.poll() is None:
            self.process.terminate()


def last_engine_error(log_path: Path, tail_bytes: int = 32_768) -> str | None:
    """The latest fatal line in the worker log: "chitragupta: …" or a Python exception's last line."""
    if not log_path.exists():
        return None
    with log_path.open("rb") as f:
        f.seek(max(0, log_path.stat().st_size - tail_bytes))
        lines = f.read().decode("utf-8", "replace").splitlines()
    for line in reversed(lines):
        if line.startswith("chitragupta: "):
            return line.removeprefix("chitragupta: ")
        head = line.split(":", 1)[0]
        if head.endswith(("Error", "Exception")) and head.replace(".", "").replace("_", "").isalnum():
            return line
    return None
