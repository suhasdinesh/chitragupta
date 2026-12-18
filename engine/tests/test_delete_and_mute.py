import json

import numpy as np
import pytest

from chitragupta import mutes, vocabulary
from chitragupta.bridge import handle
from chitragupta.cli import delete_meeting
from chitragupta.home import register_project
from chitragupta.ledger import add_manual_action, apply_extraction, load_ledger, set_status


def item(statement, ts="01:00"):
    return {"type": "action", "statement": statement, "speaker": "Me", "speaker_name": None, "timestamp": ts,
            "quote": statement[:20], "owner": "Suhas"}


def meeting(sakshi, name, status="transcribed"):
    folder = sakshi / "meetings" / name
    folder.mkdir(parents=True)
    (folder / "meta.toml").write_text(f'title = "{name}"\nstatus = "{status}"\n')
    return folder


def project(tmp_path):
    folder = tmp_path / "acme"
    folder.mkdir()
    return register_project(tmp_path, folder).sakshi


def test_delete_meeting_withdraws_its_entries_and_trashes_the_folder(tmp_path):
    sakshi = project(tmp_path)
    a = meeting(sakshi, "2026-11-20-1000-kickoff")
    b = meeting(sakshi, "2026-11-21-1000-review")
    apply_extraction(sakshi, a.name, {"new_entries": [item("Draft the plan"), item("Book the venue")]})
    apply_extraction(sakshi, b.name, {"new_entries": [item("Send the deck")],
                                      "updates": [{"id": "A-001", "status": "done", "timestamp": "02:00", "quote": "done"}]})
    manual = add_manual_action(sakshi, "Call Ram")
    vocabulary.learn(sakshi, a.name, [{"term": "Ravi Menon", "kind": "person", "heard_as": ["Ravi Menan"]},
                                      {"term": "ORB", "kind": "term", "heard_as": []}])
    vocabulary.learn(sakshi, b.name, [{"term": "ORB", "kind": "term", "heard_as": []}])

    result = delete_meeting(a, trash=tmp_path / "Trash")
    ledger = load_ledger(sakshi)
    assert result["entries"] == ["A-001", "A-002"] and result["terms"] == ["Ravi Menon"]
    assert {e.id for e in ledger.entries} == {"A-003", manual}  # the other meeting's item and the hand-added one stay
    assert not a.exists() and (tmp_path / "Trash" / f"acme-{a.name}").exists()
    assert vocabulary.load(sakshi)["terms"]["ORB"]["meetings"] == [b.name]
    assert "Draft the plan" not in (sakshi / "LEDGER.md").read_text()


def test_cannot_delete_a_meeting_that_is_recording_or_not_a_meeting(tmp_path):
    sakshi = project(tmp_path)
    busy = meeting(sakshi, "2026-11-22-1000-live", status="recording")
    with pytest.raises(ValueError, match="recording"):
        delete_meeting(busy, trash=tmp_path / "Trash")
    with pytest.raises(ValueError):
        delete_meeting(tmp_path, trash=tmp_path / "Trash")
    assert busy.exists()


def test_status_changes_made_in_the_deleted_meeting_are_undone(tmp_path):
    sakshi = project(tmp_path)
    a = meeting(sakshi, "2026-11-20-1000-kickoff")
    b = meeting(sakshi, "2026-11-21-1000-review")
    apply_extraction(sakshi, a.name, {"new_entries": [item("Draft the plan")]})
    apply_extraction(sakshi, b.name, {"updates": [{"id": "A-001", "status": "done", "timestamp": "02:00", "quote": "done"}]})
    delete_meeting(b, trash=tmp_path / "Trash")
    assert load_ledger(sakshi).get("A-001").status == "open"


# ---- muted stretches -------------------------------------------------------------------------------------------

START = 1_800_000_000_000  # ms


def test_muted_spans_from_reports():
    events = [{"t": START - 60_000, "muted": True},  # muted before recording started
              {"t": START + 10_000, "muted": False}, {"t": START + 30_000, "muted": True},
              {"t": START + 45_000, "muted": False, "meet_code": "abc"}, {"t": START + 50_000, "muted": True, "meet_code": "zzz"}]
    assert mutes.muted_spans(events, START, START + 60_000, meet_code="abc") == [(0.0, 10.0), (30.0, 45.0)]
    assert mutes.muted_spans([], START, START + 60_000) == []
    assert mutes.muted_spans([{"t": START + 50_000, "muted": True}], START, START + 60_000) == [(50.0, 60.0)]


def test_silence_keeps_a_margin_and_never_touches_the_original():
    track = np.ones(16_000 * 20, dtype=np.float32)
    quiet, seconds = mutes.silence(track, [(5.0, 10.0)], 16_000)
    assert track.min() == 1.0  # original untouched
    assert quiet[int(5.2 * 16_000)] == 1.0 and quiet[int(7 * 16_000)] == 0.0 and quiet[int(9.5 * 16_000)] == 1.0
    assert seconds == pytest.approx(10.0 - mutes.KEEP_BEFORE_UNMUTE_S - 5.0 - mutes.KEEP_AFTER_MUTE_S, abs=0.01)


def test_reports_go_through_the_bridge_and_are_saved_with_the_meeting(tmp_path):
    assert handle(tmp_path, {"type": "mute", "t": START + 5_000, "muted": True, "meet_code": "abc"}) == {"ok": True}
    assert handle(tmp_path, {"type": "mute", "t": START + 9_000, "muted": False, "meet_code": "abc"}) == {"ok": True}
    assert handle(tmp_path, {"type": "mute", "muted": "yes"})["ok"] is False
    folder = tmp_path / "meeting"
    folder.mkdir()
    assert mutes.for_meeting(tmp_path, folder, START, START + 60_000, "abc") == [(5.0, 9.0)]
    assert json.loads((folder / mutes.OUTPUT).read_text()) == {"muted": [[5.0, 9.0]]}
    for path in (tmp_path / mutes.SPOOL_DIR).glob("*"):
        path.unlink()  # the spool is gone later; the meeting's copy still answers
    assert mutes.for_meeting(tmp_path, folder, START, START + 60_000, "abc") == [(5.0, 9.0)]


def test_worker_silences_my_track_only_while_muted_and_respects_the_setting(tmp_path):
    from chitragupta.settings import set_config
    from chitragupta.worker import _respect_mute

    folder = tmp_path / "m"
    folder.mkdir()
    (folder / "capture.log").write_text("2027-01-15T08:00:00.000Z session: start project=acme\n")
    import datetime as dt

    start = dt.datetime(2027, 1, 15, 8, 0, tzinfo=dt.timezone.utc).timestamp() * 1000
    (folder / "meta.toml").write_text('status = "recorded"\n')
    mutes.append(tmp_path, {"t": int(start + 2_000), "muted": True})
    mutes.append(tmp_path, {"t": int(start + 8_000), "muted": False})
    tracks = {"me": np.ones(16_000 * 10, dtype=np.float32), "others": np.ones(16_000 * 10, dtype=np.float32)}
    out, seconds = _respect_mute(tmp_path, folder, {}, tracks, 10.0)
    assert seconds > 4 and out["me"][int(5 * 16_000)] == 0 and out["others"].min() == 1.0
    assert "muted_s" in (folder / "meta.toml").read_text()

    (folder / mutes.OUTPUT).unlink()
    set_config(tmp_path, "respect_mute", "false")
    out, seconds = _respect_mute(tmp_path, folder, {}, tracks, 10.0)
    assert seconds == 0 and out["me"].min() == 1.0
