import asyncio

from pipecat.audio.turn.base_turn_analyzer import EndOfTurnState
from pipecat.audio.vad.vad_analyzer import VADState

from chitragupta.live.turns import FRAME, TurnSegmenter

Q, S = VADState.QUIET, VADState.SPEAKING


class ScriptedVAD:
    def __init__(self, states):
        self.states = list(states)

    async def analyze_audio(self, chunk):
        return self.states.pop(0) if self.states else Q


class ScriptedTurn:
    """append_audio returns COMPLETE on the listed call numbers; analyze_end_of_turn returns `smart`."""

    def __init__(self, complete_on=(), smart=EndOfTurnState.INCOMPLETE):
        self.calls = 0
        self.complete_on = set(complete_on)
        self.smart = smart
        self.cleared = 0

    def append_audio(self, chunk, is_speech):
        self.calls += 1
        return EndOfTurnState.COMPLETE if self.calls in self.complete_on else EndOfTurnState.INCOMPLETE

    async def analyze_end_of_turn(self):
        return self.smart, None

    def clear(self):
        self.cleared += 1


def frames(n):
    return b"\x01\x00" * FRAME * n


def run(segmenter, pcm):
    return asyncio.run(segmenter.feed(pcm))


def test_smart_turn_ends_turn_when_speaker_pauses():
    vad = ScriptedVAD([Q, S, S, S, Q, Q])
    seg = TurnSegmenter("others", vad, ScriptedTurn(smart=EndOfTurnState.COMPLETE), pre_roll_frames=1)
    turns = run(seg, frames(6))
    assert len(turns) == 1
    turn = turns[0]
    assert turn.track == "others"
    assert turn.start_s == 0.0  # one pre-roll frame before speech began at frame 1
    assert round(turn.end_s, 3) == round(5 * FRAME / 16000, 3)
    assert len(turn.pcm) == 2 * FRAME * 4  # pre-roll + 3 speech frames, ended at the first quiet frame


def test_incomplete_turn_continues_until_silence_timeout():
    vad = ScriptedVAD([S, S, Q, S, Q, Q, Q])
    analyzer = ScriptedTurn(complete_on={7}, smart=EndOfTurnState.INCOMPLETE)
    seg = TurnSegmenter("me", vad, analyzer, pre_roll_frames=0)
    turns = run(seg, frames(7))
    assert len(turns) == 1 and turns[0].start_s == 0.0
    assert len(turns[0].pcm) == 2 * FRAME * 7
    assert analyzer.cleared == 1


def test_long_monologue_is_split_at_max_length():
    vad = ScriptedVAD([S] * 40)
    seg = TurnSegmenter("others", vad, ScriptedTurn(), pre_roll_frames=0, max_turn_s=FRAME * 10 / 16000)
    turns = run(seg, frames(40))
    assert len(turns) == 4
    assert [round(t.start_s, 3) for t in turns][:2] == [0.0, round(10 * FRAME / 16000, 3)]


def test_partial_frames_are_buffered_between_feeds():
    vad = ScriptedVAD([S, S, Q])
    seg = TurnSegmenter("me", vad, ScriptedTurn(smart=EndOfTurnState.COMPLETE), pre_roll_frames=0)
    pcm = frames(3)
    assert run(seg, pcm[:1000]) == []
    turns = run(seg, pcm[1000:])
    assert len(turns) == 1


def test_flush_returns_unfinished_turn():
    vad = ScriptedVAD([S, S])
    seg = TurnSegmenter("me", vad, ScriptedTurn(), pre_roll_frames=0)
    assert run(seg, frames(2)) == []
    turn = seg.flush()
    assert turn is not None and len(turn.pcm) == 2 * FRAME * 2
    assert seg.flush() is None


def test_short_turn_is_held_and_merged_with_the_next_phrase():
    # Smart Turn says "done" at every pause; a 2-frame sliver shouldn't become its own caption.
    vad = ScriptedVAD([S, S, Q, S, S, S, Q])
    seg = TurnSegmenter("others", vad, ScriptedTurn(smart=EndOfTurnState.COMPLETE), pre_roll_frames=0,
                        min_turn_s=4 * FRAME / 16000)
    turns = run(seg, frames(7))
    assert len(turns) == 1
    assert len(turns[0].pcm) == 2 * FRAME * 6  # both phrases and the pause between them


def test_short_turn_ends_after_hold_silence():
    vad = ScriptedVAD([S, Q, Q, Q, Q])
    seg = TurnSegmenter("me", vad, ScriptedTurn(smart=EndOfTurnState.COMPLETE), pre_roll_frames=0,
                        min_turn_s=10 * FRAME / 16000, hold_silence_s=3 * FRAME / 16000)
    turns = run(seg, frames(5))
    assert len(turns) == 1 and turns[0].start_s == 0.0
