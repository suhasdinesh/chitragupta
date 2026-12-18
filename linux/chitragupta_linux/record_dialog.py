"""Start a recording: project, title, context and attendees (plus mode and in-person), then the app records."""

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gtk  # noqa: E402

MODES = (("quiet", "Quiet: record only"), ("assist", "Assist: live help"), ("critical", "Critical: best cloud transcript"))


def record_dialog(window, on_start, prefill: dict | None = None) -> None:
    """`prefill` (from a calendar event): title, description, attendees, meet_code, event_id."""
    prefill = prefill or {}
    projects = window.library.projects()
    if not projects:
        window.add_project()
        return
    dialog = Adw.Dialog(title="New Recording", content_width=460)
    view = Adw.ToolbarView()
    head = Adw.HeaderBar()
    start = Gtk.Button(label="Start Recording", css_classes=["destructive-action"])
    head.pack_end(start)
    view.add_top_bar(head)
    group = Adw.PreferencesGroup(margin_top=12, margin_bottom=18, margin_start=18, margin_end=18,
                                 description="A title, a line of context and who's attending make the summary and ledger far more useful.")
    project = Adw.ComboRow(title="Project", model=Gtk.StringList.new([p.name for p in projects]))
    title = Adw.EntryRow(title="Title")
    description = Adw.EntryRow(title="Description (optional)")
    attendees = Adw.EntryRow(title="Attendees (optional, comma-separated)")
    mode = Adw.ComboRow(title="Mode", model=Gtk.StringList.new([t for _, t in MODES]))
    in_person = Adw.SwitchRow(title="In person", subtitle="Only the microphone; nothing from the computer's speakers.")
    review = Adw.SwitchRow(title="Brainstorm", subtitle="Review ledger items before they're added.")
    title.set_text(prefill.get("title", ""))
    description.set_text(prefill.get("description", "")[:300])
    attendees.set_text(", ".join(prefill.get("attendees", [])))
    for row in (project, title, description, attendees, mode, in_person, review):
        group.add(row)
    view.set_content(group)
    dialog.set_child(view)

    def go(*_):
        chosen = projects[project.get_selected()]
        people = [a.strip() for a in attendees.get_text().split(",") if a.strip()]
        dialog.close()
        on_start(project=chosen, title=title.get_text().strip() or "Meeting", description=description.get_text().strip(),
                 attendees=people, mode=MODES[mode.get_selected()][0], in_person=in_person.get_active(),
                 review_before_ledger=review.get_active() or None, meet_code=prefill.get("meet_code"),
                 event_id=prefill.get("event_id"))

    start.connect("clicked", go)
    title.connect("entry-activated", go)
    dialog.present(window)
