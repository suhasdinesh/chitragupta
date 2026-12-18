import json

import pytest

from chitragupta.ledger import apply_extraction, export_state, load_ledger, resolve_review, set_status

BASE = {
    "new_entries": [
        {"type": "decision", "statement": "Discovery is capped at one month.", "speaker": "Speaker 4",
         "speaker_name": "Mohan", "timestamp": "39:07", "quote": "no more than one month.", "owner": None, "due": None},
        {"type": "action", "statement": "Fix the diagram by Monday.", "speaker": "Speaker 4",
         "speaker_name": "Mohan", "timestamp": "18:33", "quote": "fix it by Monday", "owner": "Suhas", "due": "2026-10-05"},
    ],
    "updates": [],
    "conflicts": [],
}
CONFLICT = {
    "existing_id": "D-001", "new_statement": "Discovery can take six weeks.", "speaker": "Speaker 2",
    "speaker_name": "Hari", "timestamp": "12:00", "quote": "take six weeks", "explanation": "Contradicts the cap.",
}


@pytest.fixture
def sakshi(tmp_path):
    apply_extraction(tmp_path, "m1", BASE)
    apply_extraction(tmp_path, "m2", {"new_entries": [], "updates": [], "conflicts": [CONFLICT]})
    return tmp_path


def test_set_status_marks_action_done(sakshi):
    set_status(sakshi, "A-001", "done", note="sent on Monday")
    ledger = load_ledger(sakshi)
    assert ledger.get("A-001").status == "done"
    assert ledger.history("A-001")[-1]["meeting"] == "manual"


def test_set_status_rejects_invalid(sakshi):
    with pytest.raises(ValueError):
        set_status(sakshi, "D-001", "done")
    with pytest.raises(ValueError):
        set_status(sakshi, "X-404", "done")


def test_resolve_supersede_replaces_decision_and_closes_review(sakshi):
    review_id = load_ledger(sakshi).pending_reviews[0]["review_id"]
    new_id = resolve_review(sakshi, review_id, "supersede")
    ledger = load_ledger(sakshi)
    assert ledger.get("D-001").status == "superseded"
    assert new_id == "D-002"
    assert ledger.get("D-002").statement == "Discovery can take six weeks."
    assert ledger.get("D-002").where == "m2 12:00"
    assert ledger.pending_reviews == []


@pytest.mark.parametrize("choice", ["both_valid", "transcript_error"])
def test_resolve_without_change_keeps_entry(sakshi, choice):
    review_id = load_ledger(sakshi).pending_reviews[0]["review_id"]
    assert resolve_review(sakshi, review_id, choice) is None
    ledger = load_ledger(sakshi)
    assert ledger.get("D-001").status == "active" and ledger.pending_reviews == []
    assert ledger.reviews[-1]["choice"] == choice


def test_resolve_unknown_review_or_choice_fails(sakshi):
    with pytest.raises(ValueError):
        resolve_review(sakshi, "nope", "supersede")
    review_id = load_ledger(sakshi).pending_reviews[0]["review_id"]
    with pytest.raises(ValueError):
        resolve_review(sakshi, review_id, "maybe")


def test_export_state_for_the_app(sakshi):
    export_state(sakshi)
    state = json.loads((sakshi / "ledger.json").read_text())
    action = next(e for e in state["entries"] if e["id"] == "A-001")
    assert action["owner"] == "Suhas" and action["due"] == "2026-10-05" and action["status"] == "open"
    assert action["history"][0]["status"] == "open"
    assert [r["existing_id"] for r in state["pending_reviews"]] == ["D-001"]
