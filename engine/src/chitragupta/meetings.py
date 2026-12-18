"""Meetings across registered projects: meta.toml, discovery, retention and the MEETINGS.md log."""

import datetime as dt
from dataclasses import dataclass
from pathlib import Path

import tomli_w
import tomllib

from chitragupta.home import load_registry
from chitragupta.ledger import withdraw_meeting
from chitragupta.vocabulary import combine, ranked

AUDIO_SUFFIXES = (".caf", ".flac", ".wav")


@dataclass(frozen=True)
class Project:
    name: str
    privacy: str
    default_mode: str
    language: str
    glossary: tuple[str, ...]
    repo_path: str
    sources_path: str
    review_before_ledger: bool = False  # default for new meetings: ledger items wait for the user's review
    learned: tuple[str, ...] = ()  # vocabulary learned from meetings (vocabulary.json), most useful first

    @property
    def vocabulary(self) -> tuple[str, ...]:
        """What the transcribers are told to expect: the user's glossary, then learned terms that fit."""
        return combine(self.glossary, self.learned)


@dataclass(frozen=True)
class VaultConfig:
    monthly_budget_inr: float
    audio_retention_days: int
    apex_model_path: str
    live_model_path: str = ""  # Nemotron streaming model for live captions; empty → Moonshine


def load_config(home: Path) -> VaultConfig:
    path = home / "config.toml"
    data = tomllib.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    return VaultConfig(
        monthly_budget_inr=float(data.get("monthly_budget_inr", 500)),
        audio_retention_days=int(data.get("audio_retention_days", 30)),
        apex_model_path=str(data.get("apex_model_path", "")),
        live_model_path=str(data.get("live_model_path", "")),
    )


def load_project(folder: Path) -> Project:
    data = tomllib.loads((folder / "project.toml").read_text(encoding="utf-8"))
    return Project(
        name=data.get("name", folder.name),
        privacy=data.get("privacy", "cloud-ok"),
        default_mode=data.get("default_mode", "quiet"),
        language=data.get("language", "hinglish"),
        glossary=tuple(data.get("glossary", [])),
        repo_path=data.get("repo_path", ""),
        sources_path=data.get("sources_path", ""),
        review_before_ledger=bool(data.get("review_before_ledger", False)),
        learned=ranked(folder),
    )


def read_meta(folder: Path) -> dict:
    return tomllib.loads((folder / "meta.toml").read_text(encoding="utf-8"))


def update_meta(folder: Path, **changes) -> dict:
    """Write meta.toml with `changes` merged in; returns the new meta (the old dict is not mutated)."""
    new = {**read_meta(folder), **changes}
    tmp = folder / "meta.toml.tmp"
    tmp.write_text(tomli_w.dumps(new), encoding="utf-8")
    tmp.replace(folder / "meta.toml")
    return new


def requeue(folder: Path, ledger_only: bool = False) -> dict:
    """Send a meeting back to the worker: re-transcribe it (needs its audio), or only redo the summary + ledger
    pass. Its earlier ledger contribution is withdrawn first so nothing is duplicated. Also unsticks a meeting
    left in "processing" by a worker that died."""
    meta = read_meta(folder)
    if meta.get("status") == "recording":
        raise ValueError(f"{folder.name} is still recording")
    if not ledger_only and not any((folder / t.get("file", "")).is_file() for t in meta.get("tracks", {}).values()):
        raise ValueError(f"{folder.name} has no audio to transcribe; redo only the summary and ledger")
    if ledger_only and not (folder / "transcript.md").exists():
        raise ValueError(f"{folder.name} has no transcript yet")
    withdraw_meeting(folder.parent.parent, folder.name)
    new = {k: v for k, v in meta.items() if not k.startswith("ledger_")} | {"ledger_attempts": 0}
    if not ledger_only:
        new["status"] = "recorded"
    tmp = folder / "meta.toml.tmp"
    tmp.write_text(tomli_w.dumps(new), encoding="utf-8")
    tmp.replace(folder / "meta.toml")
    return new


def _meeting_folders(home: Path) -> list[Path]:
    """Every meeting folder in every registered project's .sakshi/meetings."""
    return sorted(m.parent for p in load_registry(home) for m in p.sakshi.glob("meetings/*/meta.toml"))


def find_pending(home: Path) -> list[Path]:
    """Meetings that finished recording and still need processing, oldest first."""
    pending = [f for f in _meeting_folders(home) if read_meta(f).get("status") == "recorded"]
    return sorted(pending, key=lambda f: read_meta(f).get("started_at", ""))


MAX_LEDGER_ATTEMPTS = 3
LEDGER_FINAL = {"done", "failed", "skipped_local_only", "awaiting_review"}


def ledger_pending(home: Path) -> list[Path]:
    """Transcribed meetings still waiting for their summary + ledger pass, oldest first."""
    pending = []
    for folder in _meeting_folders(home):
        meta = read_meta(folder)
        if meta.get("status") != "transcribed" or meta.get("merged_into"):
            continue
        if meta.get("ledger_status") in LEDGER_FINAL or meta.get("ledger_attempts", 0) >= MAX_LEDGER_ATTEMPTS:
            continue
        pending.append((meta.get("started_at", ""), folder))
    return [folder for _, folder in sorted(pending)]


def expired_audio(home: Path, today: dt.date, days: int) -> list[Path]:
    """Audio files past retention in processed, unpinned, non-upgraded meetings."""
    expired = []
    for folder in _meeting_folders(home):
        meta = read_meta(folder)
        if meta.get("status") != "transcribed" or meta.get("pinned") or meta.get("upgraded"):
            continue
        started = dt.datetime.fromisoformat(meta["started_at"]).date()
        if (today - started).days <= days:
            continue
        expired += sorted(p for p in folder.iterdir() if p.suffix in AUDIO_SUFFIXES)
    return expired


def _duration(seconds: float) -> str:
    total = int(seconds)
    hours, rest = divmod(total, 3600)
    minutes, secs = divmod(rest, 60)
    return f"{hours}:{minutes:02d}:{secs:02d}" if hours else f"{minutes:02d}:{secs:02d}"


def render_meetings_md(project_name: str, sakshi: Path) -> str:
    """The meeting log: newest first, with title, description, length, links and summary."""
    metas = []
    for meta_file in sakshi.glob("meetings/*/meta.toml"):
        meta = read_meta(meta_file.parent)
        if not meta.get("merged_into"):
            metas.append((meta_file.parent, meta))
    metas.sort(key=lambda item: item[1].get("started_at", ""), reverse=True)

    lines = [f"# {project_name} — meetings", "",
             "Written by Chitragupta. Newest first; open a transcript for the exact words.", ""]
    for folder, meta in metas:
        started = dt.datetime.fromisoformat(meta["started_at"]) if meta.get("started_at") else None
        when = started.strftime("%Y-%m-%d %H:%M") if started else folder.name
        lines.append(f"## {when} — {meta.get('title') or folder.name}")
        if meta.get("description"):
            lines.append(f"*{meta['description']}*")
        facts = [_duration(meta.get("duration_s", 0)), meta.get("mode", ""), meta.get("engine", meta.get("status", ""))]
        links = [f"[{name}](meetings/{folder.name}/{name}.md)" for name in ("transcript", "summary")
                 if (folder / f"{name}.md").exists()]
        lines += ["", " · ".join(x for x in facts + links if x), ""]
        summary = folder / "summary.md"
        if summary.exists():
            lines += [summary.read_text(encoding="utf-8").strip(), ""]
    return "\n".join(lines).rstrip() + "\n"
