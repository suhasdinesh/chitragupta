"""Project vocabulary learned from meetings: names and jargon the transcriber should spell right.

The summary + ledger call to Claude also returns the meeting's key names and terms, each with the misspellings
the transcript actually used (`heard_as`). They collect in <.sakshi>/vocabulary.json, apart from the glossary the
user curates in project.toml, and the transcribers (Apex, Sarvam, live captions) and the next extraction get both:
the user's glossary first, then learned terms seen in the most meetings, within what a Whisper prompt can hold.
"""

import datetime as dt
import json
from pathlib import Path
from typing import Iterable, Sequence

VOCAB_FILE = "vocabulary.json"
GLOSSARY_MAX_CHARS = 700  # Whisper keeps at most ~224 prompt tokens; the rest would be cut silently
MAX_TERMS_PER_MEETING = 25
MAX_TERM_CHARS = 60
MAX_HEARD_AS = 8
KINDS = ("person", "term")

SCHEMA = {
    "type": "array",
    "items": {
        "type": "object",
        "additionalProperties": False,
        "required": ["term", "kind", "heard_as"],
        "properties": {
            "term": {"type": "string"},
            "kind": {"enum": list(KINDS)},
            "heard_as": {"type": "array", "items": {"type": "string"}},
        },
    },
}

INSTRUCTIONS = """`vocabulary`: names of people, organisations, products and project-specific jargon from this meeting
that speech recognition gets wrong or could: the correct spelling as `term` (use the glossary's spelling when it
has one), `kind` person or term, and `heard_as`: the misspellings exactly as they appear in this transcript
(empty if it was spelled right). Skip everyday words and generic tech terms. List a glossary term again only
when the transcript misspelled it. At most 20."""


def _path(sakshi: Path) -> Path:
    return sakshi / VOCAB_FILE


def load(sakshi: Path) -> dict:
    path = _path(sakshi)
    if not path.exists():
        return {"terms": {}, "meetings": []}
    data = json.loads(path.read_text(encoding="utf-8"))
    return {"terms": data.get("terms", {}), "meetings": data.get("meetings", [])}


def _save(sakshi: Path, data: dict) -> None:
    tmp = _path(sakshi).with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(_path(sakshi))


def _clean(text: object) -> str:
    return " ".join(str(text).split())[:MAX_TERM_CHARS] if isinstance(text, str) else ""


def learn(sakshi: Path, meeting: str, items: Iterable[dict], today: dt.date | None = None) -> list[str]:
    """Merge one meeting's vocabulary into the project's. Returns the terms that are new to the project."""
    today_iso = (today or dt.date.today()).isoformat()
    data = load(sakshi)
    terms = data["terms"]
    by_lower = {term.lower(): term for term in terms}
    added = []
    for item in list(items)[:MAX_TERMS_PER_MEETING]:
        if not isinstance(item, dict):
            continue
        term = _clean(item.get("term"))
        if len(term) < 2:
            continue
        key = by_lower.get(term.lower(), term)
        heard = [h for h in (_clean(h) for h in item.get("heard_as") or []) if h and h.lower() != term.lower()]
        existing = terms.get(key)
        if existing is None:
            existing = {"kind": item.get("kind") if item.get("kind") in KINDS else "term", "heard_as": [],
                        "meetings": [], "first_seen": today_iso}
            by_lower[term.lower()] = key
            added.append(key)
        merged_heard = existing["heard_as"] + [h for h in heard if h not in existing["heard_as"]]
        meetings = existing["meetings"] + ([meeting] if meeting not in existing["meetings"] else [])
        terms[key] = {**existing, "heard_as": merged_heard[-MAX_HEARD_AS:], "meetings": meetings, "last_seen": today_iso}
    meetings_done = data["meetings"] + ([meeting] if meeting not in data["meetings"] else [])
    _save(sakshi, {"terms": terms, "meetings": meetings_done})
    return added


def forget(sakshi: Path, term: str) -> bool:
    data = load(sakshi)
    match = next((t for t in data["terms"] if t.lower() == term.lower()), None)
    if match is None:
        return False
    _save(sakshi, {**data, "terms": {t: v for t, v in data["terms"].items() if t != match}})
    return True


def forget_meeting(sakshi: Path, meeting: str) -> list[str]:
    """A meeting was deleted: terms learned only from it go, the rest just lose it. Returns the terms removed."""
    data = load(sakshi)
    if meeting not in data["meetings"] and not any(meeting in t["meetings"] for t in data["terms"].values()):
        return []
    kept, removed = {}, []
    for term, info in data["terms"].items():
        meetings = [m for m in info["meetings"] if m != meeting]
        if meetings or not info["meetings"]:
            kept[term] = {**info, "meetings": meetings}
        else:
            removed.append(term)
    _save(sakshi, {"terms": kept, "meetings": [m for m in data["meetings"] if m != meeting]})
    return removed


def ranked(sakshi: Path) -> tuple[str, ...]:
    """Learned terms, most useful first: seen in the most meetings, then most recently."""
    terms = load(sakshi)["terms"]
    order = sorted(terms, key=lambda t: (len(terms[t]["meetings"]), terms[t].get("last_seen", "")), reverse=True)
    return tuple(order)


def combine(curated: Sequence[str], learned: Sequence[str], max_chars: int = GLOSSARY_MAX_CHARS) -> tuple[str, ...]:
    """The user's glossary in full, then learned terms not already in it, while the list fits a Whisper prompt."""
    result = list(curated)
    seen = {term.lower() for term in curated}
    length = len(", ".join(result))
    for term in learned:
        if term.lower() in seen:
            continue
        extra = len(term) + (2 if result else 0)
        if length + extra > max_chars:
            break
        result.append(term)
        seen.add(term.lower())
        length += extra
    return tuple(result)


def hints(sakshi: Path, glossary: Sequence[str]) -> str:
    """The glossary for Claude, with known misspellings: "Nina (heard as Nino, Neeju), Sam, …"."""
    terms = {t.lower(): v for t, v in load(sakshi)["terms"].items()}
    parts = []
    for term in glossary:
        heard = terms.get(term.lower(), {}).get("heard_as", [])
        parts.append(f"{term} (heard as {', '.join(heard)})" if heard else term)
    return ", ".join(parts)
