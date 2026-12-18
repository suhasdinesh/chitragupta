"""chitragupta: writes .sakshi — transcripts, summaries, MEETINGS.md and LEDGER.md — for your project folders.

  chitragupta add-project FOLDER [--name N]  register a project folder (creates FOLDER/.sakshi, git-ignores it)
  chitragupta run                            process every pending meeting once
  chitragupta watch [--interval S]           keep processing new meetings
  chitragupta process MEETING                (re)transcribe one meeting folder
  chitragupta ledger MEETING                 summary + ledger update for one transcribed meeting
      --prompt-out FILE                      write the extraction prompt instead of calling Claude
      --from-json FILE                       apply an extraction produced elsewhere
  chitragupta cleanup [--apply]              list (or delete) audio past retention

Setup (first run, from the app's setup assistant):
  chitragupta doctor                         JSON: is this Mac supported, which models are installed, Claude login
  chitragupta setup [--json]                 download and convert the local models (idempotent, resumable)

App commands (used by the Mac app; errors exit 1 with a message on stderr):
  chitragupta status                         JSON: projects, budget, spend, Sarvam key set, Claude login
  chitragupta set-status SAKSHI ID STATUS    e.g. mark A-012 done
  chitragupta resolve SAKSHI REVIEW CHOICE   supersede | both_valid | transcript_error
  chitragupta edit-meeting MEETING [--title T] [--description D]
  chitragupta ask SAKSHI QUESTION [--backend claude|codex|gemini] [--chat ID] [--json]
                                             meeting copilot: answers from the project's records, read-only;
                                             --chat saves the turn in .sakshi/chats/ID.json and continues it
  chitragupta delete-chat SAKSHI ID          move a saved copilot chat to the Trash
  chitragupta delete-meeting MEETING         withdraw its ledger entries, forget what it taught, folder to Trash
  chitragupta requeue MEETING [--ledger-only] send back to the worker: re-transcribe, or redo summary + ledger
  chitragupta hold-for-review MEETING        ledger items wait for review (pulls back ones already added)
  chitragupta apply-review MEETING --include p1,p3   add those proposals to the ledger, exclude the rest
  chitragupta import-transcript SAKSHI FILE  Teams/Zoom/Meet transcript (.docx/.vtt/.txt): combined with the
      [--into MEETING | --new] [--title T]   overlapping meeting if there is one, else a new meeting; prints
      [--started ISO]                        the meeting folder; its summary + ledger pass then (re)runs
  chitragupta set-config KEY VALUE           monthly_budget_inr | audio_retention_days | apex_model_path
                                             | ai_provider (claude|gemini) | gemini_model | cloud_stt (sarvam|deepgram)
  chitragupta set-project SAKSHI KEY VALUE   default_mode | privacy | glossary (comma-separated)
                                             | review_before_ledger (true/false)
  chitragupta set-secret NAME                SARVAM_API_KEY | GEMINI_API_KEY | DEEPGRAM_API_KEY, value from stdin
  chitragupta gemini-models                  JSON: text models the saved Gemini key can use, cheapest first
  chitragupta calendar-status                JSON: Google client file present, connected, account
  chitragupta calendar-connect               opens Google's sign-in in the browser (adds an account); waits 5 min
  chitragupta calendar-list                  JSON: each signed-in account's calendars and which ones count
  chitragupta calendar-select ACCOUNT --ids a,b   choose which of that account's calendars count
  chitragupta calendar-events [--hours 24]   JSON: upcoming events with Meet code, attendees, project guess
      [--from YYYY-MM-DD --days 7]           or every event in that range (declined ones too)
  chitragupta calendar-assign SERIES TITLE PROJECT_PATH [--emails a,b]   remember (PROJECT_PATH "" = don't ask)
  chitragupta calendar-disconnect [--account EMAIL]   revoke and forget one account (default: all)
  chitragupta brief SAKSHI --title T [--description D] [--attendees "A, B"] [--out FILE] [--focus]
  chitragupta commitments [--digest] [--waiting]  my open actions across projects (JSON; --waiting adds what
                                             others owe me), or the digest line
  chitragupta add-commitment (--sakshi S | --personal) TEXT [--owner NAME] [--due YYYY-MM-DD]
                                             owner empty = mine, someone else = waiting on them; prints the id
  chitragupta edit-commitment SAKSHI ID [--text T] [--owner NAME] [--due YYYY-MM-DD]   "" clears owner/due

Live mode:
  chitragupta live [--port 8765]             local WebSocket server: audio in, captions + nudges out
  chitragupta live-replay SAKSHI --others FILE [--me FILE] [--meeting NAME] [--title T] [--start S] [--duration S]
"""

import argparse
import datetime as dt
import fcntl
import json
import logging
import os
import shutil
import sys
import time
from pathlib import Path

import numpy as np
from dotenv import load_dotenv

from chitragupta.brief import FOCUS_PROMPT, build_brief
from chitragupta.commitments import commitments, digest_text, personal_sakshi
from chitragupta import llm
from chitragupta.extract import build_prompt, run_claude
from chitragupta import vocabulary
from chitragupta.home import app_home, load_registry, register_project
from chitragupta.ledger import (add_manual_action, apply_extraction, edit_entry, export_state, load_ledger,
                                render_ledger_md, resolve_review, set_status)
