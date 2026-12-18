import asyncio
import json

from chitragupta.home import register_project
from chitragupta.ledger import apply_extraction
from chitragupta.live.session import LiveSession


class ScriptedStream:
    """Each feed() emits the next scripted (text, final) event at the stream's clock."""

    def __init__(self, track, on_text, prompt, script):
        self.track = track
        self.on_text = on_text
        self.script = list(script)
        self.now_s = 0.0

    async def feed(self, pcm):
        start = self.now_s
        self.now_s += 2.0
        if self.script:
            text, final = self.script.pop(0)
            await self.on_text(self.track, text, start, self.now_s, final)

    async def drain(self):
        pass


def streams(scripts):
    return lambda track, on_text, prompt: ScriptedStream(track, on_text, prompt, scripts.get(track, []))


class Judge:
    def assess(self, recent, candidates):
        if "Ravi Menon" in recent.splitlines()[-1]:
            return {"related_id": "A-001", "contradicts": False, "message": "", "confidence": 0.9}
        if "six weeks" in recent:
            return {"related_id": "D-001", "contradicts": True, "message": "Discovery was capped at one month",
                    "confidence": 0.95}
        return None

    def suggest(self, transcript, open_items):
        return ["Ask who owns Q-001"]


def project(tmp_path):
    (tmp_path / "repo").mkdir()
    sakshi = register_project(tmp_path, tmp_path / "repo").sakshi
    apply_extraction(sakshi, "2026-10-01-1334", {"new_entries": [
        {"type": "decision", "statement": "Discovery phase is capped at one month.", "speaker": "Speaker 4",
         "speaker_name": "Mohan", "timestamp": "39:07", "quote": "no more than one month", "owner": None, "due": None},
        {"type": "action", "statement": "Meet Ravi Menon to break down the ORB boxes in detail.", "speaker": "Speaker 4",
         "speaker_name": "Mohan", "timestamp": "33:12", "quote": "why not Ravi Menon", "owner": "Suhas", "due": "2026-10-05"},
    ], "updates": [], "conflicts": []})
    meeting = sakshi / "meetings" / "2026-10-08-1000-sync"
    meeting.mkdir(parents=True)
    return sakshi, meeting


def run(tmp_path, scripts, feeds):
    sakshi, meeting = project(tmp_path)
    events = []

    async def go():
        session = LiveSession(sakshi, meeting, "Weekly sync", [], Judge(), emit=events.append, streams=streams(scripts))
        for track in feeds:
            await session.feed(track, b"\x00\x00")
        await session.suggest()
        await session.stop()

    asyncio.run(go())
    return events, meeting


def test_finals_caption_then_one_judgement_covers_the_latest_window(tmp_path):
    events, meeting = run(tmp_path, {"others": [
        ("Ravi Menon will break down the ORB boxes", False),            # partial: no caption, no nudge
        ("Ravi Menon will break down the ORB boxes in detail", True),
        ("The discovery phase will take six weeks", True),
    ]}, ["others"] * 3)
    kinds = [(e["type"], e.get("kind")) for e in events]
    assert kinds[0] == ("caption", None)
    # both captions arrived before the judge ran: one judgement on the newest window, not a queue of two
    assert ("nudge", "recall") not in kinds
    assert [e["text"] for e in events if e["type"] == "caption"] == [
        "Ravi Menon will break down the ORB boxes in detail", "The discovery phase will take six weeks"]
    alert = next(e for e in events if e.get("kind") == "contradiction")
    assert alert["entry_id"] == "D-001" and alert["interrupt"] and alert["where"] == "2026-10-01-1334 39:07"
    assert len((meeting / "live.jsonl").read_text().splitlines()) == len(events)


def test_my_mic_echo_of_others_is_dropped(tmp_path):
    events, _ = run(tmp_path, {
        "others": [("we will ship the pilot in March for sure", True)],
        "me": [("we will ship the pilot in March", True)],
    }, ["others", "me"])
    assert [e["speaker"] for e in events if e["type"] == "caption"] == ["Others"]


def test_suggestions_on_demand(tmp_path):
    events, _ = run(tmp_path, {}, [])
    assert [e["text"] for e in events if e.get("kind") == "suggestion"] == ["Ask who owns Q-001"]
    assert json.dumps(events)  # events are JSON-serializable for the websocket
