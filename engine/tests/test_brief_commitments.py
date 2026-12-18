import datetime as dt

from chitragupta.brief import build_brief, relevance
from chitragupta.commitments import commitments, digest_text
from chitragupta.home import register_project
from chitragupta.ledger import apply_extraction


def entry(type_, statement, ts="10:00", owner=None, due=None, speaker="Speaker 4", name="Mohan"):
    return {"type": type_, "statement": statement, "speaker": speaker, "speaker_name": name, "timestamp": ts,
            "quote": statement[:20], "owner": owner, "due": due}


def project_with_ledger(home, name="acme"):
    folder = home / name
    folder.mkdir()
    sakshi = register_project(home, folder).sakshi
    m1 = sakshi / "meetings" / "2026-10-01-1334"
    m1.mkdir(parents=True)
    (m1 / "meta.toml").write_text('title = "Kickoff"\nstatus = "transcribed"\nstarted_at = "2026-10-01T13:34:33+05:30"\nduration_s = 4419.0\n')
    (m1 / "summary.md").write_text("- Discovery capped at one month.\n- Suhas and Sam own delivery.\n")
    apply_extraction(sakshi, "2026-10-01-1334", {"new_entries": [
        entry("decision", "Orchestrator sits at the top of the architecture."),
        entry("action", "Fix the lighthouse diagram", owner="Suhas, Sam", due="2026-10-05"),
        entry("action", "Meet Ravi Menon to break down ORB boxes", owner="Suhas", due="2026-10-12"),
        entry("action", "Share production test access", owner="Pradeep", due=None),
        entry("question", "Should Moodle's own AI be used?"),
        entry("risk", "Stakeholders may not give time"),
        entry("action", "Draft the control plane concept", owner=None, speaker="Me", name=None),
    ], "updates": [], "conflicts": []})
    return sakshi


def test_relevance_prefers_items_sharing_words_or_attendees():
    assert relevance("Meet Ravi Menon to break down ORB boxes", "ORB deep dive", ["Ravi Menon"]) > \
        relevance("Orchestrator sits at the top", "ORB deep dive", ["Ravi Menon"])


def test_brief_has_last_meeting_open_items_and_overdue_flags(tmp_path):
    sakshi = project_with_ledger(tmp_path)
    md = build_brief(sakshi, title="ORB deep dive", description="with Ravi Menon", attendees=["Ravi Menon"],
                     today=dt.date(2026, 10, 7))
    assert md.startswith("# Brief — ORB deep dive")
    assert "## Last time: Kickoff (2026-10-01)" in md and "- Discovery capped at one month." in md
    assert "## Open actions" in md and "⚠ overdue" in md
    assert md.index("Meet Ravi Menon") < md.index("Share production test access")  # relevant first
    assert "## Open questions" in md and "Moodle" in md
    assert "## Risks" in md and "## Recent decisions" in md
    assert "`2026-10-01-1334 10:00`" in md


def test_brief_for_empty_project(tmp_path):
    (tmp_path / "p").mkdir()
    sakshi = register_project(tmp_path, tmp_path / "p").sakshi
    md = build_brief(sakshi, title="First call", today=dt.date(2026, 10, 7))
    assert "No earlier meetings" in md


def test_commitments_finds_my_open_actions_across_projects_sorted_by_due(tmp_path):
    project_with_ledger(tmp_path, "acme")
    project_with_ledger(tmp_path, "zenith")
    items = commitments(tmp_path, names=["Suhas"], today=dt.date(2026, 10, 7))
    statements = [(c["project"], c["statement"]) for c in items]
    assert ("acme", "Share production test access") not in statements   # Pradeep's, not mine
    assert ("acme", "Draft the control plane concept") in statements    # said by Me
    assert items[0]["due"] == "2026-10-05" and items[0]["overdue"] is True
    assert all(c["id"].startswith("A-") for c in items)
    assert [c["due"] for c in items if c["due"]] == sorted(c["due"] for c in items if c["due"])


def test_digest_text_summarizes_overdue_and_due_soon(tmp_path):
    project_with_ledger(tmp_path)
    items = commitments(tmp_path, names=["Suhas"], today=dt.date(2026, 10, 7))
    text = digest_text(items, today=dt.date(2026, 10, 7))
    assert text.startswith("1 overdue")
    assert "Fix the lighthouse diagram" in text
    assert digest_text([], today=dt.date(2026, 10, 7)) == "No open commitments."
