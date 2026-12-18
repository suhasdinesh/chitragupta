"""The main window: sidebar (Commitments, Calendar, Settings, then each project with Ask / Ledger / Project Settings
and its meetings) and the selected page; a recording banner with Stop across the top."""

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, GLib, Gtk  # noqa: E402

from chitragupta_linux import pages_ask, pages_lists, pages_meetings, pages_settings
from chitragupta_linux.record_dialog import record_dialog
from chitragupta_linux.ui_common import background, label


class Window(Adw.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title="Chitragupta", default_width=1180, default_height=760)
        self.app = app
        self.library = app.library
        self.engine = app.engine
        self.selection = ("commitments",)

        self.toasts = Adw.ToastOverlay()
        self.split = Adw.NavigationSplitView(min_sidebar_width=250, max_sidebar_width=320)

        sidebar_view = Adw.ToolbarView()
        side_header = Adw.HeaderBar()
        side_header.set_title_widget(Adw.WindowTitle(title="Chitragupta", subtitle="Meeting records"))
        self.record_button = Gtk.Button(icon_name="media-record-symbolic", tooltip_text="Start recording", css_classes=["destructive-action"])
        self.record_button.connect("clicked", lambda *_: self.toggle_recording())
        side_header.pack_start(self.record_button)
        add = Gtk.Button(icon_name="folder-new-symbolic", tooltip_text="Add a project folder")
        add.connect("clicked", lambda *_: self.add_project())
        side_header.pack_end(add)
        sidebar_view.add_top_bar(side_header)
        self.sidebar = Gtk.ListBox(css_classes=["navigation-sidebar"], selection_mode=Gtk.SelectionMode.SINGLE)
        self.sidebar.connect("row-selected", self._row_selected)
        sidebar_view.set_content(Gtk.ScrolledWindow(child=self.sidebar, vexpand=True))
        self.split.set_sidebar(Adw.NavigationPage(title="Chitragupta", child=sidebar_view))

        self.banner = Adw.Banner(button_label="Stop")
        self.banner.connect("button-clicked", lambda *_: self.app.stop_recording())
        self.problem = Adw.Banner(button_label="Set Up / Repair…")
        self.problem.connect("button-clicked", lambda *_: self.open_setup())
        self.content_holder = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, vexpand=True)
        column = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        column.append(self.problem)
        column.append(self.banner)
        column.append(self.content_holder)
        self.content_page = Adw.NavigationPage(title="Chitragupta", child=column)
        self.split.set_content(self.content_page)

        self.toasts.set_child(self.split)
        self.set_content(self.toasts)
        self.refresh()

    # ---- sidebar ---------------------------------------------------------------------------------------------
    def _row(self, title: str, icon: str, key: tuple, subtitle: str = "") -> Gtk.ListBoxRow:
        box = Gtk.Box(spacing=10, margin_top=6, margin_bottom=6, margin_start=6, margin_end=6)
        box.append(Gtk.Image(icon_name=icon))
        text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        text.append(label(title, wrap=False))
        if subtitle:
            text.append(label(subtitle, "caption dim-label", wrap=False))
        box.append(text)
        row = Gtk.ListBoxRow(child=box)
        row.key = key
        return row

    def _header_row(self, title: str) -> Gtk.ListBoxRow:
        row = Gtk.ListBoxRow(child=label(title, "heading dim-label", wrap=False), selectable=False, activatable=False)
        row.set_margin_top(12)
        row.key = None
        return row

    def refresh(self, select_first: bool = False) -> None:
        """Rebuild the sidebar from disk and show the selected page again."""
        while (child := self.sidebar.get_first_child()) is not None:
            self.sidebar.remove(child)
        rows = [self._row("Commitments", "object-select-symbolic", ("commitments",)),
                self._row("Calendar", "x-office-calendar-symbolic", ("calendar",)),
                self._row("Settings", "emblem-system-symbolic", ("settings",))]
        for project in self.library.projects():
            rows.append(self._header_row(project.name))
            rows.append(self._row("Ask", "dialog-question-symbolic", ("ask", str(project.path))))
            rows.append(self._row("Ledger", "view-list-symbolic", ("ledger", str(project.path))))
            rows.append(self._row("Project Settings", "preferences-other-symbolic", ("project-settings", str(project.path))))
            for meeting in self.library.meetings(project):
                when = meeting.started_at.strftime("%d %b · %H:%M") if meeting.started_at else ""
                status = "" if meeting.status == "transcribed" else f" · {meeting.status}"
                rows.append(self._row(meeting.title, "audio-x-generic-symbolic", ("meeting", str(project.path), meeting.name),
                                      when + status))
        for row in rows:
            self.sidebar.append(row)
        if select_first or not any(r.key == self.selection for r in rows):
            self.selection = ("commitments",)
        target = next((r for r in rows if r.key == self.selection), rows[0])
        self.sidebar.select_row(target)
        self._show(self.selection)

    def _row_selected(self, _box, row) -> None:
        if row is None or row.key is None or row.key == self.selection:
            return
        self.selection = row.key
        self._show(row.key)
        self.split.set_show_content(True)

    # ---- pages -------------------------------------------------------------------------------------------------
    def _show(self, key: tuple) -> None:
        kind = key[0]
        project = next((p for p in self.library.projects() if len(key) > 1 and str(p.path) == key[1]), None)
        if kind == "commitments":
            widget = pages_lists.commitments_page(self)
        elif kind == "calendar":
            widget = pages_lists.calendar_page(self)
        elif kind == "settings":
            widget = pages_settings.app_settings_page(self)
        elif kind == "ledger" and project:
            widget = pages_meetings.ledger_page(self, project)
        elif kind == "ask" and project:
            widget = pages_ask.ask_page(self, project)
        elif kind == "project-settings" and project:
            widget = pages_settings.project_settings_page(self, project)
        elif kind == "meeting" and project:
            meeting = next((m for m in self.library.meetings(project) if m.name == key[2]), None)
            widget = pages_meetings.meeting_page(self, project, meeting) if meeting else Adw.StatusPage(title="Meeting not found")
        else:
            widget = Adw.StatusPage(title="Pick something on the left")
        while (child := self.content_holder.get_first_child()) is not None:
            self.content_holder.remove(child)
        widget.set_vexpand(True)
        self.content_holder.append(widget)

    def show_settings(self) -> None:
        self.selection = ("settings",)
        self.refresh()

    # ---- actions -----------------------------------------------------------------------------------------------
    def toast(self, text: str) -> None:
        self.toasts.add_toast(Adw.Toast(title=text, timeout=3))

    def show_error(self, error) -> None:
        self.toast(f"Couldn't do that: {error}")

    def toggle_recording(self, prefill: dict | None = None) -> None:
        if self.app.recorder.recording:
            self.app.stop_recording()
        else:
            record_dialog(self, self.app.start_recording, prefill)

    def set_recording(self, title: str | None, project: str | None, seconds: int) -> None:
        self.record_button.set_icon_name("media-playback-stop-symbolic" if title else "media-record-symbolic")
        self.record_button.set_tooltip_text("Stop recording" if title else "Start recording")
        if title:
            self.banner.set_title(f"● Recording · {project} · {title} · {seconds // 60}:{seconds % 60:02d}")
        self.banner.set_revealed(bool(title))

    def set_problem(self, text: str | None, repair: bool) -> None:
        if text:
            self.problem.set_title(f"Transcription has stopped: {text}")
            self.problem.set_button_label("Set Up / Repair…" if repair else "")
        self.problem.set_revealed(bool(text))

    def add_project(self) -> None:
        chooser = Gtk.FileDialog(title="Pick a folder for this project")

        def picked(dialog, result):
            try:
                folder = dialog.select_folder_finish(result)
            except GLib.Error:
                return
            background(lambda: self.engine.add_project(folder.get_path()), lambda _: (self.toast("Project added"), self.refresh()),
                       self.show_error)

        chooser.select_folder(self, None, picked)

    def open_setup(self) -> None:
        pages_ask.setup_dialog(self)

    def ask_backend(self) -> str:
        return self.app.ask_backend
