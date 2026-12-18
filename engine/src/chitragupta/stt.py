"""STT backends: local Hinglish Apex (MLX), and the cloud batch transcribers Sarvam and Deepgram."""

import json
import logging
import tempfile
import time
from pathlib import Path
from typing import Protocol, Sequence

import numpy as np

from chitragupta.audio import SAMPLE_RATE

Span = tuple[float, float]
MAX_KEYTERMS = 50
DEEPGRAM_API = "https://api.deepgram.com/v1/listen"
# Nova-3 multilingual, pre-recorded, pay-as-you-go (Oct 2026 listings; check deepgram.com/pricing).
DEEPGRAM_USD_PER_MIN = 0.0052
DEEPGRAM_MAX_KEYTERMS = 100


log = logging.getLogger(__name__)


class LocalTranscriber(Protocol):
    def transcribe(self, audio: np.ndarray, chunks: Sequence[Span], prompt: str) -> list[tuple[float, float, str]]: ...


class BatchTranscriber(Protocol):
    def transcribe_file(self, path: Path, keyterms: Sequence[str], diarize: bool) -> list[tuple[float, float, str, str]]: ...


def glossary_prompt(glossary: Sequence[str]) -> str:
    return f"Glossary: {', '.join(glossary)}." if glossary else ""


SENTENCE_PAUSE_S = 0.8
# With a glossary prompt, Apex fills the silent tail of a window with literal "nan" tokens.
ARTIFACT_WORDS = {"nan"}


def _is_artifact(word: str) -> bool:
    return word.strip().strip(".,!?").lower() in ARTIFACT_WORDS


def group_words(words: Sequence[tuple[float, float, str]], offset: float = 0.0) -> list[tuple[float, float, str]]:
    """Regroup word timings into sentence-sized utterances: split at sentence punctuation or a pause."""
    groups: list[list[tuple[float, float, str]]] = []
    for word in words:
        if _is_artifact(word[2]):
            continue
        if groups:
            previous = groups[-1][-1]
            if previous[2].rstrip().endswith((".", "?", "!")) or word[0] - previous[1] > SENTENCE_PAUSE_S:
                groups.append([word])
                continue
            groups[-1].append(word)
        else:
            groups.append([word])
    return [(round(g[0][0] + offset, 2), round(g[-1][1] + offset, 2), " ".join(w[2].strip() for w in g).strip())
            for g in groups if any(w[2].strip() for w in g)]


MLX_CACHE_LIMIT = 1 << 30  # 1 GB


def limit_mlx_cache() -> None:
    """MLX keeps freed GPU buffers in a cache that by default may grow to most of RAM. Over a long meeting that cache
    reached 12 GB on a 16 GB Mac (7 Oct 2026), pushing everything into swap and slowing transcription several-fold."""
    import mlx.core as mx

    mx.set_cache_limit(MLX_CACHE_LIMIT)


class ApexTranscriber:
    """Hinglish Apex (Whisper large-v3-turbo fine-tune) via mlx-whisper, one call per VAD chunk."""

    def __init__(self, model_path: str, single_pass: bool = False):
        if not model_path or not Path(model_path).expanduser().exists():
            raise FileNotFoundError(f"Apex model not found at '{model_path}' (set apex_model_path in config.toml)")
        self.model_path = str(Path(model_path).expanduser())
        # Live mode decodes once (no temperature fallback): a little less accurate, several times faster on
        # short noisy turns. The after-meeting pass keeps the fallback for accuracy.
        # Two attempts at most: unlimited fallback re-decodes noisy, near-silent mic audio up to six times.
        self.temperature = (0.0,) if single_pass else (0.0, 0.4)

    def transcribe(self, audio: np.ndarray, chunks: Sequence[Span], prompt: str) -> list[tuple[float, float, str]]:
        import mlx_whisper  # imported lazily: loading MLX is slow and tests never need it

        results = []
        for start, end in chunks:
            segment = audio[int(start * SAMPLE_RATE) : int(end * SAMPLE_RATE)]
            output = mlx_whisper.transcribe(
                segment,
                path_or_hf_repo=self.model_path,
                initial_prompt=prompt or None,
                condition_on_previous_text=False,
                temperature=self.temperature,
                verbose=None,
            )
            text = " ".join(s["text"].strip() for s in output["segments"])
            results.append((start, end, text))
        return results

    def transcribe_packed(self, audio: np.ndarray, windows: Sequence[Span], prompt: str,
                          on_window=None) -> list[tuple[float, float, str]]:
        """One pass per ~28 s window with word timings, regrouped into timestamped sentences."""
        import mlx.core as mx
        import mlx_whisper

        limit_mlx_cache()
        utterances = []
        started = time.monotonic()
        for index, (start, end) in enumerate(windows, 1):
            segment = audio[int(start * SAMPLE_RATE) : int(end * SAMPLE_RATE)]
            output = mlx_whisper.transcribe(
                segment, path_or_hf_repo=self.model_path, initial_prompt=prompt or None,
                condition_on_previous_text=False, temperature=self.temperature, word_timestamps=True, verbose=None,
            )
            words = [(w["start"], w["end"], w["word"]) for s in output["segments"] for w in s.get("words", [])]
            if words:
                utterances += group_words(words, offset=start)
            else:  # no word timings: keep the window's text at its own timestamps
                text = " ".join(s["text"].strip() for s in output["segments"]).strip()
                if text:
                    utterances.append((start, end, text))
            mx.clear_cache()  # freed buffers go back to macOS, not into MLX's cache
            if index % 10 == 0 or index == len(windows):
                log.info("transcribed window %d of %d (%.0f s of audio so far, %.0f s elapsed)",
                         index, len(windows), end, time.monotonic() - started)
            if on_window:  # progress and a growing partial transcript for the app
                on_window(index, len(windows), list(utterances))
        return utterances


