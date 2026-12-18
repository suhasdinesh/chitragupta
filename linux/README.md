# Chitragupta for Linux (Ubuntu)

GTK4 + libadwaita app in Python (PyGObject), PipeWire recording, the shared Python engine. Linux-only code lives
here; the engine changes are additive and platform-guarded.

## Status

| Phase | What | State |
|---|---|---|
| 0 | Engine portability: XDG paths (`platform_paths.py`), Chrome helper folders, faster-whisper backend for Apex (`stt_faster.py`), Linux setup (`setup_linux.py`: system check + CTranslate2 conversion), MLX deps macOS-only / faster-whisper Linux-only in `pyproject.toml` | **Done.** Engine suite green on macOS (266) and on Ubuntu 24.04 arm64 in Docker (255/257; the 2 others assume the IST time zone and pass with `TZ=Asia/Kolkata`). Not yet run: a real Apex conversion + transcription (needs ~6–8 GB of disk). |
| 1 | Recording with PipeWire (`chitragupta_linux/recorder.py`): `pw-record` mic → `me.wav`, default output monitor → `others.wav`, 16 kHz mono, same meeting folder/meta/capture.log as the Mac | **Done.** Unit tests + a real PipeWire run in Docker (virtual speaker: the tone landed in `others.wav`, valid 16 kHz WAVs and meta). Not yet tested with real meeting audio. |
| 2 | GTK app (`app.py`, `window.py`, `pages_*.py`): sidebar, meeting view (summary, transcript, items, Transcribe Again / Redo / Delete), ledger, commitments (add/edit/done/drop), calendar week, Ask, settings (app + project), record dialog, setup/repair, browser bridge + worker supervisor (`services.py`) | **Launched on Ubuntu 24.04 (Docker, virtual display):** every page and the record dialog render with no Python exceptions or GTK warnings, using sample data and the real engine (commitments, settings, ledger, meeting). Fixed from that run: Markdown in summaries and transcripts now renders (`markdown.py`, tested), duplicate dialog title, an untitled page. Data layer, services and Markdown: 17 tests. Not yet clicked through by hand (record, edit, ask) on a real desktop. |
| 3 | Tray companion (`tray.py`), calendar "Record?" notifications (`calendar_watch.py`, tested), per-user installer (`packaging/install.sh`: venv, launchers, desktop + autostart, extension + helper for Chrome/Chromium/Brave/Edge) | **Installer tested on a clean Ubuntu 24.04** (Docker): `--check` lists the right apt packages, install, `chitragupta doctor`, launchers, desktop + autostart entries, the app opens. Tray and calendar prompts not yet run on a desktop. Preview package: `linux/packaging/package.sh [--with-calendar]` → `linux/build/`; tester guide `linux/TESTERS.md`. |
| 3 (left) | Run everything on a real Ubuntu desktop (VM or machine): hands-on clicking through the GTK app, real meeting audio, real Apex conversion + transcription, browser card end to end; live captions and nudges on Linux (CPU-friendly models or cloud); a `.deb` | Waiting for disk space / a machine. |

## Install (on Ubuntu 24.04)

```bash
linux/packaging/install.sh --check   # lists the apt packages to add, if any
linux/packaging/install.sh           # per-user install: no sudo
```

Then open Chitragupta from the app grid (first run: Settings → Set Up / Repair downloads the speech model).

The app keeps running with its window closed (recording continues); run it again to bring the window back.

## Tests

```bash
cd engine && uv run --quiet pytest -q ../linux/tests   # Linux package (runs on macOS too)
cd engine && uv run --quiet pytest -q                  # engine
```
