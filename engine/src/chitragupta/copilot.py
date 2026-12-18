"""Copilot: ask questions about a project's meetings; a coding agent answers from the .sakshi files, read-only.

Backends are adapters around agent CLIs that can read files: Claude Code (`claude -p`, the user's own login) and
Codex (`codex exec`, read-only sandbox). Each turns a question into a command, and its output lines into Events
(text as it streams, short status lines while it searches, errors). The ledger and meeting summaries go in the prompt
so most answers need no file access (~5 s to first words); the agent greps transcripts only for details.

Conversations are saved in .sakshi/chats/<id>.json. A follow-up resumes the same Claude session (it keeps what it
already read); if that session is gone, or for Codex, the recent turns are sent as history instead.

All backends are cloud services, so the copilot is refused for local-only projects. Gemini (API key) can't read
files, so its requests carry the newest transcripts instead.
"""

import datetime as dt
import json
import re
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Iterator, Protocol, Sequence

from chitragupta.extract import _own_login_env
from chitragupta.meetings import load_project
from chitragupta.settings import find_claude

SEARCHING = "Searching the transcripts…"
MAX_HISTORY_TURNS = 10
MAX_HISTORY_CHARS = 2000  # per earlier answer, when history is sent as text
CHAT_ID = re.compile(r"^[A-Za-z0-9_-]{1,80}$")
SESSION_GONE = "No conversation found"


@dataclass(frozen=True)
class Event:
    kind: str  # text | status | error
    text: str


class Backend(Protocol):
    name: str
    available: bool

    def command(self, session: str | None = None) -> list[str]: ...
    def parse(self, line: str) -> list[Event]: ...


def _json(line: str) -> dict | None:
    try:
        data = json.loads(line)
    except json.JSONDecodeError:
        return None
    return data if isinstance(data, dict) else None


class ClaudeBackend:
    """Claude Code in print mode, streaming partial messages; only file-reading tools are allowed."""

    name = "claude"
    READ_ONLY = ["Read", "Grep", "Glob"]
    BLOCKED = ["Edit", "Write", "MultiEdit", "NotebookEdit", "Bash", "WebFetch", "WebSearch"]

    def __init__(self, binary: str | None = None, model: str = "sonnet"):
        self.binary = binary
        self.model = model
        self.available = binary is not None

    def command(self, session: str | None = None) -> list[str]:
        # project,local settings only: the user's own hooks and plugins (~/.claude) don't run here (~1 s faster).
        resume = ["--resume", session] if session else []
        return [self.binary or "claude", "-p", "--output-format", "stream-json", "--verbose",
                "--include-partial-messages", "--model", self.model, "--setting-sources", "project,local", *resume,
                "--allowedTools", *self.READ_ONLY, "--disallowedTools", *self.BLOCKED]

    def parse(self, line: str) -> list[Event]:
        data = _json(line)
        if data is None:
            return []
        if data.get("type") == "system" and data.get("subtype") == "init" and data.get("session_id"):
            return [Event("session", str(data["session_id"]))]
        if data.get("type") == "result" and data.get("is_error"):
            return [Event("error", str(data.get("result") or "Claude failed"))]
        if data.get("type") != "stream_event":
            return []
        event = data.get("event", {})
        if event.get("type") == "content_block_start" and event.get("content_block", {}).get("type") == "tool_use":
            return [Event("status", SEARCHING)]
        delta = event.get("delta", {}) if event.get("type") == "content_block_delta" else {}
        return [Event("text", delta["text"])] if delta.get("type") == "text_delta" and delta.get("text") else []


class CodexBackend:
    """OpenAI Codex CLI, `codex exec --json` in a read-only sandbox; the prompt is read from stdin.
    Answers arrive per message rather than token by token."""

    name = "codex"

    def __init__(self, binary: str | None = None, model: str | None = None):
        self.binary = binary
        self.model = model
        self.available = binary is not None

    def command(self, session: str | None = None) -> list[str]:
        model = ["--model", self.model] if self.model else []
        return [self.binary or "codex", "exec", "--json", "--sandbox", "read-only", "--skip-git-repo-check",
                *model, "-"]

    def parse(self, line: str) -> list[Event]:
        data = _json(line)
        if data is None:
            return []
        item = data.get("item") or {}
        if data.get("type") == "item.started" and item.get("type") == "command_execution":
            return [Event("status", SEARCHING)]
        if data.get("type") == "item.completed" and item.get("type") == "agent_message" and item.get("text"):
            return [Event("text", item["text"])]
        if data.get("type") in {"error", "turn.failed"}:
            return [Event("error", str(data.get("message") or data.get("error") or "Codex failed"))]
        return []


