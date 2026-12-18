import datetime as dt

import tomllib

from chitragupta.home import register_project
from chitragupta.meetings import (
    expired_audio,
    find_pending,
    load_project,
    read_meta,
    render_meetings_md,
    update_meta,
)

META = """project = "acme"
title = "{title}"
description = "Walkthrough of ORB products"
mode = "critical"
source = "app:com.google.Chrome"
status = "{status}"
started_at = "{started}"
duration_s = 2025.0
{extra}
[tracks.me]
file = "me.caf"
start_offset_s = 0.000
duration_s = 10.0
"""


def make_meeting(home, name, status="recorded", started="2026-10-01T14:30:00+05:30", project="acme", extra="", title="Kickoff"):
    """A registered project folder <home>/<project> with one meeting in .sakshi/meetings/<name>."""
    folder = home / project
    folder.mkdir(exist_ok=True)
    sakshi = register_project(home, folder).sakshi
    meeting = sakshi / "meetings" / name
    meeting.mkdir(parents=True)
    (meeting / "meta.toml").write_text(META.format(status=status, started=started, extra=extra, title=title))
    return meeting


def test_find_pending_returns_only_recorded_meetings_oldest_first(tmp_path):
    b = make_meeting(tmp_path, "2026-10-02-0900", started="2026-10-02T09:00:00+05:30")
    a = make_meeting(tmp_path, "2026-10-01-0900", started="2026-10-01T09:00:00+05:30")
    make_meeting(tmp_path, "2026-10-01-1000", status="recording")
    make_meeting(tmp_path, "2026-10-01-1100", status="transcribed")
    assert find_pending(tmp_path) == [a, b]


def test_find_pending_spans_registered_projects_only(tmp_path):
    a = make_meeting(tmp_path, "m1", project="acme")
    b = make_meeting(tmp_path, "m2", project="zenith", started="2026-10-03T09:00:00+05:30")
    stray = tmp_path / "unregistered" / ".sakshi" / "meetings" / "m3"
    stray.mkdir(parents=True)
    (stray / "meta.toml").write_text(META.format(status="recorded", started="2026-10-01T00:00:00+05:30", extra="", title="x"))
    assert find_pending(tmp_path) == [a, b]


def test_update_meta_merges_and_keeps_tracks(tmp_path):
    folder = make_meeting(tmp_path, "m1")
    new = update_meta(folder, status="transcribed", engine="sarvam", cost_inr=55.24)
    assert new["status"] == "transcribed"
    on_disk = tomllib.loads((folder / "meta.toml").read_text())
    assert on_disk["engine"] == "sarvam"
    assert on_disk["tracks"]["me"]["file"] == "me.caf"


def test_read_meta(tmp_path):
    folder = make_meeting(tmp_path, "m1")
    assert read_meta(folder)["mode"] == "critical"


def test_load_project_defaults(tmp_path):
    (tmp_path / "p").mkdir()
    (tmp_path / "p" / "project.toml").write_text('name = "p"\nglossary = ["Suhas", "Sam"]\n')
    project = load_project(tmp_path / "p")
    assert project.privacy == "cloud-ok"
    assert project.glossary == ("Suhas", "Sam")
    assert project.default_mode == "quiet"


def test_expired_audio_respects_age_and_pinning(tmp_path):
    old = make_meeting(tmp_path, "old", status="transcribed", started="2026-08-01T10:00:00+05:30")
    pinned = make_meeting(tmp_path, "pinned", status="transcribed", started="2026-08-01T10:00:00+05:30", extra="pinned = true\n")
    fresh = make_meeting(tmp_path, "fresh", status="transcribed", started="2026-09-25T10:00:00+05:30")
    pending = make_meeting(tmp_path, "pending", status="recorded", started="2026-08-01T10:00:00+05:30")
    for folder in (old, pinned, fresh, pending):
        (folder / "me.flac").write_bytes(b"x")
        (folder / "transcript.md").write_text("keep")
    expired = expired_audio(tmp_path, today=dt.date(2026, 10, 2), days=30)
    assert expired == [old / "me.flac"]


def test_meetings_md_lists_newest_first_with_summary_and_links(tmp_path):
    first = make_meeting(tmp_path, "2026-10-01-1334", status="transcribed", started="2026-10-01T13:34:33+05:30", title="Kickoff")
    second = make_meeting(tmp_path, "2026-10-02-1308", status="transcribed", started="2026-10-02T13:08:23+05:30", title="ORB walkthrough")
    merged = make_meeting(tmp_path, "2026-10-02-1310-screen", status="transcribed", started="2026-10-02T13:10:32+05:30",
                          title="backup", extra='merged_into = "2026-10-02-1308"\n')
    (second / "summary.md").write_text("- Pradeep walked through Spark, Launch, FPO.\n")
    for meeting in (first, second):
        (meeting / "transcript.md").write_text("t")
    md = render_meetings_md("acme", first.parent.parent)
    assert md.startswith("# acme — meetings")
    assert md.index("ORB walkthrough") < md.index("Kickoff")
    assert "2026-10-02 13:08" in md and "33:45" in md
    assert "[transcript](meetings/2026-10-02-1308/transcript.md)" in md
    assert "- Pradeep walked through Spark, Launch, FPO." in md
    assert "*Walkthrough of ORB products*" in md
    assert "backup" not in md and merged.exists()


def test_requeue_sends_a_meeting_back_to_the_worker(tmp_path):
    from chitragupta.ledger import apply_extraction, load_ledger
    from chitragupta.meetings import ledger_pending, read_meta, requeue

    sakshi = tmp_path / ".sakshi"
    folder = sakshi / "meetings" / "2026-10-05-2105-catchup"
    folder.mkdir(parents=True)
    (folder / "meta.toml").write_text(
        'status = "processing"\nstarted_at = "2026-10-05T21:05:23+05:30"\nledger_status = "done"\nledger_attempts = 1\n'
        '[tracks.me]\nfile = "me.flac"\n')
    (folder / "me.flac").write_bytes(b"x")
    apply_extraction(sakshi, folder.name, {"new_entries": [{
        "type": "action", "statement": "Send notes", "speaker": "Me", "speaker_name": None, "timestamp": "01:00",
        "quote": "q", "owner": "Me", "due": None}]})

    requeue(folder, ledger_only=False)
    meta = read_meta(folder)
    assert meta["status"] == "recorded" and "ledger_status" not in meta and meta["ledger_attempts"] == 0
    assert load_ledger(sakshi).entries == ()


def test_requeue_ledger_only_keeps_the_transcript_and_needs_no_audio(tmp_path):
    from chitragupta.meetings import read_meta, requeue

    folder = tmp_path / ".sakshi" / "meetings" / "m"
    folder.mkdir(parents=True)
    (folder / "meta.toml").write_text('status = "transcribed"\nledger_status = "failed"\nledger_attempts = 3\n')
    (folder / "transcript.md").write_text("# m\n")
    requeue(folder, ledger_only=True)
    meta = read_meta(folder)
    assert meta["status"] == "transcribed" and meta["ledger_attempts"] == 0 and "ledger_status" not in meta
    import pytest
    with pytest.raises(ValueError, match="no audio"):
        requeue(folder, ledger_only=False)
    (folder / "meta.toml").write_text('status = "recording"\n')
    with pytest.raises(ValueError, match="still recording"):
        requeue(folder, ledger_only=True)
