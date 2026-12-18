# Chitragupta — Architecture (v1)

See [SPEC.md](SPEC.md) for what we are building. This file is how.

## Overview

```
┌──────────────────────── Mac (M1, 16 GB) ─────────────────────────────────────────┐
│                                                                                   │
│  ┌──────────── Mac app (Swift, menu bar) ────────────┐                            │
│  │ Menu bar: project · mode · start/stop · credits   │                            │
│  │ Capture: mic (AVAudioEngine)                       │── stereo PCM 16 kHz ──┐   │
│  │          + process tap on meeting app (Core Audio) │   L = me, R = others  │   │
│  │ Nudge strip (floating panel, top-centre)           │◀── nudge events ───┐  │   │
│  │ Review window (needs-review, meetings)             │                    │  │   │
│  │ Screen-share detection → reroute nudges            │                    │  │   │
│  └───────────────┬───────────────────────────────────┘                    │  │   │
│                  │ writes me.caf + others.caf (always, every mode)         │  │   │
│                  ▼                                                         │  ▼   │
│  ┌──── .sakshi (files) ───────────┐        ┌──── Engine (Python, localhost) ─────┐│
│  │ <project folder>/.sakshi/…     │◀──────▶│ Live (Pipecat, Assist/Critical):    ││
│  │ transcripts, ledger, LEDGER.md │        │  split L/R → Silero VAD → Apex MLX  ││
│  │ index.sqlite (derived)         │        │  → rolling transcript → Nudger      ││
│  └───────────────┬────────────────┘        │     (ledger search + small LLM)     ││
│                  │                         │ Post-meeting worker (all modes):    ││
│                  │                         │  STT (Apex or Sarvam) → merge       ││
│                  │                         │  → claude -p / local LLM → ledger   ││
│                  │                         └─────────────────────────────────────┘│
│                  ▼                                                                │
│  ┌──── MCP server (Python) ────┐   used by Claude Code / Claude Desktop          │
│  │ search, get_entry, quote,    │   and the phone via Remote Control             │
│  │ open_items, resolve_review   │                                                │
│  └──────────────────────────────┘                                                │
└───────────────────────────────────────────────────────────────────────────────────┘
        ▲ iCloud Drive inbox (site-visit recordings)      ▲ later: phone app (WebRTC)
```

Four parts: **Mac app** (Swift), **Engine** (Python: Pipecat live pipeline + post-meeting
worker), **`.sakshi`** (plain files in each project folder), **MCP server** (query surface).

## 1. Mac app — Swift, menu bar only

Native (not a web app) because it must always be running — no tab to close by accident — and
process taps, a floating strip panel and screen-share detection are native macOS APIs.

| Responsibility | How |
|---|---|
| Start a meeting | Menu bar → project (remembers last) → mode (project default pre-selected) → Start. One hotkey for "start with defaults". |
| Mic capture | `AVAudioEngine` input node. |
| Meeting-app capture | Core Audio **process tap** (`CATapDescription`) on the chosen app (Zoom / Teams / browser). Needs the *System Audio Recording* permission. Volume keys keep working; other apps don't leak in. |
| In-person | Mic only, single track. |
| Recording | Always writes one file per track — `me.caf`, `others.caf` (16 kHz mono) — in every mode, plus each track's start time so the worker can align them. Separate files avoid clock drift between the mic and the tapped device; CAF survives a crash mid-meeting. The worker compresses to FLAC after transcription. |
| Live feed | Assist/Critical only: streams stereo PCM to the engine over a local WebSocket. |
| Nudge strip | Borderless `NSPanel`, always on top, top-centre under the camera. One line, fades; hover/hotkey expands the side list. |
| Screen share | Detects full-screen sharing → hides the strip, shows a menu-bar badge, forwards to phone/second display when available. Manual "presenting" hotkey as fallback. |
| Review window | Needs-review contradictions (Supersede / Both valid / Transcript error), meeting list, upgrade-to-Critical, pin. |
| Recovery | **Restart Live Help** (menu, while recording) starts a fresh `chitragupta live` after a dropped connection; the recording is untouched. **Process** (meeting window) → *Transcribe Again* / *Redo Summary and Ledger* runs `chitragupta requeue`, which hands the meeting back to the worker (also unsticks one left in "processing") and withdraws its ledger entries first. |