class GeminiBackend:
    """Gemini via its API. It can't read files, so the newest transcripts go in the request (up to
    TRANSCRIPT_BUDGET characters) next to the ledger and summaries. One reply per question, not streamed."""

    name = "gemini"
    TRANSCRIPT_BUDGET = 400_000  # ~100k tokens: about ₹1 a question on Flash-Lite

    def __init__(self, home: Path, generate=None):
        from chitragupta.settings import read_secret

        self.home = home
        self.available = read_secret(home, "GEMINI_API_KEY") is not None
        self.generate = generate

    def command(self, session: str | None = None) -> list[str]:
        raise NotImplementedError("Gemini answers through respond()")

    def parse(self, line: str) -> list[Event]:
        return []

    def transcripts(self, sakshi: Path) -> str:
        parts, used = [], 0
        for folder in sorted((sakshi / "meetings").glob("*/"), reverse=True):
            path = folder / "transcript.md"
            if not path.exists():
                continue
            text = path.read_text(encoding="utf-8")
            if used + len(text) > self.TRANSCRIPT_BUDGET:
                if not parts:  # one very long meeting: send its end rather than nothing
                    parts.append(f"===== meetings/{folder.name}/transcript.md (last part) =====\n"
                                 + text[-self.TRANSCRIPT_BUDGET:])
                break
            parts.append(f"===== meetings/{folder.name}/transcript.md =====\n{text}")
            used += len(text)
        return "\n\n".join(parts) or "(no transcripts yet)"

    def respond(self, sakshi: Path, prompt: str) -> Iterator[Event]:
        from chitragupta import llm

        model = llm.gemini_model(self.home)
        prompt = prompt.replace(GREP_HINT, GEMINI_HINT)
        try:
            reply = (self.generate or llm.gemini_generate)(llm.gemini_key(self.home), model, prompt,
                                                           self.transcripts(sakshi) + "\n\nAnswer the question above.",
                                                           None, 300)
        except Exception as error:  # shown in the chat panel
            yield Event("error", str(error))
            return
        llm._log_spend(self.home, f"ask:{load_project(sakshi).name}", model, reply)
        yield Event("text", reply.text)


def backends(model: str = "sonnet", home: Path | None = None) -> list[Backend]:
    found = [ClaudeBackend(find_claude(), model), CodexBackend(shutil.which("codex"))]
    return found + ([GeminiBackend(home)] if home else [])


def check_allowed(sakshi: Path) -> None:
    if load_project(sakshi).privacy == "local-only":
        raise ValueError(f"{load_project(sakshi).name} is local-only; the copilot uses cloud models, so it is off here")


INSTRUCTIONS = """You are the user's meeting copilot for the project "{project}". The user is shown as "Me" in
transcripts and the ledger{called}. Answer their question from this project's records:
- LEDGER.md and MEETINGS.md are below (decisions, constraints, actions, questions, risks, ideas, and every
  meeting's summary).
{transcript_hint}
How to answer (it is read in a chat panel, so brevity matters):
- Start with the direct answer in 1–3 sentences. No heading before it, no preamble.
- Then, only if useful, up to ~6 short bullets of supporting detail. Keep the whole answer under ~200 words
  unless the user asks for everything or a full summary. Use a "**Bold label**" line instead of headings.
- Cite ledger ids as they are (D-013, A-027). Cite a moment in a meeting exactly as [<meeting folder> <mm:ss>], e.g.
  [2026-10-06-1233-moodle-integration 17:53], so the app can link it; one citation per point is enough.
- Quote the transcript only when the user asks for quotes or the exact wording matters. Put a quote on its own
  line starting with "> " under its bullet, and nothing else on that line or the next.
- Say so plainly when the records don't answer the question; never guess. You cannot change anything: if something
  looks out of date (e.g. an action seems done), say so and suggest the update."""


GREP_HINT = """- For exact wording or details, read meetings/<folder>/transcript.md (timestamped "[mm:ss] **Speaker:** text")
  and meetings/<folder>/summary.md in the current folder. Search with Grep before reading whole files."""
GEMINI_HINT = """- For exact wording or details, use the transcripts sent with this question (each under its
  meetings/<folder>/transcript.md heading, lines timestamped "[mm:ss] **Speaker:** text"); older meetings may be
  left out for length, so rely on their summaries in MEETINGS.md."""


