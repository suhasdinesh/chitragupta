"""Transcript model, cleanup, gap detection and markdown rendering."""

from dataclasses import dataclass
from itertools import chain
from typing import Iterable, Mapping, Sequence

Span = tuple[float, float]

# Speech regions shorter than this are not worth an [unclear] marker.
MIN_UNCLEAR_S = 3.0
# Below this many words per second, an utterance does not count as covering its span.
MIN_WORDS_PER_S = 0.3


@dataclass(frozen=True)
class Utterance:
    start: float
    end: float
    speaker: str
    text: str

    @property
    def words(self) -> int:
        return len(self.text.split())


def _has_content(text: str) -> bool:
    return any(ch.isalnum() for ch in text)


def clean(utterances: Iterable[Utterance]) -> tuple[Utterance, ...]:
    """Strip whitespace and drop empty or punctuation-only utterances."""
    stripped = (Utterance(u.start, u.end, u.speaker, u.text.strip()) for u in utterances)
    return tuple(u for u in stripped if _has_content(u.text))


ME = "Me"
# A "Me" line this close in time to someone else's line, with this much of its words
# contained in theirs, is the mic hearing the speakers (no headphones), not the user.
ECHO_WINDOW_S = 5.0
ECHO_MIN_OVERLAP = 0.75
ECHO_MIN_WORDS = 4


def _words(text: str) -> list[str]:
    return ["".join(ch for ch in w.lower() if ch.isalnum()) for w in text.split()]


def _contained(short: str, long: str) -> float:
    """Fraction of `short`'s words that also appear in `long`."""
    short_words = [w for w in _words(short) if w]
    long_words = set(_words(long))
    return sum(w in long_words for w in short_words) / len(short_words) if short_words else 0.0


def drop_echoes(utterances: Sequence[Utterance]) -> tuple[Utterance, ...]:
    """Remove "Me" lines that duplicate another speaker's nearby line (speaker bleed into the mic)."""
    others = [u for u in utterances if u.speaker != ME]

    def is_echo(u: Utterance) -> bool:
        if u.speaker != ME or u.words < ECHO_MIN_WORDS:
            return False
        return any(
            abs(o.start - u.start) <= ECHO_WINDOW_S and _contained(u.text, o.text) >= ECHO_MIN_OVERLAP
            for o in others
        )

    return tuple(u for u in utterances if not is_echo(u))


def merge(*tracks: Iterable[Utterance]) -> tuple[Utterance, ...]:
    """Interleave utterances from several tracks by start time."""
    return tuple(sorted(chain(*tracks), key=lambda u: (u.start, u.end)))


def _subtract(span: Span, covers: Sequence[Span]) -> list[Span]:
    remaining = [span]
    for c_start, c_end in covers:
        next_remaining = []
        for r_start, r_end in remaining:
            if c_end <= r_start or c_start >= r_end:
                next_remaining.append((r_start, r_end))
                continue
            if c_start > r_start:
                next_remaining.append((r_start, c_start))
            if c_end < r_end:
                next_remaining.append((c_end, r_end))
        remaining = next_remaining
    return remaining


def unclear_spans(
    speech: Sequence[Span],
    utterances: Sequence[Utterance],
    min_len: float = MIN_UNCLEAR_S,
    min_words_per_s: float = MIN_WORDS_PER_S,
) -> list[Span]:
    """Speech regions (from VAD) that no adequately dense utterance covers.

    These become [unclear] markers so the transcript never silently drops speech.
    """
    covers = sorted(
        (u.start, u.end)
        for u in utterances
        if u.end > u.start and u.words / (u.end - u.start) >= min_words_per_s
    )
    gaps = (gap for region in speech for gap in _subtract(region, covers))
    return [gap for gap in gaps if gap[1] - gap[0] >= min_len]


def format_ts(seconds: float) -> str:
    total = int(seconds)
    hours, rest = divmod(total, 3600)
    minutes, secs = divmod(rest, 60)
    return f"{hours}:{minutes:02d}:{secs:02d}" if hours else f"{minutes:02d}:{secs:02d}"


def render_markdown(
    title: str,
    header: Mapping[str, str],
    utterances: Sequence[Utterance],
    unclear: Sequence[Span],
) -> str:
    """Render a timestamped transcript with speaker labels and [unclear ▶] markers."""
    head = [f"# {title}"]
    if header:
        head.append("\n".join(f"- **{key}:** {value}" for key, value in header.items()))

    events = [(u.start, f"[{format_ts(u.start)}] **{u.speaker}:** {u.text}") for u in utterances]
    events += [
        (start, f"[{format_ts(start)}] *[unclear {format_ts(start)}–{format_ts(end)} ▶]*")
        for start, end in unclear
    ]
    body = [text for _, text in sorted(events, key=lambda event: event[0])]
    return "\n\n".join(head + body) + "\n"
