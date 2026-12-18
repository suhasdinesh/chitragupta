"""Recording a meeting on Linux with PipeWire: your mic as `me.wav` and everything the computer plays (the meeting
app's voices) as `others.wav`, both 16 kHz mono, in the same meeting-folder format the Mac app writes, so the engine's
worker transcribes them unchanged.

    <project>/.sakshi/meetings/2026-11-27-1030-weekly-sync/
      meta.toml     status recording → recorded, tracks with start offsets and durations
      capture.log   "2026-11-27T05:00:00.123Z session: start …" first (the worker's time zero), then events
      me.wav, others.wav

Each track is one `pw-record` process. "others" records the default output's monitor (stream.capture.sink), which
is what the speakers or headphones play; on headphones it carries no echo of your own voice.
"""

import datetime as dt
import re
import signal
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

import soundfile as sf
import tomli_w

SAMPLE_RATE = 16_000
TRACKS = ("me", "others")
STOP_TIMEOUT_S = 5


def slug(name: str) -> str:
    """Same rule as the Mac app: lowercase, spaces to dashes, letters/digits/dashes only, no repeated dashes."""
    dashed = name.lower().replace(" ", "-")
    kept = "".join(c for c in dashed if c.isalnum() or c == "-")
    return "-".join(part for part in kept.split("-") if part)


def new_meeting_folder(sakshi: Path, started: dt.datetime, title: str) -> Path:
    base = sakshi / "meetings"
    base.mkdir(parents=True, exist_ok=True)
    stamp = started.strftime("%Y-%m-%d-%H%M")
    stem = f"{stamp}-{slug(title)[:40]}".rstrip("-") if slug(title) else stamp
    folder, suffix = base / stem, 2
    while folder.exists():
        folder, suffix = base / f"{stem}-{suffix}", suffix + 1
    folder.mkdir()
    return folder


def pw_record_command(track: str, path: Path, target: str | None = None) -> list[str]:
    """pw-record writing 16 kHz mono float WAV. "others" captures the default output (the monitor of the sink)."""
    cmd = ["pw-record", "--rate", str(SAMPLE_RATE), "--channels", "1", "--format", "f32"]
    if track == "others":
        cmd += ["-P", "{ stream.capture.sink = true }"]
    if target:
        cmd += ["--target", target]
    return cmd + [str(path)]


