"""Import transcripts made elsewhere (Teams, Zoom, Meet, plain text) as meetings, or into a recorded meeting.

A Teams/Zoom recording often covers what Chitragupta missed (or was stopped for). When an imported transcript
overlaps a meeting in the same project, the two are combined on the meeting's timeline: the import wins where it
covers (it has real speaker names), the recording fills the rest. The meeting's ledger contribution is then
withdrawn so the next ledger pass re-extracts from the full transcript.
"""

import datetime as dt
import html
import re
import shutil
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Sequence

import tomli_w

from chitragupta.ledger import withdraw_meeting
from chitragupta.meetings import load_project, read_meta
from chitragupta.settings import user_names
from chitragupta.transcript import Utterance, format_ts, render_markdown

SECONDS_PER_WORD = 0.4  # ~150 words a minute
COMBINE_GAP_S = 10 * 60  # an import starting within 10 min of a meeting's end continues that meeting

TEAMS_TITLE = re.compile(r"^(?P<title>.+?)-(?P<stamp>\d{8}_\d{6})(?:-Meeting Recording)?$")
TEAMS_SPEAKER = re.compile(r"^(?P<name>\S.*?)\s{2,}(?P<ts>\d{1,2}:\d{2}(?::\d{2})?)$")
TEAMS_DURATION = re.compile(r"^(?:(\d+)h\s*)?(?:(\d+)m\s*)?(?:(\d+)s)?$")
VTT_CUE = re.compile(r"^(?P<a>[\d:.]+)\s*-->\s*(?P<b>[\d:.]+)")
VTT_VOICE = re.compile(r"^<v\s+(?P<name>[^>]+)>(?P<text>.*?)(?:</v>)?$")
NAME_PREFIX = re.compile(r"^(?P<name>[^:]{1,40}):\s+(?P<text>.+)$")
OURS = re.compile(r"^\[(?P<ts>[\d:]+)\] \*\*(?P<name>[^*]+):\*\* (?P<text>.*)$")
PLAIN = re.compile(r"^\[?(?P<ts>\d{1,2}:\d{2}(?::\d{2})?)\]?\s+(?P<name>[^:]{1,40}):\s+(?P<text>.+)$")


@dataclass(frozen=True)
class Imported:
    format: str
    title: str
    started_at: dt.datetime | None  # naive local time when the source gives one
    duration_s: float
    utterances: tuple[Utterance, ...]


def seconds(ts: str) -> float:
    parts = [float(p) for p in ts.split(":")]
    total = 0.0
    for part in parts:
        total = total * 60 + part
    return total


def read_lines(path: Path) -> list[str]:
    """Text lines of a .docx (paragraphs and line breaks) or a text file (.vtt, .txt, .md)."""
    if path.suffix.lower() != ".docx":
        return path.read_text(encoding="utf-8-sig").splitlines()
    xml = zipfile.ZipFile(path).read("word/document.xml").decode("utf-8")
    lines: list[str] = []
    for paragraph in re.findall(r"<w:p[ >].*?</w:p>", xml, re.S):
        text = re.sub(r"<w:(?:br|tab)\s*/>", "\n", paragraph)
        text = "".join(run or brk for run, brk in re.findall(r"<w:t[^>]*>([^<]*)</w:t>|(\n)", text))
        lines += [html.unescape(line).strip() for line in text.split("\n")]
    return lines


def _speaker(name: str, user_names: Sequence[str]) -> str:
    name = name.strip()
    mine = {n.lower() for n in user_names}
    return "Me" if name.lower() in mine or name.split(" ")[0].lower() in mine else name


def _parse_teams(lines: list[str], names: Sequence[str]) -> Imported:
    title, started, duration = "", None, 0.0
    if lines and (m := TEAMS_TITLE.match(lines[0].strip())):
        title, started = m["title"], dt.datetime.strptime(m["stamp"], "%Y%m%d_%H%M%S")
    for line in lines[1:4]:
        if line.strip() and (d := TEAMS_DURATION.match(line.strip())) and any(d.groups()):
            h, mnt, s = (int(g or 0) for g in d.groups())
            duration = h * 3600 + mnt * 60 + s
    turns: list[tuple[float, str, list[str]]] = []
    for line in lines:
        line = line.strip()
        if m := TEAMS_SPEAKER.match(line):
            turns.append((seconds(m["ts"]), _speaker(m["name"], names), []))
        elif turns and line and not line.endswith(("started transcription", "stopped transcription")):
            turns[-1][2].append(line)
    utterances = tuple(Utterance(start, start, who, " ".join(text)) for start, who, text in turns if text)
    return Imported("teams", title, started, duration or (utterances[-1].start if utterances else 0), utterances)


