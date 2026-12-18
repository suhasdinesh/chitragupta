# Chitragupta roadmap

Things we've decided to do, not in the current release. Newest decisions first.

## Recording

- **Record card for desktop Teams and Zoom.** Today the desktop apps get a plain "Meeting in Teams?" notification
  with no project picker. Give them the same card as the browser extension: a small floating window on the Mac with
  the meeting's title (from the calendar), attendees and a project picker. *(Decided 21 Nov 2026: not in 0.4.)*

## Calendar

- **AI suggestion for untagged meetings.** When the rules (series you assigned, project name in the title, attendee
  domains) find nothing, a cheap model reads the invite plus each project's description and recent ledger items and
  suggests a project, shown as "suggested: …" for one-click accept. Never offers local-only projects.
- **Personal Google accounts (External sign-in).** The Google sign-in is Internal (the developer's Workspace only). Allowing
  gmail and other organisations needs the OAuth app published to production, which needs a public home page and
  privacy policy on a domain we control.

## Browser extension

- **Chrome Web Store (unlisted) listing.** One-click install and automatic updates instead of "Load unpacked". The
  extension already has a fixed id (manifest key); the private key stays out of git.
- **Speaker names for Teams and Zoom.** Speaker labelling reads Google Meet's tiles only; Teams and Zoom tabs are
  logged but not parsed yet.
- **Slimmer speaker log.** About 8 MB per 30 minutes; keep only the speaking-indicator changes and the roster.

## Ledger and spend

- **Your edits survive "Redo summary and ledger".** Re-extracting a meeting replaces its entries, so changes you made
  to them (text, owner, due date, done) start over; the confirmation warns for now.
- **Gemini spend counts against the monthly budget.** It's logged and shown in "Spent this month", but only cloud
  transcription is held back when the budget runs out.
