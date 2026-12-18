"""Who-is-speaking signals from the browser, kept for each meeting.

The Chrome extension (browser/speaker-probe) logs what a Meet/Teams/Zoom tab shows about speakers: tile changes,
the participant roster and per-source voice levels. It sends batches to `chitragupta probe-host`, a Chrome
native-messaging host, which appends them to a spool in the app home (one JSONL file per UTC day). When the worker
processes a meeting it copies the stretch between the meeting's start and end into the meeting folder
(speakers.probe.json), so nothing has to be saved or matched by hand. Spool days older than SPOOL_KEEP_DAYS are
dropped: they only ever matter for meetings that are still waiting to be processed.
"""

import datetime as dt
import json
import logging
import struct
from pathlib import Path
from typing import BinaryIO

log = logging.getLogger("chitragupta")

EXTENSION_ID = "jcelhhgolibhdahmjnalmbdneggafjen"  # fixed by the "key" in the extension's manifest
HOST_NAME = "com.chitragupta.speaker_probe"
SPOOL_DIR = "speaker-log"
SPOOL_KEEP_DAYS = 3
MARGIN_S = 10.0  # the tab is usually open a little before recording starts and after it stops
OUTPUT = "speakers.probe.json"
MAX_MESSAGE = 64 * 1024 * 1024


# ---- Chrome native messaging: 4-byte native-endian length, then UTF-8 JSON -----------------------------------------

def read_message(stream: BinaryIO) -> dict | None:
    header = stream.read(4)
    if len(header) < 4:
        return None  # Chrome closed the port
    (length,) = struct.unpack("=I", header)
    if length > MAX_MESSAGE:
        raise ValueError(f"message of {length} bytes is too large")
    return json.loads(stream.read(length).decode("utf-8"))


def write_message(stream: BinaryIO, message: dict) -> None:
    data = json.dumps(message).encode("utf-8")
    stream.write(struct.pack("=I", len(data)) + data)
    stream.flush()


# ---- spool ---------------------------------------------------------------------------------------------------------

def spool_dir(home: Path) -> Path:
    return home / SPOOL_DIR


def _day_file(home: Path, day: dt.date) -> Path:
    return spool_dir(home) / f"{day.isoformat()}.jsonl"


def append_batch(home: Path, batch: dict) -> int:
    """Store one batch from the extension: {"session", "frame", "url", "events": [{"t": epoch ms, ...}]}."""
    events = [e for e in batch.get("events", []) if isinstance(e, dict) and isinstance(e.get("t"), (int, float))]
    if not events:
        return 0
    spool_dir(home).mkdir(parents=True, exist_ok=True)
    source = {key: str(batch.get(key, ""))[:300] for key in ("session", "frame", "url")}
    by_day: dict[dt.date, list[dict]] = {}
    for event in events:
        by_day.setdefault(dt.datetime.fromtimestamp(event["t"] / 1000, dt.timezone.utc).date(), []).append(event)
    for day, day_events in by_day.items():
        with _day_file(home, day).open("a", encoding="utf-8") as spool:
            spool.write(json.dumps({**source, "events": day_events}, ensure_ascii=False) + "\n")
    return len(events)


def prune(home: Path, today: dt.date | None = None, keep_days: int = SPOOL_KEEP_DAYS) -> int:
    today = today or dt.datetime.now(dt.timezone.utc).date()
    removed = 0
    for path in spool_dir(home).glob("*.jsonl"):
        try:
            day = dt.date.fromisoformat(path.stem)
        except ValueError:
            continue
        if (today - day).days > keep_days:
            path.unlink()
            removed += 1
    return removed


def serve_host(home: Path, stdin: BinaryIO, stdout: BinaryIO) -> None:
    """Run as Chrome's native-messaging host until the extension disconnects."""
    prune(home)
    while (message := read_message(stdin)) is not None:
        if isinstance(message, dict) and "type" in message:  # a command from the record card (bridge.py)
            from chitragupta.bridge import handle

            write_message(stdout, handle(home, message))
            continue
        try:
            stored = append_batch(home, message)
            write_message(stdout, {"ok": True, "stored": stored})
        except Exception as error:  # reported to the extension, which keeps the batch and retries
            log.exception("speaker probe: could not store a batch")
            write_message(stdout, {"ok": False, "error": f"{type(error).__name__}: {error}"[:300]})


