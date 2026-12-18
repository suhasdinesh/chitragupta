# Chitragupta — Spec (v1)

*Chitragupta, the keeper of records, writes `.sakshi` (the testimony) into each project folder.*

A personal, per-project source of truth for online and in-person meetings. It captures audio,
gives optional live nudges, and turns every meeting into a timestamped transcript plus a
**ledger** of decisions, actions, questions, constraints, risks and ideas — each pointing back
to the exact moment it was said. Single user (Suhas). Not shared with anyone.

**Core promise:** when memory and notes disagree, the second brain shows what was actually said,
by whom, and when — and never silently fills a gap.

---

## 1. Projects

The user picks a project folder (e.g. `~/Documents/acme`); Chitragupta keeps its records in a git-ignored
`.sakshi/` inside it. Each recording asks for a **title** and an optional **description**. Each project has:

| Setting | Purpose |
|---|---|
| **Glossary** | Names, acronyms, jargon (Suhas, Sam, ORB, planner agent, multi-tenant…). Fed to STT as hints and used by Claude for cleanup. |
| **Privacy** | `cloud-ok` or `local-only`. Local-only never sends audio or text off the machine. |
| **Default mode** | Quiet / Assist / Critical (see §3). |
| **Sources** | Existing material (docs, notes) imported into the ledger before the first meeting, so nudges work from day one. |

## 2. Capture

| Situation | Device | Behaviour |
|---|---|---|
| Online meeting (Zoom, Teams, Meet, …) | Laptop | Two separate tracks: **mic = me**, **meeting app audio = others** (Core Audio process tap on the meeting app only). Headphones recommended for clean separation. |
| In-person, laptop present | Laptop mic, or phone streaming to laptop | Single mixed track. |
| Site visit, no laptop | Phone | Record only. Syncs to the laptop when both are on the same network. No live nudges. |

## 3. Meeting modes (chosen at start, default per project)

| | **Quiet** | **Assist** | **Critical** |
|---|---|---|---|
| Live nudges | off | on | on |
| Transcript engine | Local (Hinglish Apex) | Local (Hinglish Apex) | Sarvam (saaras v4, codemix, glossary as keyterms, diarization) |
| Ledger + summary | ✅ | ✅ | ✅ |
| Cost | ₹0 | ₹0 | ~₹30–45 / audio hour |

- `local-only` projects cannot pick Critical.
- Mode picker shows remaining Sarvam credits / spend this month. A **monthly budget cap** silently
  downgrades to local when reached.
- **Upgrade later:** any meeting can be reprocessed in Critical mode while its audio is retained.

## 4. Live nudges (Assist / Critical)

| Nudge | Delivery |
|---|---|
| **Contradiction** — current talk conflicts with an active ledger entry | Interrupts, only when confident |
| **Context recall** — topic mentioned → last known state | Quiet side list |
| **Unresolved items** — open questions/actions not yet raised | Once at ~halfway, once near end |
| **Suggested question** — something likely missed | At topic wrap-up, or on demand ("anything I missed?") |

- At most one interruption every few minutes; everything else waits in the side list.
- **Surface:** a thin strip at top-centre of the laptop screen (under the webcam, so glances look
  like eye contact). Hover/hotkey expands the side list.
- **Sharing the whole screen:** nudges move to the phone or a non-shared display; otherwise a
  menu-bar badge only. While presenting, only contradictions get through.
- Live transcripts are rough and are **never** written to the ledger directly.

## 5. After the meeting

1. **Accurate transcript** — re-transcribed with the mode's engine, VAD-segmented so every
   utterance has its own timestamp.
   - Speakers: `me` / `others` from tracks; Sarvam diarization in Critical; names inferred by
     Claude and marked *(inferred)*.
   - **`[unclear mm:ss–mm:ss ▶]`** wherever speech exists but text is missing or low-confidence.
2. **Ledger update** — Claude (via Max, `claude -p`) for `cloud-ok`; local model for `local-only`.
3. **Contradictions are flagged, never auto-applied** (see §6).
4. **Summary** (4–8 bullets) written to the meeting's `summary.md`; `MEETINGS.md` (the meeting log) and
   `LEDGER.md` regenerated in `.sakshi/`.

## 6. Ledger

Six entry types:

| Type | Captures | Lifecycle |
|---|---|---|
| **Decision** | Agreed or directed | active → superseded |
| **Action** | Someone will do something (owner, due) | open → done / dropped |
| **Question** | Raised, not answered | open → answered |
| **Constraint** | Stated rule or fact | active → superseded |
| **Risk** | Could derail the work | open → mitigated / happened / closed |
| **Idea** | Proposed, not decided | parked → adopted (links to a Decision) / dropped |

Every entry: `id`, `type`, one-line **statement**, **who** (verified / inferred), **where**
(meeting + timestamp), verbatim **quote** in the original language, **status**, **links**
(supersedes / answers / conflicts_with / adopted_as).

**History is append-only.** Changes create a new entry that links to the old one.

**Contradiction flow:** Claude detects a conflict → old entry stays active → new entry goes to
*Needs review* → live nudges show both meanwhile → one tap: **Supersede** / **Both valid** /
**Transcript error** (with audio link).

## 7. Asking questions

- From Claude Code (any session) or the phone (Remote Control / Claude app).
- Every answer cites meeting + timestamp, and can quote the transcript.
- Coding sessions in a project repo read that project's `LEDGER.md`.

## 8. Retention

| Data | Kept |
|---|---|
| Raw audio | 30 days; forever if pinned or upgraded |
| Transcripts, ledger, summaries | Forever |

## 9. UI principle

Three surfaces only: **menu bar** (start/stop, project, mode, credits), **nudge strip**,
**review window** (needs-review items + meeting list). Everything else is files that Claude Code
reads.

## 10. Scope

**v1.5:** tag a voice once in review → saved voiceprint per project → auto-named speakers.

**Not in v1:** Kannada, calendar integration, auto-joining meetings, team sharing, video/screen
capture, live nudges without the laptop.

## Appendix: STT benchmark (oct_1st, 1h14m, M1 16 GB)

| Engine | Time | Hindi | Names/jargon | Speakers | Cost |
|---|---|---|---|---|---|
| Whisper large-v3-turbo (MLX) | 7.3 min | dropped / garbled silently | poor | — | ₹0 |
| Whisper large-v3 (MLX) | — | silently skipped 17 s | — | — | ₹0 |
| **Hinglish Apex** (Oriserve, MLX) | 7.0 min | ✅ Roman script | poor without glossary | — | ₹0 |
| **Sarvam saaras v4** (batch, codemix, keyterms) | 65 s | ✅ Devanagari + English | ✅ | ✅ 5 speakers, lead stable | ₹55 (₹37 w/o diarization) |
| sherpa-onnx diarization (local) | 2 min / 15 min | — | — | ❌ one speaker split into 5 | ₹0 |

Experiments live in `experiments/stt/`.
