from chitragupta.ledger import Entry
from chitragupta.live.nudges import LiveTurn, NudgeEngine, NudgePolicy


def entry(id_, type_, statement, status="active", owner=None, due=None, meeting="2026-10-01-1334"):
    return Entry(id=id_, type=type_, statement=statement, who="Mohan", who_verified=False, meeting=meeting,
                 timestamp="10:00", quote=statement[:20], status=status, owner=owner, due=due)


LEDGER = [
    entry("D-001", "decision", "Discovery phase is capped at one month, then execution starts."),
    entry("D-011", "decision", "The orchestrator sits at the top of the architecture, not the bottom."),
    entry("A-006", "action", "Meet Ravi Menon to break the ORB boxes down in detail.", status="open", owner="Suhas", due="2026-10-05"),
    entry("Q-003", "question", "Where does the omni-channel platform live and who builds it?", status="open"),
    entry("C-001", "constraint", "Tenants cannot share data; multi-tenancy is a legal requirement."),
]


class FakeJudge:
    """verdict: what assess() returns; related_to: answer "related" with the first candidate (recall)."""

    def __init__(self, verdict=None, suggestions=(), related_to_first=False):
        self.verdict = verdict
        self.related_to_first = related_to_first
        self.suggestions = list(suggestions)
        self.calls = []

    def assess(self, recent, candidates):
        self.calls.append((recent, [c.id for c in candidates]))
        if self.verdict is not None:
            return self.verdict
        if self.related_to_first and candidates:
            return {"related_id": candidates[0].id, "contradicts": False, "message": "", "confidence": 0.9}
        return None

    def suggest(self, transcript, open_items):
        return self.suggestions


def contra(entry_id, message, confidence):
    return {"related_id": entry_id, "contradicts": True, "message": message, "confidence": confidence}


def engine(judge, **policy):
    return NudgeEngine(LEDGER, judge, title="ORB deep dive", attendees=["Ravi Menon"], policy=NudgePolicy(**policy))


def turn(text, at, speaker="Others"):
    return LiveTurn(speaker=speaker, start_s=at, text=text)


def test_contradiction_with_high_confidence_interrupts():
    judge = FakeJudge(contra("D-001", "Discovery was capped at one month", 0.9))
    nudges = engine(judge).on_turn(turn("I think the discovery phase can easily take six weeks this time around", 120))
    alerts = [n for n in nudges if n.kind == "contradiction"]
    assert len(alerts) == 1 and alerts[0].entry_id == "D-001" and alerts[0].interrupt
    assert "D-001" in judge.calls[0][1]
    assert alerts[0].where == "2026-10-01-1334 10:00"


def test_low_confidence_or_unknown_entry_is_ignored():
    judge = FakeJudge(contra("D-001", "maybe", 0.4))
    assert not [n for n in engine(judge).on_turn(turn("discovery phase could take six weeks maybe", 60)) if n.kind == "contradiction"]
    judge = FakeJudge(contra("D-999", "x", 0.95))
    assert not [n for n in engine(judge).on_turn(turn("discovery phase could take six weeks maybe", 60)) if n.kind == "contradiction"]


def test_interruptions_are_rate_limited():
    judge = FakeJudge(contra("D-001", "capped at one month", 0.9))
    eng = engine(judge, min_interrupt_gap_s=180)
    first = eng.on_turn(turn("discovery phase will take six weeks", 100))
    judge.verdict = contra("D-011", "orchestrator on top", 0.9)
    second = eng.on_turn(turn("let us put the orchestrator at the bottom of the architecture", 200))
    third = eng.on_turn(turn("orchestrator at the bottom of the architecture is simpler", 400))
    assert [n.kind for n in first].count("contradiction") == 1
    assert [n.kind for n in second].count("contradiction") == 0
    assert [n.kind for n in third].count("contradiction") == 1


def test_related_open_items_are_recalled_quietly_once():
    eng = engine(FakeJudge(related_to_first=True), min_judge_gap_s=0)
    first = eng.on_turn(turn("Ravi Menon can walk us through the ORB boxes in detail next week", 30))
    recalls = [n for n in first if n.kind == "recall"]
    assert [n.entry_id for n in recalls] == ["A-006"] and not recalls[0].interrupt
    again = eng.on_turn(turn("so Ravi Menon and the ORB boxes, in detail", 60))
    assert not [n for n in again if n.kind == "recall"]


def test_judge_not_called_without_related_decisions():
    judge = FakeJudge()
    engine(judge).on_turn(turn("good morning everyone, can you hear me", 5))
    assert judge.calls == []


