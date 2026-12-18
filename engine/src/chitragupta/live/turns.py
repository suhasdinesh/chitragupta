"""Turn segmentation for live audio: Pipecat's Silero VAD + Smart Turn decide when a speaker has finished."""

from collections import deque
from dataclasses import dataclass
from typing import Protocol

from pipecat.audio.turn.base_turn_analyzer import EndOfTurnState
from pipecat.audio.vad.vad_analyzer import VADState

SAMPLE_RATE = 16_000
FRAME = 512  # Silero's frame at 16 kHz
FRAME_BYTES = FRAME * 2  # int16 mono


class VAD(Protocol):
    async def analyze_audio(self, buffer: bytes) -> VADState: ...


class TurnAnalyzer(Protocol):
    def append_audio(self, buffer: bytes, is_speech: bool) -> EndOfTurnState: ...
    async def analyze_end_of_turn(self): ...
    def clear(self) -> None: ...


@dataclass(frozen=True)
class Turn:
    track: str
    start_s: float
    end_s: float
    pcm: bytes  # int16 little-endian, 16 kHz mono


class TurnSegmenter:
    """Feeds 16 kHz int16 audio through VAD + turn detection and returns finished turns.

    A turn starts when the VAD confirms speech (with a little pre-roll so the first word isn't clipped) and
    ends when Smart Turn says the speaker is done at a pause, when silence outlasts its stop_secs, or when
    the turn reaches max_turn_s (long monologues are split so captions and nudges keep flowing).

    Smart Turn calls a turn done at almost every breath in conversational speech, so a turn shorter than
    min_turn_s is held open and merged with the next phrase; it still ends after hold_silence_s of quiet.
    Fragments like "in the" give the transcriber no context and invite hallucinated fillers.
    """

    def __init__(self, track: str, vad: VAD, turn: TurnAnalyzer, pre_roll_frames: int = 10, max_turn_s: float = 25.0,
                 min_turn_s: float = 0.0, hold_silence_s: float = 0.0):
        self.track = track
        self._vad = vad
        self._turn = turn
        self._pre_roll: deque[bytes] = deque(maxlen=max(pre_roll_frames, 1))
        self._pre_roll_frames = pre_roll_frames
        self._max_frames = int(max_turn_s * SAMPLE_RATE / FRAME)
        self._min_frames = int(min_turn_s * SAMPLE_RATE / FRAME)
        self._hold_frames = int(hold_silence_s * SAMPLE_RATE / FRAME)
        self._quiet_frames = 0
        self._pending = b""
        self._frames_seen = 0
        self._buffer: list[bytes] = []
        self._start_s = 0.0
        self._was_speaking = False

    @property
    def now_s(self) -> float:
        return self._frames_seen * FRAME / SAMPLE_RATE

    async def feed(self, pcm: bytes) -> list[Turn]:
        self._pending += pcm
        turns: list[Turn] = []
        while len(self._pending) >= FRAME_BYTES:
            chunk, self._pending = self._pending[:FRAME_BYTES], self._pending[FRAME_BYTES:]
            turn = await self._process(chunk)
            if turn:
                turns.append(turn)
        return turns

    @property
    def in_turn(self) -> bool:
        return bool(self._buffer)

    def current(self) -> Turn | None:
        """The turn so far (for partial transcripts while the speaker is still talking)."""
        return Turn(self.track, self._start_s, self.now_s, b"".join(self._buffer)) if self._buffer else None

    def flush(self) -> Turn | None:
        """The unfinished turn, if any (e.g. when the meeting stops mid-sentence)."""
        return self._finish() if self._buffer else None

    async def _process(self, chunk: bytes) -> Turn | None:
        state = await self._vad.analyze_audio(chunk)
        speaking = state == VADState.SPEAKING
        frame_start = self.now_s
        self._frames_seen += 1
        end_state = self._turn.append_audio(chunk, speaking)

        finished = None
        if not self._buffer:
            if speaking:
                pre = list(self._pre_roll)[-self._pre_roll_frames:] if self._pre_roll_frames else []
                self._buffer = [*pre, chunk]
                self._start_s = max(0.0, frame_start - len(pre) * FRAME / SAMPLE_RATE)
        elif self._was_speaking and not speaking and self._long_enough and await self._smart_says_done():
            finished = self._finish()
        else:
            self._buffer.append(chunk)
            self._quiet_frames = 0 if speaking else self._quiet_frames + 1
            held_too_long = self._hold_frames and self._quiet_frames >= self._hold_frames
            if (end_state == EndOfTurnState.COMPLETE and self._long_enough) or held_too_long \
                    or len(self._buffer) >= self._max_frames:
                self._turn.clear()
                finished = self._finish()

        self._pre_roll.append(chunk)
        self._was_speaking = speaking
        return finished

    @property
    def _long_enough(self) -> bool:
        return len(self._buffer) >= self._min_frames

    async def _smart_says_done(self) -> bool:
        state, _ = await self._turn.analyze_end_of_turn()
        return state == EndOfTurnState.COMPLETE

    def _finish(self) -> Turn:
        turn = Turn(self.track, self._start_s, self.now_s, b"".join(self._buffer))
        self._buffer = []
        self._quiet_frames = 0
        return turn
