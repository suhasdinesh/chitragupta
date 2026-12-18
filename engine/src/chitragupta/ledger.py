"""The project ledger: append-only ops in ledger.jsonl, folded into current entries.

Ops: {"op": "add", "entry": {...}} and {"op": "update", "id", "status", "meeting", "timestamp", "quote", "note"}.
Contradictions never change the ledger directly; they go to review.jsonl for the user to confirm.
"""

import datetime as dt
import fcntl
import functools
import json
import re
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

TYPES = {
    "decision": ("D", "active", {"active", "superseded"}),
    "action": ("A", "open", {"open", "done", "dropped"}),
    "question": ("Q", "open", {"open", "answered"}),
    "constraint": ("C", "active", {"active", "superseded"}),
    "risk": ("R", "open", {"open", "mitigated", "happened", "closed"}),
    "idea": ("I", "parked", {"parked", "adopted", "dropped"}),
}
SECTION_TITLES = {
    "decision": "Decisions", "action": "Actions", "question": "Open questions",
    "constraint": "Constraints", "risk": "Risks", "idea": "Ideas",
}
OPEN_STATUSES = {"active", "open", "parked"}
UNATTRIBUTED = {"unknown", "Others", "Room"}  # generic track labels, not guessed names
EDITABLE = ("statement", "owner", "due")  # fields an "edit" op may change; "" clears owner/due
TIMESTAMP = re.compile(r"^\d{1,2}:\d{2}(:\d{2})?$")


@dataclass(frozen=True)
class Entry:
    id: str
    type: str
    statement: str
    who: str
    who_verified: bool
    meeting: str
    timestamp: str
    quote: str
    status: str
    owner: str | None = None
    due: str | None = None

    @property
    def where(self) -> str:
        return "added by hand" if self.meeting == "manual" else f"{self.meeting} {self.timestamp}"


@dataclass(frozen=True)
class Ledger:
    entries: tuple[Entry, ...] = ()
    ops: tuple[dict, ...] = ()
    reviews: tuple[dict, ...] = ()

    def get(self, entry_id: str) -> Entry | None:
        return next((e for e in self.entries if e.id == entry_id), None)

    def history(self, entry_id: str) -> list[dict]:
        out = []
        for op in self.ops:
            if op["op"] == "add" and op["entry"]["id"] == entry_id:
                out.append({"status": op["entry"]["status"], "meeting": op["entry"]["meeting"]})
            elif op["op"] == "update" and op["id"] == entry_id:
                out.append({"status": op["status"], "meeting": op["meeting"]})
        return out

    @property
    def pending_reviews(self) -> list[dict]:
        latest: dict[str, dict] = {}
        for record in self.reviews:  # review.jsonl is append-only; the last record per review_id wins
            latest[record["review_id"]] = {**latest.get(record["review_id"], {}), **record}
        return [r for r in latest.values() if r.get("status") == "pending"]


@dataclass(frozen=True)
class ApplyReport:
    added: int = 0
    updated: int = 0
    flagged: int = 0
    rejected: tuple[str, ...] = field(default_factory=tuple)


