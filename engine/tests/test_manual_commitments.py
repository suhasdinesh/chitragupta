import datetime as dt
import json

import pytest

from chitragupta.commitments import PERSONAL, commitments, digest_text, personal_sakshi
from chitragupta.home import register_project
from chitragupta.ledger import (add_manual_action, apply_extraction, edit_entry, load_ledger, render_ledger_md,
                                set_status, withdraw_meeting)


def meeting_action(statement, owner=None, speaker="Speaker 2", name="Alex", due=None):
    return {"type": "action", "statement": statement, "speaker": speaker, "speaker_name": name, "timestamp": "05:00",
            "quote": statement[:20], "owner": owner, "due": due}


def project(home, name="acme"):
    folder = home / name
    folder.mkdir()
    return register_project(home, folder).sakshi


def test_manual_action_is_an_open_action_of_mine(tmp_path):
    sakshi = project(tmp_path)
    entry_id = add_manual_action(sakshi, "  Send the revised plan to Ram  ", due="2026-11-25")
    entry = load_ledger(sakshi).get(entry_id)
    assert entry_id == "A-001"
    assert (entry.statement, entry.who, entry.who_verified, entry.meeting, entry.status, entry.due) == \
        ("Send the revised plan to Ram", "Me", True, "manual", "open", "2026-11-25")
    items = commitments(tmp_path, ["Suhas"], today=dt.date(2026, 11, 21))
    assert [(c["statement"], c["kind"], c["sakshi"]) for c in items] == \
        [("Send the revised plan to Ram", "mine", str(sakshi))]


def test_manual_ids_continue_after_meeting_ids(tmp_path):
    sakshi = project(tmp_path)
    apply_extraction(sakshi, "2026-11-20-1000", {"new_entries": [meeting_action("Fix the diagram", owner="Suhas")]})
    assert add_manual_action(sakshi, "Book the venue") == "A-002"


def test_rejects_empty_statement_and_bad_due(tmp_path):
    sakshi = project(tmp_path)
    with pytest.raises(ValueError):
        add_manual_action(sakshi, "   ")
    with pytest.raises(ValueError):
        add_manual_action(sakshi, "Call Ram", due="next friday")


def test_waiting_on_others(tmp_path):
    sakshi = project(tmp_path)
    apply_extraction(sakshi, "2026-11-20-1000", {"new_entries": [
        meeting_action("Share test access", owner="Pradeep", speaker="Me", name=None),  # I asked: waiting
        meeting_action("Update the deck", owner="Sam"),  # someone else's, not raised by me: not listed
    ]})
    add_manual_action(sakshi, "Send the revised plan", owner="Alex", due="2026-11-22")
    items = commitments(tmp_path, ["Suhas"], today=dt.date(2026, 11, 21), include_waiting=True)
    assert sorted((c["statement"], c["kind"]) for c in items) == \
        [("Send the revised plan", "waiting"), ("Share test access", "waiting")]
    assert commitments(tmp_path, ["Suhas"], today=dt.date(2026, 11, 21)) == []  # default: only mine
    assert digest_text([]) == "No open commitments."


def test_personal_list_without_a_project(tmp_path):
    entry_id = add_manual_action(personal_sakshi(tmp_path), "Renew passport", due="2026-11-10")
    items = commitments(tmp_path, ["Suhas"], today=dt.date(2026, 11, 21))
    assert [(c["project"], c["id"], c["overdue"], c["sakshi"]) for c in items] == \
        [(PERSONAL, entry_id, True, str(personal_sakshi(tmp_path)))]


def test_edit_changes_text_owner_and_due_and_can_clear(tmp_path):
    sakshi = project(tmp_path)
    entry_id = add_manual_action(sakshi, "Call Ram", owner="Alex", due="2026-11-22")
    edit_entry(sakshi, entry_id, statement="Call Ravi Menon", owner="", due="2026-11-30")
    entry = load_ledger(sakshi).get(entry_id)
    assert (entry.statement, entry.owner, entry.due) == ("Call Ravi Menon", None, "2026-11-30")
    edit_entry(sakshi, entry_id, due="")
    assert load_ledger(sakshi).get(entry_id).due is None
    with pytest.raises(ValueError):
        edit_entry(sakshi, "A-999", statement="x")


def test_edits_survive_withdrawing_the_meeting_they_came_from(tmp_path):
    sakshi = project(tmp_path)
    apply_extraction(sakshi, "2026-11-20-1000", {"new_entries": [meeting_action("Fix the diagram", owner="Suhas")]})
    edit_entry(sakshi, "A-001", due="2026-11-24")
    set_status(sakshi, "A-001", "dropped")
    manual = add_manual_action(sakshi, "Book the venue")
    withdraw_meeting(sakshi, "2026-11-20-1000")
    ledger = load_ledger(sakshi)
    assert ledger.get("A-001") is None  # the meeting's entry goes; my edits to it go with it
    assert ledger.get(manual).status == "open"  # hand-added items are never withdrawn


def test_done_and_dropped_leave_the_list(tmp_path):
    sakshi = project(tmp_path)
    a = add_manual_action(sakshi, "One")
    b = add_manual_action(sakshi, "Two")
    set_status(sakshi, a, "done")
    set_status(sakshi, b, "dropped")
    assert commitments(tmp_path, ["Suhas"]) == []
    ops = [json.loads(line)["op"] for line in (sakshi / "ledger.jsonl").read_text().splitlines()]
    assert ops == ["add", "add", "update", "update"]  # history kept


def test_ledger_md_shows_manual_items_without_an_empty_quote(tmp_path):
    sakshi = project(tmp_path)
    add_manual_action(sakshi, "Book the venue", due="2026-11-30")
    md = render_ledger_md("acme", load_ledger(sakshi))
    assert "**A-001** Book the venue" in md and "added by hand" in md and "> \n" not in md and not md.endswith("> ")


def test_refresh_views_skips_the_personal_list(tmp_path):
    from chitragupta.cli import refresh_views

    add_manual_action(personal_sakshi(tmp_path), "Renew passport")
    refresh_views(tmp_path, personal_sakshi(tmp_path))  # no project.toml there: must not raise
    sakshi = project(tmp_path)
    add_manual_action(sakshi, "Book the venue")
    refresh_views(tmp_path, sakshi)
    assert "Book the venue" in (sakshi / "LEDGER.md").read_text()


def test_text_is_one_line_and_bad_extracted_dues_are_dropped(tmp_path):
    sakshi = project(tmp_path)
    entry_id = add_manual_action(sakshi, "Book\n## Decisions\nvenue")
    assert load_ledger(sakshi).get(entry_id).statement == "Book ## Decisions venue"
    apply_extraction(sakshi, "2026-11-20-1000", {"new_entries": [meeting_action("Call Ram", owner="Suhas", due="next Friday")]})
    assert load_ledger(sakshi).get("A-002").due is None


def test_manual_entries_cite_added_by_hand(tmp_path):
    sakshi = project(tmp_path)
    entry_id = add_manual_action(sakshi, "x")
    assert load_ledger(sakshi).get(entry_id).where == "added by hand"
