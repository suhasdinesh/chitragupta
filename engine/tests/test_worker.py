"""Pipeline tests with fake transcribers: no models, no network."""

import json

import numpy as np
import soundfile as sf
import tomllib

from chitragupta.audio import SAMPLE_RATE
from chitragupta.home import register_project
from chitragupta.worker import Engines, process_meeting


class FakeLocal:
    def __init__(self):
        self.prompts = []

    def transcribe(self, audio, chunks, prompt):
        self.prompts.append(prompt)
        return [(start, end, f"words {start:.0f}") for start, end in chunks]


class FakeSarvam:
    def __init__(self):
        self.calls = []

    def transcribe_file(self, path, keyterms, diarize):
        self.calls.append((path.suffix, tuple(keyterms), diarize))
        return [(0.5, 1.5, "0", "main point"), (2.5, 3.5, "1", "reply")]


def fake_vad(audio):
    return [(0.5, 1.5)] if audio[: SAMPLE_RATE * 2].any() else [(2.5, 3.5)]


def make_vault(tmp_path, mode, privacy="cloud-ok"):
    """App home = tmp_path; a registered project folder tmp_path/acme with one recorded meeting."""
    (tmp_path / "acme").mkdir()
    project = register_project(tmp_path, tmp_path / "acme").sakshi
    folder = project / "meetings" / "2026-10-01-1430"
    folder.mkdir(parents=True)
    (tmp_path / "config.toml").write_text("monthly_budget_inr = 500\n")
    (project / "project.toml").write_text(
        f'name = "acme"\nprivacy = "{privacy}"\nglossary = ["Suhas", "Sam"]\n'
    )
    me = np.zeros(SAMPLE_RATE * 4, dtype=np.float32)
    others = np.zeros(SAMPLE_RATE * 4, dtype=np.float32)
    me[: SAMPLE_RATE * 2] = 0.4
    others[SAMPLE_RATE * 2 :] = 0.4
    sf.write(folder / "me.caf", me, SAMPLE_RATE, format="CAF", subtype="PCM_16")
    sf.write(folder / "others.caf", others, SAMPLE_RATE, format="CAF", subtype="PCM_16")
    (folder / "meta.toml").write_text(
        f'project = "acme"\ntitle = "Kickoff"\ndescription = "AI-first objective"\nmode = "{mode}"\nsource = "app:com.google.Chrome"\nstatus = "recorded"\n'
        'started_at = "2026-10-01T14:30:00+05:30"\nduration_s = 4.0\n\n'
        '[tracks.me]\nfile = "me.caf"\nstart_offset_s = 0.0\nduration_s = 4.0\n\n'
        '[tracks.others]\nfile = "others.caf"\nstart_offset_s = 0.0\nduration_s = 4.0\n'
    )
    return folder


def engines():
    return Engines(local=FakeLocal(), sarvam=FakeSarvam(), vad=fake_vad)


def test_quiet_meeting_transcribes_locally_per_track(tmp_path):
    folder = make_vault(tmp_path, "quiet")
    eng = engines()
    process_meeting(folder, tmp_path, eng)

    md = (folder / "transcript.md").read_text()
    assert "**Me:** words 0" in md and "**Others:** words 2" in md
    assert eng.sarvam.calls == []
    assert "Suhas" in eng.local.prompts[0]

    meta = tomllib.loads((folder / "meta.toml").read_text())
    assert meta["status"] == "transcribed" and meta["engine"] == "local"
    assert (folder / "me.flac").exists() and not (folder / "me.caf").exists()


def test_critical_meeting_uses_sarvam_once_and_labels_me_by_energy(tmp_path):
    folder = make_vault(tmp_path, "critical")
    eng = engines()
    process_meeting(folder, tmp_path, eng)

    assert len(eng.sarvam.calls) == 1
    suffix, keyterms, diarize = eng.sarvam.calls[0]
    assert suffix == ".flac" and "Sam" in keyterms and not diarize  # two tracks: no paid diarization

    md = (folder / "transcript.md").read_text()
    assert "**Me:** main point" in md and "**Speaker 1:** reply" in md

    meta = tomllib.loads((folder / "meta.toml").read_text())
    assert meta["engine"] == "sarvam" and meta["cost_inr"] > 0
    spend = [json.loads(line) for line in (tmp_path / "spend.jsonl").read_text().splitlines()]
    assert spend[0]["meeting"] == "acme/2026-10-01-1430"