No settings screens beyond project/mode basics — per-project config is a file.

## 1b. Linux app — GTK4 + libadwaita (Python), in progress

`linux/` (status per phase in `linux/README.md`). Same engine, same `.sakshi` format; Linux-only code stays there.

- **App** (`chitragupta_linux/app.py`, `window.py`, `pages_*.py`): an `Adw.Application` (one instance per user; a second
  launch with `--record` / `--stop` / `--quit` drives the running one) with a sidebar like the Mac app's. Reads come
  from the files (`data.Library`); changes go through the same `chitragupta …` commands (`data.Engine`).
- **Recording** (`recorder.py`): two `pw-record` processes, the default mic → `me.wav` and the default output's monitor
  (`stream.capture.sink`) → `others.wav`, 16 kHz mono, with the Mac's meta.toml / capture.log format.
- **Background** (`services.py`): the browser bridge (requests/ → recording, recording.json) and the worker supervisor
  for `chitragupta watch`; `calendar_watch.py` offers "Record?" desktop notifications like the Mac.
- **Tray** (`tray.py`): AppIndicator is GTK3-only, so a separate small process with Start / Stop / Open / Quit.
- **Engine on Linux**: paths follow XDG (`platform_paths.py`: `~/.local/share/chitragupta`, Chrome-family helper folders
  under `~/.config`); after-meeting transcription runs the same Apex weights with faster-whisper (`stt_faster.py`, CUDA
  if present, else CPU int8); `setup_linux.py` converts Apex to CTranslate2. MLX packages are macOS-only in
  pyproject. Live captions and nudges aren't on Linux yet.
- **Install** (`linux/packaging/install.sh`): per-user venv (with system python3-gi), launchers, desktop + autostart
  entries, the extension folder and its helper for each installed Chrome-family browser.

## 2. Engine — Python service on localhost

Started at login by the Mac app (`launchd`), idle until a meeting starts. Models load only in
Assist/Critical.

### 2a. Live pipeline (`chitragupta live`, started by the app for Assist/Critical meetings)

```
app ──WebSocket (track byte + 16 kHz PCM)──▶ LiveSession
  per track, one stream:
    local  : Pipecat Silero VAD + Smart Turn v3 (turns under 2.5 s are merged with the next phrase)
             → Nemotron-3.5 streaming ASR, Hinglish fine-tune (MLX, `live_model_path`), fed while the
             person speaks: partials every 0.5 s, final ~0.3 s after the turn ends. Hindi in Devanagari,
             English in Latin script. Fallback when the model isn't configured: Moonshine (English only)
    Sarvam : realtime websocket (saaras v3 realtime, translit = Roman script, glossary prompt,
             server VAD with 0.5 s end-of-speech), partial + final transcripts
  partial text → instant related-item recall (distinctive-word match, no LLM)
  final text   → caption + contradiction check (Qwen3-4B 4-bit via MLX, ~3–5 s, only when a decision matches)
  timers       → unresolved items; "Missed?" → suggestions
──▶ captions + nudges back to the app's strip, and live.jsonl in the meeting folder
```

- **Engine choice:** Critical meetings in cloud-ok projects use Sarvam (best Hinglish, ~₹30/h);
  Assist and local-only projects use Nemotron (free, private, Hinglish). Sarvam unreachable →
  local fallback.
- **Rate limits:** contradictions interrupt at most every 3 min and only at confidence ≥ 0.75; recalls are
  quiet, one per turn, ≥ 45 s apart; the judge runs at most every 15 s.
- **Measured (M1, replaying the Oct 2 meeting in real time):** keeps up with speech; captions 0.5–3 s after
  short sentences; recall surfaced mid-utterance. Judge: 5/5 correct on contradiction/agreement/Hinglish tests.

### 2b. Post-meeting worker (all modes)

A job queue (SQLite table) so a crash or sleep never loses a meeting.

1. **STT**
   - Quiet/Assist or `local-only`: Silero VAD segments → Apex MLX (glossary prompt). ~10× real time.
   - Critical: Sarvam batch (saaras v4, `codemix`, glossary as `keyterms`, diarization) on a
     **mono mix of both tracks**, so an hour is billed once (₹45), not twice. Each diarized
     segment is labelled *me* when the me-track is louder than the others-track over that span.
     ~1 min for an hour.
