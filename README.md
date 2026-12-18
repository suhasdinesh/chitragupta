# Chitragupta

A personal meeting record keeper. It records your calls, transcribes them on your own computer (Hindi, English and
Hinglish), and keeps a **ledger** for each project: the decisions, actions, open questions, constraints, risks and
ideas people actually said, each linked to the moment in the transcript. On top of that: what you owe and what others
owe you, your calendar, and a copilot that answers questions from your meetings.

> Alpha. Built for daily use by its author; expect rough edges.

## What it does

- **Records** your mic and the meeting app's audio as two tracks (no bot joins the call).
- **Transcribes on-device** with a Hinglish Whisper model (MLX on Apple Silicon; faster-whisper on Linux), or with
  Sarvam / Deepgram for meetings you mark Critical.
- **Keeps a ledger** per project (`.sakshi/` inside the project folder, plain files): every item cites a meeting and a
  timestamp, and contradictions with earlier decisions are flagged for review.
- **Commitments**: what you owe and what others owe you, from meetings or added by hand.
- **Google Calendar** (read-only): your week, each meeting's project, and a one-click "Record?" when a Meet starts.
- **Chrome extension**: a record card when you join Meet, Teams or Zoom on the web, speaker names for the transcript,
  and your mic left out of the transcript while you're muted.
- **Live help** (optional): live captions and nudges when something contradicts an earlier decision.
- **Ask**: questions answered from the project's ledger and transcripts.

Summaries and the ledger use **your own** Claude Code login or Gemini API key. Mark a project *local-only* to keep
everything on your machine.

## Layout

| Folder | What |
|---|---|
| `engine/` | Python engine: transcription worker, ledger, commitments, calendar, live server, CLI (`chitragupta`) |
| `mac/` | macOS app (SwiftUI, menu bar + window) |
| `linux/` | Ubuntu app (GTK4 / libadwaita, tray, PipeWire recording) |
| `browser/speaker-probe/` | Chrome extension (record card, speaker signals, mute) |
| `docs/` | Tester guide, release notes, roadmap |

`ARCHITECTURE.md` explains how the pieces fit together.

## Development

```bash
cd engine && uv run pytest -q          # engine tests
cd mac && swift build                  # macOS app (Apple Silicon, macOS 26+)
mac/scripts/build-app.sh --install     # build and install the .app
```

Secrets never live in the repo: API keys go in the app's settings (stored in its private `.env`), and the Google OAuth
client file and the extension's signing key are git-ignored.

## Licence

[GNU AGPL-3.0](LICENSE). If you run a modified version for others over a network, you must share your changes.
