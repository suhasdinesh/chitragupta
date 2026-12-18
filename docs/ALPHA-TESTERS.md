# Chitragupta: alpha tester guide

Thank you for trying Chitragupta. It records your meetings, transcribes them (Hindi, English and Hinglish), keeps a
ledger of decisions, actions, questions and risks inside each project folder, and nudges you live during calls when
something contradicts an earlier decision.

## What you need

- A Mac with **Apple Silicon** (M1 or later) and **macOS 26** or later
- About **12 GB free disk space** for setup (about 8 GB stays installed)
- A **Claude** account (Pro or Max) for summaries, the ledger and Ask. Recording and transcription work without it.
- Optional: a **Sarvam** API key, for the best Hinglish transcription of meetings you mark Critical (about ₹45/hour)

## Install

1. Open the disk image and drag **Chitragupta** onto **Applications**.
2. Open it from Applications. This alpha build isn't signed by Apple, so macOS stops it the first time:
   - Go to **System Settings → Privacy & Security**, scroll down, and click **Open Anyway** next to Chitragupta.
   - If macOS says the app "is damaged", run this once in Terminal, then open it again:
     ```
     xattr -dr com.apple.quarantine /Applications/Chitragupta.app
     ```
3. The setup assistant opens. It asks your name and a first project folder, then installs the engine and the
   speech models (about 15 minutes; keep the Mac online and awake), signs you in to Claude, and asks for microphone
   access.
4. The first time you record a call, macOS asks to let Chitragupta record other apps' audio: choose **Allow**.
5. Optional, if you meet in Chrome: Chitragupta → Settings → **Browser** → **Install in Chrome…**, then in Chrome turn
   on **Developer mode**, click **Load unpacked** and pick the **chrome-extension** folder Finder shows. When you join a
   Meet, Teams or Zoom call, a card offers to record it into the project you pick.

Because this build isn't signed by Apple, macOS may ask for microphone and audio permission again after you install
an update.

## Updating

1. Quit Chitragupta (menu bar → Quit). Don't update during a recording or while a meeting is being transcribed.
2. Open the new disk image and drag **Chitragupta** onto **Applications**, choosing **Replace**.
3. Open it. Setup doesn't run again: your engine, models, projects and meetings are kept.
4. macOS may stop it once more ("Open Anyway", as in Install) and ask again for microphone, meeting-audio and
   Documents-folder access, because alpha builds aren't signed by Apple. If the app seems to do nothing after
   opening, look for that Documents prompt (it may be behind other windows) and click **Allow**.

See **What's New** in the disk image for the changes.

## Using it

- **Record:** menu bar icon (book) → **Start Recording…**. Pick the project, mode and meeting app first.
  - **Quiet** records only. **Assist** adds live captions and nudges on this Mac. **Critical** also uses Sarvam (if
    you added a key) for the best transcript.
- **After the meeting:** the transcript, summary and ledger appear in the app (Dock icon or menu → Open Chitragupta).
  Transcription runs on the Mac and takes about half the meeting's length; the meeting shows its progress and time
  left, with transcript lines appearing as they're done.
- **Ask:** in the app, pick a project → **Ask** to ask anything about its meetings.
- **Brainstorms:** tick "Brainstorm: review ledger items" when you start a recording, and you choose what enters the
  ledger.

- **Commitments:** sidebar → **Commitments**. **I owe** and **Waiting on** fill in from meetings; **+** adds your own,
  with or without a project.
- **Calendar:** Settings → **Calendar** → **Add Google Account** (accounts in the developer's Google Workspace only for now). The **Calendar**
  page shows your week; a meeting with a Meet link gets a one-click "Record?" when it starts. Read-only.
- **Record from Chrome:** with the extension installed (see Install, step 5), joining a Meet call shows a card to
  record it into a project. Turn the card or the REC pill off from the extension's icon.
- **No Claude account?** Settings → **AI** → Gemini → **Add Key…**, paste a key from aistudio.google.com/apikey
  (pay per use).
- **Settings:** sidebar → **Settings** (or ⌘,). Each project also has **Project Settings** in the sidebar.

Your records are plain files in a hidden `.sakshi` folder inside each project folder.

## When something goes wrong

- Menu bar → **Send Diagnostics** puts a zip on your Desktop with logs and settings (**no audio, transcripts or ledger
  content**). Send it with a line on what happened.
- If live captions stop during a call: menu bar → **Restart Live Help**. The recording is not affected.
- If the menu bar icon turns into a warning triangle, transcription has stopped: the app's banner says why. For a
  missing speech model, click **Repair…**; meetings recorded meanwhile are transcribed once it's fixed.
- If a meeting is stuck or the transcript looks wrong: open it → **Process** → **Transcribe Again**.
- To redo setup (e.g. a model failed to download): menu bar → **Set Up Chitragupta…**.

## Privacy

- Audio and transcription stay on your Mac, except Critical meetings when you add a Sarvam key.
- Summaries, the ledger and Ask send the meeting's transcript and ledger to Claude under **your** account. Mark a
  project **local-only** in Settings to keep it entirely on your Mac (no summaries or Ask for that project).
- Nothing is sent to the developer unless you send a diagnostics zip yourself.

## Uninstall

Quit Chitragupta, then delete `/Applications/Chitragupta.app` and `~/Library/Application Support/Chitragupta`
(engine, models, settings). Your meeting records stay in each project's `.sakshi` folder until you delete them.
