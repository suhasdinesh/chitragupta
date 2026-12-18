import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from chitragupta_linux.markdown import to_pango  # noqa: E402


def test_headings_bullets_and_inline():
    text = "## Summary\n\nWe agreed on **5 Dec** and `v2`.\n- Launch *soon*\n* Hire"
    assert to_pango(text) == ("<span size='large' weight='bold'>Summary</span>\n\n"
                              "We agreed on <b>5 Dec</b> and <tt>v2</tt>.\n• Launch <i>soon</i>\n• Hire")


def test_transcript_speaker_lines():
    assert to_pango("**[00:00:04] Asha:** Let's start.") == "<b>[00:00:04] Asha:</b> Let's start."


def test_escapes_markup_characters():
    assert to_pango("A < B & **C > D**") == "A &lt; B &amp; <b>C &gt; D</b>"


def test_unbalanced_markers_stay_literal():
    assert to_pango("5 * 3 and a ** dangling") == "5 * 3 and a ** dangling"
