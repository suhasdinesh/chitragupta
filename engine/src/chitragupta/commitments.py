"""My commitments: open actions I own (or said I'd do) across every registered project."""

import datetime as dt
from pathlib import Path
from typing import Sequence

from chitragupta.home import load_registry
from chitragupta.ledger import MANUAL, load_ledger

DUE_SOON_DAYS = 3
PERSONAL = "Personal"
PERSONAL_DIR = "personal"


def _mine(owner: str | None, who: str, names: Sequence[str]) -> bool:
    if who == "Me" and not owner:
        return True
    owner_lower = (owner or "").lower()
    return any(name.lower() in owner_lower for name in names if name) or "me" in [o.strip().lower() for o in owner_lower.split(",")]


def personal_sakshi(home: Path) -> Path:
    """The ledger for commitments that belong to no project (personal, cross-team)."""
    return home / PERSONAL_DIR


def _ledgers(home: Path) -> list[tuple[str, str, Path]]:
    """(name, folder shown to the user, ledger dir) for every project, then the personal list."""
    out = [(p.name, str(p.path), p.sakshi) for p in load_registry(home)]
    return out + [(PERSONAL, str(personal_sakshi(home)), personal_sakshi(home))]


def _kind(entry, names: Sequence[str]) -> str | None:
    """mine: I own it. waiting: someone else owns it and I raised it (in a meeting or by hand). Else not listed."""
    if _mine(entry.owner, entry.who, names):
        return "mine"
    if entry.owner and entry.who == "Me":
        return "waiting"
    return None


def commitments(home: Path, names: Sequence[str], today: dt.date | None = None,
                include_waiting: bool = False) -> list[dict]:
    """Open actions for the user (and, with include_waiting, what others owe them), overdue first, then by due
    date (undated last)."""
    today = today or dt.date.today()
    items = []
    for name, folder, sakshi in _ledgers(home):
        if not (sakshi / "ledger.jsonl").exists():
            continue
        for e in load_ledger(sakshi).entries:
            kind = _kind(e, names) if e.type == "action" and e.status == "open" else None
            if kind is None or (kind == "waiting" and not include_waiting):
                continue
            items.append({
                "project": name, "project_path": folder, "sakshi": str(sakshi), "id": e.id, "kind": kind,
                "statement": e.statement, "owner": e.owner, "due": e.due, "meeting": e.meeting,
                "timestamp": e.timestamp, "manual": e.meeting == MANUAL,
                "overdue": bool(e.due) and e.due < today.isoformat(),
            })
    return sorted(items, key=lambda c: (not c["overdue"], c["due"] or "9999-99-99", c["project"], c["id"]))


def digest_text(items: Sequence[dict], today: dt.date | None = None) -> str:
    """One notification-sized line: counts, then the most urgent items."""
    if not items:
        return "No open commitments."
    today = today or dt.date.today()
    soon = (today + dt.timedelta(days=DUE_SOON_DAYS)).isoformat()
    overdue = [c for c in items if c["overdue"]]
    due_soon = [c for c in items if not c["overdue"] and c["due"] and c["due"] <= soon]
    counts = [f"{len(overdue)} overdue" if overdue else "", f"{len(due_soon)} due in {DUE_SOON_DAYS} days" if due_soon else "",
              f"{len(items)} open"]
    top = "; ".join(f"{c['statement']} ({c['due'] or 'no date'})" for c in (overdue + due_soon)[:2])
    return ", ".join(x for x in counts if x) + (f" — {top}" if top else "")