def test_echo_of_others_on_the_mic_is_removed(tmp_path):
    folder = make_vault(tmp_path, "critical")

    class EchoSarvam(FakeSarvam):
        def transcribe_file(self, path, keyterms, diarize):
            return [
                (2.2, 3.0, "1", "we will ship the pilot in March"),
                (0.5, 1.5, "0", "we will ship the pilot in March"),  # mic louder here -> labelled Me
            ]

    process_meeting(folder, tmp_path, Engines(local=FakeLocal(), sarvam=EchoSarvam(), vad=fake_vad))
    md = (folder / "transcript.md").read_text()
    assert md.count("ship the pilot") == 1 and "**Speaker 1:**" in md
    assert tomllib.loads((folder / "meta.toml").read_text())["echo_lines_removed"] == 1


def test_local_only_critical_meeting_stays_local(tmp_path):
    folder = make_vault(tmp_path, "critical", privacy="local-only")
    eng = engines()
    process_meeting(folder, tmp_path, eng)
    assert eng.sarvam.calls == []
    meta = tomllib.loads((folder / "meta.toml").read_text())
    assert meta["engine"] == "local" and "local-only" in meta["engine_reason"]


def test_sarvam_error_falls_back_to_local(tmp_path):
    folder = make_vault(tmp_path, "critical")

    class NoCredits(FakeSarvam):
        def transcribe_file(self, path, keyterms, diarize):
            raise RuntimeError("No credits available.")

    eng = Engines(local=FakeLocal(), sarvam=NoCredits(), vad=fake_vad)
    process_meeting(folder, tmp_path, eng)
    meta = tomllib.loads((folder / "meta.toml").read_text())
    assert meta["status"] == "transcribed" and meta["engine"] == "local"
    assert "No credits available" in meta["engine_reason"]
    assert meta["cost_inr"] == 0.0
    assert not (tmp_path / "spend.jsonl").exists()


def test_meeting_killed_mid_recording_is_recovered(tmp_path):
    folder = make_vault(tmp_path, "quiet")
    (folder / "meta.toml").write_text(
        'project = "acme"\nmode = "quiet"\nsource = "app:com.google.Chrome"\nstatus = "recorded"\n'
        'started_at = "2026-10-01T14:30:00+05:30"\n'
    )
    # A hard kill leaves the CAF data-chunk size at -1 ("unknown"), which libsndfile rejects.
    path = folder / "others.caf"
    raw = bytearray(path.read_bytes())
    data_chunk = raw.find(b"data")
    raw[data_chunk + 4 : data_chunk + 12] = b"\xff" * 8
    path.write_bytes(bytes(raw))

    process_meeting(folder, tmp_path, engines())
    meta = tomllib.loads((folder / "meta.toml").read_text())
    assert meta["status"] == "transcribed", meta.get("error")
    assert set(meta["tracks"]) == {"me", "others"}
    assert "**Others:**" in (folder / "transcript.md").read_text()


def test_failure_marks_meeting_failed_and_keeps_audio(tmp_path):
    folder = make_vault(tmp_path, "quiet")

    class Broken(FakeLocal):
        def transcribe(self, audio, chunks, prompt):
            raise RuntimeError("model exploded")

    process_meeting(folder, tmp_path, Engines(local=Broken(), sarvam=FakeSarvam(), vad=fake_vad))
    meta = tomllib.loads((folder / "meta.toml").read_text())
    assert meta["status"] == "failed" and "model exploded" in meta["error"]
    assert (folder / "me.caf").exists()


def test_an_empty_track_is_skipped_not_fatal(tmp_path):
    folder = make_vault(tmp_path, "quiet")
    (folder / "me.caf").write_bytes(b"")  # the mic died at the start: 0-byte file
    meta = process_meeting(folder, tmp_path, engines())
    assert meta["status"] == "transcribed"
    assert (folder / "transcript.md").exists()


class FakePacked(FakeLocal):
    """Packed transcriber that reports each window, like Apex."""

    def __init__(self, seen):
        super().__init__()
        self.seen = seen

    def transcribe_packed(self, audio, windows, prompt, on_window=None):
        out = []
        for index, (start, end) in enumerate(windows, 1):
            out.append((start, end, f"words {start:.0f}"))
            if on_window:
                on_window(index, len(windows), list(out))
                self.seen.append((self.folder / "transcript.partial.md").exists())
        return out


def test_local_transcription_streams_progress_and_a_partial_transcript(tmp_path):
    from chitragupta.meetings import read_meta

    folder = make_vault(tmp_path, "quiet")
    seen = []
    local = FakePacked(seen)
    local.folder = folder
    meta = process_meeting(folder, tmp_path, Engines(local=local, sarvam=None, vad=lambda audio: [(0.0, 2.0)]))
    assert meta["status"] == "transcribed"
    assert any(seen)  # the partial transcript existed while transcribing
    assert not (folder / "transcript.partial.md").exists()  # and is gone once the real one is written
    assert read_meta(folder)["progress"] == 1.0
