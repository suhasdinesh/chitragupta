import json

import pytest

from chitragupta.ledger import apply_extraction, load_ledger
from chitragupta.meetings import read_meta
from chitragupta.proposals import apply_review, hold_for_review, load_proposals, needs_review, stage

ITEM = {"type": "action", "statement": "Build the application table", "speaker": "Me", "speaker_name": None,
        "timestamp": "27:53", "quote": "I'll make a table", "owner": "Suhas", "due": None}
IDEA = {**ITEM, "type": "idea", "statement": "One agent layer with thin channel adapters", "quote": "one agent layer",
        "owner": None}


def meeting(tmp_path, meta='status = "transcribed"\n'):
    sakshi = tmp_path / ".sakshi"
    folder = sakshi / "meetings" / "2026-10-05-2105-catchup"
    folder.mkdir(parents=True)
    (folder / "meta.toml").write_text(meta)
    (sakshi / "project.toml").write_text('name = "acme"\n')
    return sakshi, folder


def test_review_flag_from_meeting_or_project_default(tmp_path):
    sakshi, folder = meeting(tmp_path)
    assert not needs_review(folder)
    (sakshi / "project.toml").write_text('name = "w"\nreview_before_ledger = true\n')
    assert needs_review(folder)
    (folder / "meta.toml").write_text('status = "transcribed"\nreview_before_ledger = false\n')
    assert not needs_review(folder)


def test_staged_items_stay_out_of_the_ledger_until_included(tmp_path):
    sakshi, folder = meeting(tmp_path)
    stage(folder, {"summary": "s", "new_entries": [ITEM, IDEA], "updates": [], "conflicts": []})
    assert load_ledger(sakshi).entries == ()
    assert read_meta(folder)["ledger_status"] == "awaiting_review"
    items = load_proposals(folder)["items"]
    assert [i["pid"] for i in items] == ["p1", "p2"] and all(i["decision"] == "pending" for i in items)

    report = apply_review(folder, include={"p2"})
    assert [e.statement for e in load_ledger(sakshi).entries] == [IDEA["statement"]]
    assert report.added == 1
    meta = read_meta(folder)
    assert meta["ledger_status"] == "done" and meta["ledger_added"] == 1 and meta["ledger_excluded"] == 1
    assert [i["decision"] for i in load_proposals(folder)["items"]] == ["excluded", "included"]


def test_apply_review_needs_pending_proposals(tmp_path):
    _, folder = meeting(tmp_path)
    with pytest.raises(ValueError, match="nothing to review"):
        apply_review(folder, include=set())


def test_hold_for_review_pulls_added_entries_back_without_a_new_claude_call(tmp_path):
    sakshi, folder = meeting(tmp_path, 'status = "transcribed"\nledger_status = "done"\nledger_added = 2\n')
    result = {"summary": "s", "new_entries": [ITEM, IDEA], "updates": [], "conflicts": []}
    (folder / "ledger_extraction.json").write_text(json.dumps(result))
    apply_extraction(sakshi, folder.name, result)
    assert len(load_ledger(sakshi).entries) == 2

    hold_for_review(folder)

    assert load_ledger(sakshi).entries == ()
    meta = read_meta(folder)
    assert meta["review_before_ledger"] is True and meta["ledger_status"] == "awaiting_review"
    assert len(load_proposals(folder)["items"]) == 2


def test_hold_for_review_before_the_ledger_pass_just_sets_the_flag(tmp_path):
    _, folder = meeting(tmp_path, 'status = "processing"\n')
    hold_for_review(folder)
    meta = read_meta(folder)
    assert meta["review_before_ledger"] is True and "ledger_status" not in meta
