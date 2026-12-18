"""Ledger review gate: for brainstorming-style meetings, extracted items wait for the user before entering the ledger.

When a meeting (or its project, by default) has `review_before_ledger = true`, the ledger pass still writes the
summary but stages the extracted items in `ledger_proposed.json` (ledger_status = "awaiting_review"). Nothing is in
the ledger, LEDGER.md, commitments or live nudges until the user includes it; excluded items are kept in the
proposals file for the record.
"""

import datetime as dt
import json
from pathlib import Path
from typing import Any

from chitragupta.ledger import ApplyReport, apply_extraction, withdraw_meeting
from chitragupta.meetings import load_project, read_meta, update_meta

PROPOSALS = "ledger_proposed.json"


def needs_review(folder: Path) -> bool:
    """The meeting's own setting wins; otherwise the project's default (off unless set)."""
    meta = read_meta(folder)
    if "review_before_ledger" in meta:
        return bool(meta["review_before_ledger"])
    sakshi = folder.parent.parent
    return (sakshi / "project.toml").exists() and load_project(sakshi).review_before_ledger


def load_proposals(folder: Path) -> dict:
    path = folder / PROPOSALS
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {"items": []}


def _now() -> str:
    return dt.datetime.now().astimezone().isoformat(timespec="seconds")


def stage(folder: Path, result: dict[str, Any]) -> int:
    """Put an extraction's ledger items up for review instead of applying them. Returns how many."""
    items = [{"pid": "", "kind": kind, **item, "decision": "pending"}
             for kind, key in (("new", "new_entries"), ("update", "updates"), ("conflict", "conflicts"))
             for item in result.get(key, [])]
    items = [{**item, "pid": f"p{i}"} for i, item in enumerate(items, 1)]
    (folder / PROPOSALS).write_text(json.dumps({"staged_at": _now(), "items": items}, ensure_ascii=False, indent=1),
                                    encoding="utf-8")
    update_meta(folder, ledger_status="awaiting_review", ledger_proposed=len(items))
    return len(items)


def apply_review(folder: Path, include: set[str]) -> ApplyReport:
    """Add the included proposals to the ledger; the rest are marked excluded."""
    proposals = load_proposals(folder)
    if not any(item["decision"] == "pending" for item in proposals["items"]):
        raise ValueError(f"{folder.name} has nothing to review")
    chosen = [item for item in proposals["items"] if item["pid"] in include]
    strip = {"pid", "kind", "decision"}

    def of(kind: str) -> list[dict]:
        return [{k: v for k, v in item.items() if k not in strip} for item in chosen if item["kind"] == kind]

    report = apply_extraction(folder.parent.parent, folder.name,
                              {"new_entries": of("new"), "updates": of("update"), "conflicts": of("conflict")})
    reviewed = [{**item, "decision": "included" if item["pid"] in include else "excluded"}
                for item in proposals["items"]]
    (folder / PROPOSALS).write_text(json.dumps({**proposals, "reviewed_at": _now(), "items": reviewed},
                                               ensure_ascii=False, indent=1), encoding="utf-8")
    update_meta(folder, ledger_status="done", ledger_added=report.added, ledger_updated=report.updated,
                ledger_flagged=report.flagged, ledger_rejected=list(report.rejected),
                ledger_excluded=len(reviewed) - len(chosen))
    return report


def hold_for_review(folder: Path) -> None:
    """Mark a meeting for review. If its items are already in the ledger, take them back out and stage them from
    the saved extraction (no new Claude call)."""
    meta = update_meta(folder, review_before_ledger=True)
    extraction = folder / "ledger_extraction.json"
    if meta.get("ledger_status") in {"done", "awaiting_review"} and extraction.exists():
        withdraw_meeting(folder.parent.parent, folder.name)
        stage(folder, json.loads(extraction.read_text(encoding="utf-8")))
