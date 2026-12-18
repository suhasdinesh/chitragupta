"""Speaker labelling for diarized segments using the separate mic track."""

from typing import Sequence

import numpy as np

from chitragupta.audio import SAMPLE_RATE


def _rms(audio: np.ndarray, start: float, end: float) -> float:
    segment = audio[int(start * SAMPLE_RATE) : int(end * SAMPLE_RATE)]
    return float(np.sqrt(np.mean(segment**2))) if len(segment) else 0.0


def label_by_energy(
    spans: Sequence[tuple[float, float, str]],
    me: np.ndarray,
    others: np.ndarray,
) -> list[str]:
    """'Me' where the mic track is louder than the others track, else 'Speaker <id>'."""
    return [
        "Me" if _rms(me, start, end) > _rms(others, start, end) else f"Speaker {speaker_id}"
        for start, end, speaker_id in spans
    ]
