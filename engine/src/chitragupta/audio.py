"""Loading, aligning, mixing and compressing meeting tracks (16 kHz mono)."""

import subprocess
from pathlib import Path
from typing import Mapping, Sequence

import numpy as np
import soundfile as sf

SAMPLE_RATE = 16_000


def _decode_with_ffmpeg(path: Path) -> np.ndarray:
    """Fallback for files whose header was never finalised (app killed mid-recording)."""
    raw = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", str(path), "-ac", "1", "-ar", str(SAMPLE_RATE), "-f", "f32le", "-"],
        check=True,
        capture_output=True,
    ).stdout
    return np.frombuffer(raw, dtype="<f4").copy()


def load_track(path: Path) -> np.ndarray:
    try:
        audio, rate = sf.read(path, dtype="float32", always_2d=True)
    except sf.LibsndfileError:
        return _decode_with_ffmpeg(path)
    if rate != SAMPLE_RATE:
        raise ValueError(f"{path.name}: expected {SAMPLE_RATE} Hz, got {rate}")
    return audio.mean(axis=1)


def align_tracks(tracks: Mapping[str, tuple[np.ndarray, float]]) -> dict[str, np.ndarray]:
    """Pad each track by its start offset (seconds) so all share one timeline and length."""
    shifted = {
        name: np.concatenate([np.zeros(round(offset * SAMPLE_RATE), dtype=np.float32), audio])
        for name, (audio, offset) in tracks.items()
    }
    length = max((len(a) for a in shifted.values()), default=0)
    return {name: np.pad(a, (0, length - len(a))) for name, a in shifted.items()}


def mix(tracks: Sequence[np.ndarray]) -> np.ndarray:
    return np.clip(np.mean(np.stack(tracks), axis=0), -1.0, 1.0).astype(np.float32)


def write_flac(path: Path, audio: np.ndarray) -> Path:
    sf.write(path, audio, SAMPLE_RATE, format="FLAC", subtype="PCM_16")
    return path


def compress_to_flac(path: Path) -> Path:
    """Replace a recorded CAF/WAV track with a lossless FLAC next to it."""
    target = path.with_suffix(".flac")
    write_flac(target, load_track(path))
    path.unlink()
    return target
