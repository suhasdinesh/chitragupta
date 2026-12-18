import base64
import datetime as dt
import json
import stat
import urllib.parse

import pytest

from chitragupta import gcal
from chitragupta.home import register_project

IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
CLIENT = {"installed": {"client_id": "cid.apps.googleusercontent.com", "client_secret": "csecret"}}


class FakeHttp:
    def __init__(self, *replies):
        self.replies = list(replies)
        self.requests = []

    def __call__(self, method, url, headers, body, timeout_s):
        self.requests.append({"method": method, "url": url, "headers": headers, "body": (body or b"").decode()})
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply


def id_token(email):
    payload = base64.urlsafe_b64encode(json.dumps({"email": email}).encode()).decode().rstrip("=")
    return f"h.{payload}.s"


def setup_client(home):
    (home / gcal.CLIENT_FILE).write_text(json.dumps(CLIENT))


def test_auth_url_uses_pkce_loopback_and_readonly_scope(tmp_path):
    setup_client(tmp_path)
    url, verifier, state = gcal.auth_url(tmp_path, "http://127.0.0.1:5555")
    query = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
    assert query["client_id"] == ["cid.apps.googleusercontent.com"]
    assert query["redirect_uri"] == ["http://127.0.0.1:5555"]
    assert query["code_challenge_method"] == ["S256"] and query["access_type"] == ["offline"]
    assert "https://www.googleapis.com/auth/calendar.events.readonly" in query["scope"][0]
    assert query["state"] == [state] and len(verifier) >= 43
    assert "csecret" not in url


def test_missing_client_file_explains_what_to_do(tmp_path):
    with pytest.raises(RuntimeError, match="google-oauth-client.json"):
        gcal.auth_url(tmp_path, "http://127.0.0.1:1")


def test_exchange_saves_refresh_token_privately(tmp_path):
    setup_client(tmp_path)
    http = FakeHttp({"access_token": "at", "expires_in": 3599, "refresh_token": "rt",
                     "id_token": id_token("suhas@example.com")})
    assert gcal.exchange(tmp_path, "CODE", "VERIFIER", "http://127.0.0.1:5555", http=http) == "suhas@example.com"
    body = urllib.parse.parse_qs(http.requests[0]["body"])
    assert body["grant_type"] == ["authorization_code"] and body["code_verifier"] == ["VERIFIER"]
    token = tmp_path / gcal.ACCOUNTS_DIR / "suhas@example.com.json"
    assert json.loads(token.read_text())["refresh_token"] == "rt"
    assert stat.S_IMODE(token.stat().st_mode) == 0o600
    assert gcal.status(tmp_path) == {"client": True, "connected": True, "account": "suhas@example.com",
                                     "accounts": ["suhas@example.com"]}


def event(**over):
    base = {"id": "e1", "summary": "ORB weekly sync", "status": "confirmed",
            "start": {"dateTime": "2026-11-21T15:00:00+05:30"}, "end": {"dateTime": "2026-11-21T15:30:00+05:30"},
            "hangoutLink": "https://meet.google.com/abc-defg-hij", "description": "Agenda: planner",
            "attendees": [{"email": "suhas@example.com", "self": True, "responseStatus": "accepted"},
                          {"email": "alex@acme.org", "displayName": "Alex Park", "responseStatus": "accepted"}]}
    return {**base, **over}


def connected(home):
    setup_client(home)
    (home / gcal.TOKEN_FILE).write_text(json.dumps({"refresh_token": "rt", "account": "suhas@example.com"}))


def test_upcoming_refreshes_token_and_parses_meet_events(tmp_path):
    connected(tmp_path)
    http = FakeHttp({"access_token": "at2", "expires_in": 3599}, {"items": [{"id": "suhas@example.com", "summary": "Me", "primary": True}]}, {"items": [
        event(),
        event(id="e2", summary="Lunch", hangoutLink=None, start={"date": "2026-11-21"}, end={"date": "2026-11-22"}),
        event(id="e3", summary="Declined one", attendees=[{"email": "suhas@example.com", "self": True,
                                                           "responseStatus": "declined"}]),
        event(id="e4", status="cancelled"),
    ]})
    now = dt.datetime(2026, 11, 21, 9, 0, tzinfo=IST)
    events = gcal.upcoming(tmp_path, now, hours=24, http=http)
    assert sorted(e["id"] for e in events) == ["e1", "e2"]
    first = next(e for e in events if e["id"] == "e1")
    assert first["meet_code"] == "abc-defg-hij" and first["title"] == "ORB weekly sync"
    assert first["attendees"] == ["Alex Park"] and first["start"] == "2026-11-21T15:00:00+05:30"
    lunch = next(e for e in events if e["id"] == "e2")
    assert lunch["all_day"] is True and lunch["meet_code"] is None and first["account"] == "suhas@example.com"
    assert http.requests[2]["headers"]["Authorization"] == "Bearer at2"
    query = urllib.parse.parse_qs(urllib.parse.urlparse(http.requests[2]["url"]).query)
    assert query["singleEvents"] == ["true"] and query["orderBy"] == ["startTime"]