def _parse_vtt(lines: list[str], names: Sequence[str]) -> Imported:
    utterances: list[Utterance] = []
    cue: tuple[float, float] | None = None
    for line in lines:
        line = line.strip()
        if m := VTT_CUE.match(line):
            cue = (seconds(m["a"]), seconds(m["b"]))
        elif cue and line:
            m = VTT_VOICE.match(line) or NAME_PREFIX.match(line)
            who, text = (_speaker(m["name"], names), m["text"].strip()) if m else ("Unknown", line)
            utterances.append(Utterance(cue[0], cue[1], who, re.sub(r"<[^>]+>", "", text)))
            cue = None
    end = max((u.end for u in utterances), default=0.0)
    return Imported("vtt", "", None, end, tuple(utterances))


def _parse_plain(lines: list[str], names: Sequence[str]) -> Imported:
    utterances = []
    for line in lines:
        if m := (OURS.match(line.strip()) or PLAIN.match(line.strip())):
            start = seconds(m["ts"])
            utterances.append(Utterance(start, start, _speaker(m["name"], names), m["text"].strip()))
    end = max((u.start for u in utterances), default=0.0)
    return Imported("text", "", None, end, tuple(utterances))


def parse_lines(lines: list[str], user_names: Sequence[str] = ()) -> Imported:
    if lines and lines[0].strip().startswith("WEBVTT"):
        parsed = _parse_vtt(lines, user_names)
    elif any(TEAMS_SPEAKER.match(line.strip()) for line in lines):
        parsed = _parse_teams(lines, user_names)
    else:
        parsed = _parse_plain(lines, user_names)
    if not parsed.utterances:
        raise ValueError("no speaker turns found; expected a Teams/Zoom/Meet transcript (.docx, .vtt or .txt)")
    return parsed


def parse_transcript_md(text: str) -> tuple[Utterance, ...]:
    """Our own transcript.md back into utterances (unclear markers dropped). The file has start times only, so
    an utterance ends at the next one or after a typical speaking time for its words, whichever is sooner."""
    rows = [(seconds(m["ts"]), m["name"], m["text"]) for line in text.splitlines() if (m := OURS.match(line))]

    def end(i: int, start: float, said: str) -> float:
        spoken = start + max(2.0, len(said.split()) * SECONDS_PER_WORD)
        return min(rows[i + 1][0], spoken) if i + 1 < len(rows) else start

    return tuple(Utterance(start, end(i, start, said), who, said) for i, (start, who, said) in enumerate(rows))


def combine(recorded: Sequence[Utterance], imported: Sequence[Utterance], offset_s: float,
            imported_end_s: float) -> tuple[Utterance, ...]:
    """The import (shifted onto the meeting's timeline) wins inside the span it covers; the recording elsewhere."""
    lo, hi = offset_s, offset_s + imported_end_s

    def covered(u: Utterance) -> bool:  # mostly inside the imported span (a line can run across its start)
        if u.end <= u.start:
            return lo <= u.start <= hi
        return (min(u.end, hi) - max(u.start, lo)) / (u.end - u.start) > 0.5

    kept = [u for u in recorded if not covered(u)]
    shifted = [Utterance(u.start + offset_s, u.end + offset_s, u.speaker, u.text) for u in imported]
    return tuple(sorted([*kept, *shifted], key=lambda u: u.start))


def _local(value: dt.datetime) -> dt.datetime:
    return value if value.tzinfo else value.astimezone()


def _overlapping_meeting(sakshi: Path, start: dt.datetime, end: dt.datetime) -> Path | None:
    for meta_path in sorted((sakshi / "meetings").glob("*/meta.toml")):
        meta = read_meta(meta_path.parent)
        try:
            m_start = dt.datetime.fromisoformat(meta["started_at"])
            m_end = dt.datetime.fromisoformat(meta.get("ended_at") or meta["started_at"])
        except (KeyError, ValueError):
            continue
        if meta.get("status") != "transcribed" or meta.get("merged_into"):
            continue
        if start <= m_end + dt.timedelta(seconds=COMBINE_GAP_S) and end >= m_start:
            return meta_path.parent
    return None


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:40] or "imported"


def _write_transcript(folder: Path, meta: dict, project: str, utterances: Sequence[Utterance]) -> None:
    header = {"Title": meta.get("title", ""), "Description": meta.get("description", ""), "Project": project,
              "Started": meta.get("started_at", ""), "Duration": format_ts(meta.get("duration_s", 0)),
              "Mode": meta.get("mode", ""), "Engine": meta.get("engine", "")}
    header = {k: v for k, v in header.items() if v}
    markdown = render_markdown(meta.get("title") or folder.name, header, utterances, [])
    (folder / "transcript.md").write_text(markdown, encoding="utf-8")