from chitragupta.proposals import apply_review, hold_for_review, needs_review, stage
from chitragupta.meetings import (
    MAX_LEDGER_ATTEMPTS,
    expired_audio,
    find_pending,
    ledger_pending,
    load_config,
    load_project,
    read_meta,
    render_meetings_md,
    update_meta,
)
from chitragupta.settings import (
    _config_value,
    claude_status,
    read_secret,
    edit_meeting,
    set_config,
    set_project,
    set_secret,
    status,
    user_names,
)

REPO_ENV = Path(__file__).resolve().parents[3] / ".env"
log = logging.getLogger("chitragupta")


def home_path() -> Path:
    return app_home()


def engine_launch() -> list[str]:
    """The command that runs this engine's CLI from outside it (Chrome starting the probe host)."""
    uv = os.environ.get("UV") or shutil.which("uv")
    if not uv:
        raise ValueError("uv not found")
    # The app's bundled engine keeps its environment outside the (read-only) bundle: carry those settings along.
    env = [f"{key}={os.environ[key]}" for key in ("UV_PROJECT_ENVIRONMENT", "UV_FROZEN", "UV_NO_DEV", "PYTHONPYCACHEPREFIX")
           if os.environ.get(key)]
    command = [uv, "run", "--quiet", "--project", str(Path(__file__).resolve().parents[2]), "chitragupta"]
    return ["/usr/bin/env", *env, *command] if env else command


def build_engines(home: Path) -> "Engines":
    # Imported here: STT/VAD pull in MLX and Pipecat, which app commands like `status` never need.
    from chitragupta.stt import ApexTranscriber
    from chitragupta.vad import speech_regions
    from chitragupta.worker import Engines

    load_dotenv(home / ".env")
    load_dotenv(REPO_ENV)
    config = load_config(home)
    if sys.platform.startswith("linux"):  # same Apex weights, run with faster-whisper (CTranslate2)
        from chitragupta.stt_faster import FasterWhisperTranscriber as ApexTranscriber
    return Engines(local=ApexTranscriber(config.apex_model_path), sarvam=cloud_transcriber(home),
                   vad=speech_regions, cloud_name=_config_value(home, "cloud_stt", "sarvam"))


def cloud_transcriber(home: Path):
    """The transcriber Critical meetings use (config cloud_stt), or None when its key isn't saved."""
    from chitragupta.stt import DeepgramTranscriber, SarvamTranscriber

    if _config_value(home, "cloud_stt", "sarvam") == "deepgram":
        key = read_secret(home, "DEEPGRAM_API_KEY")
        return DeepgramTranscriber(key, usd_inr=float(_config_value(home, "usd_inr", llm.USD_INR))) if key else None
    key = read_secret(home, "SARVAM_API_KEY")
    return SarvamTranscriber(key) if key else None


def run_calendar(args: argparse.Namespace, home: Path) -> None:
    from chitragupta import demo_calendar, gcal

    demo = demo_calendar.active(home)
    if demo is not None and args.command in {"calendar-status", "calendar-list", "calendar-events"}:
        if args.command == "calendar-status":
            print(json.dumps(demo_calendar.status(demo)))
        elif args.command == "calendar-list":
            print(json.dumps(demo_calendar.calendar_list(demo), indent=1))
        else:
            now = dt.datetime.now().astimezone()
            if args.start:
                first = dt.datetime.combine(dt.date.fromisoformat(args.start), dt.time()).astimezone()
                window = (first, first + dt.timedelta(days=max(1, min(args.days, 42))))
            else:
                window = (now - dt.timedelta(minutes=30), now + dt.timedelta(hours=args.hours))
            print(json.dumps(demo_calendar.with_pinned_projects(home, demo_calendar.between(demo, *window)), indent=1))
        return
    if args.command == "calendar-status":
        print(json.dumps(gcal.status(home)))
    elif args.command == "calendar-connect":
        print(json.dumps({"account": gcal.connect(home)}))
    elif args.command == "calendar-disconnect":
        gcal.disconnect(home, args.account)
    elif args.command == "calendar-list":
        out = []
        for account in gcal.accounts(home):
            try:
                out.append({"account": account, "calendars": gcal.calendars(home, account), "error": None})
            except RuntimeError as error:  # one account's trouble shouldn't hide the others
                out.append({"account": account, "calendars": [], "error": str(error)})
        print(json.dumps(out, indent=1))
    elif args.command == "calendar-select":
        gcal.select_calendars(home, args.account, [i for i in args.ids.split(",") if i])
    elif args.command == "calendar-events" and args.start:
        first = dt.datetime.combine(dt.date.fromisoformat(args.start), dt.time()).astimezone()
        days = max(1, min(args.days, 42))
        events = gcal.between(home, first, first + dt.timedelta(days=days))
        print(json.dumps(gcal.with_projects(home, events), indent=1))
    elif args.command == "calendar-events":
        events = gcal.upcoming(home, dt.datetime.now().astimezone(), args.hours)
        print(json.dumps(gcal.with_projects(home, events), indent=1))
    elif args.command == "calendar-assign":
        path = str(Path(args.project_path).expanduser().resolve()) if args.project_path else ""
        gcal.assign(home, args.series, args.title, path, [e for e in args.emails.split(",") if e])


BUSY_STATUSES = {"recording", "processing"}


