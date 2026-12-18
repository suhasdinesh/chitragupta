import numpy as np
import soundfile as sf

from chitragupta.audio import SAMPLE_RATE, align_tracks, load_track, mix
from chitragupta.speakers import label_by_energy
from chitragupta.vad import chunk_regions


def test_load_track_reads_caf(tmp_path):
    path = tmp_path / "me.caf"
    sf.write(path, np.full(1600, 0.25, dtype=np.float32), SAMPLE_RATE, format="CAF", subtype="PCM_16")
    audio = load_track(path)
    assert audio.dtype == np.float32 and len(audio) == 1600
    assert abs(audio[0] - 0.25) < 1e-3


def test_align_tracks_pads_by_offset_to_common_length():
    me = np.ones(10, dtype=np.float32)
    others = np.ones(5, dtype=np.float32)
    aligned = align_tracks({"me": (me, 0.0), "others": (others, 2 / SAMPLE_RATE)})
    assert len(aligned["me"]) == len(aligned["others"]) == 10
    assert aligned["others"][:2].sum() == 0 and aligned["others"][2:7].sum() == 5


def test_mix_averages_and_stays_in_range():
    a = np.array([1.0, 0.0], dtype=np.float32)
    b = np.array([1.0, 1.0], dtype=np.float32)
    assert np.allclose(mix([a, b]), [1.0, 0.5])


def test_label_by_energy_picks_me_when_mic_louder():
    sr = SAMPLE_RATE
    me = np.zeros(sr * 4, dtype=np.float32)
    others = np.zeros(sr * 4, dtype=np.float32)
    me[0 : sr * 2] = 0.5  # I talk in 0-2 s
    others[sr * 2 :] = 0.5  # they talk in 2-4 s
    spans = [(0.0, 2.0, "0"), (2.0, 4.0, "1")]
    assert label_by_energy(spans, me, others) == ["Me", "Speaker 1"]


def test_chunk_regions_merges_close_regions_and_caps_length():
    regions = [(0.0, 5.0), (5.3, 9.0), (20.0, 70.0)]
    assert chunk_regions(regions, max_len=28.0, merge_gap=0.6) == [
        (0.0, 9.0),
        (20.0, 48.0),
        (48.0, 70.0),
    ]


from chitragupta.stt import group_words
from chitragupta.vad import pack_regions


def test_pack_regions_fills_windows_up_to_max_and_keeps_real_timeline():
    regions = [(0.0, 3.0), (8.0, 12.0), (20.0, 26.0), (27.0, 40.0), (70.0, 72.0)]
    assert pack_regions(regions, max_len=28.0) == [(0.0, 26.0), (27.0, 40.0), (70.0, 72.0)]


def test_pack_regions_splits_long_speech():
    assert pack_regions([(0.0, 60.0)], max_len=28.0) == [(0.0, 28.0), (28.0, 56.0), (56.0, 60.0)]


def test_group_words_into_sentences_by_pause_and_punctuation():
    words = [(0.0, 0.4, "We"), (0.4, 0.8, "ship"), (0.8, 1.2, "Monday."), (1.3, 1.6, "Next"), (1.6, 2.0, "item"),
             (4.5, 4.9, "Okay"), (4.9, 5.3, "sure")]
    assert group_words(words, offset=10.0) == [
        (10.0, 11.2, "We ship Monday."), (11.3, 12.0, "Next item"), (14.5, 15.3, "Okay sure")]


def test_group_words_drops_nan_artifacts_at_window_tail():
    from chitragupta.stt import group_words

    words = [(0.0, 0.4, " Okay"), (0.4, 0.8, " done."), (25.9, 26.0, "nan"), (26.0, 26.1, " nan.")]
    assert group_words(words) == [(0.0, 0.8, "Okay done.")]