def build_prompt(sakshi: Path, question: str, history: Sequence[dict] = (), user_names: Sequence[str] = ()) -> str:
    called = f" (also called {', '.join(user_names)})" if user_names else ""
    parts = [INSTRUCTIONS.format(project=load_project(sakshi).name, called=called, transcript_hint=GREP_HINT)]
    for name in ("LEDGER.md", "MEETINGS.md"):
        path = sakshi / name
        if path.exists():
            parts.append(f"===== {name} =====\n{path.read_text(encoding='utf-8')}")
    turns = [t for t in history if t.get("text") and not t.get("error")][-MAX_HISTORY_TURNS:]
    if turns:
        parts.append("===== Conversation so far =====\n" + "\n\n".join(
            f"{'User' if t['role'] == 'user' else 'You'}: {t['text'][:MAX_HISTORY_CHARS]}" for t in turns))
    parts.append(f"===== Question =====\n{question}")
    return "\n\n".join(parts)


def ask(backend: Backend, sakshi: Path, prompt: str, run=None, session: str | None = None) -> Iterator[Event]:
    """Run the backend in the project's .sakshi folder and yield its events as they arrive."""
    import subprocess

    if hasattr(backend, "respond"):
        yield from backend.respond(sakshi, prompt)
        return
    process = (run or subprocess.Popen)(
        backend.command(session), cwd=str(sakshi), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
        stderr=subprocess.PIPE, text=True, env=_own_login_env())
    process.stdin.write(prompt)
    process.stdin.close()
    produced = False
    for line in _lines(process.stdout):
        for event in backend.parse(line):
            produced = produced or event.kind in {"text", "error"}
            yield event
    code = process.wait()
    if code != 0 and not produced:
        detail = process.stderr.read().strip().splitlines()
        yield Event("error", detail[-1] if detail else f"{backend.name} exited with {code}")


def _lines(stream: Iterable[str]) -> Iterator[str]:
    for line in stream:
        if line.strip():
            yield line


# ---- saved conversations ---------------------------------------------------------------------------------------

def _chat_path(sakshi: Path, chat_id: str) -> Path:
    if not CHAT_ID.match(chat_id):
        raise ValueError(f"invalid chat id {chat_id!r}")
    return sakshi / "chats" / f"{chat_id}.json"


def load_chat(sakshi: Path, chat_id: str) -> dict:
    path = _chat_path(sakshi, chat_id)
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    return {"id": chat_id, "title": "", "turns": []}


def save_chat(sakshi: Path, chat: dict) -> None:
    path = _chat_path(sakshi, chat["id"])
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(chat, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(path)


def delete_chat(sakshi: Path, chat_id: str) -> None:
    """Moved to the Trash, not deleted."""
    path = _chat_path(sakshi, chat_id)
    if not path.exists():
        return
    trash = Path.home() / ".Trash"
    trash.mkdir(exist_ok=True)
    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    shutil.move(str(path), str(trash / f"{chat_id}-{stamp}.json"))


def _now() -> str:
    return dt.datetime.now().astimezone().isoformat(timespec="seconds")


def converse(backend: Backend, sakshi: Path, chat_id: str, question: str, user_names: Sequence[str] = (),
             run=None) -> Iterator[Event]:
    """One turn of a saved conversation: resume the backend's session when there is one (just the question goes
    in), else send the records and recent turns. The question and answer are saved either way."""
    chat = load_chat(sakshi, chat_id)
    session = chat.get("claude_session") if backend.name == "claude" else None
    answer: list[str] = []
    error: str | None = None
    new_session: str | None = None

    def attempt(prompt: str, resume: str | None) -> Iterator[Event]:
        nonlocal error, new_session
        for event in ask(backend, sakshi, prompt, run, resume):
            if event.kind == "session":
                new_session = event.text
            elif event.kind == "error" and resume and not answer and SESSION_GONE in event.text:
                raise _SessionGone
            else:
                if event.kind == "text":
                    answer.append(event.text)
                elif event.kind == "error":
                    error = event.text
                yield event

    full_prompt = lambda: build_prompt(sakshi, question, chat["turns"], user_names)  # noqa: E731
    try:
        yield from attempt(question if session else full_prompt(), session)
    except _SessionGone:
        yield from attempt(full_prompt(), None)

    now = _now()
    assistant = {"role": "assistant", "text": "".join(answer), "at": now, **({"error": error} if error else {})}
    save_chat(sakshi, {
        **chat, "title": chat.get("title") or question.strip()[:60], "backend": backend.name,
        "created_at": chat.get("created_at") or now, "updated_at": now,
        "claude_session": new_session or (session if backend.name == "claude" else None),
        "turns": [*chat["turns"], {"role": "user", "text": question, "at": now}, assistant],
    })


class _SessionGone(Exception):
    """The Claude session to resume no longer exists; retry with the full prompt."""
