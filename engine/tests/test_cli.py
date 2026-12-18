import json
import sys

from chitragupta import cli
from chitragupta.worker import Engines
from test_meetings import make_meeting
from test_worker import FakeLocal, FakeSarvam, fake_vad, make_vault


def test_run_pending_processes_every_recorded_meeting(tmp_path):
    folder = make_vault(tmp_path, "quiet")
    count = cli.run_pending(tmp_path, Engines(local=FakeLocal(), sarvam=FakeSarvam(), vad=fake_vad))
    assert count == 1
    assert (folder / "transcript.md").exists()


def test_cleanup_lists_without_deleting_unless_apply(tmp_path, monkeypatch):
    old = make_meeting(tmp_path, "old", status="transcribed", started="2020-01-01T10:00:00+05:30")
    audio = old / "me.flac"
    audio.write_bytes(b"x")
    monkeypatch.setenv("CHITRAGUPTA_HOME", str(tmp_path))

    monkeypatch.setattr(sys, "argv", ["chitragupta", "cleanup"])
    cli.main()
    assert audio.exists()

    monkeypatch.setattr(sys, "argv", ["chitragupta", "cleanup", "--apply"])
    cli.main()
    assert not audio.exists()


def test_run_pending_writes_meetings_and_ledger_views(tmp_path):
    folder = make_vault(tmp_path, "quiet")
    cli.run_pending(tmp_path, Engines(local=FakeLocal(), sarvam=FakeSarvam(), vad=fake_vad))
    sakshi = folder.parent.parent
    assert "## 2026-10-01 14:30 — Kickoff" in (sakshi / "MEETINGS.md").read_text()
    assert (sakshi / "LEDGER.md").exists()


def test_add_project_command(tmp_path, monkeypatch):
    project = tmp_path / "zenith"
    project.mkdir()
    monkeypatch.setenv("CHITRAGUPTA_HOME", str(tmp_path / "home"))
    monkeypatch.setattr(sys, "argv", ["chitragupta", "add-project", str(project)])
    cli.main()
    assert (project / ".sakshi" / "project.toml").exists()
    assert ".sakshi/" in (project / ".gitignore").read_text()


def test_ledger_from_json_writes_summary_and_views(tmp_path, monkeypatch):
    folder = make_vault(tmp_path, "quiet")
    (folder / "transcript.md").write_text("# Kickoff\n\n[00:05] **Others:** Discovery is one month.\n")
    extraction = tmp_path / "x.json"
    extraction.write_text(json.dumps({
        "summary": "- Discovery capped at one month.",
        "new_entries": [{"type": "decision", "statement": "Discovery is capped at one month.", "speaker": "Others",
                         "speaker_name": None, "timestamp": "00:05", "quote": "Discovery is one month.",
                         "owner": None, "due": None}],
        "updates": [], "conflicts": [], "speaker_names": [],
    }))
    cli.update_ledger(folder, from_json=extraction)
    sakshi = folder.parent.parent
    assert (folder / "summary.md").read_text() == "- Discovery capped at one month.\n"
    assert "**D-001**" in (sakshi / "LEDGER.md").read_text()
    assert "- Discovery capped at one month." in (sakshi / "MEETINGS.md").read_text()


def test_worker_lock_allows_only_one_holder(tmp_path):
    first = cli.acquire_worker_lock(tmp_path)
    assert first is not None
    assert cli.acquire_worker_lock(tmp_path) is None
    first.close()
    again = cli.acquire_worker_lock(tmp_path)
    assert again is not None
    again.close()


def test_parent_alive_checks_the_app_pid(monkeypatch):
    import os
    monkeypatch.delenv("CHITRAGUPTA_PARENT_PID", raising=False)
    assert cli.parent_alive() is True
    monkeypatch.setenv("CHITRAGUPTA_PARENT_PID", str(os.getpid()))
    assert cli.parent_alive() is True
    monkeypatch.setenv("CHITRAGUPTA_PARENT_PID", "999999")
    assert cli.parent_alive() is False


def test_ledger_pass_holds_items_when_the_meeting_is_marked_for_review(tmp_path):
    from chitragupta.meetings import read_meta, update_meta
    from chitragupta.proposals import load_proposals

    folder = make_vault(tmp_path, "quiet")
    update_meta(folder, review_before_ledger=True)
    (folder / "transcript.md").write_text("# Kickoff\n\n[00:05] **Others:** Maybe one agent layer?\n")
    extraction = tmp_path / "x.json"
    extraction.write_text(json.dumps({
        "summary": "- Brainstormed an agent layer.",
        "new_entries": [{"type": "idea", "statement": "One agent layer", "speaker": "Others", "speaker_name": None,
                         "timestamp": "00:05", "quote": "Maybe one agent layer?", "owner": None, "due": None}],
        "updates": [], "conflicts": [], "speaker_names": [],
    }))
    cli.update_ledger(folder, from_json=extraction)
    sakshi = folder.parent.parent
    assert (folder / "summary.md").exists()
    assert "One agent layer" not in (sakshi / "LEDGER.md").read_text()
    assert read_meta(folder)["ledger_status"] == "awaiting_review"
    assert load_proposals(folder)["items"][0]["statement"] == "One agent layer"


def test_brief_never_calls_claude_for_a_local_only_project(tmp_path, monkeypatch):
    import argparse

    folder = make_vault(tmp_path, "quiet", privacy="local-only")
    sakshi = folder.parent.parent
    calls = []
    monkeypatch.setattr(cli.llm, "texter", lambda *a, **k: (lambda *x, **y: calls.append(x) or "focus"))
    out = tmp_path / "brief.md"
    cli.write_brief(argparse.Namespace(sakshi=sakshi, title="Sync", description="", attendees="", focus=True, out=out))
    assert calls == []
    assert "Suggested focus" not in out.read_text()


def test_brief_focus_runs_for_cloud_ok_projects(tmp_path, monkeypatch):
    import argparse

    folder = make_vault(tmp_path, "quiet")
    monkeypatch.setattr(cli.llm, "texter", lambda *a, **k: (lambda *x, **y: "- Ask about Q-001"))
    out = tmp_path / "brief.md"
    cli.write_brief(argparse.Namespace(sakshi=folder.parent.parent, title="Sync", description="", attendees="",
                                       focus=True, out=out))
    assert "## Suggested focus\n- Ask about Q-001" in out.read_text()