def delete_meeting(folder: Path, trash: Path | None = None) -> dict:
    """Delete a meeting: what it put in the ledger is withdrawn (entries, status changes, pending reviews), what the
    vocabulary learned only from it is forgotten, and its folder goes to the Trash. Returns what was removed."""
    from chitragupta.ledger import withdraw_meeting

    folder = folder.expanduser().resolve()
    sakshi = folder.parent.parent
    if folder.parent.name != "meetings" or not (sakshi / "project.toml").exists() or not (folder / "meta.toml").exists():
        raise ValueError(f"{folder} isn't a recorded meeting")
    status = read_meta(folder).get("status", "")
    if status in BUSY_STATUSES:
        raise ValueError(f"this meeting is still {status}; stop or wait for it first")
    before = {e.id for e in load_ledger(sakshi).entries}
    withdraw_meeting(sakshi, folder.name)
    removed_entries = sorted(before - {e.id for e in load_ledger(sakshi).entries})
    removed_terms = vocabulary.forget_meeting(sakshi, folder.name)
    trash = trash or Path.home() / ".Trash"
    trash.mkdir(exist_ok=True)
    target = trash / f"{sakshi.parent.name}-{folder.name}"
    if target.exists():
        target = target.with_name(f"{target.name}-{dt.datetime.now():%Y%m%d-%H%M%S}")
    shutil.move(str(folder), str(target))
    write_project_views(sakshi)
    return {"entries": removed_entries, "terms": removed_terms, "trash": str(target)}


def refresh_views(home: Path, sakshi: Path) -> None:
    """Regenerate a project's views; the personal list has none."""
    if sakshi.resolve() != personal_sakshi(home).resolve():
        write_project_views(sakshi)


def write_project_views(sakshi: Path) -> None:
    """Regenerate LEDGER.md and MEETINGS.md for one project's .sakshi folder."""
    project = load_project(sakshi)
    (sakshi / "LEDGER.md").write_text(render_ledger_md(project.name, load_ledger(sakshi)), encoding="utf-8")
    (sakshi / "MEETINGS.md").write_text(render_meetings_md(project.name, sakshi), encoding="utf-8")
    export_state(sakshi)


def update_ledger(folder: Path, prompt_out: Path | None = None, from_json: Path | None = None,
                  extractor=run_claude) -> None:
    """Summarize one meeting and update its project's ledger, then regenerate LEDGER.md and MEETINGS.md."""
    sakshi = folder.parent.parent
    project = load_project(sakshi)
    meta = read_meta(folder)
    if project.privacy == "local-only" and from_json is None:
        raise SystemExit(f"{project.name} is local-only; cloud summary/ledger extraction is disabled for it")
    prompt = build_prompt(
        project, folder.name, meta.get("started_at", "")[:10], load_ledger(sakshi),
        meta.get("title", ""), meta.get("description", ""), vocabulary.hints(sakshi, project.vocabulary),
    )
    transcript = (folder / "transcript.md").read_text(encoding="utf-8")

    if prompt_out:
        prompt_out.write_text(prompt + transcript, encoding="utf-8")
        log.info("prompt written to %s", prompt_out)
        return
    result = json.loads(from_json.read_text(encoding="utf-8")) if from_json else extractor(prompt, transcript)
    (folder / "ledger_extraction.json").write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    if result.get("summary"):
        (folder / "summary.md").write_text(result["summary"].strip() + "\n", encoding="utf-8")
    learned = vocabulary.learn(sakshi, folder.name, result.get("vocabulary") or [])
    if learned:
        log.info("%s: learned %s", folder.name, ", ".join(learned))

    if needs_review(folder):  # brainstorming etc.: items wait for the user (see proposals.py)
        count = stage(folder, result)
        write_project_views(sakshi)
        log.info("%s: summary %s, %d ledger items held for review", folder.name,
                 "written" if result.get("summary") else "missing", count)
        return
    report = apply_extraction(sakshi, folder.name, result)
    update_meta(folder, ledger_status="done", ledger_added=report.added, ledger_updated=report.updated,
                ledger_flagged=report.flagged, ledger_rejected=list(report.rejected))
    write_project_views(sakshi)
    log.info("%s: summary %s, +%d entries, %d updates, %d flagged, %d rejected", folder.name,
             "written" if result.get("summary") else "missing", report.added, report.updated, report.flagged,
             len(report.rejected))
    for problem in report.rejected:
        log.warning("rejected: %s", problem)


VOCABULARY_ONLY = """List the vocabulary of the meeting transcript below for the project "{project}", as JSON matching
the schema: {{"vocabulary": [...]}}.

{instructions}

Glossary (names and terms; transcripts may misspell them): {glossary}

Transcript:
"""


def learn_past_vocabulary(sakshi: Path, limit: int | None = None, extractor=run_claude) -> int:
    """Learn vocabulary from meetings transcribed before vocabulary learning existed (one small Claude call each).
    Meetings already learned from are skipped, so this can be re-run. Returns how many meetings were read."""
    project = load_project(sakshi)
    if project.privacy == "local-only":
        raise ValueError(f"{project.name} is local-only; it never sends transcripts to Claude")
    done = set(vocabulary.load(sakshi)["meetings"])
    folders = [f for f in sorted((sakshi / "meetings").glob("*/")) if (f / "transcript.md").exists() and f.name not in done]
    schema = {"type": "object", "additionalProperties": False, "required": ["vocabulary"],
              "properties": {"vocabulary": vocabulary.SCHEMA}}
    count = 0
    for folder in folders[:limit]:
        project = load_project(sakshi)  # each meeting's terms help read the next
        prompt = VOCABULARY_ONLY.format(project=project.name, instructions=vocabulary.INSTRUCTIONS,
                                        glossary=vocabulary.hints(sakshi, project.vocabulary) or "(none)")
        try:
            result = extractor(prompt, (folder / "transcript.md").read_text(encoding="utf-8"), schema=schema)
        except Exception as error:  # one bad meeting shouldn't stop the rest
            log.warning("%s: vocabulary not learned (%s)", folder.name, error)
            continue
        learned = vocabulary.learn(sakshi, folder.name, result.get("vocabulary") or [])
        log.info("%s: %s", folder.name, ", ".join(learned) or "nothing new")
        count += 1
    return count


