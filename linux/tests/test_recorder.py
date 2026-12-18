import datetime as dt
import signal
import sys
import tomllib
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from chitragupta_linux import recorder  # noqa: E402

IST = dt.timezone(dt.timedelta(hours=5, minutes=30))


class FakeProcess:
    """Writes its WAV when "pw-record" is told to stop, like the real one finalising the file."""

    def __init__(self, cmd, seconds=2.0, die=False, **_):
        self.cmd, self.path, self.seconds = cmd, Path(cmd[-1]), seconds
        self.returncode = 1 if die else None
        self.signals = []

    def poll(self):
        return self.returncode

    def send_signal(self, sig):
        self.signals.append(sig)
        sf.write(self.path, np.zeros(int(16_000 * self.seconds), dtype=np.float32), 16_000)
        self.returncode = 0

    def wait(self, timeout=None):
        return self.returncode

    def kill(self):
        self.returncode = -9


def make(times):
    clock = iter(times)
    mono = iter([100.0, 100.25, 200.0])
    spawned = []

    def spawn(cmd, **kw):
        p = FakeProcess(cmd)
        spawned.append(p)
        return p

    return recorder.Recorder(spawn=spawn, now=lambda: next(clock), monotonic=lambda: next(mono)), spawned


def test_slug_matches_the_mac_rule():
    assert recorder.slug("PLanner Design  Finalization!") == "planner-design-finalization"
    assert recorder.slug("ATL | Daily Syncup") == "atl-daily-syncup"


def test_record_writes_the_mac_meeting_format(tmp_path):
    start = dt.datetime(2026, 11, 27, 10, 30, 5, 123000, tzinfo=IST)
    rec, spawned = make([start] * 4 + [start + dt.timedelta(seconds=62)] * 3)
    folder = rec.start(tmp_path, "acme", "Weekly sync", attendees=["Alex"], meet_code="abc-defg-hij")
    assert folder.name == "2026-11-27-1030-weekly-sync" and rec.recording
    meta = tomllib.loads((folder / "meta.toml").read_text())
    assert meta["status"] == "recording" and meta["meet_code"] == "abc-defg-hij" and meta["source"] == "system"
    assert [p.cmd[-1].endswith(f"{t}.wav") for p, t in zip(spawned, ("me", "others"))] == [True, True]
    assert "stream.capture.sink = true" in " ".join(spawned[1].cmd) and "--rate" in spawned[0].cmd

    rec.stop()
    meta = tomllib.loads((folder / "meta.toml").read_text())
    assert meta["status"] == "recorded" and meta["duration_s"] == 62.0
    assert meta["tracks"]["me"] == {"file": "me.wav", "start_offset_s": 0.0, "duration_s": 2.0}
    assert meta["tracks"]["others"]["start_offset_s"] == 0.25
    assert all(signal.SIGINT in p.signals for p in spawned)
    log = (folder / "capture.log").read_text().splitlines()
    assert log[0] == "2026-11-27T05:00:05.123Z session: start project=acme title=Weekly sync mode=quiet source=system"
    assert log[-1].endswith("session: stop warnings=[]") and not rec.recording


def test_worker_reads_the_recording_start(tmp_path):
    """The engine's speaker labelling takes time zero from this capture log."""
    from chitragupta.speaker_labels import recording_start_ms

    start = dt.datetime(2026, 11, 27, 10, 30, 5, 123000, tzinfo=IST)
    rec, _ = make([start] * 4 + [start] * 3)
    folder = rec.start(tmp_path, "acme", "Sync")
    rec.stop()
    assert recording_start_ms(folder, tomllib.loads((folder / "meta.toml").read_text())) == start.timestamp() * 1000


def test_in_person_records_only_the_mic_and_a_second_meeting_gets_a_suffix(tmp_path):
    start = dt.datetime(2026, 11, 27, 9, 0, tzinfo=IST)
    rec, spawned = make([start] * 20)
    first = rec.start(tmp_path, "acme", "Site visit", in_person=True)
    assert len(spawned) == 1 and tomllib.loads((first / "meta.toml").read_text())["source"] == "in-person"
    rec.stop()
    rec.monotonic = lambda: 0.0
    second = rec.start(tmp_path, "acme", "Site visit", in_person=True)
    assert second.name == "2026-11-27-0900-site-visit-2"
    with pytest.raises(RuntimeError, match="already"):
        rec.start(tmp_path, "acme", "x")


def test_missing_pipewire_fails_clearly_and_marks_the_meeting(tmp_path):
    def spawn(cmd, **kw):
        raise FileNotFoundError("pw-record")

    rec = recorder.Recorder(spawn=spawn)
    with pytest.raises(RuntimeError, match="PipeWire"):
        rec.start(tmp_path, "acme", "Sync")
    [folder] = (tmp_path / "meetings").iterdir()
    assert tomllib.loads((folder / "meta.toml").read_text())["status"] == "failed" and not rec.recording


def test_check_reports_a_dead_capture(tmp_path):
    rec = recorder.Recorder(spawn=lambda cmd, **kw: FakeProcess(cmd, die="others" in cmd[-1]))
    folder = rec.start(tmp_path, "acme", "Sync")
    assert rec.check() == ["others capture stopped (exit 1)"]
    assert "warning: others capture stopped" in (folder / "capture.log").read_text()


def test_targets_are_plain_identifiers():
    assert recorder.valid_target("alsa_input.usb-Blue_Yeti-00.analog-stereo") == "alsa_input.usb-Blue_Yeti-00.analog-stereo"
    assert recorder.valid_target("x; rm -rf /") is None