def test_meet_link_from_conference_data_when_no_hangout_link(tmp_path):
    parsed = gcal.parse_event(event(hangoutLink=None, conferenceData={"entryPoints": [
        {"entryPointType": "phone", "uri": "tel:+1"},
        {"entryPointType": "video", "uri": "https://meet.google.com/xyz-abcd-efg"}]}))
    assert parsed["meet_code"] == "xyz-abcd-efg"


def test_expired_sign_in_says_reconnect(tmp_path):
    connected(tmp_path)
    from chitragupta.llm import HttpError

    http = FakeHttp(HttpError(400, '{"error": "invalid_grant"}'))
    with pytest.raises(RuntimeError, match="Reconnect"):
        gcal.upcoming(tmp_path, dt.datetime(2026, 11, 21, tzinfo=IST), http=http)


def test_project_guess_learns_from_assignments(tmp_path):
    acme = tmp_path / "acme"
    acme.mkdir()
    register_project(tmp_path, acme)
    flight = tmp_path / "Flight Ops"
    flight.mkdir()
    register_project(tmp_path, flight)

    by_name = gcal.with_projects(tmp_path, [gcal.parse_event(event(summary="Flight ops review", attendees=[]))])[0]
    assert (by_name["project"], by_name["match"]) == ("Flight Ops", "title")

    unknown = gcal.parse_event(event(summary="Planner deep dive"))
    assert gcal.with_projects(tmp_path, [unknown])[0]["project"] is None

    gcal.assign(tmp_path, event_series="series-1", title="Planner deep dive", project_path=str(acme),
                attendee_emails=["alex@acme.org", "someone@gmail.com"])
    series = {**unknown, "series": "series-1"}
    assert gcal.with_projects(tmp_path, [series])[0]["match"] == "series"
    other = gcal.parse_event(event(id="x", summary="Budget call",
                                   attendees=[{"email": "ravi@acme.org", "displayName": "Ravi"}]))
    guessed = gcal.with_projects(tmp_path, [other])[0]
    assert (guessed["project"], guessed["match"]) == ("acme", "attendees")  # same org domain; gmail ignored

    gcal.assign(tmp_path, event_series="series-2", title="Gym", project_path="")
    gym = gcal.with_projects(tmp_path, [{**unknown, "series": "series-2", "title": "Gym"}])[0]
    assert gym["ignored"] is True  # "don't ask for this one"


def test_disconnect_moves_the_token_to_trash(tmp_path, monkeypatch):
    connected(tmp_path)
    monkeypatch.setattr(gcal, "TRASH", tmp_path / "Trash")
    http = FakeHttp({})
    gcal.disconnect(tmp_path, http=http)
    assert http.requests[0]["url"] == gcal.REVOKE_URL and "token=rt" in http.requests[0]["body"]
    assert not (tmp_path / gcal.TOKEN_FILE).exists() and any((tmp_path / "Trash").iterdir())
    assert gcal.status(tmp_path)["connected"] is False


def test_html_descriptions_become_plain_text():
    assert gcal.plain_text("<p>Agenda:</p><ul><li>Planner &amp; memory</li><li>Next steps</li></ul>") == \
        "Agenda:\nPlanner & memory\nNext steps"
    assert gcal.plain_text("Line one\n\n\nLine two") == "Line one\nLine two"
    assert len(gcal.plain_text("x" * 5000)) == gcal.MAX_DESCRIPTION


def test_title_match_needs_whole_words(tmp_path):
    ai = tmp_path / "AI"
    ai.mkdir()
    register_project(tmp_path, ai)
    assert gcal.with_projects(tmp_path, [gcal.parse_event(event(summary="Email review", attendees=[]))])[0]["project"] is None
    assert gcal.with_projects(tmp_path, [gcal.parse_event(event(summary="AI roadmap", attendees=[]))])[0]["project"] == "AI"


def test_damaged_token_file_says_reconnect(tmp_path):
    setup_client(tmp_path)
    (tmp_path / gcal.TOKEN_FILE).write_text("{}")
    with pytest.raises(RuntimeError, match="Reconnect"):
        gcal.upcoming(tmp_path, dt.datetime(2026, 11, 21, tzinfo=IST), http=FakeHttp())


def test_between_pages_through_and_keeps_declined(tmp_path):
    connected(tmp_path)
    declined = event(id="d1", attendees=[{"email": "suhas@example.com", "self": True, "responseStatus": "declined"}])
    http = FakeHttp({"access_token": "at"}, {"items": [{"id": "suhas@example.com", "summary": "Me", "primary": True}]}, {"items": [event()], "nextPageToken": "p2"},
                    {"items": [declined, event(id="c1", status="cancelled")]})
    start = dt.datetime(2026, 11, 23, tzinfo=IST)
    events = gcal.between(tmp_path, start, start + dt.timedelta(days=7), http=http)
    assert [(e["id"], e["my_response"]) for e in events] == [("e1", "accepted"), ("d1", "declined")]
    assert "pageToken=p2" in http.requests[3]["url"]