2. **Merge** tracks into one timeline, drop empty/junk segments, insert `[unclear ▶]` markers
   (VAD says speech, STT gave little/low-confidence text).
3. **Ledger pass**
   - `cloud-ok`: `claude -p` in the project folder with the new transcript + current ledger,
     structured JSON output → new entries, status changes, conflicts, speaker-name inferences.
     Runs on the Max subscription (personal use on this Mac).
   - `local-only`: same prompt against the local LLM; lower quality, accepted.
4. **Write** transcript, summary, ledger entries; conflicts → `review.jsonl`; regenerate
   `LEDGER.md`; update the index; notify the Mac app.

Budget guard lives here: tracks Sarvam spend per month; over the cap → falls back to local.

### 2b-i. Review gate (brainstorming meetings)

A meeting can be held for review: the **Brainstorm** checkbox when recording starts, the project default
`review_before_ledger`, or **Process → Hold Ledger Items for Review** afterwards. The summary is still written, but
the ledger pass stages its items in `ledger_proposed.json` (`ledger_status = "awaiting_review"`) instead of the
ledger. The meeting window lists them with checkboxes, and *Add to Ledger* runs `chitragupta apply-review`. Excluded
items stay in the file for the record. Until then nothing reaches LEDGER.md, commitments or live nudges.
Holding a meeting that was already processed withdraws its entries and re-stages them from the saved
`ledger_extraction.json`, with no new Claude call.

### 2c. Imported transcripts (`chitragupta import-transcript`, menu: Import Transcript…)

A Teams, Zoom or Meet transcript (`.docx`, `.vtt` or `.txt`) can be added to a project. The user's names
(`user_names`) are mapped to "Me".

- **Overlaps a meeting** (or starts within 10 min of one ending): the two are combined on the meeting's timeline.
  - The import wins where it covers, because it has real names; the recording fills the rest.
  - The original recorded transcript is kept as `transcript.recorded.md`.
  - The meeting's ledger contribution is withdrawn, so the next pass re-extracts from the whole meeting.
- **Otherwise**: it becomes a new meeting with no audio (`engine = "imported:<format>"`).
- The source file is kept in `imported/` inside the meeting folder.

### 2d. Copilot (`chitragupta ask`, sidebar: Ask about <project>)

Questions about a project's meetings are answered by a coding agent reading the `.sakshi` files read-only, through
an adapter (`copilot.py`):
- **Claude Code:** `claude -p --output-format stream-json`, with only Read, Grep and Glob allowed, and the user's
  own login. The model is set by `copilot_model` and defaults to Sonnet.
- **Codex:** `codex exec --json --sandbox read-only`.

LEDGER.md and MEETINGS.md go in the prompt, so most answers start in about 5 s; the agent greps transcripts only for
exact wording. Answers cite ledger ids and `[meeting-folder mm:ss]`, which the app turns into links that open the
meeting at that moment. Earlier turns are passed as history. Off for local-only projects, because both backends
are cloud services.

### 2e. Packaging and first-run setup

`mac/scripts/package-dmg.sh <version>` builds `build/Chitragupta-<version>.dmg`: the app, an Applications shortcut
and `docs/ALPHA-TESTERS.md`. The build is ad-hoc signed, so testers clear Gatekeeper once (see that guide).
- The app carries the engine source with its `uv.lock` (`Contents/Resources/engine`) and a `uv` binary (`Resources/bin`).
- `engine_dir` in config.toml, if set, points at a developer checkout instead.
- With the bundled engine, the Python environment lives in `~/Library/Application Support/Chitragupta/engine-env`
  (`UV_PROJECT_ENVIRONMENT`, `UV_FROZEN`, `UV_NO_DEV`), and bytecode goes to `pycache/`, so the signed bundle is
  never written to.

On first launch the **setup assistant** runs:
1. Checks the Mac: Apple Silicon, macOS 26, about 12 GB free.
2. Asks for the user's names and a first project folder.
3. Runs `uv sync`, then `chitragupta setup --json`:
   - Apex is converted to MLX (no PyTorch needed).
   - Nemotron is converted with PyTorch borrowed through `uv run --with torch`.
   - Qwen3.5 is prefetched.
   - The original downloads are deleted after conversion.
4. Checks Claude (`chitragupta doctor`), with Terminal buttons for install and `claude auth login`.
5. Asks for an optional Sarvam key, then microphone permission.

