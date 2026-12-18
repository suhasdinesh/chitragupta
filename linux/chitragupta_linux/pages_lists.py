"""Commitments (I owe / Waiting on, add, edit, done, drop) and the Calendar (a week of meetings)."""

import datetime as dt

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gtk  # noqa: E402

from chitragupta_linux.ui_common import background, clear, label, page


def commitments_page(window) -> Gtk.Widget:
    root, box, header = page("Commitments")
    add = Gtk.Button(icon_name="list-add-symbolic", tooltip_text="Add a commitment")
    header.pack_end(add)
    switcher = Tabs((("mine", "I owe"), ("waiting", "Waiting on")))
    box.append(switcher.widget)
    listing = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)
    box.append(listing)
    state = {"items": []}

    def render(*_):
        clear(listing)
        kind = switcher.get_active_name() or "mine"
        shown = [c for c in state["items"] if c["kind"] == kind]
        if not shown:
            listing.append(Adw.StatusPage(title="Nothing on your plate" if kind == "mine" else "No one owes you anything",
                                          icon_name="object-select-symbolic",
                                          description="Actions from meetings show up here. Add your own with +."))
            return
        today = dt.date.today().isoformat()
        for title, pick in (("Overdue", lambda c: c["overdue"]), ("Upcoming", lambda c: not c["overdue"] and c["due"]),
                            ("No date", lambda c: not c["due"])):
            group_items = [c for c in shown if pick(c)]
            if not group_items:
                continue
            group = Adw.PreferencesGroup(title=f"{title} ({len(group_items)})")
            for c in group_items:
                bits = [c["project"], (f"from {c['owner']}" if kind == "waiting" and c.get("owner") else None),
                        (f"due {c['due']}" if c["due"] else None), ("added by you" if c.get("manual") else f"said at {c['timestamp']}")]
                row = Adw.ActionRow(title=c["statement"], subtitle=" · ".join(b for b in bits if b))
                row.set_title_lines(3)
                done = Gtk.CheckButton(valign=Gtk.Align.CENTER, tooltip_text="Mark done")
                done.connect("toggled", lambda b, item=c: b.get_active() and _set(window, item, "done", reload))
                row.add_prefix(done)
                more = Gtk.MenuButton(icon_name="view-more-symbolic", valign=Gtk.Align.CENTER, has_frame=False)
                pop = Gtk.Popover()
                items_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, margin_top=6, margin_bottom=6, margin_start=6, margin_end=6)
                for text, handler in (("Edit…", lambda item=c: _edit_dialog(window, item, reload)),
                                      ("Drop", lambda item=c: _set(window, item, "dropped", reload))):
                    b = Gtk.Button(label=text, has_frame=False)
                    b.connect("clicked", lambda _b, h=handler, p=pop: (p.popdown(), h()))
                    items_box.append(b)
                pop.set_child(items_box)
                more.set_popover(pop)
                row.add_suffix(more)
                if c["overdue"] and c["due"] < today:
                    row.add_css_class("error")
                group.add(row)
            listing.append(group)

    def reload():
        background(window.engine.commitments, lambda items: (state.__setitem__("items", items), render()), window.show_error)

    switcher.on_change = render
    add.connect("clicked", lambda *_: _edit_dialog(window, None, reload, waiting=(switcher.get_active_name() == "waiting")))
    reload()
    return root


class Tabs:
    """Linked toggle buttons acting as one choice (libadwaita 1.5 on Ubuntu 24.04 has no ToggleGroup)."""

    def __init__(self, choices):
        self.widget = Gtk.Box(css_classes=["linked"], halign=Gtk.Align.START)
        self.buttons = {}
        self.on_change = None
        first = None
        for name, title in choices:
            button = Gtk.ToggleButton(label=title, group=first)
            first = first or button
            button.connect("toggled", self._toggled)
            self.buttons[name] = button
            self.widget.append(button)
        first.set_active(True)

    def _toggled(self, button):
        if button.get_active() and self.on_change:
            self.on_change()

    def get_active_name(self):
        return next((n for n, b in self.buttons.items() if b.get_active()), None)


def _set(window, item: dict, status: str, reload) -> None:
    background(lambda: window.engine.set_status(item["sakshi"], item["id"], status), lambda _: reload(), window.show_error)


