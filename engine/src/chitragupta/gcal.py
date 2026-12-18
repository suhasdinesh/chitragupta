"""Google Calendar, read-only: sign in once (OAuth loopback + PKCE, the "installed app" flow), then list upcoming
events with their Meet code, attendees and agenda, and a guess at which project each belongs to.

Files in the app home:
- google-oauth-client.json: the OAuth client (type "Desktop app") downloaded from Google Cloud. For installed apps
  Google treats the client secret as non-confidential, but it still never goes into a URL or a log.
- google-accounts/<email>.json (0600): each signed-in account's refresh token.
- calendar-selection.json: which of each account's calendars count (until chosen: the primary one).
- calendar-projects.json: what the user told us: recurring series and titles → project folder ("" = don't ask),
  and attendee email domains seen per project, used to guess new events.
"""

import base64
import datetime as dt
import hashlib
import json
import os
import html
import re
import secrets
import shutil
import urllib.parse
from collections import Counter
from pathlib import Path

from chitragupta.home import load_registry
from chitragupta.llm import Http, HttpError, urllib_http

CLIENT_FILE = "google-oauth-client.json"
TOKEN_FILE = "google-token.json"  # before several accounts; migrated into ACCOUNTS_DIR
ACCOUNTS_DIR = "google-accounts"
SELECTION_FILE = "calendar-selection.json"
MAP_FILE = "calendar-projects.json"
AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
CALENDARS_URL = "https://www.googleapis.com/calendar/v3/calendars"
CALENDAR_LIST_URL = "https://www.googleapis.com/calendar/v3/users/me/calendarList"
SCOPES = ("openid email https://www.googleapis.com/auth/calendar.events.readonly "
          "https://www.googleapis.com/auth/calendar.calendarlist.readonly")
PUBLIC_DOMAINS = {"gmail.com", "googlemail.com", "outlook.com", "hotmail.com", "yahoo.com", "icloud.com",
                  "live.com", "protonmail.com", "resource.calendar.google.com", "group.calendar.google.com"}
TRASH = Path.home() / ".Trash"
MAX_DESCRIPTION = 1000
MAX_TITLE = 200
MAX_NAME = 80
MAX_ATTENDEES = 40


def plain_text(description: str) -> str:
    """Calendar descriptions may be HTML (Google's editor) or plain text: return readable plain text."""
    text = re.sub(r"(?i)<br\s*/?>|</p>|</li>|</div>", "\n", description or "")
    text = html.unescape(re.sub(r"<[^>]+>", "", text))
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n\s*\n+", "\n", text).strip()
    return text[:MAX_DESCRIPTION]


# ---- sign-in ----------------------------------------------------------------------------------------------------

def _client(home: Path) -> dict:
    path = home / CLIENT_FILE
    if not path.exists():
        raise RuntimeError(f"Google sign-in isn't set up: put the OAuth client file at {path} (Google Cloud → "
                           "APIs & Services → Credentials → OAuth client ID → Desktop app → Download JSON)")
    data = json.loads(path.read_text(encoding="utf-8"))
    client = data.get("installed") or data.get("web") or data
    if not client.get("client_id"):
        raise RuntimeError(f"{path} has no client_id")
    return client


def auth_url(home: Path, redirect_uri: str) -> tuple[str, str, str]:
    """The consent URL to open, plus the PKCE verifier and state to check on the way back."""
    client = _client(home)
    verifier = secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    state = secrets.token_urlsafe(16)
    query = urllib.parse.urlencode({
        "client_id": client["client_id"], "redirect_uri": redirect_uri, "response_type": "code", "scope": SCOPES,
        "code_challenge": challenge, "code_challenge_method": "S256", "access_type": "offline",
        "prompt": "consent", "state": state,
    })
    return f"{AUTH_URL}?{query}", verifier, state


def _post_form(http: Http, fields: dict) -> dict:
    return http("POST", TOKEN_URL, {"Content-Type": "application/x-www-form-urlencoded"},
                urllib.parse.urlencode(fields).encode(), 30)


