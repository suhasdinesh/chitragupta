"""Name the "Others" in a transcript from the browser's speaker signals (speakers.probe.json, see speakerlog.py).

Google Meet gives every participant tile a stable id (`spaces/…/devices/397`) and name, and animates a speaking
indicator on the tile (an element with class IisKdb) while that person talks. From the probe log we build, per
person, the moments their indicator moved, and give each "Others" utterance to the person whose indicator moved
most during it. The indicator trails the audio by ~0.25 s. An utterance stays "Others" unless one person clearly
dominates; a meeting with a single other person names all of their lines. Diarized labels from Sarvam
("Speaker 2") are renamed as a whole, by majority over that label's utterances.
"""

import datetime as dt
import re
from collections import Counter
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Sequence

import numpy as np

from chitragupta.transcript import ME, Utterance

BIN_S = 0.25
LAG_S = 0.25            # the indicator starts moving this long after the voice
SPREAD_BINS = 2         # one indicator change marks ±0.5 s as speaking
MIN_SHARE = 0.6         # the winner's share of all indicator activity during the utterance
MIN_COVER = 0.2         # and it must cover this much of the utterance
MIN_LABEL_VOTES = 0.6   # Sarvam speaker labels: share of their utterances that must agree on one person

MEET_INDICATOR = "IisKdb"
_TILE = re.compile(r"data-participant-id=(spaces/[^\]]+/devices/\d+)\]")


@dataclass(frozen=True)
class Participant:
    id: str
    name: str
    is_self: bool


# ---- who is in the meeting -------------------------------------------------------------------------------------------

def _name_from_tile_text(text: str) -> str | None:
    """Meet repeats the name on the tile: "Nina Prakash Nina Prakash" → "Nina Prakash"."""
    words = text.split()
    half = len(words) // 2
    if half and len(words) % 2 == 0 and words[:half] == words[half:]:
        return " ".join(words[:half])
    return None


def participants(sessions: Sequence[dict], user_names: Sequence[str] = ()) -> dict[str, Participant]:
    """Tile id → person, from the roster snapshots. Presentation tiles (screen shares) are left out."""
    names: dict[str, Counter] = {}
    presenting, marked_self = set(), set()
    for session in sessions:
        for event in session.get("events", []):
            if event.get("k") != "roster":
                continue
            for row in event.get("v") or []:
                parts = [part.strip() for part in str(row).split(" | ")]
                if len(parts) < 3 or not parts[0].startswith("spaces/"):
                    continue
                tile, label, text = parts[0], parts[1], parts[2]
                if "Presentation" in text or "presentation" in text:
                    presenting.add(tile)
                    continue
                if "(You)" in text:
                    marked_self.add(tile)
                name = label if label not in ("", "null") else _name_from_tile_text(text)
                if name:
                    names.setdefault(tile, Counter())[name] += 1
    mine = {n.lower() for n in user_names}
    result = {}
    for tile, counter in names.items():
        if tile in presenting:
            continue
        name = counter.most_common(1)[0][0]
        is_self = tile in marked_self or (not marked_self and name.split()[0].lower() in mine)
        result[tile] = Participant(tile, name, is_self)
    return result


# ---- when each person spoke ------------------------------------------------------------------------------------------

def activity(sessions: Sequence[dict], people: dict[str, Participant], start_ms: float, duration_s: float) -> dict[str, np.ndarray]:
    """Person's name → per-bin flags (BIN_S seconds, transcript time) for when their speaking indicator moved."""
    bins = int(duration_s / BIN_S) + 1
    result = {p.name: np.zeros(bins, dtype=bool) for p in people.values()}
    for session in sessions:
        for event in session.get("events", []):
            if event.get("k") != "attr" or event.get("a") != "class" or MEET_INDICATOR not in (event.get("v") or ""):
                continue
            match = _TILE.search(event.get("anchor") or "")
            person = people.get(match.group(1)) if match else None
            if person is None:
                continue
            index = int(((event["t"] - start_ms) / 1000 - LAG_S) / BIN_S)
            if -SPREAD_BINS <= index < bins + SPREAD_BINS:
                result[person.name][max(0, index - SPREAD_BINS):max(0, index + SPREAD_BINS + 1)] = True
    return result


