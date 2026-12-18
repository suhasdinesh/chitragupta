"""A meeting (summary, transcript, its ledger items, Transcribe Again / Redo / Delete) and a project's ledger."""

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gtk  # noqa: E402

from chitragupta_linux.data import Meeting, Project
from chitragupta_linux.markdown import to_pango
from chitragupta_linux.ui_common import background, confirm, label, page, pill

TYPE_TITLES = {"decision": "Decisions", "action": "Actions", "question": "Open questions", "constraint": "Constraints",
               "risk": "Risks", "idea": "Ideas"}
CLOSE_CHOICES = {"action": [("Done", "done"), ("Drop", "dropped")], "question": [("Answered", "answered")],
                 "risk": [("Mitigated", "mitigated"), ("Closed", "closed")], "idea": [("Adopt", "adopted"), ("Drop", "dropped")],
                 "decision": [("Superseded", "superseded")], "constraint": [("Superseded", "superseded")]}


def _status_text(m: Meeting) -> str:
    if m.status == "processing" and m.progress is not None:
        return f"Transcribing… {int(m.progress * 100)}%"
    return {"recording": "Recording", "recorded": "Waiting to be transcribed", "processing": "Transcribing…",
            "transcribed": "Transcribed", "failed": "Failed"}.get(m.status, m.status or "")


def meeting_page(window, project: Project, meeting: Meeting) -> Gtk.Widget:
    when = meeting.started_at.strftime("%a %d %b %Y · %H:%M") if meeting.started_at else ""
    root, box, header = page(meeting.title, when)

    menu = Gtk.MenuButton(icon_name="view-more-symbolic", tooltip_text="Process")
    pop = Gtk.Popover()
    actions = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, margin_top=6, margin_bottom=6, margin_start=6, margin_end=6)
    for text, handler, enabled in (
        ("Transcribe Again…", lambda *_: _requeue(window, meeting, False), not meeting.busy),
        ("Redo Summary and Ledger…", lambda *_: _requeue(window, meeting, True), not meeting.busy),
        ("Show in Files", lambda *_: Gtk.FileLauncher.new(_gfile(meeting.folder)).launch(window, None, None, None), True),
        ("Delete Meeting…", lambda *_: _delete(window, project, meeting), not meeting.busy),
    ):
        button = Gtk.Button(label=text, sensitive=enabled, has_frame=False)
        button.connect("clicked", lambda b, h=handler: (pop.popdown(), h()))
        if text.startswith("Delete"):
            button.add_css_class("destructive-action")
        actions.append(button)
    pop.set_child(actions)
    menu.set_popover(pop)
    header.pack_end(menu)

    facts = Gtk.Box(spacing=6)
    for text, css in ((_status_text(meeting), "green" if meeting.status == "transcribed" else "gold"),
                      (meeting.mode.capitalize(), ""), (f"{int(meeting.duration_s // 60)} min", "")):
        if text:
            facts.append(pill(text, css))
    box.append(facts)
    if meeting.description:
        box.append(label(meeting.description, "dim-label"))
    if meeting.attendees:
        box.append(label("With " + ", ".join(meeting.attendees), "dim-label"))

    if meeting.summary:
        group = Adw.PreferencesGroup(title="Summary")
        summary = label("", selectable=True)
        summary.set_markup(to_pango(meeting.summary.strip()))
        group.add(summary)
        box.append(group)

    items = [e for e in window.library.ledger(project).entries if e.meeting == meeting.name]
    if items:
        group = Adw.PreferencesGroup(title=f"Ledger items from this meeting ({len(items)})")
        for e in items:
            row = Adw.ActionRow(title=e.statement, subtitle=f"{e.id} · {e.type} · {e.timestamp}" + (f" · {e.owner}" if e.owner else ""))
            row.set_title_lines(3)
            group.add(row)
        box.append(group)

    transcript = meeting.transcript
    group = Adw.PreferencesGroup(title="Transcript")
    if transcript:
        text = Gtk.TextView(editable=False, cursor_visible=False, wrap_mode=Gtk.WrapMode.WORD_CHAR,
                            left_margin=12, right_margin=12, top_margin=10, bottom_margin=10)
        buffer = text.get_buffer()
        buffer.insert_markup(buffer.get_start_iter(), to_pango(transcript.strip()), -1)
        text.add_css_class("card")
        text.set_margin_top(4)
        group.add(text)
    else:
        group.add(label("No transcript yet." if meeting.busy or meeting.status == "recorded" else "No transcript.", "dim-label"))
    box.append(group)
    return root


