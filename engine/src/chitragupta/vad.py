"""Speech regions via Pipecat's Silero VAD, run offline over a whole track."""

import asyncio
from typing import Sequence

import numpy as np
from pipecat.audio.vad.silero import SileroVADAnalyzer
from pipecat.audio.vad.vad_analyzer import VADParams, VADState

from chitragupta.audio import SAMPLE_RATE

Span = tuple[float, float]

FRAME = 512  # Silero frame at 16 kHz

# Pipecat's live default stop_secs is 0.2 s; offline, a longer pause tolerance keeps
# sentences together and avoids tiny chunks (each STT pass costs a full 30 s window).
POST_MEETING_VAD = VADParams(stop_secs=0.8)


async def _speech_regions(audio: np.ndarray, params: VADParams) -> list[Span]:
    analyzer = SileroVADAnalyzer(sample_rate=SAMPLE_RATE, params=params)
    analyzer.set_sample_rate(SAMPLE_RATE)
    pcm = (np.clip(audio, -1, 1) * 32767).astype("<i2").tobytes()
    frame_bytes = FRAME * 2
    regions: list[Span] = []
    start: float | None = None
    try:
        for offset in range(0, len(pcm) - frame_bytes + 1, frame_bytes):
            state = await analyzer.analyze_audio(pcm[offset : offset + frame_bytes])
            now = (offset // 2 + FRAME) / SAMPLE_RATE
            if state == VADState.SPEAKING and start is None:
                start = max(0.0, now - params.start_secs)
            elif state == VADState.QUIET and start is not None:
                regions.append((start, max(start, now - params.stop_secs)))
                start = None
        if start is not None:
            regions.append((start, len(audio) / SAMPLE_RATE))
    finally:
        await analyzer.cleanup()
    return regions


def speech_regions(audio: np.ndarray, params: VADParams | None = None) -> list[Span]:
    """Where someone is talking, in seconds. Uses POST_MEETING_VAD unless overridden."""
    return asyncio.run(_speech_regions(audio, params or POST_MEETING_VAD))


def chunk_regions(regions: Sequence[Span], max_len: float = 28.0, merge_gap: float = 0.6) -> list[Span]:
    """Merge regions separated by short pauses, then split anything longer than max_len.

    Whisper-family models take at most 30 s per pass, and each chunk gets its own timestamp.
    """
    merged: list[Span] = []
    for start, end in regions:
        if merged and start - merged[-1][1] <= merge_gap:
            merged[-1] = (merged[-1][0], end)
        else:
            merged.append((start, end))

    chunks: list[Span] = []
    for start, end in merged:
        while end - start > max_len:
            chunks.append((start, start + max_len))
            start += max_len
        chunks.append((start, end))
    return chunks


def pack_regions(regions: Sequence[Span], max_len: float = 28.0) -> list[Span]:
    """Fill ~30 s Whisper windows with as much speech as fits (silences between regions included, so
    timestamps stay on the real timeline). Far fewer passes than one per region."""
    windows: list[Span] = []
    for start, end in regions:
        while end - start > max_len:
            windows.append((start, start + max_len))
            start += max_len
        if windows and end - windows[-1][0] <= max_len:
            windows[-1] = (windows[-1][0], end)
        else:
            windows.append((start, end))
    return windows