def test_unresolved_items_surface_after_interval_if_not_discussed():
    eng = engine(FakeJudge(), unresolved_every_s=900)
    eng.on_turn(turn("Ravi Menon walks through the ORB boxes in detail", 30))
    assert eng.due_unresolved(now_s=600) == []
    pending = eng.due_unresolved(now_s=901)
    assert "Q-003" in [n.entry_id for n in pending]
    assert "A-006" not in [n.entry_id for n in pending]  # already discussed
    assert eng.due_unresolved(now_s=1000) == []  # each item once


def test_suggestions_on_demand():
    eng = engine(FakeJudge(suggestions=["Ask who owns the omni-channel platform (Q-003)"]))
    eng.on_turn(turn("we covered Spark and Launch", 10))
    nudges = eng.suggest(now_s=50)
    assert [n.kind for n in nudges] == ["suggestion"] and "Q-003" in nudges[0].text


def test_common_project_words_do_not_trigger_recalls():
    crowded = LEDGER + [
        entry(f"A-1{i:02d}", "action", f"Suhas and Sam to review discovery item number {i} for the architecture", status="open")
        for i in range(10)
    ]
    eng = NudgeEngine(crowded, FakeJudge(related_to_first=True), title="sync", attendees=["Sam"], policy=NudgePolicy())
    nudges = eng.on_turn(turn("So Suhas and Sam are doing the discovery for the architecture review", 5))
    assert not [n for n in nudges if n.kind == "recall"]


def test_at_most_one_recall_per_turn_and_judge_budget():
    judge = FakeJudge(related_to_first=True)
    eng = engine(judge, min_judge_gap_s=15)
    eng.on_turn(turn("discovery phase planning, one month", 10))
    eng.on_turn(turn("discovery phase again, one month", 12))
    assert len(judge.calls) == 1
    nudges = eng.on_turn(turn("Ravi Menon ORB boxes detail and the omni-channel platform owner who builds it", 70))
    assert len([n for n in nudges if n.kind == "recall"]) == 1


def test_filler_words_never_make_a_candidate():
    judge = FakeJudge(related_to_first=True)
    ledger = [entry("D-013", "decision", "If people do not give Suhas and Sam time, they should escalate to Shreya first.")]
    eng = NudgeEngine(ledger, judge, policy=NudgePolicy(min_judge_gap_s=0))
    eng.on_turn(turn("Then they started thinking on those lines and they should be designing their product", 10))
    assert judge.calls == []


def test_plurals_match_and_the_judge_decides_relevance():
    ledger = [entry("D-010", "decision", "Services are sliced by feature, one common content service, not by product.")]
    rejecting = FakeJudge()
    eng = NudgeEngine(ledger, rejecting, policy=NudgePolicy(min_judge_gap_s=0))
    assert eng.on_turn(turn("each of these products have separate services, previously common services", 10)) == []
    assert rejecting.calls and rejecting.calls[0][1] == ["D-010"]
    eng = NudgeEngine(ledger, FakeJudge(related_to_first=True), policy=NudgePolicy(min_judge_gap_s=0))
    nudges = eng.on_turn(turn("each of these products have separate services, previously common services", 10))
    assert [(n.kind, n.entry_id) for n in nudges] == [("recall", "D-010")]


def test_partials_do_not_nudge():
    eng = engine(FakeJudge(related_to_first=True))
    assert eng.on_partial(turn("Ravi Menon can walk us through the ORB boxes in detail", 30)) == []


def test_candidates_come_from_the_recent_conversation_not_just_the_last_sentence():
    judge = FakeJudge(related_to_first=True)
    eng = engine(judge, min_judge_gap_s=0)
    eng.on_turn(turn("good morning", 0))  # no candidates yet
    eng.on_turn(turn("what if the discovery phase runs for six weeks instead", 40))
    judge.calls.clear()
    eng.on_turn(turn("yeah, that could work", 50))
    assert judge.calls and judge.calls[0][1][0] == "D-001"
    assert "six weeks" in judge.calls[0][0] and "[00:40]" in judge.calls[0][0]


def test_old_turns_fall_out_of_the_window():
    judge = FakeJudge()
    eng = engine(judge, min_judge_gap_s=0, context_s=90)
    eng.on_turn(turn("the discovery phase runs six weeks", 0))
    judge.calls.clear()
    eng.on_turn(turn("anyway, lunch plans?", 200))
    assert judge.calls == []
