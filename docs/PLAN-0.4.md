# Chitragupta 0.4: plan

Four pieces, built in this order. Each ships behind its own tests and can be released on its own.

## 1. Commitments for managers (no outside dependencies)

- **I owe**: actions I own from meetings (as today) plus ones I add by hand.
- **Waiting on**: things others owe me: actions owned by someone else that I raised in a meeting, or that I add by
  hand ("Alex: send the revised plan, by Fri").
- **No project needed**: a personal list in the app home (`personal/ledger.jsonl`), shown as "Personal".
- Add, edit (text, who, due), mark done, drop. All are append-only ledger ops, so history is kept; manual items are
  `action` entries with `meeting = "manual"`. A later meeting can still close them ("done, sent it yesterday").
- Works in local-only projects (no Claude needed).
- Wording: "project folder" (any folder), no "repo", no Terminal language in setup or settings.

Engine: `add-commitment`, `edit-commitment`, `commitments` gains `kind` (mine / waiting). App: two tabs, an Add sheet,
edit and drop from the row's menu.

## 2. AI provider choice: Claude CLI or Gemini API

- New setting `ai_provider = "claude" | "gemini"` (Claude stays the default).
- Gemini uses an API key (stored like the Sarvam key, never shown again). The model list comes from Google's
  models endpoint, filtered to text models that support structured output; the default is the cheapest Flash.
- Every Claude call site (summary + ledger, vocabulary, focus line, Ask) goes through one `llm` module with the same
  JSON-schema contract, so the ledger validation is unchanged.
- Spend is tracked per call (tokens × listed price) in `spend.jsonl`, alongside Sarvam.
- Local-only projects still send nothing to either.

## 3. Deepgram as a cloud transcriber

- `DeepgramTranscriber` next to Sarvam: diarized, multilingual (Hindi + English code-switching), keyterms from the
  project vocabulary.
- Setting `cloud_stt = "sarvam" | "deepgram"` decides which one Critical meetings use; budget rules unchanged.
- Cost per minute recorded like Sarvam's.

## 4. Google Calendar + Meet, end to end

Your work calendar isn't in Calendar.app, so this connects to Google directly (OAuth, read-only calendar scope).

- **Connect Google Calendar** button in Settings opens Google's sign-in in the browser (loopback + PKCE); the refresh
  token stays in the app home (0600). Nothing is requested at launch.
- **Today**: upcoming meetings in the app and menu bar, each with its project (learned from title/attendee domains,
  editable once and remembered).
- **One-click start**: when a meeting with a Meet link starts, a notification asks "Record 'Weekly sync' in
  Acme?". Title, attendees and agenda come from the invite. You stop it yourself; meetings overrun.
- The recorded meeting is linked to the event (id, Meet code), so re-runs and the speaker probe line up.
- Read-only in this version: nothing is written to your calendar.

Setup needed from you: a Google Cloud project with an OAuth client of type "Desktop app" and the Calendar API
enabled. Publish the consent screen as **In production** (unverified is fine for up to 100 users); in "Testing"
status Google expires the sign-in every 7 days. If your Workspace admin blocks unverified third-party apps, the
sign-in will be refused; we'd then fall back to reading the meeting title from the Meet page via the extension.