def _keep_source(folder: Path, path: Path, parsed: Imported, offset_s: float) -> dict:
    (folder / "imported").mkdir(exist_ok=True)
    shutil.copy2(path, folder / "imported" / path.name)
    return {"file": f"imported/{path.name}", "format": parsed.format, "offset_s": round(offset_s, 1),
            "at": dt.datetime.now().astimezone().isoformat(timespec="seconds")}


def import_transcript(home: Path, sakshi: Path, path: Path, into: str | None = None, new: bool = False,
                      title: str | None = None, started: dt.datetime | None = None) -> Path:
    """Import a transcript file into the project; returns the meeting folder it landed in."""
    parsed = parse_lines(read_lines(path), user_names(home))
    start = _local(started or parsed.started_at or dt.datetime.fromtimestamp(path.stat().st_mtime))
    end = start + dt.timedelta(seconds=parsed.duration_s)
    target = sakshi / "meetings" / into if into else (None if new else _overlapping_meeting(sakshi, start, end))
    project = load_project(sakshi).name
    if target is not None:
        return _combine_into(target, project, path, parsed, start, end)
    return _new_meeting(sakshi, project, path, parsed, start, title)


def _combine_into(folder: Path, project: str, path: Path, parsed: Imported, start: dt.datetime,
                  end: dt.datetime) -> Path:
    meta = read_meta(folder)
    m_start = dt.datetime.fromisoformat(meta["started_at"])
    offset = (start - m_start).total_seconds()
    transcript = folder / "transcript.md"
    if not (folder / "transcript.recorded.md").exists() and transcript.exists():
        shutil.copy2(transcript, folder / "transcript.recorded.md")
    recorded = parse_transcript_md(transcript.read_text(encoding="utf-8")) if transcript.exists() else ()
    utterances = combine(recorded, parsed.utterances, offset, parsed.duration_s)
    if offset < 0:  # the import started first: move the meeting's start back
        utterances = tuple(Utterance(u.start - offset, u.end - offset, u.speaker, u.text) for u in utterances)
        m_start, offset = start, 0.0
    m_end = max(dt.datetime.fromisoformat(meta.get("ended_at") or meta["started_at"]), end)
    sources = [*meta.get("imported", []), _keep_source(folder, path, parsed, offset)]
    engine = meta.get("engine", "")
    engine = engine if f"imported:{parsed.format}" in engine else " + ".join(filter(None, [engine, f"imported:{parsed.format}"]))
    new_meta = {k: v for k, v in meta.items() if not k.startswith("ledger_")}
    new_meta |= {"started_at": m_start.isoformat(timespec="seconds"), "ended_at": m_end.isoformat(timespec="seconds"),
                 "duration_s": round((m_end - m_start).total_seconds(), 1), "engine": engine, "imported": sources,
                 "ledger_attempts": 0}
    _replace_meta(folder, new_meta)
    _write_transcript(folder, new_meta, project, utterances)
    withdraw_meeting(folder.parent.parent, folder.name)
    return folder


def _new_meeting(sakshi: Path, project: str, path: Path, parsed: Imported, start: dt.datetime,
                 title: str | None) -> Path:
    name = title or parsed.title or path.stem
    folder = sakshi / "meetings" / f"{start:%Y-%m-%d-%H%M}-{_slug(name)}"
    if folder.exists():
        raise ValueError(f"{folder.name} already exists; use --into {folder.name} to combine with it")
    folder.mkdir(parents=True)
    end = start + dt.timedelta(seconds=parsed.duration_s)
    meta = {"project": project, "title": name, "description": "", "attendees": [], "mode": "assist",
            "source": f"import:{parsed.format}", "status": "transcribed",
            "started_at": start.isoformat(timespec="seconds"), "ended_at": end.isoformat(timespec="seconds"),
            "duration_s": round(parsed.duration_s, 1), "engine": f"imported:{parsed.format}",
            "engine_reason": "imported transcript", "transcript": "transcript.md", "ledger_attempts": 0,
            "processed_at": dt.datetime.now().astimezone().isoformat(timespec="seconds")}
    meta["imported"] = [_keep_source(folder, path, parsed, 0.0)]
    _replace_meta(folder, meta)
    _write_transcript(folder, meta, project, parsed.utterances)
    return folder


def _replace_meta(folder: Path, meta: dict) -> None:
    tmp = folder / "meta.toml.tmp"
    tmp.write_text(tomli_w.dumps(meta), encoding="utf-8")
    tmp.replace(folder / "meta.toml")
