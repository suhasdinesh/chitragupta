"""Speaker-probe spool: native messages in, per-meeting slices out."""

import datetime as dt
import io
import json

import pytest

from chitragupta import speakerlog


def ms(timestamp: str) -> int:
    return int(dt.datetime.fromisoformat(timestamp).timestamp() * 1000)


def framed(*messages: dict) -> io.BytesIO:
    out = io.BytesIO()
    for message in messages:
        speakerlog.write_message(out, message)
    out.seek(0)
    return out


def test_native_message_round_trip():
    stream = framed({"a": 1}, {"b": "two"})
    assert speakerlog.read_message(stream) == {"a": 1}
    assert speakerlog.read_message(stream) == {"b": "two"}
    assert speakerlog.read_message(stream) is None


def test_host_stores_batches_and_acknowledges(tmp_path):
    t = ms("2026-10-22T13:06:20+05:30")
    stdin = framed({"session": "meet_x", "frame": "top", "url": "https://meet.google.com/x",
                    "events": [{"t": t, "k": "rtc", "v": []}, {"k": "no time"}]})
    stdout = io.BytesIO()
    speakerlog.serve_host(tmp_path, stdin, stdout)
    stdout.seek(0)
    assert speakerlog.read_message(stdout) == {"ok": True, "stored": 1}
    lines = (tmp_path / "speaker-log" / "2026-10-22.jsonl").read_text().splitlines()
    assert json.loads(lines[0])["events"] == [{"t": t, "k": "rtc", "v": []}]


def test_meeting_gets_only_its_own_window(tmp_path):
    inside, before, after = (ms("2026-10-22T13:06:30+05:30"), ms("2026-10-22T12:50:00+05:30"),
                             ms("2026-10-22T13:20:00+05:30"))
    speakerlog.append_batch(tmp_path, {"session": "meet_x", "frame": "top", "url": "u",
                                       "events": [{"t": after, "k": "a"}, {"t": inside, "k": "b"}, {"t": before, "k": "c"}]})
    folder = tmp_path / "meeting"
    folder.mkdir()
    meta = {"started_at": "2026-10-22T13:06:11+05:30", "ended_at": "2026-10-22T13:07:04+05:30"}
    assert speakerlog.extract_for_meeting(tmp_path, folder, meta) == 1
    saved = json.loads((folder / speakerlog.OUTPUT).read_text())
    assert [e["k"] for e in saved["sessions"][0]["events"]] == ["b"]


def test_meeting_across_midnight_utc_reads_both_days(tmp_path):
    speakerlog.append_batch(tmp_path, {"session": "s", "events": [
        {"t": ms("2026-10-22T23:59:50+00:00"), "k": "late"}, {"t": ms("2026-10-23T00:00:10+00:00"), "k": "early"}]})
    folder = tmp_path / "m"
    folder.mkdir()
    meta = {"started_at": "2026-10-22T23:59:40+00:00", "ended_at": "2026-10-23T00:00:20+00:00"}
    assert speakerlog.extract_for_meeting(tmp_path, folder, meta) == 2


def test_no_signals_writes_nothing(tmp_path):
    folder = tmp_path / "m"
    folder.mkdir()
    meta = {"started_at": "2026-10-22T13:06:11+05:30", "ended_at": "2026-10-22T13:07:04+05:30"}
    assert speakerlog.extract_for_meeting(tmp_path, folder, meta) == 0
    assert not (folder / speakerlog.OUTPUT).exists()


def test_prune_drops_old_days_only(tmp_path):
    spool = tmp_path / "speaker-log"
    spool.mkdir()
    for day in ("2026-10-15", "2026-10-21", "2026-10-22"):
        (spool / f"{day}.jsonl").write_text("{}\n")
    assert speakerlog.prune(tmp_path, today=dt.date(2026, 10, 22)) == 1
    assert sorted(p.stem for p in spool.iterdir()) == ["2026-10-21", "2026-10-22"]


def test_install_host_writes_launcher_and_manifest(tmp_path):
    ext = "lnbbfjbfgphpmlflpjcgchkhloapaejg"
    manifest = speakerlog.install_host(tmp_path, ext, ["/opt/uv", "run", "--project", "/e e", "chitragupta"],
                                       hosts_dir=tmp_path / "hosts")
    data = json.loads(manifest.read_text())
    assert data["allowed_origins"] == [f"chrome-extension://{ext}/"]
    launcher = (tmp_path / "bin" / "speaker-probe-host").read_text()
    assert "'/e e'" in launcher and launcher.rstrip().endswith('probe-host "$@"')
    with pytest.raises(ValueError):
        speakerlog.install_host(tmp_path, "../evil", ["x"], hosts_dir=tmp_path / "hosts")