def label_meeting(folder: Path, home: Path, dry_run: bool = False) -> dict[str, int]:
    """Name the Others in an already transcribed meeting (transcript.md is rewritten; the ledger isn't redone)."""
    from chitragupta.speaker_labels import recording_start_ms, relabel_markdown
    from chitragupta.speakerlog import OUTPUT, extract_for_meeting

    meta = read_meta(folder)
    if not (folder / "transcript.md").exists():
        raise ValueError(f"{folder.name} has no transcript yet")
    if not (folder / OUTPUT).exists() and not extract_for_meeting(home, folder, meta):
        raise ValueError(f"{folder.name} has no browser speaker signals (the speaker probe wasn't running)")
    start_ms = recording_start_ms(folder, meta)
    sessions = json.loads((folder / OUTPUT).read_text(encoding="utf-8"))["sessions"]
    markdown, counts = relabel_markdown((folder / "transcript.md").read_text(encoding="utf-8"), sessions, start_ms,
                                        user_names(home))
    if counts and not dry_run:
        (folder / "transcript.md").write_text(markdown, encoding="utf-8")
        update_meta(folder, named_lines=counts)
    return counts


def run_ledgers(home: Path, extractor=None, claude_ready: bool | None = None) -> int:
    """Summary + ledger pass for every transcribed meeting that still needs one. Returns how many succeeded."""
    pending = ledger_pending(home)
    if not pending:
        return 0
    ready = llm.ready(home) if claude_ready is None else claude_ready
    done = 0
    for folder in pending:
        if load_project(folder.parent.parent).privacy == "local-only":
            update_meta(folder, ledger_status="skipped_local_only")
            continue
        if not ready:
            update_meta(folder, ledger_status="waiting_for_claude")
            continue
        attempts = read_meta(folder).get("ledger_attempts", 0) + 1
        try:
            update_ledger(folder, extractor=extractor or llm.extractor(home, label=folder.name))
            update_meta(folder, ledger_attempts=attempts)
            done += 1
        except Exception as error:  # recorded per meeting; retried up to MAX_LEDGER_ATTEMPTS
            log.exception("%s: ledger pass failed", folder.name)
            status = "failed" if attempts >= MAX_LEDGER_ATTEMPTS else "retrying"
            update_meta(folder, ledger_status=status, ledger_attempts=attempts, ledger_error=f"{type(error).__name__}: {error}"[:500])
    return done


def acquire_worker_lock(home: Path):
    """Exclusive lock so only one `watch` processes meetings; returns the open lock file, or None if held."""
    home.mkdir(parents=True, exist_ok=True)
    handle = open(home / "worker.lock", "w")
    try:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        handle.close()
        return None
    return handle


