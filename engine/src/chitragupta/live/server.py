"""Local WebSocket server for live mode (127.0.0.1 only).

Protocol (one client, the Mac app):
  text  {"type": "start", "sakshi": "...", "meeting": "...", "title": "...", "attendees": [...]}
  bytes [track byte: 0 = me, 1 = others] + 16 kHz mono int16 little-endian PCM
  text  {"type": "suggest"}            -> suggestion nudges ("anything I missed?")
  text  {"type": "stop"}
Server -> client: {"type": "status", "state": "ready" | "live" | "stopped"}, captions and nudges (see LiveSession).
"""

import asyncio
import json
import logging
from pathlib import Path

import websockets

from chitragupta.live.session import LiveSession, StreamFactory
from chitragupta.live.streams import SarvamRealtimeStream
from chitragupta.meetings import load_project

log = logging.getLogger(__name__)
TRACKS = {0: "me", 1: "others"}
DEFAULT_PORT = 8765


def choose_engine(mode: str, privacy: str, sarvam_key: str | None) -> str:
    """Critical meetings in cloud-ok projects stream to Sarvam (best Hinglish); everything else stays local."""
    return "sarvam" if mode == "critical" and privacy == "cloud-ok" and sarvam_key else "local"


class LiveServer:
    def __init__(self, local: StreamFactory, judge, sarvam_key: str | None = None, warm_local=lambda: None):
        self.judge = judge
        self.sarvam_key = sarvam_key
        self._local = local
        self._warm_local = warm_local

    def streams_for(self, engine: str):
        if engine == "sarvam":
            return lambda track, on_text, prompt: SarvamRealtimeStream(track, self.sarvam_key, on_text, prompt)
        return self._local

    async def open_session(self, sakshi: Path, meeting: Path | None, title: str, attendees, mode: str, emit) -> LiveSession:
        engine = choose_engine(mode, load_project(sakshi).privacy, self.sarvam_key)
        session = LiveSession(sakshi, meeting, title, attendees, self.judge, emit, self.streams_for(engine))
        try:
            await session.connect()
        except Exception as error:  # Sarvam unreachable: fall back to the local engine
            log.warning("Sarvam realtime unavailable (%s); using local transcription", error)
            engine = "local"
            session = LiveSession(sakshi, meeting, title, attendees, self.judge, emit, self._local)
        await emit({"type": "status", "state": "live", "engine": engine})
        return session

    async def handle(self, websocket) -> None:
        session: LiveSession | None = None

        async def emit(event: dict) -> None:
            await websocket.send(json.dumps(event, ensure_ascii=False))

        await emit({"type": "status", "state": "ready"})
        try:
            async for message in websocket:
                if isinstance(message, bytes):
                    if session and message and message[0] in TRACKS:
                        await session.feed(TRACKS[message[0]], message[1:])
                    continue
                command = json.loads(message)
                if command.get("type") == "start":
                    if session:
                        await session.stop()
                    meeting = Path(command["meeting"]) if command.get("meeting") else None
                    session = await self.open_session(Path(command["sakshi"]), meeting, command.get("title", ""),
                                                      command.get("attendees", []), command.get("mode", "assist"), emit)
                elif command.get("type") == "suggest" and session:
                    await session.suggest()
                elif command.get("type") == "stop" and session:
                    await session.stop()
                    session = None
                    await emit({"type": "status", "state": "stopped"})
        except websockets.ConnectionClosed:
            pass
        finally:
            if session:
                await session.stop()

    def warm_up(self) -> None:
        """Load both models before accepting audio, so the first turn isn't slow."""
        self._warm_local()
        self.judge.suggest("", [])

    async def serve(self, port: int = DEFAULT_PORT, should_run=lambda: True) -> None:
        # No keepalive pings: both ends are on this Mac, and a busy GPU (judge + recognizer) can delay a pong past
        # the timeout and drop a healthy connection mid-meeting. The app notices if this process dies.
        async with websockets.serve(self.handle, "127.0.0.1", port, max_size=2**22, ping_interval=None):
            log.info("live server ready on ws://127.0.0.1:%d", port)
            while should_run():
                await asyncio.sleep(2)
