"""Live transcription streams: text arrives as partials (while someone talks) and finals (sentence/turn end).

- LocalStream: Pipecat VAD + Smart Turn segment the audio; a fast local model (Moonshine, the fallback) transcribes the
  turn so far every `partial_every_s` and the whole turn when it ends. Private and free; English-focused.
- StreamingTurnStream: the same VAD + Smart Turn segmentation, but a streaming recognizer (Nemotron) is fed the
  turn's audio as it arrives, so captions grow word by word and the final lands ~0.2 s after the turn ends,
  however long the turn was. Local, Hinglish.
- SarvamRealtimeStream: Sarvam's realtime websocket (saaras v3 realtime, codemix) with server-side VAD,
  partial and final transcripts, and the project glossary as a prompt. Best for Hinglish.
"""

import asyncio
import base64
import json
import logging
from concurrent.futures import ThreadPoolExecutor
from typing import Awaitable, Callable
from urllib.parse import urlencode

import numpy as np

from chitragupta.live.turns import SAMPLE_RATE, Turn

log = logging.getLogger(__name__)

OnText = Callable[[str, str, float, float, bool], Awaitable[None]]  # track, text, start_s, end_s, final
MIN_AUDIO_S = 0.4

# What Whisper-family models say on noise, breaths and clipped audio. Dropped only from short audio,
# where a real "thank you" is unlikely to be the whole utterance.
HALLUCINATIONS = {"you", "thank you", "thanks for watching", "thank you for watching", "bye", "so"}
HALLUCINATION_MAX_S = 2.5


def is_hallucination(text: str, duration_s: float) -> bool:
    words = "".join(ch for ch in text.lower() if ch.isalnum() or ch.isspace()).split()
    return duration_s < HALLUCINATION_MAX_S and " ".join(words) in HALLUCINATIONS


def _to_float(pcm: bytes) -> np.ndarray:
    return np.frombuffer(pcm, dtype="<i2").astype(np.float32) / 32768.0


class LocalStream:
    def __init__(self, track: str, segmenter, transcriber, on_text: OnText, prompt: str = "",
                 partial_every_s: float = 1.5, executor: ThreadPoolExecutor | None = None):
        self.track = track
        self._segmenter = segmenter
        self._transcriber = transcriber
        self._on_text = on_text
        self._prompt = prompt
        self._partial_every_s = partial_every_s
        self._executor = executor or ThreadPoolExecutor(max_workers=1)
        self._last_partial_at = 0.0
        self._partial_task: asyncio.Task | None = None
        self._finals: list[asyncio.Task] = []

    @property
    def now_s(self) -> float:
        return self._segmenter.now_s

    async def feed(self, pcm: bytes) -> None:
        for turn in await self._segmenter.feed(pcm):
            self._last_partial_at = 0.0
            self._finals.append(asyncio.create_task(self._emit(turn, final=True)))
        current = self._segmenter.current() if self._segmenter.in_turn else None
        idle = self._partial_task is None or self._partial_task.done()
        if current and idle and current.end_s - current.start_s - self._last_partial_at >= self._partial_every_s:
            self._last_partial_at = current.end_s - current.start_s
            self._partial_task = asyncio.create_task(self._emit(current, final=False))

    async def drain(self) -> None:
        if (turn := self._segmenter.flush()) is not None:
            self._finals.append(asyncio.create_task(self._emit(turn, final=True)))
        await asyncio.gather(*self._finals, *([self._partial_task] if self._partial_task else []))

    async def _emit(self, turn: Turn, final: bool) -> None:
        audio = _to_float(turn.pcm)
        duration = len(audio) / SAMPLE_RATE
        if duration < MIN_AUDIO_S:
            return
        loop = asyncio.get_running_loop()
        try:
            pieces = await loop.run_in_executor(self._executor, self._transcriber.transcribe, audio, [(0.0, duration)], self._prompt)
        except Exception:
            log.exception("%s transcription failed", self.track)
            return
        text = " ".join(t for _, _, t in pieces).strip()
        if any(ch.isalnum() for ch in text) and not is_hallucination(text, duration):
            await self._on_text(self.track, text, turn.start_s, turn.end_s, final)


