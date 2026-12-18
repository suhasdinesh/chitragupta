"""Naming the Others from browser speaker signals (Google Meet tiles)."""

import datetime as dt
import json

from chitragupta import cli
from chitragupta.speaker_labels import label, participants, recording_start_ms, relabel_markdown
from chitragupta.transcript import Utterance

START = 1_800_000_000_000  # epoch ms of transcript time 0
TILE = "spaces/abc/devices/{}"
ROSTER = {"t": START, "k": "roster", "v": [
    f"{TILE.format(1)} | null | Suhas Dinesh Suhas Dinesh",
    f"{TILE.format(1)} | Suhas Dinesh | Suhas Dinesh(You)Meeting hostdevicesmore_vert",
    f"{TILE.format(2)} | null | Nina Prakash Nina Prakash",
    f"{TILE.format(3)} | Sam Mathews | Sam Mathewsdomain_disabledVisitordevices",
    f"{TILE.format(4)} | Nina Prakash | keepNina PrakashdevicesPresentationdevices",
    "null | Turn off microphone | null",
]}


def speaking(device: int, start_s: float, end_s: float) -> list[dict]:
    """Indicator changes every 0.2 s while someone talks (the indicator trails the voice by ~0.25 s)."""
    events, t = [], start_s + 0.25
    while t < end_s + 0.25:
        events.append({"t": START + t * 1000, "k": "attr", "a": "class", "v": "IisKdb GF8M7d gjg47c",
                       "el": "div", "anchor": f"div[data-participant-id={TILE.format(device)}]"})
        t += 0.2
    return events


def sessions(*events) -> list[dict]:
    return [{"session": "meet", "frame": "top", "events": [ROSTER, *[e for group in events for e in group]]}]


def test_participants_skips_presentations_and_finds_me():
    people = participants(sessions())
    assert {p.name for p in people.values()} == {"Suhas Dinesh", "Nina Prakash", "Sam Mathews"}
    assert [p.name for p in people.values() if p.is_self] == ["Suhas Dinesh"]


def test_self_from_user_names_when_the_panel_was_never_open():
    rows = {"t": START, "k": "roster", "v": [f"{TILE.format(1)} | null | Suhas Dinesh Suhas Dinesh",
                                             f"{TILE.format(2)} | null | Nina Prakash Nina Prakash"]}
    people = participants([{"events": [rows]}], user_names=["Suhas"])
    assert [p.name for p in people.values() if p.is_self] == ["Suhas Dinesh"]


def test_others_lines_go_to_whoever_was_speaking():
    lines = [Utterance(0, 4, "Others", "intro"), Utterance(5, 7, "Me", "question"),
             Utterance(8, 12, "Others", "answer"), Utterance(14, 16, "Others", "nobody's tile moved")]
    labelled, counts = label(lines, sessions(speaking(2, 0, 4), speaking(1, 5, 7), speaking(3, 8, 12)), START)
    assert [u.speaker for u in labelled] == ["Nina Prakash", "Me", "Sam Mathews", "Others"]
    assert counts == {"Nina Prakash": 1, "Sam Mathews": 1}


def test_overlap_without_a_clear_winner_stays_others():
    lines = [Utterance(0, 4, "Others", "crosstalk")]
    labelled, _ = label(lines, sessions(speaking(2, 0, 4), speaking(3, 0, 4)), START)
    assert labelled[0].speaker == "Others"


def test_a_single_other_person_gets_every_line():
    roster = {"t": START, "k": "roster", "v": [f"{TILE.format(1)} | Suhas | Suhas(You)", f"{TILE.format(2)} | Srinivas Y | x"]}
    labelled, _ = label([Utterance(0, 2, "Others", "hi")], [{"events": [roster]}], START)
    assert labelled[0].speaker == "Srinivas Y"


def test_diarized_labels_are_renamed_by_majority():
    lines = [Utterance(0, 3, "Speaker 2", "a"), Utterance(4, 7, "Speaker 2", "b"), Utterance(8, 10, "Speaker 2", "c")]
    labelled, _ = label(lines, sessions(speaking(3, 0, 7)), START)
    assert {u.speaker for u in labelled} == {"Sam Mathews"}


def test_no_roster_changes_nothing():
    lines = (Utterance(0, 2, "Others", "hi"),)
    assert label(lines, [{"events": []}], START) == (lines, {})


def test_recording_start_comes_from_the_capture_log_in_milliseconds(tmp_path):
    (tmp_path / "capture.log").write_text("2026-10-22T09:33:13.975Z session: start project=x\n")
    assert recording_start_ms(tmp_path, {"started_at": "2026-10-22T15:03:13+05:30"}) % 1000 == 975
    assert recording_start_ms(tmp_path / "missing", {"started_at": "2026-10-22T15:03:13+05:30"}) % 1000 == 0


def test_relabel_markdown_rewrites_only_speaker_names():
    markdown = "# M\n\n[00:00] **Others:** intro\n\n[00:05] **Me:** question\n\n[00:08] **Others:** answer\n"
    new, counts = relabel_markdown(markdown, sessions(speaking(2, 0, 4), speaking(3, 8, 12)), START)
    assert new == "# M\n\n[00:00] **Nina Prakash:** intro\n\n[00:05] **Me:** question\n\n[00:08] **Sam Mathews:** answer\n"
    assert counts == {"Nina Prakash": 1, "Sam Mathews": 1}


def test_label_meeting_rewrites_the_transcript(tmp_path):
    folder = tmp_path / "meeting"
    folder.mkdir()
    (folder / "meta.toml").write_text('started_at = "2027-01-15T08:00:00+00:00"\nended_at = "2027-01-15T08:01:00+00:00"\n')
    (folder / "capture.log").write_text("2027-01-15T08:00:00.000Z session: start\n")
    (folder / "transcript.md").write_text("# M\n\n[00:00] **Others:** intro\n")
    t0 = dt.datetime.fromisoformat("2027-01-15T08:00:00+00:00").timestamp() * 1000
    shifted = [{**e, "t": e["t"] - START + t0} for e in [ROSTER, *speaking(2, 0, 4)]]
    (folder / "speakers.probe.json").write_text(json.dumps({"sessions": [{"events": shifted}]}))
    assert cli.label_meeting(folder, tmp_path, dry_run=True) == {"Nina Prakash": 1}
    assert "**Others:**" in (folder / "transcript.md").read_text()
    assert cli.label_meeting(folder, tmp_path) == {"Nina Prakash": 1}
    assert "**Nina Prakash:** intro" in (folder / "transcript.md").read_text()