def _edit_dialog(window, item: dict | None, reload, waiting: bool = False) -> None:
    """Add (item None) or edit: text, who owes it, due date, and when adding, which project (or none)."""
    dialog = Adw.Dialog(title="Edit Commitment" if item else "Add Commitment", content_width=440)
    view = Adw.ToolbarView()
    head = Adw.HeaderBar()
    save = Gtk.Button(label="Save" if item else "Add", css_classes=["suggested-action"])
    head.pack_end(save)
    view.add_top_bar(head)
    group = Adw.PreferencesGroup(margin_top=12, margin_bottom=18, margin_start=18, margin_end=18)
    text = Adw.EntryRow(title="What")
    who = Adw.EntryRow(title="Who owes it (empty = you)")
    due = Adw.EntryRow(title="Due (YYYY-MM-DD, optional)")
    if item:
        text.set_text(item["statement"])
        who.set_text(item.get("owner") or "" if item["kind"] == "waiting" else "")
        due.set_text(item.get("due") or "")
    group.add(text)
    group.add(who)
    group.add(due)
    projects = window.library.projects()
    project_row = None
    if not item:
        names = Gtk.StringList.new(["None (personal)"] + [p.name for p in projects])
        project_row = Adw.ComboRow(title="Project", model=names)
        group.add(project_row)
    view.set_content(group)
    dialog.set_child(view)

    def submit(*_):
        statement = text.get_text().strip()
        owner = who.get_text().strip()
        when = due.get_text().strip() or None
        if not statement:
            return
        if item:
            new_owner = None
            if item["kind"] == "waiting" and not owner:
                new_owner = "Me"
            elif owner != (item.get("owner") or "") and (owner or item["kind"] == "waiting"):
                new_owner = owner
            work = lambda: window.engine.edit_commitment(item["sakshi"], item["id"],  # noqa: E731
                                                         text=statement if statement != item["statement"] else None,
                                                         owner=new_owner, due=(when or "") if when != item.get("due") else None)
        else:
            index = project_row.get_selected() if project_row else 0
            sakshi = projects[index - 1].sakshi if index > 0 else None
            work = lambda: window.engine.add_commitment(statement, owner=owner, due=when, sakshi=sakshi)  # noqa: E731
        background(work, lambda _: (dialog.close(), reload()), window.show_error)

    save.connect("clicked", submit)
    dialog.present(window)


def calendar_page(window) -> Gtk.Widget:
    root, box, header = page("Calendar")
    nav = Gtk.Box(spacing=6)
    prev_b = Gtk.Button(icon_name="go-previous-symbolic", tooltip_text="Previous week")
    today_b = Gtk.Button(label="Today")
    next_b = Gtk.Button(icon_name="go-next-symbolic", tooltip_text="Next week")
    for b in (prev_b, today_b, next_b):
        nav.append(b)
    header.pack_end(nav)
    week_label = label("", "title-4")
    box.append(week_label)
    listing = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)
    box.append(listing)
    state = {"start": _monday(dt.date.today())}

    def render(events: list[dict]):
        clear(listing)
        end = state["start"] + dt.timedelta(days=6)
        week_label.set_label(f"{state['start']:%d %b} – {end:%d %b %Y}")
        for offset in range(7):
            day = state["start"] + dt.timedelta(days=offset)
            todays = [e for e in events if (e.get("start") or "")[:10] == day.isoformat()]
            if not todays:
                continue
            group = Adw.PreferencesGroup(title=("Today · " if day == dt.date.today() else "") + day.strftime("%A %d %b"))
            for e in todays:
                time = "All day" if e.get("all_day") else f"{e['start'][11:16]}–{(e.get('end') or '')[11:16]}"
                bits = [time, e.get("project") or "no project", "Meet" if e.get("meet_code") else None,
                        "declined" if e.get("my_response") == "declined" else None, e.get("calendar_name")]
                row = Adw.ActionRow(title=e["title"], subtitle=" · ".join(b for b in bits if b))
                if e.get("meet_url"):
                    join = Gtk.Button(label="Join", valign=Gtk.Align.CENTER)
                    join.connect("clicked", lambda _b, url=e["meet_url"]: Gtk.UriLauncher.new(url).launch(window, None, None, None))
                    row.add_suffix(join)
                if e.get("my_response") == "declined":
                    row.add_css_class("dim-label")
                group.add(row)
            listing.append(group)
        if not listing.get_first_child():
            listing.append(Adw.StatusPage(title="No meetings this week", icon_name="x-office-calendar-symbolic"))

    def load():
        start = state["start"]
        background(lambda: window.engine.calendar_events(start), render,
                   lambda error: (clear(listing), listing.append(Adw.StatusPage(
                       title="Calendar not available", description=str(error), icon_name="x-office-calendar-symbolic"))))

    def shift(days):
        state["start"] = state["start"] + dt.timedelta(days=days) if days else _monday(dt.date.today())
        load()

    prev_b.connect("clicked", lambda *_: shift(-7))
    next_b.connect("clicked", lambda *_: shift(7))
    today_b.connect("clicked", lambda *_: shift(0))
    load()
    return root


def _monday(day: dt.date) -> dt.date:
    return day - dt.timedelta(days=day.weekday())