def _email(id_token: str | None) -> str | None:
    """The account's email from the ID token's payload (display only; the token came straight from Google)."""
    if not id_token or id_token.count(".") != 2:
        return None
    payload = id_token.split(".")[1]
    try:
        return json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4))).get("email")
    except ValueError:
        return None


def _write_private(path: Path, data: dict) -> None:
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(data, f)
    os.chmod(path, 0o600)


def _account_file(home: Path, account: str) -> Path:
    safe = "".join(c if c.isalnum() or c in "@._-" else "_" for c in account)[:120] or "account"
    return home / ACCOUNTS_DIR / f"{safe}.json"


def _migrate(home: Path) -> None:
    """Before several accounts were supported, the one sign-in lived in google-token.json."""
    old = home / TOKEN_FILE
    if not old.exists():
        return
    try:
        data = json.loads(old.read_text(encoding="utf-8"))
    except ValueError:
        return
    (home / ACCOUNTS_DIR).mkdir(exist_ok=True)
    _write_private(_account_file(home, data.get("account") or "account"), data)
    old.unlink()


def accounts(home: Path) -> list[str]:
    """Signed-in Google accounts (emails), oldest first."""
    _migrate(home)
    folder = home / ACCOUNTS_DIR
    if not folder.exists():
        return []
    found = []
    for path in sorted(folder.glob("*.json"), key=lambda p: p.stat().st_mtime):
        try:
            found.append(json.loads(path.read_text(encoding="utf-8")).get("account") or path.stem)
        except ValueError:
            continue
    return found


def exchange(home: Path, code: str, verifier: str, redirect_uri: str, http: Http = urllib_http) -> str | None:
    """Trade the authorization code for tokens; keep the refresh token for that account. Returns its email."""
    client = _client(home)
    try:
        reply = _post_form(http, {"code": code, "client_id": client["client_id"],
                                  "client_secret": client.get("client_secret", ""), "redirect_uri": redirect_uri,
                                  "grant_type": "authorization_code", "code_verifier": verifier})
    except HttpError as error:
        raise RuntimeError(f"Google sign-in failed ({error.status}): {error.body[:200]}") from None
    if not reply.get("refresh_token"):
        raise RuntimeError("Google didn't return a refresh token; try Connect again")
    account = _email(reply.get("id_token")) or "account"
    (home / ACCOUNTS_DIR).mkdir(parents=True, exist_ok=True)
    _write_private(_account_file(home, account), {
        "refresh_token": reply["refresh_token"], "account": account,
        "connected_at": dt.datetime.now().astimezone().isoformat(timespec="seconds")})
    return account


def connect(home: Path, open_browser=None, timeout_s: float = 300, transport: Http = urllib_http) -> str | None:
    """Open Google's consent page and wait for it to redirect back to a one-shot server on 127.0.0.1."""
    import http.server
    import webbrowser

    result: dict = {}

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802 (http.server API)
            parsed = urllib.parse.urlparse(self.path)
            if parsed.path != "/":
                self.send_response(404)
                self.end_headers()
                return
            query = urllib.parse.parse_qs(parsed.query)
            result.update({k: v[0] for k, v in query.items()})
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            done = "code" in query
            self.wfile.write(("<h2>Chitragupta is connected to Google Calendar.</h2><p>You can close this tab.</p>"
                              if done else "<h2>Google sign-in was cancelled.</h2>").encode())

        def log_message(self, *args):  # keep the code out of logs
            return

    import time

    Handler.timeout = 5  # a stray idle connection can't hold up the real redirect
    server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
    server.timeout = 5
    redirect = f"http://127.0.0.1:{server.server_address[1]}"
    url, verifier, state = auth_url(home, redirect)
    (open_browser or webbrowser.open)(url)
    deadline = time.monotonic() + timeout_s
    try:
        while time.monotonic() < deadline:  # ignore favicon, preconnects and anything without our state
            result.clear()
            server.handle_request()
            if result.get("state") == state and ("code" in result or "error" in result):
                break
    finally:
        server.server_close()
    if result.get("state") != state:
        raise RuntimeError("Google sign-in didn't complete in time")
    if "code" not in result:
        raise RuntimeError(f"Google sign-in cancelled ({result.get('error', 'no code')})")
    return exchange(home, result["code"], verifier, redirect, transport)