# ---- per meeting ---------------------------------------------------------------------------------------------------

def _epoch_ms(timestamp: str) -> float:
    return dt.datetime.fromisoformat(timestamp).timestamp() * 1000


def extract_for_meeting(home: Path, folder: Path, meta: dict) -> int:
    """Copy the spool's events during the meeting into <folder>/speakers.probe.json. Returns the event count."""
    if not meta.get("started_at") or not meta.get("ended_at"):
        return 0
    start = _epoch_ms(meta["started_at"]) - MARGIN_S * 1000
    end = _epoch_ms(meta["ended_at"]) + MARGIN_S * 1000
    first = dt.datetime.fromtimestamp(start / 1000, dt.timezone.utc).date()
    last = dt.datetime.fromtimestamp(end / 1000, dt.timezone.utc).date()

    sessions: dict[tuple[str, str], dict] = {}
    day = first
    while day <= last:
        path = _day_file(home, day)
        if path.exists():
            for line in path.read_text(encoding="utf-8").splitlines():
                try:
                    batch = json.loads(line)
                except json.JSONDecodeError:
                    continue  # a line cut short by a crash; the rest of the spool is fine
                events = [e for e in batch.get("events", []) if start <= e.get("t", 0) <= end]
                if events:
                    key = (batch.get("session", ""), batch.get("frame", ""))
                    session = sessions.setdefault(key, {"session": key[0], "frame": key[1], "url": batch.get("url", ""), "events": []})
                    session["events"].extend(events)
        day += dt.timedelta(days=1)

    if not sessions:
        return 0
    for session in sessions.values():
        session["events"].sort(key=lambda e: e["t"])
    count = sum(len(s["events"]) for s in sessions.values())
    payload = {"started_at": meta["started_at"], "ended_at": meta["ended_at"], "sessions": list(sessions.values())}
    (folder / OUTPUT).write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    return count


# ---- installing the host for Chrome --------------------------------------------------------------------------------

def chrome_hosts_dir() -> Path:
    from chitragupta.platform_paths import chrome_hosts_dirs

    return chrome_hosts_dirs()[0]


def install_host(home: Path, extension_ids: str | list[str] = EXTENSION_ID, launch: list[str] | None = None,
                 hosts_dir: Path | None = None) -> Path:
    """Write the launcher script and Chrome's host manifest so the extension can reach `chitragupta probe-host`.
    Origins already allowed (e.g. a developer's unpacked copy) are kept."""
    ids = [extension_ids] if isinstance(extension_ids, str) else list(extension_ids)
    for extension_id in ids:
        if not extension_id.isalpha() or len(extension_id) != 32:
            raise ValueError(f"not a Chrome extension id: {extension_id!r}")
    launcher = home / "bin" / "speaker-probe-host"
    launcher.parent.mkdir(parents=True, exist_ok=True)
    quoted = " ".join("'" + part.replace("'", "'\\''") + "'" for part in (launch or []))
    launcher.write_text(f"#!/bin/sh\nexec {quoted} probe-host \"$@\"\n", encoding="utf-8")
    launcher.chmod(0o755)
    hosts_dir = hosts_dir or chrome_hosts_dir()
    hosts_dir.mkdir(parents=True, exist_ok=True)
    manifest = hosts_dir / f"{HOST_NAME}.json"
    kept: list[str] = []
    if manifest.exists():
        try:
            kept = json.loads(manifest.read_text(encoding="utf-8")).get("allowed_origins", [])
        except ValueError:
            kept = []
    origins = list(dict.fromkeys([f"chrome-extension://{i}/" for i in ids] + kept))
    manifest.write_text(json.dumps({
        "name": HOST_NAME,
        "description": "Chitragupta: the record card and who-is-speaking signals from meeting tabs",
        "path": str(launcher),
        "type": "stdio",
        "allowed_origins": origins,
    }, indent=1) + "\n", encoding="utf-8")
    return manifest
