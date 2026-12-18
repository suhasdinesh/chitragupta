from chitragupta.transcript import Utterance, clean, drop_echoes, merge, render_markdown, unclear_spans


def test_drop_echoes_removes_me_lines_repeating_someone_else():
    utts = [
        Utterance(29.0, 32.0, "Others", "First we have a book club coming up on inspired in 4 weeks on August seventh."),
        Utterance(32.0, 35.0, "Me", "First we have a book club coming up on inspired in 4 weeks on August 7."),
        Utterance(40.0, 42.0, "Speaker 1", "Think about product management and does a good job of explaining."),
        Utterance(43.0, 44.0, "Me", "Think about product management and does a good job."),
    ]
    assert [u.speaker for u in drop_echoes(utts)] == ["Others", "Speaker 1"]


def test_drop_echoes_keeps_genuine_replies_and_distant_repeats():
    utts = [
        Utterance(10.0, 12.0, "Others", "Discovery has to be no more than one month."),
        Utterance(12.5, 13.5, "Me", "Okay, got it sir."),
        Utterance(100.0, 103.0, "Me", "Discovery has to be no more than one month."),  # quoting it much later
    ]
    assert drop_echoes(utts) == tuple(utts)


def test_drop_echoes_ignores_short_me_lines():
    utts = [Utterance(5.0, 6.0, "Others", "Yes."), Utterance(5.5, 6.0, "Me", "Yes.")]
    assert drop_echoes(utts) == tuple(utts)


def test_clean_drops_empty_and_punctuation_only_and_strips():
    utts = [
        Utterance(0.0, 1.0, "Me", "  hello  "),
        Utterance(1.0, 1.0, "Me", ""),
        Utterance(2.0, 3.0, "Others", "!"),
        Utterance(3.0, 4.0, "Others", " ... "),
    ]
    assert clean(utts) == (Utterance(0.0, 1.0, "Me", "hello"),)


def test_merge_orders_tracks_by_start_time():
    me = [Utterance(5.0, 6.0, "Me", "b")]
    others = [Utterance(1.0, 2.0, "Others", "a"), Utterance(9.0, 10.0, "Others", "c")]
    assert [u.text for u in merge(me, others)] == ["a", "b", "c"]


def test_unclear_spans_flags_speech_without_text():
    speech = [(0.0, 10.0), (20.0, 30.0)]
    utts = [Utterance(0.0, 10.0, "Others", "plenty of words were captured right here in this one")]
    assert unclear_spans(speech, utts) == [(20.0, 30.0)]


def test_unclear_spans_flags_sparse_text_and_ignores_short_gaps():
    speech = [(0.0, 20.0), (40.0, 42.0)]
    utts = [Utterance(0.0, 20.0, "Others", "uh okay")]  # 2 words in 20 s -> sparse
    assert unclear_spans(speech, utts) == [(0.0, 20.0)]


def test_unclear_spans_partial_coverage_reports_remainder():
    speech = [(0.0, 20.0)]
    utts = [Utterance(0.0, 8.0, "Others", "one two three four five six seven eight")]
    assert unclear_spans(speech, utts) == [(8.0, 20.0)]


def test_render_markdown_has_timestamps_speakers_and_unclear_markers():
    utts = [
        Utterance(5.2, 7.0, "Others", "Discovery is one month."),
        Utterance(65.0, 66.0, "Me", "Got it."),
    ]
    md = render_markdown(
        title="2026-10-01-1430",
        header={"Project": "acme", "Mode": "critical", "Engine": "sarvam"},
        utterances=utts,
        unclear=[(30.0, 41.5)],
    )
    assert md.startswith("# 2026-10-01-1430\n")
    assert "- **Project:** acme" in md
    assert "[00:05] **Others:** Discovery is one month." in md
    assert "[00:30] *[unclear 00:30–00:41 ▶]*" in md
    assert "[01:05] **Me:** Got it." in md
    assert md.index("[00:05]") < md.index("[00:30]") < md.index("[01:05]")


def test_render_markdown_uses_hours_for_long_meetings():
    md = render_markdown("t", {}, [Utterance(3725.0, 3726.0, "Me", "late")], [])
    assert "[1:02:05] **Me:** late" in md