def status(home: Path) -> dict:
    found = accounts(home)
    return {"client": (home / CLIENT_FILE).exists(), "connected": bool(found), "account": found[0] if found else None,
            "accounts": found}


REVOKE_URL = "https://oauth2.googleapis.com/revoke"


def disconnect(home: Path, account: str | None = None, http: Http = urllib_http) -> None:
    """Revoke at Google (best effort) and forget one account, or all of them. Spent token files go to the Trash."""
    for email in [account] if account else accounts(home):
        path = _account_file(home, email)
        if not path.exists():
            continue
        try:
            refresh = json.loads(path.read_text(encoding="utf-8")).get("refresh_token", "")
            http("POST", REVOKE_URL, {"Content-Type": "application/x-www-form-urlencoded"},
                 urllib.parse.urlencode({"token": refresh}).encode(), 15)
        except (HttpError, OSError, ValueError):
            pass  # offline or already revoked: forgetting it locally still disconnects
        TRASH.mkdir(exist_ok=True)
        shutil.move(str(path), str(TRASH / f"google-{path.stem}-{dt.datetime.now():%Y%m%d-%H%M%S}.json"))
        selection = _selection(home)
        selection.pop(email, None)
        _save_selection(home, selection)


def _access_token(home: Path, account: str, http: Http) -> str:
    path = _account_file(home, account)
    if not path.exists():
        raise RuntimeError("Google Calendar isn't connected")
    client = _client(home)
    try:
        refresh = json.loads(path.read_text(encoding="utf-8"))["refresh_token"]
    except (ValueError, KeyError):
        raise RuntimeError(f"The saved Google sign-in for {account} is damaged. Reconnect in Settings → Calendar.") from None
    try:
        reply = _post_form(http, {"client_id": client["client_id"], "client_secret": client.get("client_secret", ""),
                                  "refresh_token": refresh, "grant_type": "refresh_token"})
    except HttpError as error:
        if "invalid_grant" in error.body:
            raise RuntimeError(f"Google sign-in for {account} expired or was revoked. Reconnect in Settings → Calendar.") from None
        raise RuntimeError(f"Google token refresh failed ({error.status})") from None
    return reply["access_token"]


# ---- calendars ----------------------------------------------------------------------------------------------------

def _get(http: Http, url: str, access: str) -> dict:
    try:
        return http("GET", url, {"Authorization": f"Bearer {access}"}, None, 30)
    except HttpError as error:
        if error.status == 403 and "insufficient" in error.body.lower():
            raise RuntimeError("This account was connected before Chitragupta could list calendars. "
                               "Reconnect it in Settings → Calendar.") from None
        try:
            message = json.loads(error.body)["error"]["message"]
        except (ValueError, KeyError, TypeError):
            message = error.body[:200]
        raise RuntimeError(f"Google Calendar error {error.status}: {message}") from None


def _selection(home: Path) -> dict:
    path = home / SELECTION_FILE
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def _save_selection(home: Path, selection: dict) -> None:
    tmp = home / (SELECTION_FILE + ".tmp")
    tmp.write_text(json.dumps(selection, indent=1), encoding="utf-8")
    tmp.replace(home / SELECTION_FILE)