class SarvamTranscriber:
    """Sarvam batch STT (saaras v4, codemix) with diarization."""

    name = "sarvam"

    @staticmethod
    def estimate_inr(duration_s: float, diarize: bool) -> float:
        from chitragupta.budget import estimate_cost_inr

        return estimate_cost_inr(duration_s, diarize)

    def __init__(self, api_key: str, model: str = "saaras:v4", mode: str = "codemix", language: str = "hi-IN"):
        from sarvamai import SarvamAI

        self.client = SarvamAI(api_subscription_key=api_key)
        self.model = model
        self.mode = mode
        self.language = language

    def transcribe_file(self, path: Path, keyterms: Sequence[str], diarize: bool) -> list[tuple[float, float, str, str]]:
        job = self.client.speech_to_text_job.create_job(
            model=self.model,
            mode=self.mode,
            language_code=self.language,
            with_diarization=diarize,
            with_timestamps=True,
            keyterms=list(keyterms)[:MAX_KEYTERMS] or None,
        )
        job.upload_files(file_paths=[str(path)])
        job.start()
        job.wait_until_complete(poll_interval=10, timeout=7200)
        status = job.get_status()
        if status.failed_files_count or not status.successful_files_count:
            raise RuntimeError(f"Sarvam job {status.job_id} failed: {status.error_message or status.job_details}")

        with tempfile.TemporaryDirectory() as tmp:
            job.download_outputs(output_dir=tmp)
            outputs = list(Path(tmp).glob("*.json"))
            if not outputs:
                raise RuntimeError(f"Sarvam job {status.job_id} produced no output")
            result = json.loads(outputs[0].read_text(encoding="utf-8"))

        return parse_sarvam(result)


def parse_sarvam(result: dict) -> list[tuple[float, float, str, str]]:
    """Sarvam's batch output: diarized entries when diarization was on, else the timestamped chunks
    (timestamps.words / start_time_seconds / end_time_seconds), all as speaker "0"."""
    entries = (result.get("diarized_transcript") or {}).get("entries") or []
    if entries:
        return [(float(e["start_time_seconds"]), float(e["end_time_seconds"]), str(e["speaker_id"]), e["transcript"])
                for e in entries]
    stamps = result.get("timestamps") or {}
    words, starts, ends = stamps.get("words") or [], stamps.get("start_time_seconds") or [], stamps.get("end_time_seconds") or []
    chunks = [(float(s), float(e), "0", str(w).strip()) for w, s, e in zip(words, starts, ends) if str(w).strip()]
    if chunks:
        return chunks
    raise RuntimeError("Sarvam returned no timestamped transcript")


