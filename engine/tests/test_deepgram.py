import pytest

from chitragupta.llm import HttpError
from chitragupta.stt import DEEPGRAM_USD_PER_MIN, DeepgramTranscriber


class FakeHttp:
    def __init__(self, *replies):
        self.replies = list(replies)
        self.requests = []

    def __call__(self, method, url, headers, body, timeout_s):
        self.requests.append({"url": url, "headers": headers, "size": len(body or b"")})
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply


REPLY = {"results": {"utterances": [
    {"start": 0.5, "end": 2.0, "speaker": 0, "transcript": "Hello sab log"},
    {"start": 2.4, "end": 4.1, "speaker": 1, "transcript": "Haan, let's start."},
]}}


def test_sends_audio_with_multilingual_diarized_options(tmp_path):
    audio = tmp_path / "mix.flac"
    audio.write_bytes(b"fLaC" + b"\0" * 100)
    http = FakeHttp(REPLY)
    entries = DeepgramTranscriber("KEY", http=http).transcribe_file(audio, ["Nina", "ORB planner"], diarize=True)
    assert entries == [(0.5, 2.0, "0", "Hello sab log"), (2.4, 4.1, "1", "Haan, let's start.")]
    req = http.requests[0]
    assert req["headers"]["Authorization"] == "Token KEY" and req["headers"]["Content-Type"] == "audio/flac"
    assert "KEY" not in req["url"] and req["size"] == 104
    for part in ("model=nova-3", "language=multi", "diarize=true", "utterances=true", "smart_format=true",
                 "keyterm=Nina", "keyterm=ORB+planner"):
        assert part in req["url"]


def test_retries_without_keyterms_when_refused(tmp_path):
    audio = tmp_path / "mix.flac"
    audio.write_bytes(b"x")
    http = FakeHttp(HttpError(400, '{"err_msg": "keyterm not supported"}'), REPLY)
    assert len(DeepgramTranscriber("KEY", http=http).transcribe_file(audio, ["Nina"], diarize=True)) == 2
    assert "keyterm" not in http.requests[1]["url"]


def test_errors_hide_the_key_and_empty_results_fail(tmp_path):
    audio = tmp_path / "mix.flac"
    audio.write_bytes(b"x")
    with pytest.raises(RuntimeError) as caught:
        DeepgramTranscriber("SECRET9", http=FakeHttp(HttpError(401, '{"err_msg": "Invalid credentials SECRET9"}'))) \
            .transcribe_file(audio, [], diarize=True)
    assert "Invalid credentials" in str(caught.value) and "SECRET9" not in str(caught.value)
    with pytest.raises(RuntimeError, match="no utterances"):
        DeepgramTranscriber("K", http=FakeHttp({"results": {"utterances": []}})).transcribe_file(audio, [], True)


def test_cost_estimate_in_inr():
    transcriber = DeepgramTranscriber("K", usd_inr=88.0)
    assert transcriber.name == "deepgram"
    assert transcriber.estimate_inr(3600, diarize=True) == pytest.approx(60 * DEEPGRAM_USD_PER_MIN * 88.0, abs=0.01)


def test_cloud_transcriber_follows_the_setting(tmp_path, monkeypatch):
    from chitragupta.cli import cloud_transcriber
    from chitragupta.settings import set_config, set_secret

    monkeypatch.delenv("SARVAM_API_KEY", raising=False)
    monkeypatch.delenv("DEEPGRAM_API_KEY", raising=False)
    assert cloud_transcriber(tmp_path) is None  # Sarvam by default, no key
    set_config(tmp_path, "cloud_stt", "deepgram")
    assert cloud_transcriber(tmp_path) is None
    set_secret(tmp_path, "DEEPGRAM_API_KEY", "dg")
    assert cloud_transcriber(tmp_path).name == "deepgram"


def test_sarvam_output_with_and_without_diarization():
    from chitragupta.stt import parse_sarvam

    diarized = {"diarized_transcript": {"entries": [{"start_time_seconds": 0, "end_time_seconds": 2, "speaker_id": "1",
                                                     "transcript": "Haan"}]}}
    assert parse_sarvam(diarized) == [(0.0, 2.0, "1", "Haan")]
    plain = {"transcript": "Haan chalo. Let's start.", "diarized_transcript": None,
             "timestamps": {"words": ["Haan chalo.", "Let's start.", " "], "start_time_seconds": [0.0, 1.5, 3.0],
                            "end_time_seconds": [1.2, 2.8, 3.1]}}
    assert parse_sarvam(plain) == [(0.0, 1.2, "0", "Haan chalo."), (1.5, 2.8, "0", "Let's start.")]
    with pytest.raises(RuntimeError):
        parse_sarvam({"transcript": "x"})
