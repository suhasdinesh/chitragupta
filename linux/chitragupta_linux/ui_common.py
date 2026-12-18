"""Small GTK helpers shared by the pages: run engine calls off the main thread, toasts, and common widgets."""

import threading
from typing import Callable

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, GLib, Gtk, Pango  # noqa: E402


def background(work: Callable, done: Callable | None = None, failed: Callable[[Exception], None] | None = None):
    """Run `work` on a thread; hand its result to `done` (or the error to `failed`) back on the GTK thread."""
    def run():
        try:
            result = work()
        except Exception as error:  # surfaced to the page
            if failed:
                GLib.idle_add(failed, error)
            return
        if done:
            GLib.idle_add(done, result)

    threading.Thread(target=run, daemon=True).start()


def label(text: str, css: str | None = None, wrap: bool = True, xalign: float = 0.0, selectable: bool = False) -> Gtk.Label:
    widget = Gtk.Label(label=text, xalign=xalign, wrap=wrap, selectable=selectable)
    widget.set_wrap_mode(Pango.WrapMode.WORD_CHAR)
    if css:
        for name in css.split():
            widget.add_css_class(name)
    return widget


def pill(text: str, css: str = "") -> Gtk.Label:
    widget = Gtk.Label(label=text)
    widget.add_css_class("pill")
    for name in css.split():
        widget.add_css_class(name)
    return widget


def clear(box: Gtk.Box) -> None:
    child = box.get_first_child()
    while child is not None:
        nxt = child.get_next_sibling()
        box.remove(child)
        child = nxt


def page(title: str, subtitle: str | None = None) -> tuple[Gtk.Widget, Gtk.Box, Adw.HeaderBar]:
    """A scrolling page with a header bar; returns (root, content box, header)."""
    header = Adw.HeaderBar()
    header.set_title_widget(Adw.WindowTitle(title=title, subtitle=subtitle or ""))
    content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18, margin_top=18, margin_bottom=24,
                      margin_start=24, margin_end=24)
    clamp = Adw.Clamp(maximum_size=900, child=content)
    scroller = Gtk.ScrolledWindow(vexpand=True, child=clamp)
    view = Adw.ToolbarView()
    view.add_top_bar(header)
    view.set_content(scroller)
    return view, content, header


def confirm(parent: Gtk.Widget, heading: str, body: str, action: str, destructive: bool, on_yes: Callable) -> None:
    dialog = Adw.AlertDialog(heading=heading, body=body)
    dialog.add_response("cancel", "Cancel")
    dialog.add_response("yes", action)
    dialog.set_response_appearance("yes", Adw.ResponseAppearance.DESTRUCTIVE if destructive else Adw.ResponseAppearance.SUGGESTED)
    dialog.set_default_response("cancel")
    dialog.connect("response", lambda _d, r: on_yes() if r == "yes" else None)
    dialog.present(parent)


CSS = """
.pill { padding: 2px 9px; border-radius: 999px; background: alpha(@accent_bg_color, 0.14); font-size: 0.85em; }
.pill.gold { background: alpha(#e6a845, 0.18); color: #c98a1e; }
.pill.red { background: alpha(@error_color, 0.16); color: @error_color; }
.pill.green { background: alpha(@success_color, 0.16); color: @success_color; }
.rec-banner { background: alpha(@error_color, 0.12); border-radius: 12px; padding: 10px 14px; }
.rec-dot { color: @error_color; }
.transcript { font-family: monospace; }
.entry-card { padding: 12px 14px; }
"""


def install_css() -> None:
    from gi.repository import Gdk

    provider = Gtk.CssProvider()
    provider.load_from_string(CSS)
    Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