def _who(utterance: Utterance, active: dict[str, np.ndarray]) -> str | None:
    first = int(utterance.start / BIN_S)
    last = max(first + 1, int(utterance.end / BIN_S) + 1)
    counts = {name: int(flags[first:last].sum()) for name, flags in active.items()}
    total = sum(counts.values())
    if not total:
        return None
    name, best = max(counts.items(), key=lambda item: item[1])
    return name if best >= MIN_SHARE * total and best >= MIN_COVER * (last - first) else None


# ---- labelling -------------------------------------------------------------------------------------------------------

def label(utterances: Sequence[Utterance], sessions: Sequence[dict], start_ms: float,
          user_names: Sequence[str] = ()) -> tuple[tuple[Utterance, ...], dict[str, int]]:
    """Give "Others" (and Sarvam's "Speaker N") lines their speakers' names. Returns the new utterances and how
    many lines each person got. "Me" lines are never touched."""
    people = participants(sessions, user_names)
    others = {p.name for p in people.values() if not p.is_self}
    if not others or not utterances:
        return tuple(utterances), {}
    duration = max(u.end for u in utterances)
    active = {name: flags for name, flags in activity(sessions, people, start_ms, duration).items() if name in others}

    guesses = [None if u.speaker == ME else (next(iter(others)) if len(others) == 1 else _who(u, active))
               for u in utterances]
    renames = {}
    for speaker in {u.speaker for u in utterances if u.speaker not in (ME, "Others")}:  # diarized labels
        votes = Counter(g for u, g in zip(utterances, guesses) if u.speaker == speaker and g)
        lines = sum(1 for u in utterances if u.speaker == speaker)
        if votes:
            name, count = votes.most_common(1)[0]
            if count >= MIN_LABEL_VOTES * lines:
                renames[speaker] = name

    labelled = []
    for utterance, guess in zip(utterances, guesses):
        if utterance.speaker == "Others" and guess:
            labelled.append(replace(utterance, speaker=guess))
        elif utterance.speaker in renames:
            labelled.append(replace(utterance, speaker=renames[utterance.speaker]))
        else:
            labelled.append(utterance)
    counts = Counter(u.speaker for u, old in zip(labelled, utterances) if u.speaker != old.speaker)
    return tuple(labelled), dict(counts)


def recording_start_ms(folder: Path, meta: dict) -> float | None:
    """When transcript time 0 was, to the millisecond: the capture log's session start (meta.toml keeps seconds)."""
    log = folder / "capture.log"
    if log.exists():
        for line in log.read_text(encoding="utf-8", errors="replace").splitlines():
            if "session: start" in line:
                try:
                    return dt.datetime.fromisoformat(line.split(" ", 1)[0].replace("Z", "+00:00")).timestamp() * 1000
                except ValueError:
                    break
    started = meta.get("started_at")
    return dt.datetime.fromisoformat(started).timestamp() * 1000 if started else None


# ---- relabelling an existing transcript.md ---------------------------------------------------------------------------

_LINE = re.compile(r"^\[(?:(\d+):)?(\d+):(\d+)\] \*\*(.+?):\*\* (.*)$")
WORDS_PER_S = 2.5  # transcript.md keeps only start times: a line's length is estimated from its words


def parse_lines(markdown: str) -> list[tuple[int, Utterance]]:
    """(line index, utterance) for each speaker line; it ends after its words are spoken, or at the next line."""
    lines = markdown.split("\n")
    found = []
    for index, line in enumerate(lines):
        match = _LINE.match(line)
        if match:
            hours, minutes, seconds = int(match.group(1) or 0), int(match.group(2)), int(match.group(3))
            found.append((index, hours * 3600 + minutes * 60 + seconds, match.group(4), match.group(5)))
    result = []
    for position, (index, start, speaker, text) in enumerate(found):
        spoken = start + max(1.0, len(text.split()) / WORDS_PER_S)
        following = [s for _, s, _, _ in found[position + 1:] if s > start]
        end = min(spoken, following[0]) if following else spoken
        result.append((index, Utterance(float(start), float(max(end, start + 1)), speaker, text)))
    return result


def relabel_markdown(markdown: str, sessions: Sequence[dict], start_ms: float,
                     user_names: Sequence[str] = ()) -> tuple[str, dict[str, int]]:
    parsed = parse_lines(markdown)
    labelled, counts = label([u for _, u in parsed], sessions, start_ms, user_names)
    lines = markdown.split("\n")
    for (index, old), new in zip(parsed, labelled):
        if new.speaker != old.speaker:
            lines[index] = lines[index].replace(f"**{old.speaker}:**", f"**{new.speaker}:**", 1)
    return "\n".join(lines), counts
