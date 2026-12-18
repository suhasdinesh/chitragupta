"""Ask about a project's meetings (streamed answers), and the setup/repair dialog (model install progress)."""

import json
import uuid

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, GLib, Gtk  # noqa: E402

from chitragupta_linux.data import Project
from chitragupta_linux.ui_common import background, label, page


def ask_page(window, project: Project) -> Gtk.Widget:
    root, box, _ = page("Ask", project.name)
    chat_id = uuid.uuid4().hex[:12]
    conversation = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
    box.append(conversation)
    box.append(label("Ask anything about this project's meetings: decisions, who said what, what's still open.", "dim-label"))
    entry = Gtk.Entry(placeholder_text="e.g. What did we decide about the planner agent?", hexpand=True)
    send = Gtk.Button(label="Ask", css_classes=["suggested-action"])
    row = Gtk.Box(spacing=6)
    row.append(entry)
    row.append(send)
    box.append(row)

    def ask(*_):
        question = entry.get_text().strip()
        if not question:
            return
        entry.set_text("")
        conversation.append(label(question, "heading"))
        answer = label("…", selectable=True)
        conversation.append(answer)
        send.set_sensitive(False)
        text = []

        def work():
            for line in window.engine.stream(["ask", str(project.sakshi), question, "--json", "--chat", chat_id,
                                              "--backend", window.ask_backend()]):
                try:
                    event = json.loads(line)
                except ValueError:
                    continue
                if event.get("type") == "text":
                    text.append(event["text"])
                    GLib.idle_add(answer.set_label, "".join(text))
                elif event.get("type") == "error":
                    GLib.idle_add(answer.set_label, f"⚠ {event.get('text')}")

        background(work, lambda _: send.set_sensitive(True),
                   lambda error: (answer.set_label(f"⚠ {error}"), send.set_sensitive(True)))

    send.connect("clicked", ask)
    entry.connect("activate", ask)
    return root


def setup_dialog(window) -> None:
    """Runs `chitragupta setup --json` and shows each model's progress. Safe to run again (skips what's there)."""
    dialog = Adw.Dialog(title="Set Up Chitragupta", content_width=480)
    view = Adw.ToolbarView()
    view.add_top_bar(Adw.HeaderBar())
    group = Adw.PreferencesGroup(margin_top=12, margin_bottom=18, margin_start=18, margin_end=18,
                                 description="Downloads and prepares the on-device speech model (about 3 GB). Keep the computer online.")
    rows = {}
    view.set_content(group)
    dialog.set_child(view)

    def update(step: dict):
        row = rows.get(step["id"])
        if row is None:
            row = rows[step["id"]] = Adw.ActionRow(title=step["id"].capitalize())
            group.add(row)
        progress = f" · {int(step['progress'] * 100)}%" if step.get("progress") not in (None, 1.0) else ""
        row.set_subtitle(f"{step['state']}: {step.get('detail', '')}{progress}")

    def work():
        for line in window.engine.stream(["setup", "--json"]):
            try:
                step = json.loads(line)
            except ValueError:
                continue
            if step.get("type") == "step":
                GLib.idle_add(update, step)

    background(work, lambda _: window.toast("Setup finished"), window.show_error)
    dialog.present(window)