def test_old_single_sign_in_is_migrated(tmp_path):
    connected(tmp_path)
    assert gcal.accounts(tmp_path) == ["suhas@example.com"]
    assert not (tmp_path / gcal.TOKEN_FILE).exists()


def add_account(home, email):
    (home / gcal.ACCOUNTS_DIR).mkdir(exist_ok=True)
    (home / gcal.ACCOUNTS_DIR / f"{email}.json").write_text(json.dumps({"refresh_token": f"rt-{email}", "account": email}))


def test_several_accounts_and_chosen_calendars_merge_without_duplicates(tmp_path):
    setup_client(tmp_path)
    add_account(tmp_path, "work@example.com")
    add_account(tmp_path, "me@gmail.com")
    shared = event(id="s1", iCalUID="uid-1", summary="Board sync")
    calendar_list = {"items": [
        {"id": "work@example.com", "summary": "Work", "primary": True, "backgroundColor": "#4285f4"},
        {"id": "team@group.calendar.google.com", "summary": "Team", "selected": True, "backgroundColor": "#0b8043"},
        {"id": "holidays", "summary": "Holidays"}]}
    gcal.select_calendars(tmp_path, "work@example.com", ["work@example.com", "team@group.calendar.google.com"])
    urls = []

    def http(method, url, headers, body, timeout_s):  # answers by URL: account order doesn't matter
        urls.append(url)
        if url == gcal.TOKEN_URL:
            return {"access_token": "g" if "rt-me%40gmail.com" in body.decode() else "w"}
        if url.startswith(gcal.CALENDAR_LIST_URL):
            if headers["Authorization"] == "Bearer g":
                return {"items": [{"id": "me@gmail.com", "summary": "Me", "primary": True}]}
            return calendar_list
        if "/calendars/me%40gmail.com/" in url:
            return {"items": [event(id="g1", iCalUID="uid-g1", summary="Dentist")]}
        if "/calendars/work%40example.com/" in url:
            return {"items": [event(id="w1", iCalUID="uid-w1"), shared]}
        if "/calendars/team%40group.calendar.google.com/" in url:
            return {"items": [shared]}
        raise AssertionError(url)

    start = dt.datetime(2026, 11, 21, tzinfo=IST)
    events = gcal.between(tmp_path, start, start + dt.timedelta(days=1), http=http)
    assert sorted(e["id"] for e in events) == ["g1", "s1", "w1"]  # the shared invite once
    by_id = {e["id"]: e for e in events}
    assert by_id["g1"]["account"] == "me@gmail.com" and by_id["g1"]["calendar"] == "me@gmail.com"
    assert by_id["w1"]["calendar_name"] == "Work" and by_id["w1"]["color"] == "#4285f4"
    assert any("/calendars/team%40group.calendar.google.com/events" in u for u in urls)


def test_calendar_list_defaults_to_primary_and_visible_ones(tmp_path):
    setup_client(tmp_path)
    add_account(tmp_path, "work@example.com")
    http = FakeHttp({"access_token": "w"}, {"items": [
        {"id": "holidays", "summary": "Holidays in India"},
        {"id": "work@example.com", "summary": "Work", "primary": True},
        {"id": "team", "summary": "Team", "selected": True}]})
    found = gcal.calendars(tmp_path, "work@example.com", http=http)
    assert [(c["name"], c["enabled"]) for c in found] == [("Work", True), ("Holidays in India", False), ("Team", True)]
    with pytest.raises(ValueError):
        gcal.select_calendars(tmp_path, "stranger@x.com", ["a"])


def test_disconnect_one_account_keeps_the_other(tmp_path, monkeypatch):
    setup_client(tmp_path)
    monkeypatch.setattr(gcal, "TRASH", tmp_path / "Trash")
    add_account(tmp_path, "work@example.com")
    add_account(tmp_path, "me@gmail.com")
    gcal.disconnect(tmp_path, "me@gmail.com", http=FakeHttp({}))
    assert gcal.accounts(tmp_path) == ["work@example.com"]


def test_unchosen_account_uses_the_same_defaults_settings_shows(tmp_path):
    setup_client(tmp_path)
    add_account(tmp_path, "work@example.com")
    seen = []

    def http(method, url, headers, body, timeout_s):
        seen.append(url)
        if url == gcal.TOKEN_URL:
            return {"access_token": "w"}
        if url.startswith(gcal.CALENDAR_LIST_URL):
            return {"items": [{"id": "work@example.com", "primary": True}, {"id": "holidays", "selected": True},
                              {"id": "hidden"}]}
        return {"items": []}

    start = dt.datetime(2026, 11, 21, tzinfo=IST)
    gcal.between(tmp_path, start, start + dt.timedelta(days=1), http=http)
    fetched = [u for u in seen if "/events?" in u]
    assert len(fetched) == 2 and any("/calendars/holidays/" in u for u in fetched)
