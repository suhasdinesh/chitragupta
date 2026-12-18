"""The Linux app: one instance per user (a second launch, e.g. from the tray, talks to the running one), the window,
the recorder, the browser bridge and the worker supervisor, ticking once a second.

    chitragupta-linux            open the window
    chitragupta-linux --record   start recording (opens the details dialog)
    chitragupta-linux --stop     stop the current recording
    chitragupta-linux --quit     save any recording and quit (the tray's Quit)
"""

import datetime as dt
import sys
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gio, GLib  # noqa: E402

from chitragupta.home import app_home  # noqa: E402
from chitragupta.platform_paths import logs_dir  # noqa: E402
from chitragupta_linux.data import Engine, Library  # noqa: E402
from chitragupta_linux.recorder import Recorder  # noqa: E402
from chitragupta_linux.services import BrowserBridge, WorkerSupervisor  # noqa: E402
from chitragupta_linux.calendar_watch import REFRESH_S, due_prompts, notification_text  # noqa: E402
from chitragupta_linux.ui_common import background, install_css  # noqa: E402

APP_ID = "app.chitragupta.Chitragupta"


class ChitraguptaApp(Adw.Application):
    def __init__(self):
        super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.HANDLES_COMMAND_LINE)
        self.home = app_home()
        self.home.mkdir(parents=True, exist_ok=True)
        self.library = Library(self.home)
        self.engine = Engine(self.home)
        self.recorder = Recorder()
        self.bridge = BrowserBridge(self.home)
        self.worker = WorkerSupervisor(self.engine.watch_command(), logs_dir() / "worker.log",
                                       env={"CHITRAGUPTA_HOME": str(self.home)})
        self.window = None
        self.ask_backend = "claude"
        self.recording_info: dict | None = None
        self._ticks = 0
        self.add_main_option("record", 0, GLib.OptionFlags.NONE, GLib.OptionArg.NONE, "Start recording", None)
        self.add_main_option("stop", 0, GLib.OptionFlags.NONE, GLib.OptionArg.NONE, "Stop recording", None)
        self.add_main_option("quit", 0, GLib.OptionFlags.NONE, GLib.OptionArg.NONE, "Quit (saves a recording first)", None)

    def do_startup(self):
        Adw.Application.do_startup(self)
        install_css()
        self.calendar_events: list[dict] = []
        self.prompted: set[str] = set()
        record_event = Gio.SimpleAction.new("record-event", GLib.VariantType.new("s"))
        record_event.connect("activate", lambda _a, value: self._record_event(value.get_string()))
        self.add_action(record_event)
        GLib.timeout_add_seconds(1, self._tick)
        self.hold()  # keeps running (and recording) with the window closed; the tray brings it back

    def do_activate(self):
        if self.window is None:
            from chitragupta_linux.window import Window

            self.window = Window(self)
        self.window.present()

    def do_command_line(self, command_line):
        options = command_line.get_options_dict().end().unpack()
        if options.get("quit"):
            self.stop_recording()
            self.release()  # undo hold(): the app ends once its window is gone
            if self.window:
                self.window.destroy()
            self.quit()
            return 0
        self.activate()
        if options.get("record") and not self.recorder.recording:
            self.window.toggle_recording()
        elif options.get("stop") and self.recorder.recording:
            self.stop_recording()
        return 0

    # ---- recording -----------------------------------------------------------------------------------------------
    def start_recording(self, project, title, description="", attendees=(), mode="quiet", in_person=False,
                        review_before_ledger=None, meet_code=None, event_id=None):
        try:
            self.recorder.start(project.sakshi, project.name, title, description, attendees, mode,
                                source="app:browser" if meet_code else "system", in_person=in_person,
                                review_before_ledger=review_before_ledger, calendar_event_id=event_id, meet_code=meet_code)
        except RuntimeError as error:
            self.window and self.window.show_error(error)
            return
        self.recording_info = {"project": project.name, "project_path": str(project.path), "title": title,
                               "meet_code": meet_code, "started_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")}
        self._publish()
        if self.window:
            self.window.refresh()

    def stop_recording(self):
        if not self.recorder.recording:
            return
        self.recorder.stop()
        self.recording_info = None
        self._publish()
        if self.window:
            self.window.toast("Recording saved; it's transcribed shortly")
            self.window.refresh()

    def _publish(self):
        self.bridge.publish(self.recording_info)
        if self.window:
            started = dt.datetime.fromisoformat(self.recording_info["started_at"]) if self.recording_info else None
            seconds = int((dt.datetime.now(dt.timezone.utc) - started).total_seconds()) if started else 0
            info = self.recording_info or {}
            self.window.set_recording(info.get("title"), info.get("project"), seconds)

    # ---- once a second -----------------------------------------------------------------------------------------
    def _tick(self):
        self._ticks += 1
        for request in self.bridge.take_requests():
            self._browser_request(request)
        if self.recorder.recording:
            for problem in self.recorder.check():
                self.window and self.window.toast(problem)
        self._publish()
        if self._ticks % 5 == 1:
            self.worker.tick()
            if self.window:
                self.window.set_problem(self.worker.problem, self.worker.needs_repair)
        if self._ticks % REFRESH_S == 1:
            background(lambda: self.engine.json(["calendar-events", "--hours", "18"]),
                       lambda events: setattr(self, "calendar_events", events or []), lambda _e: None)
        if not self.recorder.recording:
            for event in due_prompts(self.calendar_events, dt.datetime.now().astimezone(), self.prompted):
                self._offer(event)
        return True

    # ---- calendar "Record?" prompts ------------------------------------------------------------------------------
    def _offer(self, event: dict):
        title, body = notification_text(event)
        note = Gio.Notification.new(title)
        note.set_body(body)
        note.set_priority(Gio.NotificationPriority.HIGH)
        note.add_button_with_target("Record", "app.record-event", GLib.Variant.new_string(event["id"]))
        note.set_default_action_and_target("app.record-event", GLib.Variant.new_string(event["id"]))
        self.send_notification(f"calendar-{event['id']}", note)

    def _record_event(self, event_id: str):
        event = next((e for e in self.calendar_events if e["id"] == event_id), None)
        if not event or self.recorder.recording:
            return
        project = next((p for p in self.library.projects() if str(p.path) == event.get("project_path")), None)
        if project:
            self.start_recording(project, event["title"], event.get("description", ""), event.get("attendees", []),
                                 meet_code=event.get("meet_code"), event_id=event["id"])
        else:  # unknown project: ask, with the title filled in
            self.activate()
            self.window.toggle_recording(prefill={"title": event["title"], "description": event.get("description", ""),
                                                  "attendees": event.get("attendees", []), "meet_code": event.get("meet_code"),
                                                  "event_id": event["id"]})

    def _browser_request(self, request):
        if request.action == "stop":
            self.stop_recording()
            return
        if self.recorder.recording:
            return
        project = next((p for p in self.library.projects() if str(p.path) == request.project_path), None)
        if project:
            self.start_recording(project, request.title or "Meeting", request.description, request.attendees,
                                 meet_code=request.meet_code, event_id=request.event_id)

    def do_shutdown(self):
        if self.recorder.recording:
            self.recorder.stop()
        self.bridge.publish(None)
        self.worker.stop()
        Adw.Application.do_shutdown(self)


def main() -> int:
    return ChitraguptaApp().run(sys.argv)


if __name__ == "__main__":
    sys.exit(main())