def _locked(write):
    """Serialize ledger writers per project (the app and the worker both append): read, pick ids, append."""
    @functools.wraps(write)
    def run(project_dir: Path, *args, **kwargs):
        project_dir.mkdir(parents=True, exist_ok=True)
        with (project_dir / ".ledger.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            try:
                return write(project_dir, *args, **kwargs)
            finally:
                fcntl.flock(lock, fcntl.LOCK_UN)
    return run


def _read_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def _append_jsonl(path: Path, records: list[dict]) -> None:
    if not records:
        return
    with path.open("a", encoding="utf-8") as f:
        for record in records:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")


def _op_meeting(op: dict) -> str | None:
    return op["entry"]["meeting"] if op["op"] == "add" else op.get("meeting")


def fold(ops: list[dict]) -> tuple[Entry, ...]:
    """Replay the ops. A withdraw op cancels every earlier add/update from its meeting (re-extraction)."""
    withdrawn_before = {op["meeting"]: i for i, op in enumerate(ops) if op["op"] == "withdraw"}
    entries: dict[str, Entry] = {}
    for i, op in enumerate(ops):
        if i < withdrawn_before.get(_op_meeting(op), -1):
            continue
        if op["op"] == "add":
            entry = Entry(**op["entry"])
            entries[entry.id] = entry
        elif op["op"] == "update" and op["id"] in entries:
            entries[op["id"]] = replace(entries[op["id"]], status=op["status"])
        elif op["op"] == "edit" and op["id"] in entries:
            entries[op["id"]] = replace(entries[op["id"]], **{k: op[k] or None for k in EDITABLE if k in op})
    return tuple(entries.values())


def load_ledger(project_dir: Path) -> Ledger:
    ops = _read_jsonl(project_dir / "ledger.jsonl")
    return Ledger(entries=fold(ops), ops=tuple(ops), reviews=tuple(_read_jsonl(project_dir / "review.jsonl")))


def _next_id(prefix: str, taken: set[str]) -> str:
    numbers = [int(i.split("-")[1]) for i in taken if i.startswith(prefix + "-")]
    return f"{prefix}-{max(numbers, default=0) + 1:03d}"


def _who(item: dict) -> tuple[str, bool]:
    speaker = (item.get("speaker") or "").strip()
    if speaker == "Me":
        return "Me", True
    return (item.get("speaker_name") or speaker or "unknown").strip(), False


def _validate_new(item: dict) -> str | None:
    if item.get("type") not in TYPES:
        return f"unknown type {item.get('type')!r}"
    if not (item.get("statement") or "").strip():
        return "missing statement"
    if not (item.get("quote") or "").strip():
        return f"{item['type']} '{item['statement'][:40]}' has no quote"
    if not TIMESTAMP.match(item.get("timestamp") or ""):
        return f"{item['type']} '{item['statement'][:40]}' has bad timestamp {item.get('timestamp')!r}"
    return None


@_locked
def apply_extraction(project_dir: Path, meeting: str, result: dict[str, Any]) -> ApplyReport:
    """Validate a model's extraction for one meeting and append it to the ledger and review queue."""
    ledger = load_ledger(project_dir)
    taken = {op["entry"]["id"] for op in ledger.ops if op["op"] == "add"}  # withdrawn ids are never reused
    now = dt.datetime.now().astimezone().isoformat(timespec="seconds")
    ops: list[dict] = []
    reviews: list[dict] = []
    rejected: list[str] = []

    for item in result.get("new_entries", []):
        problem = _validate_new(item)
        if problem:
            rejected.append(problem)
            continue
        prefix, initial, _ = TYPES[item["type"]]
        entry_id = _next_id(prefix, taken)
        taken.add(entry_id)
        who, verified = _who(item)
        entry = Entry(
            id=entry_id, type=item["type"], statement=item["statement"].strip(), who=who, who_verified=verified,
            meeting=meeting, timestamp=item["timestamp"], quote=item["quote"].strip(), status=initial,
            owner=item.get("owner") or None, due=_due_or_none(item.get("due")),
        )
        ops.append({"op": "add", "at": now, "entry": entry.__dict__})

    for item in result.get("updates", []):
        target = ledger.get(item.get("id", ""))
        if target is None:
            rejected.append(f"update for unknown id {item.get('id')!r}")
            continue
        if item.get("status") not in TYPES[target.type][2]:
            rejected.append(f"{target.id}: status {item.get('status')!r} not valid for a {target.type}")
            continue
        ops.append({
            "op": "update", "at": now, "id": target.id, "status": item["status"], "meeting": meeting,
            "timestamp": item.get("timestamp", ""), "quote": item.get("quote", ""), "note": item.get("note", ""),
        })

    for item in result.get("conflicts", []):
        if ledger.get(item.get("existing_id", "")) is None:
            rejected.append(f"conflict with unknown id {item.get('existing_id')!r}")
            continue
        who, _ = _who(item)
        reviews.append({
            "review_id": f"{meeting}#{len(ledger.reviews) + len(reviews) + 1}", "status": "pending", "at": now,
            "existing_id": item["existing_id"], "new_statement": item.get("new_statement", ""), "who": who,
            "meeting": meeting, "timestamp": item.get("timestamp", ""), "quote": item.get("quote", ""),
            "explanation": item.get("explanation", ""),
        })

    _append_jsonl(project_dir / "ledger.jsonl", ops)
    _append_jsonl(project_dir / "review.jsonl", reviews)
    return ApplyReport(
        added=sum(op["op"] == "add" for op in ops),
        updated=sum(op["op"] == "update" for op in ops),
        flagged=len(reviews),
        rejected=tuple(rejected),
    )


@_locked
def withdraw_meeting(project_dir: Path, meeting: str) -> None:
    """Retract everything one meeting contributed (entries, status updates, pending reviews), e.g. before
    re-extracting it from a fuller transcript. Append-only: the history stays in ledger.jsonl."""
    now = _now()
    _append_jsonl(project_dir / "ledger.jsonl", [{"op": "withdraw", "at": now, "meeting": meeting}])
    pending = [r for r in load_ledger(project_dir).pending_reviews if r.get("meeting") == meeting]
    _append_jsonl(project_dir / "review.jsonl",
                  [{"review_id": r["review_id"], "status": "withdrawn", "at": now} for r in pending])


def _render_entry(e: Entry) -> str:
    who = e.who if e.who_verified or e.who in UNATTRIBUTED else f"{e.who} *(inferred)*"
    extras = [f"owner: {e.owner}" if e.owner else "", f"due: {e.due}" if e.due else ""]
    where = "added by hand" if e.meeting == MANUAL else f"`{e.where}`"
    meta = " · ".join(x for x in [who, where, *extras] if x)
    status = "" if e.status in OPEN_STATUSES else f" — *{e.status}*"
    quote = f"\n  > {e.quote}" if e.quote else ""
    return f"- **{e.id}** {e.statement}{status}\n  {meta}{quote}"


def render_ledger_md(project: str, ledger: Ledger) -> str:
    """LEDGER.md: what is currently true and open, each item citing meeting + timestamp."""
    lines = [
        f"# {project} — ledger",
        "",
        "Generated from meeting transcripts. Every item cites `meeting mm:ss`; open the meeting's "
        "transcript.md to read the context. *(inferred)* = speaker name guessed from context.",
    ]
    if ledger.pending_reviews:
        lines += ["", "## ⚠ Needs your review"]
        for r in ledger.pending_reviews:
            old = ledger.get(r["existing_id"])
            lines.append(
                f"- **{r['existing_id']}** ({old.statement if old else '?'}) may be contradicted: "
                f"{r['new_statement']} — {r['who']} `{r['meeting']} {r['timestamp']}`\n  > {r['quote']}\n  {r['explanation']}"
            )
    for entry_type, title in SECTION_TITLES.items():
        current = [e for e in ledger.entries if e.type == entry_type and e.status in OPEN_STATUSES]
        if current:
            lines += ["", f"## {title}", *(_render_entry(e) for e in current)]
    closed = [e for e in ledger.entries if e.status not in OPEN_STATUSES]
    if closed:
        lines += ["", "## Closed / superseded", *(_render_entry(e) for e in closed)]
    return "\n".join(lines) + "\n"


MANUAL = "manual"
REVIEW_CHOICES = {"supersede", "both_valid", "transcript_error"}


def _now() -> str:
    return dt.datetime.now().astimezone().isoformat(timespec="seconds")


@_locked
def set_status(sakshi: Path, entry_id: str, status: str, note: str = "") -> None:
    """A manual status change from the app (e.g. mark an action done)."""
    entry = load_ledger(sakshi).get(entry_id)
    if entry is None:
        raise ValueError(f"unknown ledger id {entry_id!r}")
    if status not in TYPES[entry.type][2]:
        raise ValueError(f"{status!r} is not a valid status for a {entry.type}")
    _append_jsonl(sakshi / "ledger.jsonl", [{
        "op": "update", "at": _now(), "id": entry_id, "status": status, "meeting": MANUAL,
        "timestamp": "", "quote": "", "note": note,
    }])


@_locked
def resolve_review(sakshi: Path, review_id: str, choice: str) -> str | None:
    """Apply the user's decision on a flagged contradiction. Returns the new entry id on supersede."""
    if choice not in REVIEW_CHOICES:
        raise ValueError(f"unknown choice {choice!r}; expected one of {sorted(REVIEW_CHOICES)}")
    ledger = load_ledger(sakshi)
    review = next((r for r in ledger.pending_reviews if r["review_id"] == review_id), None)
    if review is None:
        raise ValueError(f"no pending review {review_id!r}")

    new_id = None
    if choice == "supersede":
        old = ledger.get(review["existing_id"])
        prefix = TYPES[old.type][0]
        new_id = _next_id(prefix, {op["entry"]["id"] for op in ledger.ops if op["op"] == "add"})
        entry = Entry(
            id=new_id, type=old.type, statement=review["new_statement"], who=review["who"], who_verified=review["who"] == "Me",
            meeting=review["meeting"], timestamp=review["timestamp"], quote=review["quote"], status=TYPES[old.type][1],
            owner=old.owner, due=old.due,
        )
        _append_jsonl(sakshi / "ledger.jsonl", [
            {"op": "add", "at": _now(), "entry": entry.__dict__},
            {"op": "update", "at": _now(), "id": old.id, "status": "superseded", "meeting": review["meeting"],
             "timestamp": review["timestamp"], "quote": review["quote"], "note": f"superseded by {new_id}"},
        ])
    _append_jsonl(sakshi / "review.jsonl", [
        {"review_id": review_id, "status": "resolved", "choice": choice, "resolved_at": _now(), "new_id": new_id},
    ])
    return new_id


def export_state(sakshi: Path) -> None:
    """ledger.json: the current ledger plus history and pending reviews, for the Mac app to read."""
    ledger = load_ledger(sakshi)
    state = {
        "generated_at": _now(),
        "entries": [{**e.__dict__, "history": ledger.history(e.id)} for e in ledger.entries],
        "pending_reviews": ledger.pending_reviews,
    }
    (sakshi / "ledger.json").write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")


def _valid_due(due: str | None) -> str | None:
    """An ISO date (YYYY-MM-DD), or None for no date."""
    if not due:
        return None
    try:
        return dt.date.fromisoformat(due.strip()).isoformat()
    except ValueError:
        raise ValueError(f"due date {due!r} is not YYYY-MM-DD") from None


def _due_or_none(due: str | None) -> str | None:
    """Extracted due dates that aren't real dates ("next Friday") are dropped rather than mis-sorted."""
    try:
        return _valid_due(due)
    except ValueError:
        return None


def _one_line(text: str | None) -> str:
    return " ".join((text or "").split())


@_locked
def add_manual_action(sakshi: Path, statement: str, owner: str | None = None, due: str | None = None) -> str:
    """A commitment typed in by the user: an open action with no meeting behind it. Owner empty = mine; someone
    else = I'm waiting on them. Returns the new id."""
    text = _one_line(statement)
    if not text:
        raise ValueError("a commitment needs some text")
    taken = {op["entry"]["id"] for op in load_ledger(sakshi).ops if op["op"] == "add"}
    entry = Entry(id=_next_id(TYPES["action"][0], taken), type="action", statement=text, who="Me",
                  who_verified=True, meeting=MANUAL, timestamp="", quote="", status=TYPES["action"][1],
                  owner=_one_line(owner) or None, due=_valid_due(due))
    _append_jsonl(sakshi / "ledger.jsonl", [{"op": "add", "at": _now(), "entry": entry.__dict__}])
    return entry.id


@_locked
def edit_entry(sakshi: Path, entry_id: str, statement: str | None = None, owner: str | None = None,
               due: str | None = None) -> None:
    """Change an entry's text, owner or due date (None = leave as is, "" = clear owner/due)."""
    if load_ledger(sakshi).get(entry_id) is None:
        raise ValueError(f"unknown ledger id {entry_id!r}")
    changes: dict[str, str] = {}
    if statement is not None:
        if not _one_line(statement):
            raise ValueError("a commitment needs some text")
        changes["statement"] = _one_line(statement)
    if owner is not None:
        changes["owner"] = _one_line(owner)
    if due is not None:
        changes["due"] = _valid_due(due) or ""
    if changes:
        _append_jsonl(sakshi / "ledger.jsonl", [{"op": "edit", "at": _now(), "id": entry_id, "meeting": MANUAL,
                                                 **changes}])
