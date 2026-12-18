import json

import pytest

from chitragupta.copilot import (
    ClaudeBackend,
    CodexBackend,
    Event,
    backends,
    build_prompt,
    check_allowed,
)

STREAM = [
    {"type": "system", "subtype": "init"},
    {"type": "stream_event", "event": {"type": "content_block_start", "content_block": {"type": "tool_use", "name": "Grep"}}},
    {"type": "stream_event", "event": {"type": "content_block_delta", "delta": {"type": "thinking_delta", "thinking": "hm"}}},
    {"type": "stream_event", "event": {"type": "content_block_delta", "delta": {"type": "text_delta", "text": "Alok said "}}},
    {"type": "stream_event", "event": {"type": "content_block_delta", "delta": {"type": "text_delta", "text": "3,500."}}},
    {"type": "result", "is_error": False, "result": "Alok said 3,500."},
]


def test_claude_stream_becomes_status_and_text_events():
    backend = ClaudeBackend(binary="/bin/claude")
    events = [e for line in STREAM for e in backend.parse(json.dumps(line))]
    assert events == [Event("status", "Searching the transcripts…"), Event("text", "Alok said "), Event("text", "3,500.")]


def test_claude_error_result_is_reported():
    backend = ClaudeBackend(binary="/bin/claude")
    assert backend.parse(json.dumps({"type": "result", "is_error": True, "result": "Not logged in"})) == [
        Event("error", "Not logged in")]
    assert backend.parse("not json") == []


def test_claude_command_is_read_only_and_uses_the_model_setting():
    argv = ClaudeBackend(binary="/bin/claude", model="sonnet").command()
    assert argv[:2] == ["/bin/claude", "-p"] and "--include-partial-messages" in argv
    tools = argv[argv.index("--allowedTools") + 1:argv.index("--allowedTools") + 4]
    assert tools == ["Read", "Grep", "Glob"]
    assert "Edit" in argv[argv.index("--disallowedTools") + 1:]
    assert argv[argv.index("--model") + 1] == "sonnet"


def test_codex_items_become_events():
    backend = CodexBackend(binary="/bin/codex")
    started = {"type": "item.started", "item": {"type": "command_execution", "command": "rg Moodle"}}
    done = {"type": "item.completed", "item": {"type": "agent_message", "text": "It peaks at 3,500."}}
    assert backend.parse(json.dumps(started)) == [Event("status", "Searching the transcripts…")]
    assert backend.parse(json.dumps(done)) == [Event("text", "It peaks at 3,500.")]
    argv = backend.command()
    assert "read-only" in argv and argv[-1] == "-"


def test_backends_report_availability(monkeypatch):
    monkeypatch.setattr("chitragupta.copilot.shutil.which", lambda name: "/bin/claude" if name == "claude" else None)
    monkeypatch.setattr("chitragupta.copilot.find_claude", lambda: "/bin/claude")
    found = {b.name: b.available for b in backends()}
    assert found == {"claude": True, "codex": False}


def test_prompt_has_the_ledger_meetings_history_and_citation_rules(tmp_path):
    sakshi = tmp_path / ".sakshi"
    sakshi.mkdir()
    (sakshi / "project.toml").write_text('name = "acme"\n')
    (sakshi / "LEDGER.md").write_text("# Ledger\n- **D-001** Discovery is one month\n")
    (sakshi / "MEETINGS.md").write_text("# Meetings\n## Kickoff\n")
    history = [{"role": "user", "text": "Who owns discovery?"}, {"role": "assistant", "text": "Suhas and Sam (D-001)."}]
    prompt = build_prompt(sakshi, "And the deadline?", history, user_names=["Suhas"])
    assert "D-001 Discovery is one month" in prompt.replace("**", "")
    assert "## Kickoff" in prompt
    assert "Who owns discovery?" in prompt and prompt.rstrip().endswith("And the deadline?")
    assert "[2026-10-06-1233-moodle-integration 17:53]" in prompt  # the citation format the app links
    assert '"Me"' in prompt and "Suhas" in prompt


def test_local_only_projects_cannot_use_cloud_copilots(tmp_path):
    sakshi = tmp_path / ".sakshi"
    sakshi.mkdir()
    (sakshi / "project.toml").write_text('name = "private"\nprivacy = "local-only"\n')
    with pytest.raises(ValueError, match="local-only"):
        check_allowed(sakshi)


class FakeProcess:
    """Popen stand-in: replays canned stdout lines, records the argv and prompt."""

    calls: list = []

    def __init__(self, lines, code=0):
        self._lines, self._code = lines, code
        self.stdin = self
        self.stdout = iter(lines)
        self.stderr = type("E", (), {"read": staticmethod(lambda: "")})()
        self.prompt = ""

    def write(self, text):
        self.prompt += text

    def close(self):
        FakeProcess.calls.append((self.argv, self.prompt))

    def wait(self):
        return self._code


