"""When you were muted in the meeting: the browser extension reports the meeting page's mic button (Meet, Teams, Zoom
on the web) while Chitragupta records, and the worker leaves your track out of transcription while you were muted,
so side conversations in the room don't end up in the transcript. The audio files are never changed.

Spool: <app home>/mute-log/YYYY-MM-DD.jsonl (UTC days, kept a few days), one {"t": ms, "muted": bool, ...} per line.
A processed meeting keeps its own copy in mutes.json, so "Transcribe Again" later still knows.
"""

import datetime as dt
import json
from pathlib import Path

import numpy as np

SPOOL_DIR = "mute-log"
KEEP_DAYS = 4
OUTPUT = "mutes.json"
LOOKBACK_MS = 6 * 3600 * 1000  # how far before the recording to look for the state it started in
KEEP_AFTER_MUTE_S = 0.4  # the first moment after muting is kept (the click can lag the voice)
KEEP_BEFORE_UNMUTE_S = 0.8  # people start talking as they unmute: keep a little before it


def _day_file(home: Path, day: dt.date) -> Path:
    return home / SPOOL_DIR / f"{day.isoformat()}.jsonl"


def append(home: Path, event: dict) -> None:
    """Store one mute/unmute report from the extension."""
    t = int(event.get("t") or 0)
    if t <= 0 or not isinstance(event.get("muted"), bool):
        raise ValueError("a mute report needs t (ms) and muted (true/false)")
    record = {"t": t, "muted": event["muted"], "meet_code": (event.get("meet_code") or None),
              "site": str(event.get("site") or "")[:40]}
    day = dt.datetime.fromtimestamp(t / 1000, dt.timezone.utc).date()
    path = _day_file(home, day)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(record) + "\n")
    _prune(home, day)


def _prune(home: Path, today: dt.date) -> None:
    for path in (home / SPOOL_DIR).glob("*.jsonl"):
        try:
            if (today - dt.date.fromisoformat(path.stem)).days > KEEP_DAYS:
                path.unlink()
        except ValueError:
            continue


def _events(home: Path, start_ms: float, end_ms: float) -> list[dict]:
    first = dt.datetime.fromtimestamp((start_ms - LOOKBACK_MS) / 1000, dt.timezone.utc).date()
    last = dt.datetime.fromtimestamp(end_ms / 1000, dt.timezone.utc).date()
    out, day = [], first
    while day <= last:
        path = _day_file(home, day)
        if path.exists():
            for line in path.read_text(encoding="utf-8").splitlines():
                try:
                    out.append(json.loads(line))
                except ValueError:
                    continue
        day += dt.timedelta(days=1)
    return sorted((e for e in out if start_ms - LOOKBACK_MS <= e["t"] <= end_ms), key=lambda e: e["t"])


def muted_spans(events: list[dict], start_ms: float, end_ms: float, meet_code: str | None = None) -> list[tuple[float, float]]:
    """Muted stretches in seconds from the recording's start. Only reports for this meeting count (by Meet code,
    when both sides know it); before the first report the state is unknown, so nothing is treated as muted."""
    relevant = [e for e in events if not (meet_code and e.get("meet_code") and e["meet_code"] != meet_code)]
    spans: list[tuple[float, float]] = []
    muted_since: float | None = None
    for e in relevant:
        t = max(e["t"], start_ms)
        if e["t"] > end_ms:
            break
        if e["muted"] and muted_since is None:
            muted_since = t
        elif not e["muted"] and muted_since is not None:
            spans.append(((muted_since - start_ms) / 1000, (t - start_ms) / 1000))
            muted_since = None
    if muted_since is not None:
        spans.append(((muted_since - start_ms) / 1000, (end_ms - start_ms) / 1000))
    return [(a, b) for a, b in spans if b > a]


def for_meeting(home: Path, folder: Path, start_ms: float, end_ms: float, meet_code: str | None) -> list[tuple[float, float]]:
    """The meeting's muted spans: its saved copy if it has one, else from the spool (and saved for next time)."""
    saved = folder / OUTPUT
    if saved.exists():
        return [tuple(s) for s in json.loads(saved.read_text(encoding="utf-8")).get("muted", [])]
    spans = muted_spans(_events(home, start_ms, end_ms), start_ms, end_ms, meet_code)
    if spans:
        saved.write_text(json.dumps({"muted": spans}), encoding="utf-8")
    return spans


def silence(track: np.ndarray, spans: list[tuple[float, float]], sample_rate: int) -> tuple[np.ndarray, float]:
    """A copy of the track with the muted stretches made silent (a short margin kept at each edge). Returns the
    copy and how many seconds were silenced."""
    out = track.copy()
    total = 0.0
    for start, end in spans:
        a, b = start + KEEP_AFTER_MUTE_S, end - KEEP_BEFORE_UNMUTE_S
        if b <= a:
            continue
        i, j = max(0, int(a * sample_rate)), min(len(out), int(b * sample_rate))
        if j > i:
            out[i:j] = 0
            total += (j - i) / sample_rate
    return out, total
