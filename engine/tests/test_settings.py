import os
import stat

import pytest
import tomllib

from chitragupta.home import register_project
from chitragupta.settings import edit_meeting, set_config, set_project, set_secret, status


@pytest.fixture
def home(tmp_path):
    (tmp_path / "config.toml").write_text("monthly_budget_inr = 500\naudio_retention_days = 30\napex_model_path = \"\"\n")
    (tmp_path / "proj").mkdir()
    register_project(tmp_path, tmp_path / "proj")
    return tmp_path


def test_set_config_types_and_validation(home):
    set_config(home, "monthly_budget_inr", "750")
    set_config(home, "audio_retention_days", "45")
    config = tomllib.loads((home / "config.toml").read_text())
    assert config["monthly_budget_inr"] == 750.0 and config["audio_retention_days"] == 45
    with pytest.raises(ValueError):
        set_config(home, "monthly_budget_inr", "-1")
    with pytest.raises(ValueError):
        set_config(home, "unknown_key", "1")


def test_set_project_fields(home):
    sakshi = home / "proj" / ".sakshi"
    set_project(sakshi, "default_mode", "critical")
    set_project(sakshi, "glossary", "Suhas, Sam ,  planner agent")
    project = tomllib.loads((sakshi / "project.toml").read_text())
    assert project["default_mode"] == "critical"
    assert project["glossary"] == ["Suhas", "Sam", "planner agent"]
    with pytest.raises(ValueError):
        set_project(sakshi, "default_mode", "loud")
    with pytest.raises(ValueError):
        set_project(sakshi, "privacy", "public")


def test_set_secret_writes_private_env_and_keeps_other_lines(home):
    (home / ".env").write_text("OTHER=1\nSARVAM_API_KEY=old\n")
    set_secret(home, "SARVAM_API_KEY", "sk_new")
    assert (home / ".env").read_text() == "OTHER=1\nSARVAM_API_KEY=sk_new\n"
    assert stat.S_IMODE(os.stat(home / ".env").st_mode) == 0o600
    with pytest.raises(ValueError):
        set_secret(home, "AWS_SECRET", "x")


def test_status_reports_projects_budget_and_key_without_leaking_it(home, monkeypatch):
    monkeypatch.setenv("SB_CLAUDE_BIN", str(home / "no-such-claude"))
    monkeypatch.setattr("chitragupta.settings.find_claude", lambda: None)
    set_secret(home, "SARVAM_API_KEY", "sk_secret_value")
    (home / "spend.jsonl").write_text('{"date": "2099-01-01", "meeting": "x", "cost_inr": 5}\n')
    info = status(home)
    assert info["projects"][0]["name"] == "proj"
    assert info["projects"][0]["default_mode"] == "quiet"
    assert info["budget_inr"] == 500.0
    assert info["sarvam_key_set"] is True
    assert "sk_secret_value" not in str(info)
    assert info["claude"] == {"found": False, "logged_in": False}


def test_edit_meeting(home):
    meeting = home / "proj" / ".sakshi" / "meetings" / "m1"
    meeting.mkdir(parents=True)
    (meeting / "meta.toml").write_text('title = "Meeting"\nstatus = "transcribed"\n')
    edit_meeting(meeting, title="ORB walkthrough", description="with Pradeep")
    meta = tomllib.loads((meeting / "meta.toml").read_text())
    assert meta["title"] == "ORB walkthrough" and meta["description"] == "with Pradeep"
    with pytest.raises(ValueError):
        edit_meeting(meeting, title="   ")