The worker starts only once setup finishes. **Send Diagnostics** zips logs, settings and capture logs to the Desktop
(no audio, transcripts or ledger).

### 2f. Learned vocabulary (`vocabulary.py`)

The summary + ledger call also returns `vocabulary`: the meeting's names and jargon with the misspellings the
transcript used (`heard_as`). They collect in `.sakshi/vocabulary.json`, apart from the user's glossary in
`project.toml`. `Project.vocabulary` = the user's glossary in full, then learned terms seen in the most meetings,
capped at ~700 characters (Whisper keeps ~224 prompt tokens). Apex, Sarvam keyterms, live captions and the next
extraction all use it; Claude also gets the known misspellings as hints. `chitragupta learn-vocabulary SAKSHI`
backfills from older meetings (one small Claude call each, skipped for local-only projects);
`chitragupta vocabulary SAKSHI [--forget TERM]` lists or removes terms.

### 2g. Speaker signals from the browser (experimental)

`browser/speaker-probe` is a Chrome extension for Meet/Teams/Zoom web tabs. It logs the participant roster
(stable tile ids and names), class changes on each tile's speaking indicator, and per-source WebRTC voice levels
(`rtc.js`, page world). Batches go every 5 s through Chrome native messaging to `chitragupta probe-host`
(`install-probe-host EXTENSION_ID` writes the launcher and Chrome's host manifest), which spools them in
`<app home>/speaker-log/YYYY-MM-DD.jsonl` (3 days). After transcription the worker copies the meeting's window
into `speakers.probe.json`. On a 31-minute, three-person Meet call the tile indicators covered 99% of the
others' speech and gave all but ~3% of it to a single person, lagging the audio by ~0.25 s.

`speaker_labels.py` turns this into names before the transcript is rendered. The roster gives tile id → name
(presentation tiles skipped; "(You)", or the configured user names, marks the user's own tile). Each "Others" line
goes to the person whose indicator moved for ≥60% of the indicator activity during it, covering ≥20% of the line;
otherwise it stays "Others". With one other person, every line is theirs. Sarvam's "Speaker N" labels are renamed
by majority. Transcript time 0 is the capture log's `session: start` (milliseconds). Meta records `named_lines`.
`chitragupta label-speakers FOLDER [--dry-run]` relabels an existing transcript.md (line lengths estimated from
word counts). Google Meet only for now; Teams and Zoom tabs are logged but not yet parsed.

### 2h. Commitments (`commitments.py`, sidebar: Commitments)

Two lists across every project plus a **Personal** list that belongs to no project:
- **I owe**: open actions I own (named as owner, or said by Me with no owner).
- **Waiting on**: open actions someone else owns that I raised (said by Me in a meeting, or added by hand).

Hand-added items are ordinary `action` entries with `meeting = "manual"`, empty quote and timestamp
(`add-commitment`). Edits are an `edit` op (statement / owner / due; "" clears) and done/dropped are the usual
`update` op, so history stays in `ledger.jsonl`. Manual ops are never withdrawn by re-extraction; edits to a
meeting's entry go with it if that meeting is withdrawn. A later meeting can still close a manual item through the
normal extraction. The personal list is `personal/ledger.jsonl` in the app home (no LEDGER.md views).

### 2i. AI providers (`llm.py`)

`ai_provider = "claude" | "gemini"` in config.toml decides who writes summaries, the ledger, vocabulary, focus lines
and (as one more Ask backend) chat answers. Claude runs through the user's own `claude -p` login. Gemini uses an
API key and the REST API directly (`generateContent` with `responseJsonSchema`, same schema as Claude, so ledger
validation is unchanged). `gemini-models` lists the text models the key can call, cheapest Flash first. Each
Gemini call appends `{service: "gemini", model, input_tokens, output_tokens, cost_usd, cost_inr}` to spend.jsonl,
priced from `GEMINI_PRICES` (unknown models: cost 0). Gemini Ask can't read files, so the newest transcripts (up
to 400k characters) travel with the question.

### 2j. Cloud transcription choice

`cloud_stt = "sarvam" | "deepgram"` picks the transcriber for Critical meetings. `DeepgramTranscriber` posts the
mixed FLAC to `/v1/listen` (Nova-3, `language=multi` for Hindi–English code-switching, diarized utterances,
`keyterm` from the project vocabulary; retried without keyterms if refused). Routing, budget and the fallback to
local are unchanged; meta's `engine` records which service ran.

### 2k. Google Calendar and Meet (`gcal.py`, `CalendarWatcher.swift`)

Read-only (`calendar.events.readonly` + `calendar.calendarlist.readonly`). Several Google accounts can be
connected (work, personal); each sign-in is Google's installed-app flow: the engine opens the consent page, receives
the code on a one-shot `127.0.0.1` server (PKCE + state), and keeps that account's refresh token in
`google-accounts/<email>.json` (0600). Per account the user chooses which calendars count
(`calendar-selection.json`; until then, the primary calendar). Events from all of them are merged, an invite that
sits on two calendars appears once (by iCalUID), and each carries its account, calendar name and colour. The OAuth client (Desktop app) ships in the app bundle as `google-oauth-client.json` and
is copied to the app home. `calendar-events` returns the next 18 hours (declined and cancelled events dropped) with
Meet code, attendees, plain-text agenda and a project guess: the series the user assigned, the project's name as a
whole word in the title, or attendee email domains seen for that project. Titles alone aren't learned (a one-off
"Sync" shouldn't claim every future "Sync"). Invite text is untrusted: it's capped and fenced in the extraction
prompt as context, never as instructions. The app refreshes every 5 minutes
and, from one minute before a Meet event to ten minutes after its start, posts one "Record '…'?" notification. Record
starts with the event's project, title, agenda and attendees and the browser as meeting audio; meta gets
`calendar_event_id` and `meet_code`. It never auto-starts or auto-stops. For an unknown event, Record asks which project
(remembered for the series if the user leaves the box ticked). Ledger writers take a per-project file lock, since
the app and the worker both append.

### 2l. Record card in the browser (`prompt.js`, `bridge.py`, `BrowserBridge.swift`)

The extension's third content script watches Meet, Teams and Zoom tabs. On the join screen or once in a call
(asked once per meeting page), it shows a card in a closed shadow root: the meeting's title (from the calendar event
with the same Meet code, else the page), attendees, and a project picker preselected from the calendar's guess.
Record sends `{type: "record", project_path, title, attendees, description, meet_code, event_id, remember}` through
the same native-messaging host as the speaker probe; `bridge.py` validates it (registered projects only, text
capped) and writes `<home>/requests/<ns>-record.json` (0600). The app picks requests up within a second (ignoring
ones older than 2 minutes), starts recording with the browser as meeting audio, marks the calendar event handled
(no second "Record?" notification), and keeps `<home>/recording.json` current. The card turns into a REC pill with
Stop, and asks "Looks like the call ended: stop?" when the call ends. Nothing auto-starts or auto-stops.

