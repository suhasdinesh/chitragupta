"""Settings for the whole app and for one project, on the same engine settings as the Mac app."""

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gtk  # noqa: E402

from chitragupta_linux.data import Project
from chitragupta_linux.ui_common import background, label, page

MODES = (("quiet", "Quiet"), ("assist", "Assist"), ("critical", "Critical"))


def _saved_entry(window, title: str, value: str, key: str, project: Project | None = None) -> Adw.EntryRow:
    """An entry saved when you press Enter or click its ✓ (like the Mac app's SavedTextField)."""
    row = Adw.EntryRow(title=title, show_apply_button=True)
    row.set_text(value)

    def apply(*_):
        text = row.get_text().strip()
        work = (lambda: window.engine.set_project(project, key, text)) if project else (lambda: window.engine.set_config(key, text))
        background(work, lambda _: window.toast("Saved"), window.show_error)

    row.connect("apply", apply)
    return row


def _choice(window, title: str, options, current: str, on_pick, subtitle: str = "") -> Adw.ComboRow:
    row = Adw.ComboRow(title=title, subtitle=subtitle, model=Gtk.StringList.new([t for _, t in options]))
    keys = [k for k, _ in options]
    row.set_selected(keys.index(current) if current in keys else 0)
    row.connect("notify::selected", lambda r, _p: on_pick(keys[r.get_selected()]))
    return row


def _key_row(window, title: str, is_set: bool, secret: str, link: str) -> Adw.PasswordEntryRow:
    """Paste a key and press Enter: it's saved once and never shown again."""
    row = Adw.PasswordEntryRow(title=f"{title} ({'saved' if is_set else 'not set'}): paste a new key", show_apply_button=True)

    def apply(*_):
        value = row.get_text().strip()
        if value:
            background(lambda: window.engine.set_secret(secret, value),
                       lambda _: (row.set_text(""), row.set_title(f"{title} (saved): paste a new key"), window.toast("Key saved")),
                       window.show_error)

    row.connect("apply", apply)
    row.set_tooltip_text(f"Get a key at {link}")
    return row


def app_settings_page(window) -> Gtk.Widget:
    root, box, _ = page("Settings", "Chitragupta on this computer")

    def render(status: dict):
        ai = status.get("ai") or {}
        you = Adw.PreferencesGroup(title="You", description="How meetings and the ledger refer to you, so your actions show up under Commitments.")
        you.add(_saved_entry(window, "Your names (comma-separated)", ", ".join(status.get("user_names") or []), "user_names"))
        you.add(_saved_entry(window, "Morning commitments time (HH:MM)", status.get("digest_time") or "09:00", "digest_time"))
        box.append(you)

        group = Adw.PreferencesGroup(title="AI", description="Summaries, the ledger and Ask. Local-only projects never send anything.")
        group.add(_choice(window, "Use", (("claude", "Claude (your Claude plan)"), ("gemini", "Gemini (API key, pay per use)")),
                          ai.get("provider", "claude"), lambda v: _set_config(window, "ai_provider", v, rerender=True)))
        if ai.get("provider") == "gemini":
            group.add(_key_row(window, "Gemini API key", ai.get("gemini_key_set", False), "GEMINI_API_KEY", "aistudio.google.com/apikey"))
            group.add(_saved_entry(window, "Gemini model", ai.get("gemini_model", ""), "gemini_model"))
        else:
            claude = status.get("claude") or {}
            state = "Signed in" if claude.get("logged_in") else ("Not signed in: run `claude auth login`" if claude.get("found") else "Claude Code not installed")
            group.add(Adw.ActionRow(title="Claude Code", subtitle=state))
        box.append(group)

        stt = Adw.PreferencesGroup(title="Transcription", description="Critical meetings use a cloud service; everything else runs on this computer.")
        cloud = status.get("cloud_stt") or "sarvam"
        stt.add(_choice(window, "Cloud service", (("sarvam", "Sarvam (best for Hinglish)"), ("deepgram", "Deepgram (Nova-3)")), cloud,
                        lambda v: _set_config(window, "cloud_stt", v, rerender=True)))
        if cloud == "deepgram":
            stt.add(_key_row(window, "Deepgram API key", status.get("deepgram_key_set", False), "DEEPGRAM_API_KEY", "console.deepgram.com"))
        else:
            stt.add(_key_row(window, "Sarvam API key", status.get("sarvam_key_set", False), "SARVAM_API_KEY", "dashboard.sarvam.ai"))
        stt.add(_saved_entry(window, "Monthly budget (₹)", f"{status.get('budget_inr', 500):.0f}", "monthly_budget_inr"))
        stt.add(Adw.ActionRow(title="Spent this month", subtitle=f"₹{status.get('spent_this_month_inr', 0):.2f}"))
        stt.add(_saved_entry(window, "Keep audio for (days)", str(status.get("audio_retention_days", 30)), "audio_retention_days"))
        mute = Adw.SwitchRow(title="Leave me out while I'm muted",
                             subtitle="In browser meetings (with the Chrome extension), your mic isn't transcribed while you're muted.",
                             active=status.get("respect_mute", True))
        mute.connect("notify::active", lambda r, _p: _set_config(window, "respect_mute", "true" if r.get_active() else "false"))
        stt.add(mute)
        box.append(stt)

        models = Adw.PreferencesGroup(title="On-device model")
        models.add(Adw.ActionRow(title="After-meeting transcription", subtitle=status.get("apex_model_path") or "not installed"))
        repair = Gtk.Button(label="Set Up / Repair…", valign=Gtk.Align.CENTER)
        repair.connect("clicked", lambda *_: window.open_setup())
        row = Adw.ActionRow(title="Something missing?", subtitle="Installs only what's missing.")
        row.add_suffix(repair)
        models.add(row)
        box.append(models)

    background(window.engine.status, render, window.show_error)
    return root