def parent_alive() -> bool:
    """False once the Mac app that started this worker (CHITRAGUPTA_PARENT_PID) has gone away."""
    pid = os.environ.get("CHITRAGUPTA_PARENT_PID")
    if not pid:
        return True
    try:
        os.kill(int(pid), 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def run_pending(home: Path, engines: "Engines") -> int:
    from chitragupta.worker import process_meeting

    pending = find_pending(home)
    for folder in pending:
        meta = process_meeting(folder, home, engines)
        log.info("%s → %s", folder.name, meta["status"])
        write_project_views(folder.parent.parent)
    return len(pending)


def main() -> None:
    parser = argparse.ArgumentParser(prog="chitragupta", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    add = sub.add_parser("add-project")
    add.add_argument("folder", type=Path)
    add.add_argument("--name")
    sub.add_parser("run")
    watch = sub.add_parser("watch")
    watch.add_argument("--interval", type=float, default=20.0)
    process = sub.add_parser("process")
    process.add_argument("folder", type=Path)
    ledger_cmd = sub.add_parser("ledger")
    ledger_cmd.add_argument("folder", type=Path)
    ledger_cmd.add_argument("--prompt-out", type=Path)
    ledger_cmd.add_argument("--from-json", type=Path)
    cleanup = sub.add_parser("cleanup")
    cleanup.add_argument("--apply", action="store_true", help="actually delete (default: list only)")
    sub.add_parser("status")
    p = sub.add_parser("set-status")
    p.add_argument("sakshi", type=Path)
    p.add_argument("id")
    p.add_argument("status")
    p.add_argument("--note", default="")
    p = sub.add_parser("resolve")
    p.add_argument("sakshi", type=Path)
    p.add_argument("review_id")
    p.add_argument("choice")
    p = sub.add_parser("edit-meeting")
    p.add_argument("folder", type=Path)
    p.add_argument("--title")
    p.add_argument("--description")
    sub.add_parser("doctor")
    p = sub.add_parser("setup")
    p.add_argument("--json", action="store_true", help="one JSON progress event per line (for the app)")
    p = sub.add_parser("ask")
    p.add_argument("sakshi", type=Path)
    p.add_argument("question")
    p.add_argument("--backend", choices=["claude", "codex", "gemini"], default="claude")
    p.add_argument("--chat", help="saved conversation id (continued if it exists)")
    p.add_argument("--json", action="store_true", help="one JSON event per line (for the app)")
    p = sub.add_parser("delete-meeting")
    p.add_argument("folder", type=Path)
    p = sub.add_parser("delete-chat")
    p.add_argument("sakshi", type=Path)
    p.add_argument("chat")
    p = sub.add_parser("hold-for-review")
    p.add_argument("folder", type=Path)
    p = sub.add_parser("apply-review")
    p.add_argument("folder", type=Path)
    p.add_argument("--include", default="", help="comma-separated proposal ids (pN); empty = exclude all")
    p = sub.add_parser("requeue")
    p.add_argument("folder", type=Path)
    p.add_argument("--ledger-only", action="store_true", help="keep the transcript; redo summary + ledger")
    p = sub.add_parser("import-transcript")
    p.add_argument("sakshi", type=Path)
    p.add_argument("file", type=Path)
    p.add_argument("--into", help="meeting folder name to combine with (default: the overlapping one)")
    p.add_argument("--new", action="store_true", help="always create a new meeting")
    p.add_argument("--title")
    p.add_argument("--started", type=dt.datetime.fromisoformat, help="start time if the file doesn't say")
    p = sub.add_parser("set-config")
    p.add_argument("key")
    p.add_argument("value")
    p = sub.add_parser("set-project")
    p.add_argument("sakshi", type=Path)
    p.add_argument("key")
    p.add_argument("value")
    p = sub.add_parser("set-secret")
    p.add_argument("name")
    p = sub.add_parser("brief")
    p.add_argument("sakshi", type=Path)
    p.add_argument("--title", required=True)
    p.add_argument("--description", default="")
    p.add_argument("--attendees", default="")
    p.add_argument("--out", type=Path)
    p.add_argument("--focus", action="store_true", help="add Claude's suggested focus (needs Claude login)")
    p = sub.add_parser("commitments")
    p.add_argument("--digest", action="store_true")
    p.add_argument("--waiting", action="store_true", help="also list what others owe me")
    sub.add_parser("gemini-models")
    sub.add_parser("calendar-status")
    sub.add_parser("calendar-connect")
    p = sub.add_parser("calendar-disconnect")
    p.add_argument("--account", help="just this Google account (default: all)")
    sub.add_parser("calendar-list")
    p = sub.add_parser("calendar-select")
    p.add_argument("account")
    p.add_argument("--ids", default="", help="comma-separated calendar ids that count")
    p = sub.add_parser("calendar-events")
    p.add_argument("--hours", type=float, default=24)
    p.add_argument("--from", dest="start", help="YYYY-MM-DD: every event from that day (with --days), declined too")
    p.add_argument("--days", type=int, default=7)
    p = sub.add_parser("calendar-assign")
    p.add_argument("series")
    p.add_argument("title")
    p.add_argument("project_path")
    p.add_argument("--emails", default="")
    p = sub.add_parser("add-commitment")
    where = p.add_mutually_exclusive_group(required=True)
    where.add_argument("--sakshi", type=Path)
    where.add_argument("--personal", action="store_true")
    p.add_argument("text")
    p.add_argument("--owner")
    p.add_argument("--due")
    p = sub.add_parser("edit-commitment")
    p.add_argument("sakshi", type=Path)
    p.add_argument("id")
    p.add_argument("--text")
    p.add_argument("--owner")
    p.add_argument("--due")
    p = sub.add_parser("vocabulary", help="show what a project has learned; --forget removes a term")
    p.add_argument("sakshi", type=Path)
    p.add_argument("--forget")
    p.add_argument("--json", action="store_true")
    p = sub.add_parser("learn-vocabulary", help="learn vocabulary from earlier meetings (one Claude call each)")
    p.add_argument("sakshi", type=Path)
    p.add_argument("--limit", type=int)
    p = sub.add_parser("label-speakers", help="name the Others in a transcribed meeting from browser speaker signals")
    p.add_argument("folder", type=Path)
    p.add_argument("--dry-run", action="store_true")
    p = sub.add_parser("probe-host", help="Chrome native-messaging host for the speaker probe (Chrome starts it)")
    p.add_argument("origin", nargs="?", help="the calling extension's origin, passed by Chrome")
    p = sub.add_parser("install-probe-host", help="let the Chitragupta extension reach this engine")
    p.add_argument("extension_id", nargs="*", help="default: the published extension's id")
    p = sub.add_parser("live")
    p.add_argument("--port", type=int, default=8765)
    p = sub.add_parser("live-replay")
    p.add_argument("sakshi", type=Path)
    p.add_argument("--others", type=Path, required=True)
    p.add_argument("--me", type=Path)
    p.add_argument("--meeting", default="")
    p.add_argument("--title", default="")
    p.add_argument("--attendees", default="")
    p.add_argument("--start", type=float, default=0.0)
    p.add_argument("--duration", type=float, default=0.0)
    p.add_argument("--mode", default="assist", help="critical uses Sarvam realtime (cloud-ok projects)")
    p.add_argument("--realtime", action="store_true", help="feed at real speed and report lag")
    p.add_argument("--stt", choices=["nemotron", "moonshine"], help="local live recognizer (default: nemotron if set)")
    args = parser.parse_args()
    try:
        run_command(args)
    except (ValueError, FileNotFoundError, RuntimeError) as error:  # known failures: one line for the app
        print(f"chitragupta: {error}", file=sys.stderr)
        raise SystemExit(1) from error


def run_ask(args: argparse.Namespace, home: Path) -> None:
    """Stream the copilot's answer: plain text for a terminal, or JSON events ({"type", "text"}) for the app."""
    from chitragupta.copilot import ask, backends, build_prompt, check_allowed, converse
    from chitragupta.settings import _config_value

    sakshi = args.sakshi.expanduser().resolve()
    check_allowed(sakshi)
    backend = next(b for b in backends(_config_value(home, "copilot_model", "sonnet"), home) if b.name == args.backend)
    if not backend.available:
        raise ValueError(f"{args.backend} is not set up" if args.backend == "gemini" else f"{args.backend} is not installed")
    if args.chat:
        events = converse(backend, sakshi, args.chat, args.question, user_names(home))
    else:
        events = ask(backend, sakshi, build_prompt(sakshi, args.question, [], user_names(home)))
    for event in events:
        if event.kind == "session":
            continue
        if args.json:
            print(json.dumps({"type": event.kind, "text": event.text}, ensure_ascii=False), flush=True)
        elif event.kind == "text":
            print(event.text, end="", flush=True)
        else:
            print(f"\n[{event.kind}] {event.text}", file=sys.stderr, flush=True)
    if not args.json:
        print()


def write_brief(args: argparse.Namespace) -> None:
    """Deterministic brief from the ledger, plus Claude's suggested focus when asked and available.
    Local-only projects never send their ledger to Claude, whoever asks."""
    sakshi = args.sakshi.expanduser().resolve()
    attendees = [a.strip() for a in args.attendees.split(",") if a.strip()]
    brief = build_brief(sakshi, args.title, args.description, attendees)
    if args.focus and load_project(sakshi).privacy == "local-only":
        log.info("suggested focus skipped: %s is local-only", sakshi.parent.name)
    elif args.focus:
        try:
            focus = llm.texter(app_home(), label="focus")(FOCUS_PROMPT + f"Meeting: {args.title}. {args.description}", brief)
            brief = brief.replace("\n\n", f"\n\n## Suggested focus\n{focus}\n\n", 1)
        except Exception as error:  # the ledger-based brief is still useful without Claude
            log.warning("suggested focus skipped: %s", error)
    out = args.out or sakshi / "briefs" / f"{dt.date.today().isoformat()}-{args.title.lower().replace(' ', '-')[:40]}.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(brief, encoding="utf-8")
    print(out)


def live_recognizer(model_path: str, choice: str | None = None):
    """(stream factory, warm-up) for local live captions: Nemotron streaming when its model is configured,
    else Moonshine (English only)."""
    from chitragupta.live.session import local_streams, streaming_streams
    from chitragupta.stt import MoonshineTranscriber, NemotronStreamer

    if choice != "moonshine" and model_path and Path(model_path).expanduser().exists():
        recognizer = NemotronStreamer(model_path)

        def warm() -> None:
            turn = recognizer.open()
            turn.push(np.zeros(16_000, dtype=np.float32))
            turn.finish()

        log.info("live captions: Nemotron streaming (%s)", model_path)
        return streaming_streams(recognizer), warm
    if choice == "nemotron":
        raise ValueError(f"Nemotron model not found at '{model_path}' (set live_model_path)")
    log.warning("live captions: Moonshine (English only); set live_model_path for Nemotron")
    moonshine = MoonshineTranscriber()
    return local_streams(moonshine), lambda: moonshine.transcribe(np.zeros(16_000, dtype=np.float32), [(0.0, 1.0)], "")


def run_live(args: argparse.Namespace, home: Path) -> None:
    import asyncio

    from chitragupta.live.judge import LocalJudge
    from chitragupta.live.server import LiveServer

    load_dotenv(home / ".env")
    load_dotenv(REPO_ENV)
    started = time.time()
    from chitragupta.stt import limit_mlx_cache

    limit_mlx_cache()  # Nemotron + Qwen share the GPU with everything else on the Mac
    local, warm = live_recognizer(load_config(home).live_model_path, getattr(args, "stt", None))
    from chitragupta.setup import MODELS, models_dir

    judge = next(m for m in MODELS if m.key == "judge")
    local_judge = models_dir(home) / judge.folder
    judge_model = str(local_judge) if (local_judge / judge.weights).is_file() else judge.repo
    server = LiveServer(local, LocalJudge(judge_model, user_names=user_names(home)), os.environ.get("SARVAM_API_KEY"), warm)
    server.warm_up()
    log.info("live models loaded in %.0fs", time.time() - started)
    if args.command == "live":
        asyncio.run(server.serve(args.port, should_run=parent_alive))
        return
    asyncio.run(replay(args, server))


async def replay(args: argparse.Namespace, server) -> None:
    """Feed recorded tracks through the live pipeline and print what it would have shown.

    With --realtime, audio is fed at real speed and each line shows how long after the speech it appeared.
    """
    import asyncio

    from chitragupta.audio import SAMPLE_RATE, load_track

    def clip(path: Path):
        audio = load_track(path)
        start = int(args.start * SAMPLE_RATE)
        end = start + int(args.duration * SAMPLE_RATE) if args.duration else len(audio)
        return (np.clip(audio[start:end], -1, 1) * 32767).astype("<i2").tobytes()

    tracks = {"others": clip(args.others), **({"me": clip(args.me)} if args.me else {})}
    started = time.time()
    lags: list[float] = []
    caption_lags: list[float] = []

    async def show(event: dict) -> None:
        if event["type"] == "status":
            print(f"engine: {event.get('engine')}", flush=True)
            return
        at = event.get("at", 0) + args.start
        lag = time.time() - started - event.get("at", 0) if args.realtime else None
        if lag is not None and event["type"] == "nudge" and event["kind"] in {"recall", "contradiction"}:
            lags.append(lag)
        stamp = f"{int(at // 60):02d}:{int(at % 60):02d}" + (f" +{lag:4.1f}s" if lag is not None else "")
        if event["type"] == "caption":
            after_end = time.time() - started - event.get("end", 0) if args.realtime else None
            if after_end is not None:
                caption_lags.append(after_end)
            suffix = f" (+{after_end:.1f}s after it ended)" if after_end is not None else ""
            print(f"[{stamp}] {event['speaker']}: {event['text']}{suffix}", flush=True)
        elif event["type"] == "nudge":
            print(f"[{stamp}]   >>> {event['kind'].upper()}: {event['text']} ({event.get('where') or ''})", flush=True)

    sakshi = args.sakshi.expanduser().resolve()
    meeting = sakshi / "meetings" / args.meeting if args.meeting else None
    attendees = [a.strip() for a in args.attendees.split(",") if a.strip()]
    session = await server.open_session(sakshi, meeting, args.title, attendees, args.mode, show)
    step = int(SAMPLE_RATE * 0.1) * 2  # 100 ms of int16 per feed, like the app's audio frames
    longest = max(len(pcm) for pcm in tracks.values())
    for offset in range(0, longest, step):
        for track, pcm in tracks.items():
            if offset < len(pcm):
                await session.feed(track, pcm[offset:offset + step])
        if args.realtime:
            await asyncio.sleep(max(0.0, started + (offset + step) / 2 / SAMPLE_RATE - time.time()))
    await session.stop()
    log.info("replayed %.0fs of audio in %.0fs", longest / 2 / SAMPLE_RATE, time.time() - started)
    if caption_lags:
        caption_lags.sort()
        log.info("caption delay after the turn ended: median %.1fs, p90 %.1fs, worst %.1fs",
                 caption_lags[len(caption_lags) // 2], caption_lags[int(len(caption_lags) * 0.9)], caption_lags[-1])
    if lags:
        lags.sort()
        log.info("nudge delay after the utterance started: median %.1fs, worst %.1fs", lags[len(lags) // 2], lags[-1])


def run_command(args: argparse.Namespace) -> None:

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    home = home_path()

    if args.command == "vocabulary":
        sakshi = args.sakshi.expanduser().resolve()
        if args.forget:
            print("forgotten" if vocabulary.forget(sakshi, args.forget) else f"{args.forget!r} isn't learned")
        elif args.json:
            terms = vocabulary.load(sakshi)["terms"]
            print(json.dumps([{"term": t, "kind": terms[t].get("kind", "term"), "meetings": len(terms[t]["meetings"]),
                               "heard_as": terms[t]["heard_as"]} for t in vocabulary.ranked(sakshi)], indent=1))
        else:
            terms = vocabulary.load(sakshi)["terms"]
            for term in vocabulary.ranked(sakshi):
                heard = terms[term]["heard_as"]
                print(f"{term} ({len(terms[term]['meetings'])} meetings)" + (f": heard as {', '.join(heard)}" if heard else ""))
            print(f"\ntranscribers get: {', '.join(load_project(sakshi).vocabulary)}")
    elif args.command == "learn-vocabulary":
        print(learn_past_vocabulary(args.sakshi.expanduser().resolve(), args.limit,
                                    extractor=llm.extractor(home, label="vocabulary")), "meetings read")
    elif args.command == "label-speakers":
        counts = label_meeting(args.folder.expanduser().resolve(), home, args.dry_run)
        print(", ".join(f"{name}: {n} lines" for name, n in counts.items()) or "no lines named")
    elif args.command == "probe-host":  # stdout is Chrome's channel: nothing else may print to it
        from chitragupta.speakerlog import serve_host
        serve_host(home, sys.stdin.buffer, sys.stdout.buffer)
    elif args.command == "install-probe-host":
        from chitragupta.speakerlog import install_host
        from chitragupta.speakerlog import EXTENSION_ID

        print(install_host(home, args.extension_id or [EXTENSION_ID], engine_launch()))
    elif args.command in {"live", "live-replay"}:
        run_live(args, home)
    elif args.command == "status":
        print(json.dumps(status(home), indent=1))
    elif args.command == "brief":
        write_brief(args)
    elif args.command == "commitments":
        items = commitments(home, user_names(home), include_waiting=args.waiting and not args.digest)
        print(digest_text(items) if args.digest else json.dumps(items, indent=1))
    elif args.command.startswith("calendar-"):
        run_calendar(args, home)
    elif args.command == "gemini-models":
        print(json.dumps(llm.list_gemini_models(llm.gemini_key(home)), indent=1))
    elif args.command == "add-commitment":
        sakshi = personal_sakshi(home) if args.personal else args.sakshi.expanduser().resolve()
        if not args.personal and not (sakshi / "project.toml").exists():
            raise ValueError(f"{sakshi} is not a project's records folder")
        entry_id = add_manual_action(sakshi, args.text, owner=args.owner, due=args.due)
        refresh_views(home, sakshi)
        print(json.dumps({"id": entry_id, "sakshi": str(sakshi)}))
    elif args.command == "edit-commitment":
        sakshi = args.sakshi.expanduser().resolve()
        edit_entry(sakshi, args.id, statement=args.text, owner=args.owner, due=args.due)
        refresh_views(home, sakshi)
    elif args.command == "set-status":
        sakshi = args.sakshi.expanduser().resolve()
        set_status(sakshi, args.id, args.status, args.note)
        refresh_views(home, sakshi)
    elif args.command == "resolve":
        sakshi = args.sakshi.expanduser().resolve()
        new_id = resolve_review(sakshi, args.review_id, args.choice)
        write_project_views(sakshi)
        print(json.dumps({"new_id": new_id}))
    elif args.command == "doctor":
        from chitragupta.setup import MIN_FREE_GB, MODELS, check_mac, model_ready

        if sys.platform.startswith("linux"):
            from chitragupta.setup_linux import MIN_FREE_GB, MODELS, model_ready
            from chitragupta.setup_linux import check_system as check_mac
        ready = {m.key: model_ready(home, m) for m in MODELS}
        print(json.dumps({"mac": check_mac(need_gb=0 if all(ready.values()) else MIN_FREE_GB), "models": ready,
                          "models_titles": {m.key: m.title for m in MODELS}, "claude": claude_status(),
                          "user_names": user_names(home), "projects": len(load_registry(home))}, indent=1))
    elif args.command == "setup":
        from chitragupta.setup import run_setup

        if sys.platform.startswith("linux"):
            from chitragupta.setup_linux import run_setup

        for step in run_setup(home):
            print(step.json() if args.json else f"{step.id}: {step.state} {step.detail}", flush=True)
    elif args.command == "ask":
        run_ask(args, home)
    elif args.command == "delete-meeting":
        print(json.dumps(delete_meeting(args.folder)))
    elif args.command == "delete-chat":
        from chitragupta.copilot import delete_chat

        delete_chat(args.sakshi.expanduser().resolve(), args.chat)
    elif args.command in {"hold-for-review", "apply-review"}:
        folder = args.folder.expanduser().resolve()
        if args.command == "hold-for-review":
            hold_for_review(folder)
        else:
            apply_review(folder, {p.strip() for p in args.include.split(",") if p.strip()})
        write_project_views(folder.parent.parent)
    elif args.command == "requeue":
        from chitragupta.meetings import requeue

        folder = args.folder.expanduser().resolve()
        requeue(folder, ledger_only=args.ledger_only)
        write_project_views(folder.parent.parent)
    elif args.command == "import-transcript":
        from chitragupta.imports import import_transcript

        sakshi = args.sakshi.expanduser().resolve()
        folder = import_transcript(home, sakshi, args.file.expanduser().resolve(), into=args.into, new=args.new,
                                   title=args.title, started=args.started)
        write_project_views(sakshi)
        print(folder)
    elif args.command == "edit-meeting":
        folder = args.folder.expanduser().resolve()
        edit_meeting(folder, args.title, args.description)
        write_project_views(folder.parent.parent)
    elif args.command == "set-config":
        set_config(home, args.key, args.value)
    elif args.command == "set-project":
        set_project(args.sakshi.expanduser().resolve(), args.key, args.value)
    elif args.command == "set-secret":
        set_secret(home, args.name, sys.stdin.readline())
    elif args.command == "add-project":
        project = register_project(home, args.folder, args.name)
        log.info("registered %s → %s (git-ignored)", project.name, project.sakshi)
    elif args.command == "ledger":
        folder = args.folder.expanduser().resolve()
        update_ledger(folder, args.prompt_out, args.from_json, extractor=llm.extractor(home, label=folder.name))
    elif args.command == "cleanup":
        config = load_config(home)
        for path in expired_audio(home, dt.date.today(), config.audio_retention_days):
            log.info("%s %s", "deleting" if args.apply else "would delete", path)
            if args.apply:
                path.unlink()
    elif args.command == "run":
        run_pending(home, build_engines(home))
        run_ledgers(home)
    elif args.command == "process":
        folder = args.folder.expanduser().resolve()
        from chitragupta.worker import process_meeting

        update_meta(folder, status="recorded")
        meta = process_meeting(folder, home, build_engines(home))
        write_project_views(folder.parent.parent)
        log.info("%s → %s", folder.name, meta["status"])
    elif args.command == "watch":
        lock = acquire_worker_lock(home)
        while lock is None:  # another worker is running; take over when it exits
            if not parent_alive():
                return
            time.sleep(args.interval)
            lock = acquire_worker_lock(home)
        engines = build_engines(home)
        log.info("watching registered projects in %s every %.0fs", home / "projects.json", args.interval)
        while parent_alive():
            run_pending(home, engines)
            run_ledgers(home)
            time.sleep(args.interval)
        log.info("app exited; worker stopping")


if __name__ == "__main__":
    main()