def fake_run(*scripts):
    """Each call to run() returns the next scripted process."""
    queue = list(scripts)

    def run(argv, **kwargs):
        lines, code = queue.pop(0)
        process = FakeProcess(lines, code)
        process.argv = argv
        return process
    return run


def claude_lines(text, session="s-1", error=None):
    lines = [json.dumps({"type": "system", "subtype": "init", "session_id": session})]
    if error:
        return lines + [json.dumps({"type": "result", "is_error": True, "result": error, "session_id": session})]
    delta = {"type": "stream_event", "event": {"type": "content_block_delta", "delta": {"type": "text_delta", "text": text}}}
    return lines + [json.dumps(delta), json.dumps({"type": "result", "is_error": False, "result": text, "session_id": session})]


def project(tmp_path):
    sakshi = tmp_path / ".sakshi"
    sakshi.mkdir()
    (sakshi / "project.toml").write_text('name = "acme"\n')
    (sakshi / "LEDGER.md").write_text("# Ledger\n")
    return sakshi


def test_a_chat_is_saved_and_its_follow_up_resumes_the_claude_session(tmp_path):
    from chitragupta.copilot import converse, load_chat

    sakshi = project(tmp_path)
    FakeProcess.calls = []
    backend = ClaudeBackend(binary="/bin/claude")
    first = list(converse(backend, sakshi, "chat-1", "Who owns discovery?",
                          run=fake_run((claude_lines("Suhas and Sam."), 0))))
    assert Event("text", "Suhas and Sam.") in first
    chat = load_chat(sakshi, "chat-1")
    assert chat["title"] == "Who owns discovery?" and chat["claude_session"] == "s-1"
    assert [t["role"] for t in chat["turns"]] == ["user", "assistant"]

    list(converse(backend, sakshi, "chat-1", "And the deadline?", run=fake_run((claude_lines("30 Oct."), 0))))
    argv, prompt = FakeProcess.calls[-1]
    assert argv[argv.index("--resume") + 1] == "s-1"
    assert prompt.strip() == "And the deadline?"  # the session already has the records and earlier turns
    assert [t["text"] for t in load_chat(sakshi, "chat-1")["turns"]][-1] == "30 Oct."


def test_an_expired_session_falls_back_to_sending_the_history(tmp_path):
    from chitragupta.copilot import converse, load_chat, save_chat

    sakshi = project(tmp_path)
    save_chat(sakshi, {"id": "chat-2", "title": "t", "claude_session": "gone",
                       "turns": [{"role": "user", "text": "Who owns discovery?"},
                                 {"role": "assistant", "text": "Suhas and Sam."}]})
    FakeProcess.calls = []
    events = list(converse(ClaudeBackend(binary="/bin/claude"), sakshi, "chat-2", "And the deadline?",
                           run=fake_run((claude_lines("", error="No conversation found with session ID: gone"), 1),
                                        (claude_lines("30 Oct.", session="s-9"), 0))))
    assert Event("text", "30 Oct.") in events and not any(e.kind == "error" for e in events)
    argv, prompt = FakeProcess.calls[-1]
    assert "--resume" not in argv and "Who owns discovery?" in prompt and "Suhas and Sam." in prompt
    assert load_chat(sakshi, "chat-2")["claude_session"] == "s-9"


def test_claude_skips_user_settings_and_hooks():
    argv = ClaudeBackend(binary="/bin/claude").command()
    assert argv[argv.index("--setting-sources") + 1] == "project,local"


def test_failed_answers_are_saved_with_the_error(tmp_path):
    from chitragupta.copilot import converse, load_chat

    sakshi = project(tmp_path)
    list(converse(ClaudeBackend(binary="/bin/claude"), sakshi, "chat-3", "Q?",
                  run=fake_run((claude_lines("", error="Not logged in"), 1))))
    turns = load_chat(sakshi, "chat-3")["turns"]
    assert turns[-1]["error"] == "Not logged in"


def test_delete_chat_moves_it_to_the_trash(tmp_path, monkeypatch):
    from chitragupta.copilot import delete_chat, save_chat

    sakshi = project(tmp_path)
    monkeypatch.setenv("HOME", str(tmp_path))
    save_chat(sakshi, {"id": "chat-4", "title": "t", "turns": []})
    delete_chat(sakshi, "chat-4")
    assert not (sakshi / "chats" / "chat-4.json").exists()
    assert list((tmp_path / ".Trash").glob("chat-4*.json"))


def test_chat_ids_cannot_escape_the_chats_folder(tmp_path):
    from chitragupta.copilot import load_chat

    with pytest.raises(ValueError):
        load_chat(project(tmp_path), "../../etc/passwd")
