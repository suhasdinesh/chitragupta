# Chitragupta for Ubuntu: preview

Thank you for trying the Linux preview. Chitragupta records your meetings, transcribes them (Hindi, English and
Hinglish), and keeps a ledger of decisions, actions and questions inside each project folder.

**This is an early preview.** The app has been tested in containers but not yet on many real desktops, so expect
rough edges. Please tell me about anything that breaks (see "If something goes wrong").

## Licence

Chitragupta is open source under the GNU AGPL-3.0 (see `LICENSE`).

## What you need

- **Ubuntu 24.04** or later (GNOME desktop), on an Intel/AMD or ARM computer
- About **12 GB free disk space** for setup (the speech model is about 3 GB; converting it needs room)
- A **Claude** account (Pro or Max) and Claude Code signed in, for summaries, the ledger and Ask. Recording and
  transcription work without it. Or use a Gemini key (Settings → AI).
- An NVIDIA GPU is used if present; otherwise transcription runs on the processor (slower, still fine for
  meetings processed after they end)

## Install

1. Unpack the file and open a terminal in the unpacked folder:
   ```
   tar -xzf chitragupta-linux-*-preview.tar.gz
   cd chitragupta-linux-*-preview
   ```
2. Check what's missing. If it lists packages, install them with the `sudo apt install …` line it prints:
   ```
   ./install.sh --check
   ```
3. Install (no sudo; everything goes in your home folder):
   ```
   ./install.sh
   ```
   You can delete the unpacked folder afterwards.
4. Open **Chitragupta** from the app grid. Go to **Settings → Set Up / Repair** to download the speech model (this
   takes a while the first time).
5. Add a project folder with the folder button at the top of the sidebar.
6. Optional, if you meet in Chrome: open `chrome://extensions`, turn on **Developer mode**, click **Load unpacked**
   and pick `~/.local/share/chitragupta/chrome-extension`.

The tray icon starts at login. To start it now: `chitragupta-tray &`

## Using it

- **Record:** the red button at the top of the sidebar (or the tray menu). Give it a title, a line of context and
  who's attending. Recording keeps going if you close the window; stop it from the banner or the tray.
- Chitragupta records your microphone and whatever your computer plays (the other people in the call).
- After you stop, the meeting is transcribed and summarised in the background. It appears in the sidebar.
- **Commitments** lists what you owe and what others owe you, across projects.

## If something goes wrong

- Logs are in `~/.local/state/chitragupta/`. Send `worker.log` with a line on what happened (it contains no audio
  or transcripts).
- To redo setup (e.g. a model download failed): **Settings → Set Up / Repair**.

## Privacy

- Audio, transcripts and the ledger stay on your computer, inside each project's `.sakshi` folder.
- Summaries, the ledger and Ask send the meeting's transcript to Claude (or Gemini) under **your** account. Mark a
  project local-only in Project Settings to keep it entirely on this computer.
- Nothing is sent to the developer unless you send a log yourself.

## Uninstall

```
rm -rf ~/.local/share/chitragupta ~/.local/state/chitragupta
rm -f ~/.local/bin/chitragupta ~/.local/bin/chitragupta-linux ~/.local/bin/chitragupta-tray
rm -f ~/.local/share/applications/chitragupta.desktop ~/.config/autostart/chitragupta-tray.desktop
```

Your projects' `.sakshi` folders (recordings, transcripts, ledgers) are left alone; delete them yourself if you want.