def _set_config(window, key: str, value: str, rerender: bool = False) -> None:
    def done(_):
        window.toast("Saved")
        if rerender:
            window.show_settings()

    background(lambda: window.engine.set_config(key, value), done, window.show_error)


def project_settings_page(window, project: Project) -> Gtk.Widget:
    root, box, _ = page(project.name, "Project settings")

    def render(status: dict):
        settings = next((p for p in status.get("projects", []) if p["path"] == str(project.path)), None)
        if not settings:
            box.append(label("This project isn't registered.", "dim-label"))
            return
        rec = Adw.PreferencesGroup(title="Recording")
        rec.add(_choice(window, "Default mode", MODES, settings["default_mode"],
                        lambda v: _set_project(window, project, "default_mode", v),
                        "Quiet records only; Assist adds live help; Critical also uses cloud transcription."))
        review = Adw.SwitchRow(title="Review ledger items first", subtitle="New meetings hold their items until you approve them.",
                               active=bool(settings.get("review_before_ledger")))
        review.connect("notify::active", lambda r, _p: _set_project(window, project, "review_before_ledger",
                                                                     "true" if r.get_active() else "false"))
        rec.add(review)
        box.append(rec)

        privacy = Adw.PreferencesGroup(title="Privacy")
        privacy.add(_choice(window, "Where it's processed", (("cloud-ok", "Cloud OK"), ("local-only", "This computer only")),
                            settings["privacy"], lambda v: _set_project(window, project, "privacy", v),
                            "This computer only: no summaries, ledger updates, Ask or cloud transcription."))
        box.append(privacy)

        glossary = Adw.PreferencesGroup(title="Glossary", description="Names and terms transcription should expect (comma-separated).")
        glossary.add(_saved_entry(window, "Glossary", ", ".join(settings.get("glossary", [])), "glossary", project=project))
        box.append(glossary)

        learned = Adw.PreferencesGroup(title="Learned from meetings", description="With how transcripts misheard them. Forget anything wrong.")
        box.append(learned)

        def show_terms(terms):
            if not terms:
                learned.add(Adw.ActionRow(title="Nothing learned yet"))
            for t in terms[:40]:
                heard = ", ".join(t["heard_as"][:4])
                row = Adw.ActionRow(title=t["term"], subtitle=f"{t['kind']} · {t['meetings']} meetings" + (f" · heard as {heard}" if heard else ""))
                forget = Gtk.Button(label="Forget", valign=Gtk.Align.CENTER, has_frame=False)
                forget.connect("clicked", lambda _b, term=t["term"], r=row: background(
                    lambda: window.engine.forget_term(project, term), lambda _: learned.remove(r), window.show_error))
                row.add_suffix(forget)
                learned.add(row)

        background(lambda: window.engine.vocabulary(project), show_terms, window.show_error)

    background(window.engine.status, render, window.show_error)
    return root


def _set_project(window, project: Project, key: str, value: str) -> None:
    background(lambda: window.engine.set_project(project, key, value), lambda _: window.toast("Saved"), window.show_error)
