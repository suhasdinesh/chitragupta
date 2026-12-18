"""After-meeting transcription on Linux: the same Hinglish Apex model (a Whisper large-v3-turbo fine-tune) run with
faster-whisper (CTranslate2), on an NVIDIA GPU when there is one, else on the CPU. Same interface as
stt.ApexTranscriber, so the worker doesn't care which one it has.

The model folder is the CTranslate2 conversion that setup_linux makes (model.bin + tokenizer/config files).
"""

import logging
import os
import time
from pathlib import Path
from typing import Sequence

import numpy as np

from chitragupta.audio import SAMPLE_RATE
from chitragupta.stt import group_words

log = logging.getLogger(__name__)
CT2_WEIGHTS = "model.bin"


def pick_device() -> tuple[str, str]:
    """(device, compute_type): CUDA in float16 when a GPU is usable, else CPU in int8 (about 4x lighter)."""
    try:
        import ctranslate2

        if ctranslate2.get_cuda_device_count() > 0:
            return "cuda", "float16"
    except Exception:  # no CUDA runtime: fine, use the CPU
        pass
    return "cpu", "int8"


class FasterWhisperTranscriber:
    """Hinglish Apex via faster-whisper. The model loads on first use and stays loaded."""

    def __init__(self, model_path: str, single_pass: bool = False, model=None):
        if model is None and (not model_path or not (Path(model_path).expanduser() / CT2_WEIGHTS).exists()):
            raise FileNotFoundError(f"Apex model not found at '{model_path}' (set apex_model_path in config.toml)")
        self.model_path = str(Path(model_path).expanduser()) if model_path else ""
        self.temperature = [0.0] if single_pass else [0.0, 0.4]
        self._model = model

    @property
    def model(self):
        if self._model is None:
            from faster_whisper import WhisperModel

            device, compute_type = pick_device()
            threads = max(1, (os.cpu_count() or 4) - 1)
            log.info("loading Apex on %s (%s)", device, compute_type)
            self._model = WhisperModel(self.model_path, device=device, compute_type=compute_type,
                                       cpu_threads=threads if device == "cpu" else 0)
        return self._model

    def _decode(self, segment: np.ndarray, prompt: str, words: bool):
        segments, _info = self.model.transcribe(
            segment.astype(np.float32), language=None, initial_prompt=prompt or None,
            condition_on_previous_text=False, temperature=self.temperature, word_timestamps=words,
            vad_filter=False, beam_size=5,
        )
        return list(segments)

    def transcribe(self, audio: np.ndarray, chunks: Sequence[tuple[float, float]], prompt: str) -> list[tuple[float, float, str]]:
        results = []
        for start, end in chunks:
            segment = audio[int(start * SAMPLE_RATE): int(end * SAMPLE_RATE)]
            text = " ".join(s.text.strip() for s in self._decode(segment, prompt, words=False))
            results.append((start, end, text))
        return results

    def transcribe_packed(self, audio: np.ndarray, windows: Sequence[tuple[float, float]], prompt: str,
                          on_window=None) -> list[tuple[float, float, str]]:
        """One pass per ~28 s window with word timings, regrouped into timestamped sentences."""
        utterances = []
        started = time.monotonic()
        for index, (start, end) in enumerate(windows, 1):
            segment = audio[int(start * SAMPLE_RATE): int(end * SAMPLE_RATE)]
            decoded = self._decode(segment, prompt, words=True)
            words = [(w.start, w.end, w.word) for s in decoded for w in (s.words or [])]
            if words:
                utterances += group_words(words, offset=start)
            else:
                text = " ".join(s.text.strip() for s in decoded).strip()
                if text:
                    utterances.append((start, end, text))
            if index % 10 == 0 or index == len(windows):
                log.info("transcribed window %d of %d (%.0f s of audio so far, %.0f s elapsed)",
                         index, len(windows), end, time.monotonic() - started)
            if on_window:
                on_window(index, len(windows), list(utterances))
        return utterances