def calendars(home: Path, account: str, http: Http = urllib_http, access: str | None = None) -> list[dict]:
    """The account's calendars, with whether each one counts. Until the user chooses, that's the primary
    calendar plus the ones they show in Google Calendar."""
    access = access or _access_token(home, account, http)
    items, token = [], ""
    for _ in range(5):
        url = f"{CALENDAR_LIST_URL}?maxResults=250" + (f"&pageToken={urllib.parse.quote(token)}" if token else "")
        page = _get(http, url, access)
        items += page.get("items", [])
        token = page.get("nextPageToken", "")
        if not token:
            break
    chosen = _selection(home).get(account)
    out = []
    for c in items:
        default = bool(c.get("primary") or c.get("selected"))
        out.append({"id": c["id"], "name": c.get("summaryOverride") or c.get("summary") or c["id"],
                    "color": c.get("backgroundColor"), "primary": bool(c.get("primary")),
                    "enabled": (c["id"] in chosen) if chosen is not None else default})
    return sorted(out, key=lambda c: (not c["primary"], c["name"].lower()))


def select_calendars(home: Path, account: str, calendar_ids: list[str]) -> None:
    if account not in accounts(home):
        raise ValueError(f"{account} isn't connected")
    selection = _selection(home)
    selection[account] = list(dict.fromkeys(calendar_ids))
    _save_selection(home, selection)


def _enabled(home: Path, http: Http) -> list[tuple[str, str, dict]]:
    """(account, access token, calendar) for every calendar that counts, across accounts."""
    out = []
    for account in accounts(home):
        access = _access_token(home, account, http)
        chosen = _selection(home).get(account)
        try:
            listed = calendars(home, account, http, access)  # same defaults Settings shows
        except RuntimeError:
            listed = []  # e.g. connected before calendar listing was allowed: fall back to the primary calendar
        if chosen is None:
            enabled = [c for c in listed if c["enabled"]] or [{"id": "primary", "name": account, "color": None, "primary": True}]
        else:
            known = {c["id"]: c for c in listed}
            enabled = [known.get(c, {"id": c, "name": c, "color": None, "primary": c == "primary"}) for c in chosen]
        out += [(account, access, c) for c in enabled]
    return out


# ---- events -----------------------------------------------------------------------------------------------------

def _meet_url(item: dict) -> str | None:
    if item.get("hangoutLink"):
        return item["hangoutLink"]
    for entry in (item.get("conferenceData") or {}).get("entryPoints", []):
        if entry.get("entryPointType") == "video" and "meet.google.com" in entry.get("uri", ""):
            return entry["uri"]
    return None


def parse_event(item: dict) -> dict:
    """The parts of a Calendar event Chitragupta uses."""
    start, end = item.get("start", {}), item.get("end", {})
    url = _meet_url(item)
    people = [a for a in item.get("attendees", []) if not a.get("self") and not a.get("resource")]
    me = next((a for a in item.get("attendees", []) if a.get("self")), {})
    return {
        "id": item["id"], "series": item.get("recurringEventId") or item["id"],
        "title": " ".join((item.get("summary") or "(no title)").split())[:MAX_TITLE],
        "description": plain_text(item.get("description") or ""),
        "start": start.get("dateTime") or start.get("date"), "end": end.get("dateTime") or end.get("date"),
        "all_day": "dateTime" not in start, "meet_url": url,
        "meet_code": url.rstrip("/").rsplit("/", 1)[-1].split("?")[0] if url else None,
        "attendees": [(a.get("displayName") or a.get("email", "").split("@")[0])[:MAX_NAME] for a in people][:MAX_ATTENDEES],
        "attendee_emails": [a.get("email", "")[:MAX_NAME] for a in people if a.get("email")][:MAX_ATTENDEES],
        "my_response": me.get("responseStatus"),
    }




def _events(http: Http, access: str, calendar_id: str, start: dt.datetime, end: dt.datetime) -> list[dict]:
    items, token = [], ""
    for _ in range(10):
        query = {"timeMin": start.isoformat(), "timeMax": end.isoformat(), "singleEvents": "true",
                 "orderBy": "startTime", "maxResults": "250", "conferenceDataVersion": "1"}
        if token:
            query["pageToken"] = token
        reply = _get(http, f"{CALENDARS_URL}/{urllib.parse.quote(calendar_id, safe='')}/events?{urllib.parse.urlencode(query)}", access)
        items += reply.get("items", [])
        token = reply.get("nextPageToken", "")
        if not token:
            break
    return items


