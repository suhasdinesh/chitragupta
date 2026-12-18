import json

import pytest

from chitragupta.extract import SCHEMA, UPDATE_STATUSES, build_prompt, parse_cli_output
from chitragupta.ledger import Ledger, apply_extraction, load_ledger
from chitragupta.meetings import Project

PROJECT = Project("acme", "cloud-ok", "critical", "hinglish", ("Suhas", "Sam"), "", "")


def test_prompt_includes_glossary_meeting_and_open_items(tmp_path):
    apply_extraction(tmp_path, "m1", {"new_entries": [{
        "type": "decision", "statement": "Orchestrator sits at the top.", "speaker": "Speaker 4",
        "speaker_name": None, "timestamp": "63:53", "quote": "It has to be at the top.", "owner": None, "due": None,
    }], "updates": [], "conflicts": []})
    prompt = build_prompt(PROJECT, "2026-10-02-1308", "2026-10-02", load_ledger(tmp_path))
    assert "Suhas, Sam" in prompt
    assert "2026-10-02-1308" in prompt
    assert "D-001 · decision · active · Orchestrator sits at the top." in prompt


def test_prompt_with_empty_ledger():
    assert "(none yet)" in build_prompt(PROJECT, "m", "2026-10-01", Ledger())


def test_schema_update_statuses_exclude_initial_states():
    assert "done" in UPDATE_STATUSES and "answered" in UPDATE_STATUSES
    assert "open" not in UPDATE_STATUSES and "active" not in UPDATE_STATUSES
    assert SCHEMA["properties"]["new_entries"]["items"]["properties"]["type"]["enum"][0] == "decision"


def test_parse_cli_output_prefers_structured_output():
    payload = {"new_entries": [], "updates": [], "conflicts": [], "speaker_names": []}
    assert parse_cli_output(json.dumps({"is_error": False, "structured_output": payload, "result": ""})) == payload
    assert parse_cli_output(json.dumps({"is_error": False, "result": json.dumps(payload)})) == payload


def test_parse_cli_output_raises_on_error():
    with pytest.raises(RuntimeError, match="OAuth session expired"):
        parse_cli_output(json.dumps({"is_error": True, "result": "Failed to authenticate: OAuth session expired"}))


def test_claude_env_is_an_allowlist(monkeypatch):
    from chitragupta.extract import _own_login_env
    monkeypatch.setenv("ANTHROPIC_BASE_URL", "http://proxy")
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "x")
    monkeypatch.setenv("HTTPS_PROXY", "http://proxy")
    env = _own_login_env()
    assert "PATH" in env and "HOME" in env
    assert not {"ANTHROPIC_BASE_URL", "CLAUDE_CODE_SESSION_ID", "HTTPS_PROXY"} & set(env)
