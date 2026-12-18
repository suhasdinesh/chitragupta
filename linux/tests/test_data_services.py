import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from chitragupta_linux import data, services  # noqa: E402


def make_project(home: Path, name="acme") -> Path:
    folder = home / name
    sakshi = folder / ".sakshi" / "meetings"
    sakshi.mkdir(parents=True)
    (home / "projects.json").write_text(json.dumps({"projects": [{"name": name, "path": str(folder)}]}))
    return folder


def add_meeting(folder: Path, name: str, started: str, status="transcribed"):
    m = folder / ".sakshi" / "meetings" / name
    m.mkdir()
    (m / "meta.toml").write_text(f'title = "{name}"\nstatus = "{status}"\nstarted_at = "{started}"\nduration_s = 60.0\n'
                                 'meet_code = "abc-defg-hij"\n')
    (m / "transcript.md").write_text("[00:01] **Me:** Haan")
    return m


def test_library_reads_projects_meetings_and_ledger(tmp_path):
    folder = make_project(tmp_path)
    add_meeting(folder, "2026-11-20-1000-old", "2026-11-20T10:00:00+05:30")
    add_meeting(folder, "2026-11-21-1000-new", "2026-11-21T10:00:00+05:30", status="processing")
    (folder / ".sakshi" / "ledger.json").write_text(json.dumps({"entries": [
        {"id": "A-001", "type": "action", "statement": "Send plan", "who": "Me", "who_verified": True,
         "meeting": "2026-11-20-1000-old", "timestamp": "01:00", "quote": "q", "status": "open", "history": []}],
        "pending_reviews": []}))
    lib = data.Library(tmp_path)
    [project] = lib.projects()
    meetings = lib.meetings(project)
    assert [m.name for m in meetings] == ["2026-11-21-1000-new", "2026-11-20-1000-old"]
    assert meetings[0].busy and not meetings[1].busy and meetings[1].transcript.startswith("[00:01]")
    assert meetings[1].meet_code == "abc-defg-hij"
    ledger = lib.ledger(project)
    assert ledger.entries[0].id == "A-001" and ledger.entries[0].is_open


def test_library_survives_broken_files(tmp_path):
    folder = make_project(tmp_path)
    (folder / ".sakshi" / "meetings" / "junk").mkdir()
    (folder / ".sakshi" / "ledger.json").write_text("{not json")
    lib = data.Library(tmp_path)
    [project] = lib.projects()
    assert lib.meetings(project) == [] and lib.ledger(project).entries == []


def test_engine_runs_the_real_cli(tmp_path):
    """The data layer drives the actual engine CLI (same Python), e.g. personal commitments."""
    engine = data.Engine(tmp_path)
    engine.add_commitment("Renew passport", due="2026-12-01")
    [item] = engine.commitments()
    assert item["statement"] == "Renew passport" and item["project"] == "Personal"
    engine.set_status(Path(item["sakshi"]), item["id"], "done")
    assert engine.commitments() == []
    import pytest

    with pytest.raises(data.EngineError, match="YYYY-MM-DD"):
        engine.add_commitment("x", due="tomorrow")


def test_bridge_takes_fresh_requests_once_and_publishes_state(tmp_path):
    bridge = services.BrowserBridge(tmp_path, clock=time.time)
    bridge.requests.mkdir()
    (bridge.requests / "1-record.json").write_text(json.dumps({"action": "record", "project_path": "/p",
                                                               "title": "Sync", "attendees": ["Alex"]}))
    stale = bridge.requests / "0-stop.json"
    stale.write_text(json.dumps({"action": "stop"}))
    os.utime(stale, (time.time() - 600, time.time() - 600))
    [request] = bridge.take_requests()
    assert request.action == "record" and request.attendees == ("Alex",)
    assert bridge.take_requests() == [] and not list(bridge.requests.iterdir())
    bridge.publish({"project": "acme", "title": "Sync"})
    assert json.loads(bridge.state_file.read_text())["title"] == "Sync"
    bridge.publish(None)
    assert not bridge.state_file.exists()


class FakeProc:
    def __init__(self, exit_code=None):
        self.returncode = exit_code

    def poll(self):
        return self.returncode

    def terminate(self):
        self.returncode = 0


def test_supervisor_restarts_and_reports_a_crash_loop(tmp_path):
    log = tmp_path / "worker.log"
    now = [0.0]
    spawned = []

    def spawn(cmd, **kw):
        log.write_text("chitragupta: Apex model not found at '/x' (set apex_model_path in config.toml)\n")
        spawned.append(FakeProc(exit_code=1))
        return spawned[-1]

    sup = services.WorkerSupervisor(["chitragupta", "watch"], log, spawn=spawn, clock=lambda: now[0])
    sup.tick()
    assert len(spawned) == 1
    now[0] = 1
    sup.tick()  # exited quickly: wait before restarting
    assert len(spawned) == 1 and sup.problem is None
    now[0] = 12
    sup.tick()
    now[0] = 13
    sup.tick()  # second quick exit: a problem, with the engine's own words
    assert "model not found" in sup.problem and sup.needs_repair


def test_last_engine_error_reads_tracebacks(tmp_path):
    log = tmp_path / "w.log"
    log.write_text("INFO fine\nTraceback (most recent call last):\nKeyError: 'tracks'\n")
    assert services.last_engine_error(log) == "KeyError: 'tracks'"
