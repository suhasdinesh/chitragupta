import datetime as dt
import zipfile

import pytest

from chitragupta.imports import (
    combine,
    import_transcript,
    parse_lines,
    parse_transcript_md,
    read_lines,
)
from chitragupta.ledger import apply_extraction, load_ledger
from chitragupta.meetings import read_meta
from chitragupta.transcript import Utterance

IST = dt.timezone(dt.timedelta(hours=5, minutes=30))

TEAMS = [
    "NovaAI Architecture discussion-20261005_143541-Meeting Recording",
    "October 5, 2026, 9:05AM",
    "1h 1m 40s",
    "",
    "Priya Shende started transcription",
    "",
    "Abhi   0:03",
    "Shriram, before we start, right?",
    "",
    "Suhas   2:21",
    "Just a moment, sriram.",
    "",
    "sriram   1:00:02",
    "Power BI is completely used by analytics team.",
    "Priya Shende stopped transcription",
]


def test_teams_transcript_is_parsed_with_names_times_and_local_start():
    parsed = parse_lines(TEAMS, user_names=["Suhas"])
    assert parsed.format == "teams"
    assert parsed.title == "NovaAI Architecture discussion"
    assert parsed.started_at == dt.datetime(2026, 10, 5, 14, 35, 41)
    assert parsed.duration_s == 3700
    assert [(u.start, u.speaker, u.text) for u in parsed.utterances] == [
        (3, "Abhi", "Shriram, before we start, right?"),
        (141, "Me", "Just a moment, sriram."),
        (3602, "sriram", "Power BI is completely used by analytics team."),
    ]


def test_webvtt_with_voice_tags_and_name_prefixes():
    lines = [
        "WEBVTT", "",
        "00:00:03.120 --> 00:00:05.000", "<v Abhi Kumar>Hello there.</v>", "",
        "00:01:10.000 --> 00:01:12.500", "Suhaas: Sounds good.", "",
    ]
    parsed = parse_lines(lines, user_names=["Suhas", "Suhaas"])
    assert parsed.format == "vtt"
    assert [(u.start, u.end, u.speaker, u.text) for u in parsed.utterances] == [
        (3.12, 5.0, "Abhi Kumar", "Hello there."),
        (70.0, 72.5, "Me", "Sounds good."),
    ]


def test_docx_paragraph_breaks_become_lines(tmp_path):
    body = ("<w:document xmlns:w='w'><w:body>"
            "<w:p><w:r><w:t>Title-20261005_143541-Meeting Recording</w:t></w:r></w:p>"
            "<w:p><w:r><w:br/><w:t xml:space='preserve'>Abhi   </w:t><w:t>0:03</w:t><w:br/>"
            "<w:t>Hi &amp; welcome.</w:t></w:r></w:p>"
            "</w:body></w:document>")
    path = tmp_path / "t.docx"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("word/document.xml", body)
    lines = read_lines(path)
    assert "Abhi   0:03" in lines and "Hi & welcome." in lines


def test_our_transcript_markdown_round_trips():
    text = "# T\n\n- **Started:** x\n\n[00:00] **Speaker 4:** Okay.\n\n[01:05] **Me:** Right.\n\n[02:00] *[unclear 02:00–02:10 ▶]*\n"
    assert parse_transcript_md(text) == (
        Utterance(0, 2.0, "Speaker 4", "Okay."), Utterance(65, 65, "Me", "Right."),
    )


def test_combine_keeps_recording_before_the_import_and_prefers_the_import_after():
    recorded = (Utterance(0, 10, "Speaker 4", "intro"), Utterance(200, 210, "Speaker 0", "overlap"),
                Utterance(900, 905, "Me", "after import ended?"))
    imported = (Utterance(3, 8, "Abhi", "named"), Utterance(600, 605, "sriram", "late"))
    merged = combine(recorded, imported, offset_s=251, imported_end_s=700)
    assert [(u.start, u.speaker) for u in merged] == [(0, "Speaker 4"), (200, "Speaker 0"), (254, "Abhi"), (851, "sriram")]


def test_combine_drops_a_recorded_line_that_runs_into_the_import():
    recorded = (Utterance(240, 249, "Speaker 4", "before"), Utterance(250, 254, "Speaker 1", "same words as Abhi"))
    merged = combine(recorded, (Utterance(3, 8, "Abhi", "named"),), offset_s=251, imported_end_s=700)
    assert [u.speaker for u in merged] == ["Speaker 4", "Abhi"]


@pytest.fixture
def project(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    (home / "config.toml").write_text('user_names = ["Suhas"]\n')
    sakshi = tmp_path / "acme" / ".sakshi"
    (sakshi / "meetings").mkdir(parents=True)
    (sakshi / "project.toml").write_text('name = "acme"\nprivacy = "cloud-ok"\nglossary = []\n')
    return home, sakshi


def _teams_file(tmp_path):
    path = tmp_path / "Nova.txt"
    path.write_text("\n".join(TEAMS), encoding="utf-8")
    return path


def test_import_into_overlapping_meeting_combines_and_redoes_the_ledger(tmp_path, project):
    home, sakshi = project
    meeting = sakshi / "meetings" / "2026-10-05-1431-orb-deep-dive"
    meeting.mkdir()
    (meeting / "meta.toml").write_text(
        'title = "ORB deep dive"\nstatus = "transcribed"\nstarted_at = "2026-10-05T14:31:30+05:30"\n'
        'ended_at = "2026-10-05T14:46:22+05:30"\nduration_s = 892.5\nledger_status = "done"\nledger_attempts = 1\n')
    (meeting / "transcript.md").write_text("# ORB\n\n[00:00] **Speaker 4:** intro\n\n[14:44] **Speaker 0:** overlap\n")
    apply_extraction(sakshi, meeting.name, {"new_entries": [{
        "type": "decision", "statement": "Use Mongo", "speaker": "Speaker 0", "speaker_name": None,
        "timestamp": "14:44", "quote": "q", "owner": None, "due": None}]})

    folder = import_transcript(home, sakshi, _teams_file(tmp_path))

    assert folder == meeting
    meta = read_meta(meeting)
    assert meta["ledger_attempts"] == 0 and "ledger_status" not in meta
    assert meta["ended_at"] == "2026-10-05T15:37:21+05:30"
    assert meta["imported"][0]["file"] == "imported/Nova.txt"
    text = (meeting / "transcript.md").read_text()
    assert "**Speaker 4:** intro" in text and "overlap" not in text
    assert "[04:14] **Abhi:**" in text and "**Me:** Just a moment" in text
    assert (meeting / "transcript.recorded.md").exists()
    assert load_ledger(sakshi).entries == ()  # withdrawn; the ledger pass re-extracts from the full transcript


def test_import_without_overlap_creates_a_new_meeting(tmp_path, project):
    home, sakshi = project
    folder = import_transcript(home, sakshi, _teams_file(tmp_path))
    assert folder.name == "2026-10-05-1435-novaai-architecture-discussion"
    meta = read_meta(folder)
    assert meta["status"] == "transcribed" and meta["engine"] == "imported:teams"
    assert meta["started_at"] == "2026-10-05T14:35:41+05:30"
    assert "[00:03] **Abhi:**" in (folder / "transcript.md").read_text()
