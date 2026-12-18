from chitragupta.ledger import (
    Ledger,
    apply_extraction,
    load_ledger,
    render_ledger_md,
)

MEETING = "2026-10-01-1334"


def extraction(**overrides):
    base = {
        "new_entries": [
            {
                "type": "decision",
                "statement": "Discovery phase is capped at one month, then execution.",
                "speaker": "Speaker 4",
                "speaker_name": "Meeting lead",
                "timestamp": "39:07",
                "quote": "The discovery phase has to be no more than one month.",
                "owner": None,
                "due": None,
            },
            {
                "type": "action",
                "statement": "Deliver as-is / to-be / delta analysis document.",
                "speaker": "Speaker 4",
                "speaker_name": None,
                "timestamp": "17:31",
                "quote": "End of this 30 days is a clear analysis document.",
                "owner": "Suhas, Sam",
                "due": "2026-10-30",
            },
        ],
        "updates": [],
        "conflicts": [],
    }
    return {**base, **overrides}


def test_new_entries_get_typed_ids_and_initial_status(tmp_path):
    report = apply_extraction(tmp_path, MEETING, extraction())
    ledger = load_ledger(tmp_path)
    assert [e.id for e in ledger.entries] == ["D-001", "A-001"]
    assert ledger.get("D-001").status == "active"
    assert ledger.get("A-001").status == "open"
    assert ledger.get("A-001").owner == "Suhas, Sam"
    assert ledger.get("D-001").who == "Meeting lead"
    assert ledger.get("D-001").where == f"{MEETING} 39:07"
    assert report.added == 2


def test_ids_continue_across_meetings(tmp_path):
    apply_extraction(tmp_path, MEETING, extraction())
    apply_extraction(tmp_path, "2026-10-02-1308", extraction())
    ids = [e.id for e in load_ledger(tmp_path).entries]
    assert ids == ["D-001", "A-001", "D-002", "A-002"]


def test_me_speaker_is_verified_others_are_inferred(tmp_path):
    entry = {**extraction()["new_entries"][0], "speaker": "Me", "speaker_name": None}
    apply_extraction(tmp_path, MEETING, extraction(new_entries=[entry]))
    e = load_ledger(tmp_path).get("D-001")
    assert e.who == "Me" and e.who_verified


def test_updates_change_status_and_keep_history(tmp_path):
    apply_extraction(tmp_path, MEETING, extraction())
    update = {"id": "A-001", "status": "done", "timestamp": "05:00", "quote": "Document is shared.", "note": "sent"}
    report = apply_extraction(tmp_path, "2026-10-02-1308", extraction(new_entries=[], updates=[update]))
    ledger = load_ledger(tmp_path)
    assert ledger.get("A-001").status == "done"
    assert [h["status"] for h in ledger.history("A-001")] == ["open", "done"]
    assert report.updated == 1


def test_invalid_updates_are_rejected_not_applied(tmp_path):
    apply_extraction(tmp_path, MEETING, extraction())
    bad = [
        {"id": "X-999", "status": "done", "timestamp": "01:00", "quote": "q", "note": ""},
        {"id": "D-001", "status": "done", "timestamp": "01:00", "quote": "q", "note": ""},  # decisions can't be "done"
    ]
    report = apply_extraction(tmp_path, "m2", extraction(new_entries=[], updates=bad))
    assert report.updated == 0 and len(report.rejected) == 2
    assert load_ledger(tmp_path).get("D-001").status == "active"


def test_conflicts_go_to_review_and_leave_entry_active(tmp_path):
    apply_extraction(tmp_path, MEETING, extraction())
    conflict = {
        "existing_id": "D-001",
        "new_statement": "Discovery can take six weeks.",
        "speaker": "Speaker 2",
        "speaker_name": None,
        "timestamp": "12:00",
        "quote": "Let's take six weeks for discovery.",
        "explanation": "Contradicts the one-month cap.",
    }
    report = apply_extraction(tmp_path, "2026-10-08-1000", extraction(new_entries=[], conflicts=[conflict]))
    ledger = load_ledger(tmp_path)
    assert ledger.get("D-001").status == "active"
    assert report.flagged == 1
    assert [r["existing_id"] for r in ledger.pending_reviews] == ["D-001"]


def test_entries_missing_quote_or_timestamp_are_rejected(tmp_path):
    entry = {**extraction()["new_entries"][0], "quote": ""}
    report = apply_extraction(tmp_path, MEETING, extraction(new_entries=[entry]))
    assert report.added == 0 and report.rejected


def test_render_groups_open_items_and_cites_sources(tmp_path):
    apply_extraction(tmp_path, MEETING, extraction())
    md = render_ledger_md("acme", load_ledger(tmp_path))
    assert md.startswith("# acme — ledger")
    assert "## Decisions" in md and "## Actions" in md
    assert "**D-001**" in md and f"{MEETING} 39:07" in md
    assert "owner: Suhas, Sam" in md and "due: 2026-10-30" in md
    assert "> The discovery phase has to be no more than one month." in md


def test_empty_ledger_loads(tmp_path):
    ledger = load_ledger(tmp_path)
    assert isinstance(ledger, Ledger) and ledger.entries == ()


def test_withdrawn_meeting_entries_disappear_and_ids_are_not_reused(tmp_path):
    from chitragupta.ledger import apply_extraction, load_ledger, withdraw_meeting

    item = {"type": "decision", "statement": "Use Mongo", "speaker": "Me", "speaker_name": None,
            "timestamp": "01:00", "quote": "q", "owner": None, "due": None}
    apply_extraction(tmp_path, "m1", {"new_entries": [item]})
    withdraw_meeting(tmp_path, "m1")
    assert load_ledger(tmp_path).entries == ()
    apply_extraction(tmp_path, "m1", {"new_entries": [item]})
    assert [e.id for e in load_ledger(tmp_path).entries] == ["D-002"]