class StreamingTurnStream:
    """Turns from the segmenter; text from a streaming recognizer (see stt.NemotronStreamer) fed incrementally.

    recognizer.open() starts a turn; turn.push(samples) returns newly recognised text; turn.finish() flushes.
    All recognizer calls run on one executor thread (MLX), shared by both tracks.
    """

    def __init__(self, track: str, segmenter, recognizer, on_text: OnText, partial_every_s: float = 0.5,
                 executor: ThreadPoolExecutor | None = None):
        self.track = track
        self._segmenter = segmenter
        self._recognizer = recognizer
        self._on_text = on_text
        self._partial_every_s = partial_every_s
        self._executor = executor or ThreadPoolExecutor(max_workers=1)
        self._turn = None
        self._fed = 0
        self._text = ""
        self._partial_at = 0.0

    @property
    def now_s(self) -> float:
        return self._segmenter.now_s

    async def feed(self, pcm: bytes) -> None:
        for turn in await self._segmenter.feed(pcm):
            await self._finish(turn)
        if self._segmenter.in_turn and (current := self._segmenter.current()) is not None:
            try:
                grew = await self._push(current)
            except Exception:  # one bad chunk must not end the live session; the turn restarts
                log.exception("%s streaming transcription failed", self.track)
                self._turn = None
                return
            if grew:
                await self._maybe_partial(current)

    async def drain(self) -> None:
        if (turn := self._segmenter.flush()) is not None:
            await self._finish(turn)

    async def _run(self, fn, *args):
        return await asyncio.get_running_loop().run_in_executor(self._executor, fn, *args)

    async def _push(self, turn: Turn) -> bool:
        """Feed the turn's audio not yet sent; True if new text was recognised."""
        if self._turn is None:
            self._turn, self._fed, self._text, self._partial_at = await self._run(self._recognizer.open), 0, "", 0.0
        new = turn.pcm[self._fed:]
        self._fed = len(turn.pcm)
        if not new:
            return False
        delta = await self._run(self._turn.push, _to_float(new))
        self._text += delta
        return bool(delta)

    async def _maybe_partial(self, turn: Turn) -> None:
        elapsed = turn.end_s - turn.start_s
        text = self._text.strip()
        if elapsed - self._partial_at >= self._partial_every_s and any(ch.isalnum() for ch in text):
            self._partial_at = elapsed
            await self._on_text(self.track, text, turn.start_s, turn.end_s, False)

    async def _finish(self, turn: Turn) -> None:
        try:
            await self._push(turn)
            tail = await self._run(self._turn.finish)
        except Exception:
            log.exception("%s streaming transcription failed", self.track)
            self._turn = None
            return
        text = (self._text + tail).strip()
        self._turn = None
        duration = len(turn.pcm) / 2 / SAMPLE_RATE
        if any(ch.isalnum() for ch in text) and not is_hallucination(text, duration):
            await self._on_text(self.track, text, turn.start_s, turn.end_s, True)


def sarvam_event_text(message: dict) -> tuple[str, bool] | None:
    """(text, is_final) for a transcript event, else None."""
    event = message.get("event")
    if event not in {"transcript.partial", "transcript.final"}:
        return None
    text = (message.get("text") or "").strip()
    return (text, event == "transcript.final") if text else None


class SarvamRealtimeStream:
    BASE_URL = "wss://api.sarvam.ai/speech-to-text-realtime/ws"
    MODEL = "saaras:v3-realtime"

    # Roman script throughout (codemix can write English words in Devanagari, which breaks ledger matching),
    # and short end-of-speech silence so finals arrive per sentence rather than per long monologue.
    MODE = "translit"
    SILENCE_MS = 500
    KEEPALIVE_S = 20  # Sarvam closes a stream after 60 s without audio (e.g. the unused track in person)

    def __init__(self, track: str, api_key: str, on_text: OnText, prompt: str = "", language: str = "hi-IN"):
        self.track = track
        self._api_key = api_key
        self._on_text = on_text
        self._prompt = prompt
        self._language = language
        self._socket = None
        self._receiver: asyncio.Task | None = None
        self._keepalive: asyncio.Task | None = None
        self._last_send = 0.0
        self._sent_bytes = 0
        self._utterance_start = 0.0

    @property
    def now_s(self) -> float:
        return self._sent_bytes / 2 / SAMPLE_RATE

    @classmethod
    def url(cls, prompt: str = "", language: str = "hi-IN") -> str:
        params = {
            "language_code": language, "stream_type": "fast", "endpointing": "vad", "encoding": "linear16",
            "sample_rate": SAMPLE_RATE, "model": cls.MODEL, "mode": cls.MODE, "return_timestamps": "false",
            "silence_duration_ms": cls.SILENCE_MS,
        }
        if prompt:
            params["prompt"] = prompt
        return f"{cls.BASE_URL}?{urlencode(params)}"

    @staticmethod
    def audio_message(pcm: bytes) -> str:
        return json.dumps({"event": "audio_input", "audio": base64.b64encode(pcm).decode("ascii")})

    async def connect(self) -> None:
        import websockets

        self._socket = await websockets.connect(self.url(self._prompt, self._language),
                                                additional_headers={"API-SUBSCRIPTION-KEY": self._api_key},
                                                max_size=2**22)
        self._receiver = asyncio.create_task(self._receive())
        self._keepalive = asyncio.create_task(self._ping_while_idle())

    async def feed(self, pcm: bytes) -> None:
        if self._socket is None:
            return
        await self._socket.send(self.audio_message(pcm))
        self._sent_bytes += len(pcm)
        self._last_send = asyncio.get_running_loop().time()

    async def _ping_while_idle(self) -> None:
        loop = asyncio.get_running_loop()
        self._last_send = loop.time()
        while self._socket is not None:
            await asyncio.sleep(self.KEEPALIVE_S / 2)
            if self._socket is not None and loop.time() - self._last_send >= self.KEEPALIVE_S:
                try:
                    await self._socket.send(json.dumps({"event": "ping"}))
                    self._last_send = loop.time()
                except Exception:
                    return

    async def drain(self) -> None:
        if self._socket is None:
            return
        if self._keepalive:
            self._keepalive.cancel()
        try:
            await self._socket.send(json.dumps({"event": "end"}))
            await asyncio.wait_for(self._receiver, timeout=5)
        except (asyncio.TimeoutError, Exception):
            pass
        await self._socket.close()
        self._socket = None

    async def _receive(self) -> None:
        try:
            async for raw in self._socket:
                await self._handle(json.loads(raw))
        except Exception as error:  # connection closed or server error: captions stop, the recording continues
            log.warning("%s Sarvam stream ended: %s", self.track, error)

    async def _handle(self, message: dict) -> None:
        if message.get("event") == "vad.speech_start":
            self._utterance_start = self.now_s
        if message.get("event") == "error":
            log.error("Sarvam realtime error: %s", message)
        parsed = sarvam_event_text(message)
        if parsed:
            text, final = parsed
            await self._on_text(self.track, text, self._utterance_start, self.now_s, final)
