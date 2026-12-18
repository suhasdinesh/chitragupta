"""Pre-meeting brief: what happened last time and what is still open, most relevant first."""

import datetime as dt
import re
from pathlib import Path
from typing import Sequence

from chitragupta.ledger import Entry, load_ledger
from chitragupta.meetings import read_meta

MAX_ITEMS = {"action": 12, "question": 8, "risk": 6, "decision": 10}
SECTIONS = [("action", "Open actions"), ("question", "Open questions"), ("risk", "Risks")]
_WORD = re.compile(r"[a-z0-9]{4,}")


def _words(text: str) -> set[str]:
    return set(_WORD.findall(text.lower()))


def relevance(text: str, topic: str, attendees: Sequence[str] = ()) -> int:
    """How strongly an item relates to the meeting: shared topic words, plus attendees it mentions."""
    score = len(_words(text) & _words(topic))
    lowered = text.lower()
    score += sum(3 for name in attendees if name and name.lower() in lowered)
    return score


def _is_overdue(entry: Entry, today: dt.date) -> bool:
    return bool(entry.due) and entry.due < today.isoformat()


def _line(entry: Entry, today: dt.date) -> str:
    extras = [f"owner: {entry.owner}" if entry.owner else "", f"due: {entry.due}" if entry.due else "",
              "⚠ overdue" if _is_overdue(entry, today) else ""]
    tail = " · ".join(x for x in extras if x)
    return f"- **{entry.id}** {entry.statement}" + (f" — {tail}" if tail else "") + f" `{entry.where}`"


def _last_meeting(sakshi: Path) -> tuple[str, str, str] | None:
    """(title, date, summary) of the most recent processed meeting."""
    latest = None
    for meta_file in sakshi.glob("meetings/*/meta.toml"):
        meta = read_meta(meta_file.parent)
        if meta.get("merged_into") or meta.get("status") != "transcribed":
            continue
        if latest is None or meta.get("started_at", "") > latest[1].get("started_at", ""):
            latest = (meta_file.parent, meta)
    if latest is None:
        return None
    folder, meta = latest
    summary_file = folder / "summary.md"
    summary = summary_file.read_text(encoding="utf-8").strip() if summary_file.exists() else ""
    return meta.get("title") or folder.name, meta.get("started_at", "")[:10], summary


def build_brief(sakshi: Path, title: str, description: str = "", attendees: Sequence[str] = (),
                today: dt.date | None = None) -> str:
    today = today or dt.date.today()
    topic = f"{title} {description}"
    ledger = load_ledger(sakshi)
    open_entries = [e for e in ledger.entries if e.status in {"active", "open", "parked"}]

    def ranked(entry_type: str) -> list[Entry]:
        items = [e for e in open_entries if e.type == entry_type]
        return sorted(items, key=lambda e: (
            -relevance(f"{e.statement} {e.owner or ''} {e.who}", topic, attendees),
            not _is_overdue(e, today),
            e.due or "9999",
        ))[: MAX_ITEMS[entry_type]]

    lines = [f"# Brief — {title}", ""]
    details = [today.isoformat(), description, f"with {', '.join(attendees)}" if attendees else ""]
    lines += [" · ".join(x for x in details if x), ""]

    last = _last_meeting(sakshi)
    if last:
        last_title, last_date, summary = last
        lines += [f"## Last time: {last_title} ({last_date})", summary or "- (no summary yet)", ""]
    else:
        lines += ["No earlier meetings in this project yet.", ""]

    for entry_type, heading in SECTIONS:
        items = ranked(entry_type)
        if items:
            lines += [f"## {heading}", *(_line(e, today) for e in items), ""]

    recent_meetings = sorted({e.meeting for e in ledger.entries if e.type == "decision"}, reverse=True)[:2]
    decisions = [e for e in ranked("decision") if e.meeting in recent_meetings]
    if decisions:
        lines += ["## Recent decisions", *(_line(e, today) for e in decisions), ""]

    if ledger.pending_reviews:
        lines += ["## Needs your review",
                  *(f"- {r['existing_id']}: {r['new_statement']}" for r in ledger.pending_reviews), ""]
    return "\n".join(lines).rstrip() + "\n"


FOCUS_PROMPT = """You are preparing the user (shown as "Me" in transcripts and the ledger) for a meeting. Below is a
brief built from the project's ledger and last meeting. Write 3–5 markdown bullets ("- ") under no heading: the most important things to raise,
confirm or follow up in THIS meeting, given its title, description and attendees. Cite ledger ids like A-002.
Be concrete and brief. Output only the bullets.

"""
