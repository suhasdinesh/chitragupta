"""One live meeting: audio in, captions and nudges out (and logged to the meeting's live.jsonl).

Text arrives from a stream per track (see streams.py) as partials while someone is talking and finals at
sentence/turn end. Partials drive instant related-item recall; finals drive captions and the local LLM's
contradiction check, so nudges land seconds after the words, not after the whole turn.
"""

import asyncio
import datetime as dt
import inspect
import json
import logging
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Awaitable, Callable, Sequence

from chitragupta.ledger import load_ledger
from chitragupta.live.nudges import LiveTurn, Nudge, NudgeEngine
from chitragupta.live.streams import LocalStream, OnText, StreamingTurnStream
from chitragupta.live.turns import SAMPLE_RATE, TurnSegmenter
from chitragupta.meetings import load_project
from chitragupta.stt import glossary_prompt
from chitragupta.transcript import Utterance, drop_echoes

log = logging.getLogger(__name__)

SPEAKERS = {"me": "Me", "others": "Others"}
ECHO_LOOKBACK = 4

Emit = Callable[[dict], Awaitable[None] | None]
StreamFactory = Callable[[str, OnText, str], object]  # (track, on_text, prompt) -> stream with feed/drain/now_s


def real_segmenter(track: str) -> TurnSegmenter:
    """Pipecat's Silero VAD + Smart Turn v3, both local."""
    from pipecat.audio.turn.smart_turn.local_smart_turn_v3 import LocalSmartTurnAnalyzerV3
    from pipecat.audio.vad.silero import SileroVADAnalyzer
    from pipecat.audio.vad.vad_analyzer import VADParams

    vad = SileroVADAnalyzer(sample_rate=SAMPLE_RATE, params=VADParams(stop_secs=0.3))
    vad.set_sample_rate(SAMPLE_RATE)
    turn = LocalSmartTurnAnalyzerV3(sample_rate=SAMPLE_RATE)
    turn.set_sample_rate(SAMPLE_RATE)
    return TurnSegmenter(track, vad, turn, max_turn_s=15.0, min_turn_s=2.5, hold_silence_s=1.2)


def local_streams(transcriber) -> StreamFactory:
    executor = ThreadPoolExecutor(max_workers=1)  # one transcription at a time, off the event loop
    return lambda track, on_text, prompt: LocalStream(track, real_segmenter(track), transcriber, on_text, prompt,
                                                      executor=executor)


def streaming_streams(recognizer) -> StreamFactory:
    """Nemotron: the turn's audio is recognised as it arrives (see StreamingTurnStream)."""
    executor = ThreadPoolExecutor(max_workers=1)  # MLX on one thread, shared by both tracks
    return lambda track, on_text, prompt: StreamingTurnStream(track, real_segmenter(track), recognizer, on_text,
                                                              executor=executor)


class LiveSession:
    def __init__(self, sakshi: Path, meeting: Path | None, title: str, attendees: Sequence[str], judge,
                 emit: Emit, streams: StreamFactory):
        meeting_name = meeting.name if meeting else ""
        project = load_project(sakshi)
        # Earlier meetings only: a meeting shouldn't be nudged about items extracted from itself.
        ledger = [e for e in load_ledger(sakshi).entries if e.meeting != meeting_name]
        self.engine = NudgeEngine(ledger, judge, title=title, attendees=list(attendees))
        prompt = glossary_prompt([*project.vocabulary, *attendees])
        self._emit = emit
        self._judge_executor = ThreadPoolExecutor(max_workers=1)  # the local LLM runs on one thread
        self._judging = False
        self._judge_again = False
        self._log = meeting / "live.jsonl" if meeting else None
        self._recent_others: list[Utterance] = []
        self._streams = {track: streams(track, self._on_text, prompt) for track in SPEAKERS}
        self._tasks: set[asyncio.Task] = set()

    @property
    def now_s(self) -> float:
        return max(stream.now_s for stream in self._streams.values())

    async def connect(self) -> None:
        for stream in self._streams.values():
            if hasattr(stream, "connect"):
                await stream.connect()

    async def feed(self, track: str, pcm: bytes) -> None:
        await self._streams[track].feed(pcm)

    async def suggest(self) -> None:
        loop = asyncio.get_running_loop()
        for nudge in await loop.run_in_executor(self._judge_executor, self.engine.suggest, self.now_s):
            await self._send(self._nudge_event(nudge))

    async def stop(self) -> None:
        for stream in self._streams.values():
            await stream.drain()
        if self._tasks:
            await asyncio.gather(*self._tasks)
        self._judge_executor.shutdown(wait=False)

    async def _on_text(self, track: str, text: str, start_s: float, end_s: float, final: bool) -> None:
        speaker = SPEAKERS[track]
        if not final:
            for nudge in self.engine.on_partial(LiveTurn(speaker, start_s, text)):
                await self._send(self._nudge_event(nudge))
            return
        if self._is_echo(track, text, start_s, end_s):
            return
        await self._send({"type": "caption", "speaker": speaker, "at": round(start_s, 1), "end": round(end_s, 1),
                         "text": text})
        self.engine.add_turn(LiveTurn(speaker, start_s, text))
        if self._judging:  # the running judgement finishes, then one more runs on the latest window
            self._judge_again = True
            return
        self._judging = True
        task = asyncio.create_task(self._judge())
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def _judge(self) -> None:
        """One judgement at a time, always on the newest conversation window; turns that arrive meanwhile are
        folded into the next run instead of queueing up (the local LLM takes 2-4 s)."""
        loop = asyncio.get_running_loop()
        try:
            while True:
                self._judge_again = False
                started = time.monotonic()
                try:
                    nudges = await loop.run_in_executor(self._judge_executor, self.engine.assess)
                    nudges += self.engine.due_unresolved(self.now_s)
                except Exception:  # one bad judgement must not end the live session
                    log.exception("judging the conversation at %.1fs failed", self.now_s)
                    nudges = []
                log.info("judged in %.2fs", time.monotonic() - started)
                for nudge in nudges:
                    await self._send(self._nudge_event(nudge))
                if not self._judge_again:
                    return
        finally:
            self._judging = False

    def _is_echo(self, track: str, text: str, start_s: float, end_s: float) -> bool:
        """Drop my-mic text that just repeats what the others said (speakers, no headphones)."""
        utterance = Utterance(start_s, end_s, SPEAKERS[track], text)
        if track == "others":
            self._recent_others = [*self._recent_others[-ECHO_LOOKBACK:], utterance]
            return False
        return utterance not in drop_echoes([*self._recent_others, utterance])

    @staticmethod
    def _nudge_event(nudge: Nudge) -> dict:
        return {"type": "nudge", "kind": nudge.kind, "text": nudge.text, "entry_id": nudge.entry_id,
                "where": nudge.where, "interrupt": nudge.interrupt, "confidence": nudge.confidence,
                "at": round(nudge.at_s, 1)}

    async def _send(self, event: dict) -> None:
        if self._log:
            with self._log.open("a", encoding="utf-8") as f:
                f.write(json.dumps({**event, "logged_at": dt.datetime.now().isoformat(timespec="seconds")},
                                   ensure_ascii=False) + "\n")
        result = self._emit(event)
        if inspect.isawaitable(result):
            await result
