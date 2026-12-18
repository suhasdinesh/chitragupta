# What's new in Chitragupta

## Unreleased

- **Delete a meeting.** Open it → Process → **Delete Meeting…**. Its recording and transcript go to the Trash, the
  ledger items it added (and status changes it made) are removed, and names it alone taught are forgotten.
- **Record after saying "Not now".** If you dismiss the record card, a small **Record** pill stays in the corner
  while you're in the call; the extension's popup also offers **Record this meeting…**. Drag the card or any pill
  to where you like it (remembered per site); hover a pill for **×** to hide it (recording carries on).
- **Stop is always reachable.** The extension's popup shows what's recording, with **Stop recording** and **Show on
  page**; hiding the REC pill no longer hides the "call ended, stop?" prompt.
- **Fixed:** the popup's "Show recording on the meeting page" switch did nothing in 0.4.0.
- **Your mic is left out while you're muted.** In Meet, Teams and Zoom on the web (with the extension), whatever you
  say while muted in the call isn't transcribed. The audio is kept; turn it off in Settings → Transcription.

## 0.4.0 (21 Nov 2026)

- **Commitments, for anyone who runs meetings.** Two lists: **I owe** and **Waiting on** (what others promised
  you). Add your own with **+**, with or without a project (a **Personal** list for everything else), and edit, tick
  or drop them. Things said in meetings still show up by themselves, with a link to the moment.
- **Google Calendar.** Settings → Calendar → **Add Google Account** (read-only; several accounts, and you choose
  which calendars count). A new **Calendar** page shows your week with each meeting's project; click one to join,
  record or open its recording. When a meeting with a Meet link starts, one notification asks "Record?" with the
  title, agenda and attendees filled in. Pick a project once for a recurring meeting and it's remembered.
  *For now only Google accounts in the developer's Workspace can connect.*
- **Record from the browser.** With the new Chrome extension (Settings → Browser → **Install in Chrome**), joining a
  Google Meet call shows a card: pick the project and press Record. A small REC pill offers Stop, and it asks
  when the call ends. Each part can be turned off from the extension's icon. *Teams and Zoom on the web: beta.*
- **New Settings.** A proper Settings page in the main window, and **Project Settings** for each project (mode,
  privacy, glossary, and the names it has learned, which you can forget). Keys paste reliably now.
- **Gemini as an alternative to Claude** for summaries, the ledger and Ask, with your own API key (Flash-Lite: well
  under ₹1 a meeting). *New; Claude stays the default.*
- **Deepgram as an alternative to Sarvam** for Critical meetings. Calls no longer pay for cloud speaker separation
  (Sarvam: ₹30 an hour instead of ₹45); in-person recordings still get it.
- **Fixed:** clicking a "Meeting in Chrome?" notification during a recording could stop it.

## 0.3.0 (17 Nov 2026)

- **It learns your project's names and terms.** After each meeting, the same Claude pass that writes the summary
  also notes the people, products and jargon that came up, and how the transcript misspelled them. The next
  meeting's transcription is told to expect them, so names like colleagues' and clients' come out right more often.
  Local-only projects never send anything to Claude, so they don't learn.
- **It tells you when transcription has stopped.** If a speech model goes missing (for example, a folder was
  cleaned up) or the transcriber can't start, the menu bar icon turns into a warning, the app shows a banner with the
  reason, and waiting meetings say why. **Repair…** reinstalls only what's missing. Before, meetings just waited
  silently. Your recordings are always kept until they're transcribed.

## 0.2.1 (7 Oct 2026)

- **Faster, lighter transcription after meetings.** A memory leak in the on-device speech model could take most of
  the Mac's memory on long meetings and slow everything down. Memory now stays around 2 GB, and transcription is about
  30% faster.
- **Watch it transcribe.** A meeting that's being transcribed shows a progress bar with the time left, and its
  transcript lines appear as they're done; the other participants come first. The sidebar shows the percentage.

## 0.2.0 (7 Oct 2026)

First alpha.
