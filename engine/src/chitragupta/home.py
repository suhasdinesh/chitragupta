"""Chitragupta's app home and the per-project .sakshi folders.

App home (~/Library/Application Support/Chitragupta, or $CHITRAGUPTA_HOME):
  config.toml    budget cap, retention, local model path
  projects.json  registry of project folders [{"name", "path"}]; the Mac app reads and writes it too
  spend.jsonl    Sarvam spend log
Each registered project folder gets <folder>/.sakshi/ (git-ignored) holding its meetings and ledger.
"""

import json
import os
from dataclasses import dataclass
from pathlib import Path


SAKSHI = ".sakshi"
GITIGNORE_LINE = ".sakshi/"

PROJECT_TEMPLATE = """name = "{name}"
privacy = "cloud-ok"        # cloud-ok | local-only
default_mode = "quiet"      # quiet | assist | critical
language = "hinglish"
glossary = []               # names and jargon, e.g. ["Suhas", "Sam", "planner agent"]
"""


@dataclass(frozen=True)
class RegisteredProject:
    name: str
    path: Path

    @property
    def sakshi(self) -> Path:
        return self.path / SAKSHI


def app_home() -> Path:
    from chitragupta.platform_paths import default_app_home  # macOS: ~/Library/Application Support; Linux: XDG

    return Path(os.environ.get("CHITRAGUPTA_HOME", default_app_home())).expanduser()


def load_registry(home: Path) -> tuple[RegisteredProject, ...]:
    path = home / "projects.json"
    if not path.exists():
        return ()
    data = json.loads(path.read_text(encoding="utf-8"))
    return tuple(RegisteredProject(p["name"], Path(p["path"]).expanduser()) for p in data.get("projects", []))


def ensure_gitignored(folder: Path) -> bool:
    """Add `.sakshi/` to the folder's .gitignore. Returns True if the file changed."""
    gitignore = folder / ".gitignore"
    existing = gitignore.read_text(encoding="utf-8") if gitignore.exists() else ""
    if any(line.strip() in {".sakshi", ".sakshi/", "/.sakshi", "/.sakshi/"} for line in existing.splitlines()):
        return False
    prefix = existing if not existing or existing.endswith("\n") else existing + "\n"
    gitignore.write_text(prefix + GITIGNORE_LINE + "\n", encoding="utf-8")
    return True


def register_project(home: Path, folder: Path, name: str | None = None) -> RegisteredProject:
    """Create <folder>/.sakshi (if needed), git-ignore it, and add the folder to the registry once."""
    folder = folder.expanduser().resolve()
    existing = next((p for p in load_registry(home) if p.path.resolve() == folder), None)
    project = existing or RegisteredProject(name or folder.name, folder)

    (project.sakshi / "meetings").mkdir(parents=True, exist_ok=True)
    project_toml = project.sakshi / "project.toml"
    if not project_toml.exists():
        project_toml.write_text(PROJECT_TEMPLATE.format(name=project.name), encoding="utf-8")
    ensure_gitignored(folder)

    if existing is None:
        home.mkdir(parents=True, exist_ok=True)
        projects = [{"name": p.name, "path": str(p.path)} for p in load_registry(home)]
        projects.append({"name": project.name, "path": str(folder)})
        (home / "projects.json").write_text(json.dumps({"projects": projects}, indent=2) + "\n", encoding="utf-8")
    return project