def _utc_stamp(moment: dt.datetime) -> str:
    return moment.astimezone(dt.timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


@dataclass
class Recording:
    folder: Path
    started: dt.datetime
    processes: dict = field(default_factory=dict)
    starts: dict = field(default_factory=dict)  # track -> monotonic start, for offsets


class Recorder:
    """Starts and stops one recording at a time. `spawn` is subprocess.Popen in real use, a fake in tests."""

    def __init__(self, spawn: Callable[..., subprocess.Popen] = subprocess.Popen, now=None, monotonic=time.monotonic):
        self.spawn = spawn
        self.now = now or (lambda: dt.datetime.now().astimezone())
        self.monotonic = monotonic
        self.current: Recording | None = None

    @property
    def recording(self) -> bool:
        return self.current is not None

    def log(self, line: str) -> None:
        if self.current:
            with (self.current.folder / "capture.log").open("a", encoding="utf-8") as f:
                f.write(f"{_utc_stamp(self.now())} {line}\n")

    def start(self, sakshi: Path, project: str, title: str, description: str = "", attendees=(), mode: str = "quiet",
              source: str = "system", in_person: bool = False, review_before_ledger: bool | None = None,
              calendar_event_id: str | None = None, meet_code: str | None = None, mic_target: str | None = None) -> Path:
        if self.current:
            raise RuntimeError("already recording")
        started = self.now()
        folder = new_meeting_folder(sakshi, started, title)
        meta = {"project": project, "title": title, "description": description, "attendees": list(attendees),
                "mode": mode, "source": "in-person" if in_person else source, "status": "recording",
                "started_at": started.isoformat(timespec="seconds")}
        if review_before_ledger is not None:
            meta["review_before_ledger"] = review_before_ledger
        if calendar_event_id:
            meta["calendar_event_id"] = calendar_event_id
        if meet_code:
            meta["meet_code"] = meet_code
        (folder / "meta.toml").write_text(tomli_w.dumps(meta), encoding="utf-8")
        self.current = Recording(folder, started)
        self.log(f"session: start project={project} title={title} mode={mode} source={meta['source']}")
        for track in (("me",) if in_person else TRACKS):
            path = folder / f"{track}.wav"
            try:
                process = self.spawn(pw_record_command(track, path, mic_target if track == "me" else None),
                                     stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
            except OSError as error:
                self._abort(f"{track}: could not start pw-record ({error})")
                raise RuntimeError(f"Couldn't start recording {track}: is PipeWire installed? ({error})") from None
            self.current.processes[track] = process
            self.current.starts[track] = self.monotonic()
            self.log(f"{track}: started pw-record ({SAMPLE_RATE} Hz, 1 ch)")
        return folder

    def check(self) -> list[str]:
        """Problems right now (a capture process that died), also written to capture.log."""
        problems = []
        if not self.current:
            return problems
        for track, process in self.current.processes.items():
            if process.poll() is not None:
                problems.append(f"{track} capture stopped (exit {process.returncode})")
        for problem in problems:
            self.log(f"warning: {problem}")
        return problems

    def stop(self) -> Path:
        if not self.current:
            raise RuntimeError("not recording")
        rec = self.current
        ended = self.now()
        for process in rec.processes.values():
            if process.poll() is None:
                process.send_signal(signal.SIGINT)  # pw-record finalises the WAV header on SIGINT
        for track, process in rec.processes.items():
            try:
                process.wait(timeout=STOP_TIMEOUT_S)
            except subprocess.TimeoutExpired:
                process.kill()
                self.log(f"warning: {track} capture didn't stop in time")
        origin = min(rec.starts.values(), default=0.0)
        tracks, warnings = {}, []
        for track in rec.processes:
            path = rec.folder / f"{track}.wav"
            try:
                info = sf.info(str(path))
                duration = info.frames / info.samplerate
            except (RuntimeError, OSError):
                warnings.append(f"{track} track is unreadable or empty")
                continue
            tracks[track] = {"file": path.name, "start_offset_s": round(rec.starts[track] - origin, 3),
                             "duration_s": round(duration, 1)}
        self.log(f"session: stop warnings={warnings}")
        meta = {**_read_toml(rec.folder / "meta.toml"), "status": "recorded",
                "ended_at": ended.isoformat(timespec="seconds"),
                "duration_s": round((ended - rec.started).total_seconds(), 1), "tracks": tracks}
        if warnings:
            meta["warnings"] = warnings
        (rec.folder / "meta.toml").write_text(tomli_w.dumps(meta), encoding="utf-8")
        self.current = None
        return rec.folder

    def _abort(self, reason: str) -> None:
        if not self.current:
            return
        self.log(f"session: failed {reason}")
        for process in self.current.processes.values():
            if process.poll() is None:
                process.kill()
        meta = {**_read_toml(self.current.folder / "meta.toml"), "status": "failed", "error": reason}
        (self.current.folder / "meta.toml").write_text(tomli_w.dumps(meta), encoding="utf-8")
        self.current = None


def _read_toml(path: Path) -> dict:
    import tomllib

    return tomllib.loads(path.read_text(encoding="utf-8"))


def default_source_name(run=subprocess.run) -> str | None:
    """The default microphone's description from `wpctl`/`pactl` (shown in the UI), if PipeWire answers."""
    try:
        out = run(["pactl", "get-default-source"], capture_output=True, text=True, timeout=3).stdout.strip()
        return out or None
    except (OSError, subprocess.SubprocessError):
        return None


_SAFE = re.compile(r"^[\w.:@-]+$")


def valid_target(name: str | None) -> str | None:
    """A PipeWire node name/serial safe to pass on (they're plain identifiers)."""
    return name if name and _SAFE.match(name) else None
