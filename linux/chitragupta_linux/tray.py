"""The tray companion: a small AppIndicator menu (Ubuntu's top bar) for Start / Stop recording and opening the app.

AppIndicator (libayatana-appindicator) is GTK3-only, so this runs as its own small process next to the GTK4 app and
drives it through the app's command line (`--record`, `--stop`, `--quit`), which reaches the running instance over
D-Bus. It shows what's recording from <app home>/recording.json, which the app keeps current.
"""

import json
import subprocess
import sys
from pathlib import Path

APP_COMMAND = [sys.executable, "-m", "chitragupta_linux.app"]
POLL_SECONDS = 2


def recording(home: Path) -> dict | None:
    path = home / "recording.json"
    try:
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None
    except (OSError, ValueError):
        return None


def status_text(state: dict | None) -> str:
    if not state:
        return "Not recording"
    return f"● Recording · {state.get('project', '')} · {state.get('title', '')}"


def run_app(*args: str) -> None:
    subprocess.Popen([*APP_COMMAND, *args], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def main() -> int:
    import gi

    gi.require_version("Gtk", "3.0")
    try:
        gi.require_version("AyatanaAppIndicator3", "0.1")
        from gi.repository import AyatanaAppIndicator3 as AppIndicator
    except (ValueError, ImportError):
        print("chitragupta-tray: install gir1.2-ayatanaappindicator3-0.1 for the tray icon", file=sys.stderr)
        return 1
    from gi.repository import GLib, Gtk

    from chitragupta.home import app_home

    home = app_home()
    indicator = AppIndicator.Indicator.new("chitragupta", "chitragupta", AppIndicator.IndicatorCategory.APPLICATION_STATUS)
    indicator.set_status(AppIndicator.IndicatorStatus.ACTIVE)
    indicator.set_title("Chitragupta")

    menu = Gtk.Menu()
    status = Gtk.MenuItem(label="Not recording", sensitive=False)
    start = Gtk.MenuItem(label="Start Recording…")
    stop = Gtk.MenuItem(label="Stop Recording")
    open_app = Gtk.MenuItem(label="Open Chitragupta")
    quit_item = Gtk.MenuItem(label="Quit Chitragupta")
    start.connect("activate", lambda *_: run_app("--record"))
    stop.connect("activate", lambda *_: run_app("--stop"))
    open_app.connect("activate", lambda *_: run_app())
    quit_item.connect("activate", lambda *_: (run_app("--quit"), Gtk.main_quit()))
    for item in (status, Gtk.SeparatorMenuItem(), start, stop, Gtk.SeparatorMenuItem(), open_app, quit_item):
        menu.append(item)
    menu.show_all()
    indicator.set_menu(menu)

    def refresh():
        state = recording(home)
        status.set_label(status_text(state))
        start.set_sensitive(state is None)
        stop.set_sensitive(state is not None)
        indicator.set_icon_full("media-record" if state else "chitragupta", "Recording" if state else "Chitragupta")
        return True

    refresh()
    GLib.timeout_add_seconds(POLL_SECONDS, refresh)
    Gtk.main()
    return 0


if __name__ == "__main__":
    sys.exit(main())