def between(home: Path, start: dt.datetime, end: dt.datetime, http: Http = urllib_http) -> list[dict]:
    """Every event in [start, end) across the calendars that count, sorted by start. An event on several of
    them (an invite you and a shared calendar both have) appears once. Cancelled ones are dropped; declined ones
    are kept, marked by my_response."""
    seen: set = set()
    out = []
    for account, access, calendar in _enabled(home, http):
        for item in _events(http, access, calendar["id"], start, end):
            if item.get("status") == "cancelled":
                continue
            key = (item.get("iCalUID") or item["id"], (item.get("start") or {}).get("dateTime") or (item.get("start") or {}).get("date"))
            if key in seen:
                continue
            seen.add(key)
            out.append({**parse_event(item), "account": account, "calendar": calendar["id"],
                        "calendar_name": calendar["name"], "color": calendar.get("color")})
    return sorted(out, key=lambda e: (e["start"] or ""))


def upcoming(home: Path, now: dt.datetime, hours: float = 24, http: Http = urllib_http) -> list[dict]:
    """From 30 minutes ago through `hours` ahead, minus ones I declined (for the "Record?" prompts)."""
    events = between(home, now - dt.timedelta(minutes=30), now + dt.timedelta(hours=hours), http)
    return [e for e in events if e["my_response"] != "declined"]


# ---- which project ----------------------------------------------------------------------------------------------

def _map(home: Path) -> dict:
    path = home / MAP_FILE
    data = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    return {"series": data.get("series", {}), "titles": data.get("titles", {}), "domains": data.get("domains", {})}


def _domains(emails) -> list[str]:
    return [e.split("@")[-1].lower() for e in emails if "@" in e and e.split("@")[-1].lower() not in PUBLIC_DOMAINS]


def assign(home: Path, event_series: str, title: str, project_path: str, attendee_emails=()) -> None:
    """Remember the user's choice for this series (and title); "" = never ask about it."""
    mapping = _map(home)
    mapping["series"][event_series] = project_path
    mapping["titles"][title.strip().lower()] = project_path
    if project_path:
        counts = mapping["domains"].setdefault(project_path, {})
        for domain in _domains(attendee_emails):
            counts[domain] = counts.get(domain, 0) + 1
    tmp = home / (MAP_FILE + ".tmp")
    tmp.write_text(json.dumps(mapping, indent=1), encoding="utf-8")
    tmp.replace(home / MAP_FILE)


def _guess(event: dict, mapping: dict, projects: dict[str, str]) -> tuple[str | None, str | None]:
    """(project path or "" for ignored, how it was matched)."""
    if event["series"] in mapping["series"]:
        return mapping["series"][event["series"]], "series"
    for path, name in projects.items():
        if re.search(rf"(?<!\w){re.escape(name.lower())}(?!\w)", event["title"].lower()):
            return path, "title"
    votes: Counter = Counter()
    for domain in _domains(event.get("attendee_emails", [])):
        for path, counts in mapping["domains"].items():
            votes[path] += counts.get(domain, 0)
    if votes and votes.most_common(1)[0][1] > 0:
        return votes.most_common(1)[0][0], "attendees"
    return None, None


def with_projects(home: Path, events: list[dict]) -> list[dict]:
    """Each event plus its project guess: project (name), project_path, match, ignored."""
    projects = {str(p.path): p.name for p in load_registry(home)}
    mapping = _map(home)
    out = []
    for event in events:
        path, how = _guess(event, mapping, projects)
        known = path in projects
        out.append({**event, "project_path": path if known else None, "project": projects.get(path) if known else None,
                    "match": how if known else None, "ignored": path == ""})
    return out
