import asyncio
import json

from chitragupta.live.streams import LocalStream, SarvamRealtimeStream, sarvam_event_text
from chitragupta.live.turns import Turn

SR = 16000


class GrowingSegmenter:
    """A turn that keeps growing; finishes on the call number in `finish_on`."""

    def __init__(self, finish_on):
        self.finish_on = finish_on
        self.calls = 0
        self.buffer = b""
        self.start_s = 0.0

    @property
    def now_s(self):
        return self.calls * 0.5

    @property
    def in_turn(self):
        return bool(self.buffer)

    def current(self):
        return Turn("others", self.start_s, self.now_s, self.buffer) if self.buffer else None

    async def feed(self, pcm):
        self.calls += 1
        self.buffer += pcm
        if self.calls == self.finish_on:
            turn, self.buffer = Turn("others", 0.0, self.now_s, self.buffer), b""
            return [turn]
        return []

    def flush(self):
        return None


class SizeTranscriber:
    def transcribe(self, audio, chunks, prompt):
        return [(0.0, chunks[0][1], f"{len(audio) // SR} seconds of words")]


def collect():
    events = []

    async def on_text(track, text, start_s, end_s, final):
        events.append((track, text, start_s, final))

    return events, on_text


def test_local_stream_emits_partials_while_speaking_and_a_final_at_turn_end():
    events, on_text = collect()

    async def go():
        stream = LocalStream("others", GrowingSegmenter(finish_on=8), SizeTranscriber(), on_text, partial_every_s=1.0)
        for _ in range(8):
            await stream.feed(b"\x00\x00" * (SR // 2))
            await asyncio.sleep(0.02)  # audio arrives in real time; partials finish between frames
        await stream.drain()

    asyncio.run(go())
    partials = [e for e in events if not e[3]]
    finals = [e for e in events if e[3]]
    assert len(partials) >= 2
    assert finals == [("others", "4 seconds of words", 0.0, True)]


def test_sarvam_event_parsing():
    assert sarvam_event_text({"event": "transcript.partial", "text": " Ravi Menon "}) == ("Ravi Menon", False)
    assert sarvam_event_text({"event": "transcript.final", "text": "Discovery is one month."}) == ("Discovery is one month.", True)
    assert sarvam_event_text({"event": "transcript.final", "text": "  "}) is None
    assert sarvam_event_text({"event": "vad.speech_start"}) is None


def test_sarvam_url_has_codemix_glossary_and_pcm_format():
    url = SarvamRealtimeStream.url(prompt="Suhas, Sam", language="hi-IN")
    assert url.startswith("wss://api.sarvam.ai/speech-to-text-realtime/ws?")
    for part in ("mode=translit", "silence_duration_ms=500", "encoding=linear16", "sample_rate=16000", "model=saaras%3Av3-realtime", "prompt=Suhas%2C+Sam"):
        assert part in url


def test_sarvam_audio_message_is_base64_json():
    message = json.loads(SarvamRealtimeStream.audio_message(b"\x01\x02"))
    assert message == {"event": "audio_input", "audio": "AQI="}


def test_filler_hallucinations_are_dropped():
    from chitragupta.live.streams import is_hallucination

    assert is_hallucination("you", 0.8)
    assert is_hallucination("Thank you.", 1.2)
    assert not is_hallucination("Thank you.", 6.0)
    assert not is_hallucination("Yeah.", 0.8)


class WordPerSecond:
    """Streaming recognizer fake: one word per second of audio pushed; finish() adds the tail word."""

    def __init__(self):
        self.opened = 0

    def open(self):
        self.opened += 1
        recognizer = self

        class Turn:
            def __init__(self):
                self.samples = 0
                self.words = 0

            def push(self, samples):
                self.samples += len(samples)
                new = self.samples // SR - self.words
                self.words += new
                return " w" * new

            def finish(self):
                return " end"

        return Turn()


def test_streaming_stream_grows_partials_and_finalizes_at_turn_end():
    from chitragupta.live.streams import StreamingTurnStream

    events, on_text = collect()
    recognizer = WordPerSecond()

    async def go():
        stream = StreamingTurnStream("others", GrowingSegmenter(finish_on=8), recognizer, on_text, partial_every_s=1.0)
        for _ in range(8):
            await stream.feed(b"\x01\x00" * (SR // 2))
        await stream.drain()

    asyncio.run(go())
    partials = [e[1] for e in events if not e[3]]
    finals = [e for e in events if e[3]]
    assert partials and partials[-1].startswith("w w")
    assert finals == [("others", "w w w w end", 0.0, True)]
    assert recognizer.opened == 1  # one recognizer session per turn, fed incrementally


def test_streaming_stream_drops_empty_turns():
    from chitragupta.live.streams import StreamingTurnStream

    class Silent:
        def open(self):
            class Turn:
                def push(self, samples):
                    return ""

                def finish(self):
                    return ""
            return Turn()

    events, on_text = collect()

    async def go():
        stream = StreamingTurnStream("me", GrowingSegmenter(finish_on=3), Silent(), on_text)
        for _ in range(3):
            await stream.feed(b"\x01\x00" * (SR // 2))

    asyncio.run(go())
    assert events == []
