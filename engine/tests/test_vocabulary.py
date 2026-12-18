"""Vocabulary learned from meetings: merging, ranking, the Whisper-sized glossary and the Claude hooks."""

import datetime as dt
import json

import pytest

from chitragupta import cli, vocabulary
from chitragupta.extract import SCHEMA, build_prompt
from chitragupta.ledger import Ledger
from chitragupta.meetings import load_project
from test_auto_ledger import EXTRACTION, transcribed_meeting


def sakshi_with_project(tmp_path, glossary=("Suhas",), privacy="cloud-ok"):
    sakshi = tmp_path / ".sakshi"
    sakshi.mkdir()
    (sakshi / "project.toml").write_text(f'name = "acme"\nprivacy = "{privacy}"\nglossary = {json.dumps(list(glossary))}\n')
    return sakshi


def test_learn_merges_misspellings_and_counts_meetings(tmp_path):
    sakshi = sakshi_with_project(tmp_path)
    assert vocabulary.learn(sakshi, "m1", [{"term": "Nina", "kind": "person", "heard_as": ["Nino"]}]) == ["Nina"]
    assert vocabulary.learn(sakshi, "m2", [{"term": "nina", "kind": "person", "heard_as": ["Neeju", "Nino", "nina"]}]) == []
    entry = vocabulary.load(sakshi)["terms"]["Nina"]
    assert entry["heard_as"] == ["Nino", "Neeju"]
    assert entry["meetings"] == ["m1", "m2"]
    assert vocabulary.load(sakshi)["meetings"] == ["m1", "m2"]


def test_learn_ignores_junk(tmp_path):
    sakshi = sakshi_with_project(tmp_path)
    added = vocabulary.learn(sakshi, "m1", ["text", {"term": "x"}, {"term": None}, {"term": "  Boost  portal ",
                                                                                  "kind": "weird"}])
    assert added == ["Boost portal"]
    assert vocabulary.load(sakshi)["terms"]["Boost portal"]["kind"] == "term"


def test_ranked_prefers_terms_seen_in_more_meetings(tmp_path):
    sakshi = sakshi_with_project(tmp_path)
    vocabulary.learn(sakshi, "m1", [{"term": "Rare", "kind": "term", "heard_as": []},
                                    {"term": "Common", "kind": "term", "heard_as": []}], today=dt.date(2026, 10, 1))
    vocabulary.learn(sakshi, "m2", [{"term": "Common", "kind": "term", "heard_as": []}], today=dt.date(2026, 10, 2))
    assert vocabulary.ranked(sakshi) == ("Common", "Rare")


def test_combine_keeps_the_users_glossary_and_fits_the_prompt():
    combined = vocabulary.combine(["Suhas", "Sam"], ["sam", "Nina", "x" * 50], max_chars=25)
    assert combined == ("Suhas", "Sam", "Nina")


def test_project_vocabulary_includes_learned_terms(tmp_path):
    sakshi = sakshi_with_project(tmp_path)
    vocabulary.learn(sakshi, "m1", [{"term": "Nina", "kind": "person", "heard_as": ["Nino"]}])
    project = load_project(sakshi)
    assert project.glossary == ("Suhas",)  # the user's own list is untouched
    assert project.vocabulary == ("Suhas", "Nina")
    assert vocabulary.hints(sakshi, project.vocabulary) == "Suhas, Nina (heard as Nino)"


def test_forget(tmp_path):
    sakshi = sakshi_with_project(tmp_path)
    vocabulary.learn(sakshi, "m1", [{"term": "Nina", "kind": "person", "heard_as": []}])
    assert vocabulary.forget(sakshi, "nina")
    assert not vocabulary.forget(sakshi, "nina")
    assert load_project(sakshi).vocabulary == ("Suhas",)


def test_extraction_asks_for_vocabulary_with_hints(tmp_path):
    sakshi = sakshi_with_project(tmp_path)
    prompt = build_prompt(load_project(sakshi), "m1", "2026-10-22", Ledger((), ()), glossary="Nina (heard as Nino)")
    assert "`vocabulary`" in prompt and "Nina (heard as Nino)" in prompt
    assert "vocabulary" in SCHEMA["required"]


def test_ledger_pass_learns_vocabulary(tmp_path):
    folder = transcribed_meeting(tmp_path)
    result = {**EXTRACTION, "vocabulary": [{"term": "Boost", "kind": "term", "heard_as": ["Excelerate"]}]}
    prompts = []
    cli.update_ledger(folder, extractor=lambda prompt, transcript: prompts.append(prompt) or result)
    sakshi = folder.parent.parent
    assert "Boost" in vocabulary.load(sakshi)["terms"]
    assert "Boost" in load_project(sakshi).vocabulary


def test_learn_past_vocabulary_reads_each_meeting_once(tmp_path):
    folder = transcribed_meeting(tmp_path)
    sakshi = folder.parent.parent
    calls = []

    def fake(prompt, transcript, schema):
        calls.append(schema["required"])
        return {"vocabulary": [{"term": "Launch", "kind": "term", "heard_as": ["Lift off"]}]}

    assert cli.learn_past_vocabulary(sakshi, extractor=fake) == 1
    assert cli.learn_past_vocabulary(sakshi, extractor=fake) == 0  # already learned from
    assert calls == [["vocabulary"]]
    assert vocabulary.load(sakshi)["terms"]["Launch"]["heard_as"] == ["Lift off"]


def test_learn_past_vocabulary_refuses_local_only(tmp_path):
    folder = transcribed_meeting(tmp_path, privacy="local-only")
    with pytest.raises(ValueError):
        cli.learn_past_vocabulary(folder.parent.parent, extractor=lambda *a, **k: {})
