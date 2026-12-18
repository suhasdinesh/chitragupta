"""Real-model checks on a slice of the oct_1st recording. Run with: pytest -m integration"""

import os
import subprocess
from pathlib import Path

import pytest

from chitragupta.audio import SAMPLE_RATE, load_track
from chitragupta.stt import ApexTranscriber
from chitragupta.vad import chunk_regions, speech_regions

RECORDING = Path.home() / "Downloads" / "oct_1st.mp3"
APEX = os.environ.get("SB_APEX_MODEL", str(Path(__file__).resolve().parents[2] / "experiments/stt/models/hinglish-apex-mlx"))

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not RECORDING.exists(), reason="oct_1st.mp3 not available"),
]


@pytest.fixture(scope="module")
def hindi_slice(tmp_path_factory):
    """23:30–24:30 of oct_1st: English with the 'life itni simple hoti' Hindi passage."""
    path = tmp_path_factory.mktemp("audio") / "slice.wav"
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-ss", "1410", "-t", "60", "-i", str(RECORDING), "-ac", "1", "-ar", str(SAMPLE_RATE), str(path)],
        check=True,
    )
    return load_track(path)


def test_pipecat_vad_finds_speech_in_a_meeting(hindi_slice):
    regions = speech_regions(hindi_slice)
    speech_s = sum(end - start for start, end in regions)
    assert regions and 20 < speech_s < 60
    assert all(end - start <= 28.0 for start, end in chunk_regions(regions))


def test_apex_transcribes_hindi_in_roman_script(hindi_slice):
    chunks = chunk_regions(speech_regions(hindi_slice))
    text = " ".join(t for _, _, t in ApexTranscriber(APEX).transcribe(hindi_slice, chunks, "Glossary: Suhas, Sam, Shreya.")).lower()
    assert "simple" in text and "naukri" in text