def _gfile(path):
    from gi.repository import Gio

    return Gio.File.new_for_path(str(path))


def _requeue(window, meeting: Meeting, ledger_only: bool) -> None:
    body = ("The transcript stays. The summary is rewritten and this meeting's ledger items are replaced."
            if ledger_only else "The transcript, summary and this meeting's ledger items are all redone from the audio.")
    body += " Changes you made to those items start over."
    confirm(window, "Redo the summary and ledger?" if ledger_only else "Transcribe this meeting again?", body,
            "Redo" if ledger_only else "Transcribe Again", False,
            lambda: background(lambda: window.engine.requeue(meeting, ledger_only), lambda _: window.toast("Sent back to the worker"),
                               window.show_error))


def _delete(window, project: Project, meeting: Meeting) -> None:
    items = sum(1 for e in window.library.ledger(project).entries if e.meeting == meeting.name)
    body = "Its recording, transcript and summary go to the Trash. "
    body += (f"The {items} ledger item{'s' if items != 1 else ''} it added are removed, along with any status changes it made, "
             "and commitments from it disappear. " if items else "It added nothing to the ledger. ")
    body += "Names and terms learned only from this meeting are forgotten."

    def done(_):
        window.toast("Meeting deleted")
        window.refresh(select_first=True)

    confirm(window, f"Delete “{meeting.title}”?", body, "Delete Meeting", True,
            lambda: background(lambda: window.engine.delete_meeting(meeting), done, window.show_error))


def ledger_page(window, project: Project) -> Gtk.Widget:
    ledger = window.library.ledger(project)
    open_count = sum(e.is_open for e in ledger.entries)
    root, box, _ = page("Ledger", f"{project.name} · {open_count} open")
    if ledger.pending_reviews:
        group = Adw.PreferencesGroup(title=f"Needs your review ({len(ledger.pending_reviews)})")
        for r in ledger.pending_reviews:
            group.add(Adw.ActionRow(title=r.get("new_statement", ""), subtitle=f"May contradict {r.get('existing_id')}: {r.get('explanation', '')}"))
        box.append(group)
    for kind, title in TYPE_TITLES.items():
        entries = [e for e in ledger.entries if e.type == kind and e.is_open]
        if not entries:
            continue
        group = Adw.PreferencesGroup(title=f"{title} ({len(entries)})")
        for e in entries:
            where = "added by you" if e.meeting == "manual" else f"{e.meeting} {e.timestamp}"
            extra = " · ".join(x for x in (e.owner, f"due {e.due}" if e.due else "") if x)
            row = Adw.ActionRow(title=e.statement, subtitle=f"{e.id} · {e.who} · {where}" + (f" · {extra}" if extra else ""))
            row.set_title_lines(4)
            for text, status in CLOSE_CHOICES.get(kind, []):
                button = Gtk.Button(label=text, valign=Gtk.Align.CENTER)
                button.connect("clicked", lambda _b, eid=e.id, st=status: background(
                    lambda: window.engine.set_status(project.sakshi, eid, st), lambda _: window.refresh(), window.show_error))
                row.add_suffix(button)
            group.add(row)
        box.append(group)
    if not ledger.entries:
        box.append(Adw.StatusPage(title="Nothing in the ledger yet", description="Decisions, actions, questions and risks from this project's meetings show up here.",
                                  icon_name="view-list-symbolic"))
    return root