Cloud transcription no longer pays for diarization on calls: the Me / Others tracks already say who spoke and the
browser probe names the others. Diarization is still requested for single-track (in-person) recordings.

### 2m. Deleting a meeting and muted stretches

`chitragupta delete-meeting MEETING` (Process → Delete Meeting…) refuses while recording or processing; otherwise it
appends a `withdraw` op for the meeting (its entries, status updates and pending reviews drop out of the fold), removes
the meeting from `vocabulary.json` (terms only it taught are dropped), moves the folder to the Trash and regenerates
LEDGER.md / MEETINGS.md. The history stays in ledger.jsonl.

While recording a browser meeting, the record card reports the page's mic button (`{type: "mute", t, muted,
meet_code}`; Meet's `data-is-muted`, Teams/Zoom's Mute/Unmute labels) to `<home>/mute-log/` via the bridge. The worker
turns that into muted spans from the capture log's start (saved as `mutes.json` in the meeting, for re-runs) and
silences the Me track in memory for those spans, keeping 0.4 s after muting and 0.8 s before unmuting. Audio files
are untouched; `respect_mute = false` turns it off. Before the first report the state is unknown, so nothing is
silenced.

## 3. Storage — `.sakshi` inside each project folder

Chitragupta (the app) writes the record — *sakshi* — into the project folder the user picks, so the
context lives where the user and their agents already work. `.sakshi/` is always added to the folder's
`.gitignore`: meeting audio and client conversations are never committed.

```
<project folder>/.sakshi/            # e.g. ~/Documents/acme/.sakshi
  project.toml                       # privacy, default mode, glossary
  vocabulary.json                    # names and terms learned from meetings, with misspellings seen
  MEETINGS.md                        # log, newest first: date · title · description · length · summary · links
  LEDGER.md                          # generated: decisions, actions, questions, constraints, risks, ideas
  ledger.jsonl                       # source of truth, append-only ops
  review.jsonl                       # contradictions awaiting confirmation
  meetings/2026-10-02-1308-orb-walkthrough/
    meta.toml                        # title, description, mode, engine, cost, tracks, warnings
    me.flac, others.flac             # deleted after 30 days unless pinned/upgraded
    capture.log                      # tap starts, device changes, stalls, reconnects
    transcript.md, summary.md, ledger_extraction.json
    speakers.probe.json              # browser speaker signals during the meeting, when the probe ran

