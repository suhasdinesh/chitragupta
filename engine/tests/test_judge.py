import pytest

from chitragupta.ledger import Entry
from chitragupta.live.judge import assess_prompt, parse_bullets, parse_verdict

D001 = Entry(id="D-001", type="decision", statement="Discovery is capped at one month.", who="Mohan", who_verified=False,
             meeting="2026-10-01-1334", timestamp="39:07", quote="no more than one month", status="active")


def test_parse_verdict_contradiction_and_plain_relation():
    text = 'Sure. {"related_id": "D-001", "contradicts": true, "message": "Capped at one month.", "confidence": 0.86}'
    assert parse_verdict(text) == {"related_id": "D-001", "contradicts": True, "message": "Capped at one month.",
                                   "confidence": 0.86}
    related = parse_verdict('{"related_id": "A-006", "contradicts": false, "message": "", "confidence": 0.7}')
    assert related["related_id"] == "A-006" and not related["contradicts"]


def test_parse_verdict_unrelated_or_garbage():
    assert parse_verdict('{"related_id": "", "contradicts": false, "message": "", "confidence": 0.2}') is None
    assert parse_verdict("no json here") is None
    assert parse_verdict('{broken json} {"related_id": "D-001", "contradicts": true, "message": "m", "confidence": "0.9"}')["confidence"] == 0.9


def test_parse_bullets():
    assert parse_bullets("Here:\n- Ask about Q-003\n* Confirm A-006 owner\n- Third\n- Fourth") == [
        "Ask about Q-003", "Confirm A-006 owner", "Third"]


def test_parse_bullets_strips_quotes_and_invented_ids():
    reply = '- "Q-003: What is the exit criteria for discovery?"\n- Confirm owner for A-006'
    assert parse_bullets(reply, known_ids={"A-006"}) == ["What is the exit criteria for discovery?", "Confirm owner for A-006"]


def test_assess_prompt_lists_items_and_conversation():
    prompt = assess_prompt("Others: discovery can take six weeks", [D001])
    assert "D-001 (decision, active, 2026-10-01-1334): Discovery is capped at one month." in prompt
    assert prompt.rstrip().endswith("JSON:")


@pytest.mark.integration
def test_local_judge_flags_real_contradiction_and_ignores_agreement():
    from chitragupta.live.judge import LocalJudge

    judge = LocalJudge()
    flagged = judge.assess("Others: I think discovery should run for six weeks, one month is too short.", [D001])
    assert flagged and flagged["related_id"] == "D-001" and flagged["contradicts"] and flagged["confidence"] >= 0.75
    agreed = judge.assess("Others: right, so we have one month for discovery, let's plan the weeks.", [D001])
    assert agreed is None or not agreed["contradicts"]


def test_prompts_carry_no_built_in_names_and_use_the_configured_ones():
    import inspect

    from chitragupta.live import judge as module
    from chitragupta.live.judge import suggest_system

    source = inspect.getsource(module)
    assert "Suhas" not in source and "Mohan" not in source
    assert '"Me"' in suggest_system(["Asha", "Ashu"]) and "Asha, Ashu" in suggest_system(["Asha", "Ashu"])
    assert "(" not in suggest_system([]).split("\n")[0]  # no empty "(also called )"
