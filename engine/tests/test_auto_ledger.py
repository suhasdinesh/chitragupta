import tomllib

from chitragupta import cli
from chitragupta.meetings import ledger_pending
from test_worker import make_vault

EXTRACTION = {
    "summary": "- Discovery capped at one month.",
    "new_entries": [{"type": "decision", "statement": "Discovery is capped at one month.", "speaker": "Others",
                     "speaker_name": None, "timestamp": "00:05", "quote": "Discovery is one month.",
                     "owner": None, "due": None}],
    "updates": [], "conflicts": [], "speaker_names": [],
}


def transcribed_meeting(tmp_path, privacy="cloud-ok", **meta_extra):
    folder = make_vault(tmp_path, "quiet", privacy=privacy)
    (folder / "transcript.md").write_text("# Kickoff\n\n[00:05] **Others:** Discovery is one month.\n")
    meta = (folder / "meta.toml").read_text().replace('status = "recorded"', 'status = "transcribed"')
    extra = "".join(f"{k} = {v!r}\n".replace("'", '"') for k, v in meta_extra.items())
    (folder / "meta.toml").write_text(extra + meta)
    return folder


def test_ledger_pending_lists_transcribed_meetings_without_a_ledger_pass(tmp_path):
    folder = transcribed_meeting(tmp_path)
    assert ledger_pending(tmp_path) == [folder]


def test_ledger_pending_skips_done_merged_and_exhausted(tmp_path):
    transcribed_meeting(tmp_path, ledger_status="done")
    assert ledger_pending(tmp_path) == []
    other = tmp_path / "b"
    other.mkdir()
    assert ledger_pending(other) == []


def test_run_ledgers_applies_extraction_and_marks_done(tmp_path):
    folder = transcribed_meeting(tmp_path)
    done = cli.run_ledgers(tmp_path, extractor=lambda prompt, transcript: EXTRACTION, claude_ready=True)
    assert done == 1
    meta = tomllib.loads((folder / "meta.toml").read_text())
    assert meta["ledger_status"] == "done"
    assert (folder / "summary.md").exists()
    assert "**D-001**" in (folder.parent.parent / "LEDGER.md").read_text()


def test_run_ledgers_waits_when_claude_is_not_logged_in(tmp_path):
    folder = transcribed_meeting(tmp_path)
    assert cli.run_ledgers(tmp_path, extractor=lambda p, t: EXTRACTION, claude_ready=False) == 0
    meta = tomllib.loads((folder / "meta.toml").read_text())
    assert meta["ledger_status"] == "waiting_for_claude"
    assert ledger_pending(tmp_path) == [folder]  # retried once Claude is available


def test_run_ledgers_records_failures_and_gives_up_after_three(tmp_path):
    folder = transcribed_meeting(tmp_path)

    def broken(prompt, transcript):
        raise RuntimeError("rate limited")

    for _ in range(3):
        cli.run_ledgers(tmp_path, extractor=broken, claude_ready=True)
    meta = tomllib.loads((folder / "meta.toml").read_text())
    assert meta["ledger_status"] == "failed" and meta["ledger_attempts"] == 3
    assert "rate limited" in meta["ledger_error"]
    assert ledger_pending(tmp_path) == []


def test_local_only_projects_are_skipped(tmp_path):
    folder = transcribed_meeting(tmp_path, privacy="local-only")
    cli.run_ledgers(tmp_path, extractor=lambda p, t: EXTRACTION, claude_ready=True)
    assert tomllib.loads((folder / "meta.toml").read_text())["ledger_status"] == "skipped_local_only"