class DeepgramTranscriber:
    """Deepgram Nova-3 pre-recorded STT: multilingual (Hindi + English code-switching), diarized utterances,
    keyterm prompting from the project vocabulary. Plain REST; the key goes in a header, never in a URL or error."""

    name = "deepgram"

    def __init__(self, api_key: str, model: str = "nova-3", language: str = "multi", http=None, usd_inr: float = 88.0):
        from chitragupta.llm import urllib_http

        self.api_key = api_key
        self.model = model
        self.language = language
        self.http = http or urllib_http
        self.usd_inr = usd_inr

    def estimate_inr(self, duration_s: float, diarize: bool) -> float:
        return round(duration_s / 60 * DEEPGRAM_USD_PER_MIN * self.usd_inr, 2)

    def _url(self, keyterms: Sequence[str], diarize: bool) -> str:
        from urllib.parse import urlencode

        params = [("model", self.model), ("language", self.language), ("smart_format", "true"),
                  ("punctuate", "true"), ("utterances", "true"), ("diarize", "true" if diarize else "false")]
        params += [("keyterm", term) for term in list(keyterms)[:DEEPGRAM_MAX_KEYTERMS]]
        return f"{DEEPGRAM_API}?{urlencode(params)}"

    def _post(self, audio: bytes, keyterms: Sequence[str], diarize: bool) -> dict:
        headers = {"Authorization": f"Token {self.api_key}", "Content-Type": "audio/flac"}
        return self.http("POST", self._url(keyterms, diarize), headers, audio, 3600)

    def transcribe_file(self, path: Path, keyterms: Sequence[str], diarize: bool) -> list[tuple[float, float, str, str]]:
        from chitragupta.llm import HttpError

        audio = Path(path).read_bytes()
        try:
            try:
                reply = self._post(audio, keyterms, diarize)
            except HttpError as error:
                if error.status != 400 or not keyterms:
                    raise
                log.warning("Deepgram refused the keyterms (%s); retrying without them", error.body[:200])
                reply = self._post(audio, [], diarize)
        except HttpError as error:
            try:
                message = json.loads(error.body).get("err_msg") or error.body[:300]
            except ValueError:
                message = error.body[:300]
            raise RuntimeError(f"Deepgram error {error.status}: {message}".replace(self.api_key, "***")) from None
        utterances = (reply.get("results") or {}).get("utterances") or []
        if not utterances:
            raise RuntimeError("Deepgram returned no utterances")
        return [(float(u["start"]), float(u["end"]), str(u.get("speaker", 0)), u["transcript"].strip())
                for u in utterances if u.get("transcript", "").strip()]


class MoonshineTranscriber:
    """Moonshine (local ONNX, via moonshine_voice): fast on short audio, no 30 s padding. English model."""

    def __init__(self, language: str = "en", model: str = "small_streaming"):
        from moonshine_voice import get_model_for_language, string_to_model_arch
        from moonshine_voice.transcriber import Transcriber

        try:
            path, arch = get_model_for_language(language, string_to_model_arch(model))
        except ValueError:
            path, arch = get_model_for_language(language)
        self._transcriber = Transcriber(path, arch)

    def transcribe(self, audio: np.ndarray, chunks: Sequence[Span], prompt: str) -> list[tuple[float, float, str]]:
        results = []
        for start, end in chunks:
            segment = audio[int(start * SAMPLE_RATE) : int(end * SAMPLE_RATE)]
            transcript = self._transcriber.transcribe_without_streaming(segment.tolist(), SAMPLE_RATE)
            results.append((start, end, " ".join(line.text for line in transcript.lines).strip()))
        return results


class NemotronStreamer:
    """Nemotron-3.5 streaming ASR (Hinglish fine-tune, MLX via mlx-audio). Fed audio while someone talks, so the
    text is ready ~0.2 s after they stop. Hindi comes out in Devanagari, English in Latin script."""

    def __init__(self, model_path: str, language: str | None = None):
        path = Path(model_path).expanduser()
        if not model_path or not path.exists():
            raise FileNotFoundError(f"Nemotron model not found at '{model_path}' (set live_model_path in config.toml)")
        from mlx_audio.stt import load_model  # lazy: loading MLX is slow and tests never need it

        self._model = load_model(str(path))
        self._language = language

    def open(self) -> "_NemotronTurn":
        from mlx_audio.stt.models.nemotron_asr.session import NemotronStreamingSession

        return _NemotronTurn(NemotronStreamingSession(self._model, language=self._language))


class _NemotronTurn:
    """One turn's decoding session. push() returns the newly recognised text; finish() flushes the rest."""

    def __init__(self, session):
        self._session = session

    def push(self, samples: np.ndarray) -> str:
        self._session.feed(samples)
        return self._drain()

    def finish(self) -> str:
        self._session.close()
        return self._drain()

    def _drain(self) -> str:
        # Step until the session stops making progress (all queued audio encoded and decoded). The session
        # exposes no "idle" flag, so progress is read from its queue/frame counters.
        s, out = self._session, []
        while not s.done:
            before = (s._queued, len(s._encoded), s._frame, s._flushed)
            out += s.step(max_decode_tokens=32)
            if (s._queued, len(s._encoded), s._frame, s._flushed) == before:
                break
        return "".join(out)