~/Library/Application Support/Chitragupta/   # app-wide, never inside a repo
  projects.json                      # registry of project folders (app + engine)
  config.toml                        # budget cap, retention, model paths, ai_provider, gemini_model, cloud_stt
  spend.jsonl, .env                  # cloud spend log (Sarvam, Deepgram, Gemini); API keys (0600)
  personal/ledger.jsonl              # commitments that belong to no project
  google-oauth-client.json           # copied from the app bundle
  google-accounts/<email>.json       # one Google sign-in per account (0600)
  calendar-selection.json            # which calendars count, per account
  calendar-projects.json             # event series → project, attendee domains per project
  requests/, recording.json          # record/stop requests from the browser card; what's recording now
```

- `ledger.jsonl` is append-only; current state = fold over ops. A `withdraw` op cancels a meeting's earlier
  ops (used before re-extracting it); withdrawn ids are never reused. `LEDGER.md` and `MEETINGS.md` are
  derived and regenerated after every meeting.
- Menu → **Connect to Agent File** adds a short section to the project's `CLAUDE.md` or `AGENTS.md`
  pointing at `.sakshi/LEDGER.md` and `.sakshi/MEETINGS.md` (or the user points their chatbot there).

## 4. MCP server — the query surface

A small local MCP server over the registered `.sakshi` folders, registered in Claude Code and Claude Desktop:

| Tool | Returns |
|---|---|
| `search(project, query)` | Ledger entries + transcript snippets with citations |
| `open_items(project)` | Open actions, questions, risks; pending reviews |
| `get_entry(id)` / `history(id)` | An entry and its supersede chain |
| `quote(meeting, from, to)` | Verbatim transcript range |
| `resolve_review(id, choice)` | Apply a Supersede / Both valid / Transcript error |

The phone reaches it through Remote Control (a Claude Code session on the Mac).

## 5. Phone

- **v1 — site visits, zero app:** record with any recorder app and save to an iCloud Drive
  folder `Chitragupta/Inbox/<project>/`. The worker watches the folder and processes new files.
- **Later — in-person with laptop:** small iOS app streaming audio to the engine over local
  WebRTC (Pipecat SmallWebRTC) and showing the same nudge feed.

## 6. External services

| Service | Used for | Data sent |
|---|---|---|
| Sarvam or Deepgram | Critical-mode transcript | Meeting audio (`cloud-ok` projects only) |
| Claude (Max via `claude -p`) or Gemini API | Ledger pass, Q&A | Transcript + ledger (`cloud-ok` only) |
| Google Calendar API | Upcoming meetings | Nothing sent; events read with the user's own sign-in |

Secrets live in a git-ignored `.env` / macOS Keychain, never in `.sakshi` or code.

## 7. Build order

| Milestone | Delivers | Proves |
|---|---|---|
| **M1 Record → transcript** | Menu bar app, mic + process tap → `audio.flac`; worker → `transcript.md` (Apex / Sarvam); vault layout | Capture works with Zoom/Teams/Meet; Quiet mode minus ledger |
| **M2 Ledger** | Claude pass, `ledger.jsonl`, `LEDGER.md`, review window, MCP server, iCloud inbox | The "source of truth" is trustworthy and queryable |
| **M3 Live** | Pipecat engine, nudger, strip, screen-share handling | Nudges are useful, fit in 16 GB |
| **M4 Phone** | iOS streaming app | In-person live nudges |
| **v1.5 Voices** | Voice tagging in review → auto-named speakers | — |

M1 + M2 are already useful on their own (Quiet and Critical modes, no live help).
