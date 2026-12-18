"""Settings and status for the Mac app: config, per-project settings, secrets, Claude login state."""

import datetime as dt
import json
import math
import os
import re
import shutil
import subprocess
from pathlib import Path

import tomli_w
import tomllib

from chitragupta.budget import month_spend
from chitragupta.extract import _own_login_env, find_claude
from chitragupta.home import load_registry
from chitragupta.meetings import load_config, load_project, update_meta

def _bool(value: str) -> bool:
    if value not in {"true", "false"}:
        raise ValueError("must be true or false")
    return value == "true"


def _names(value: str) -> list[str]:
    return [name.strip() for name in value.split(",") if name.strip()]


CONFIG_KEYS = {
    "user_names": _names,  # how meetings and the ledger refer to you, e.g. "Suhas, Suhaas"
    "digest_time": str,    # HH:MM for the morning commitments notification
    "monthly_budget_inr": float,
    "audio_retention_days": int,
    "apex_model_path": str,
    "live_model_path": str,  # Nemotron streaming model (MLX) for live captions
    "copilot_model": str,  # model the Claude copilot uses (default "sonnet": first words in ~5 s)
    "engine_dir": str,  # where the Mac app runs `uv run chitragupta …` from
    "ai_provider": str,  # who writes summaries, the ledger and focus lines: claude (CLI login) | gemini (API key)
    "gemini_model": str,  # e.g. gemini-2.5-flash-lite; the app lists what the key can use
    "cloud_stt": str,  # transcriber for Critical meetings: sarvam | deepgram
    "usd_inr": float,  # exchange rate for costing USD-priced APIs in the INR budget
    "respect_mute": lambda v: _bool(v),  # leave my mic out of the transcript while I'm muted (browser meetings)
}
CONFIG_CHOICES = {"ai_provider": {"claude", "gemini"}, "cloud_stt": {"sarvam", "deepgram"}}
PROJECT_CHOICES = {
    "default_mode": {"quiet", "assist", "critical"},
    "privacy": {"cloud-ok", "local-only"},
}
SECRETS = {"SARVAM_API_KEY", "GEMINI_API_KEY", "DEEPGRAM_API_KEY"}


def _rewrite_toml(path: Path, changes: dict) -> None:
    current = tomllib.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    tmp = path.with_suffix(".tmp")
    tmp.write_text(tomli_w.dumps({**current, **changes}), encoding="utf-8")
    tmp.replace(path)


def set_config(home: Path, key: str, value: str) -> None:
    if key not in CONFIG_KEYS:
        raise ValueError(f"unknown setting {key!r}; expected one of {sorted(CONFIG_KEYS)}")
    parsed = CONFIG_KEYS[key](value)
    if key == "gemini_model" and not re.fullmatch(r"[\w.\-]{1,100}", parsed):
        raise ValueError("gemini_model looks wrong; pick one from the list")
    if isinstance(parsed, float) and not math.isfinite(parsed):
        raise ValueError(f"{key} must be a number")
    if key in CONFIG_CHOICES and parsed not in CONFIG_CHOICES[key]:
        raise ValueError(f"{key} must be one of {sorted(CONFIG_CHOICES[key])}")
    if key == "digest_time" and not (len(parsed) == 5 and parsed[2] == ":" and parsed.replace(":", "").isdigit()):
        raise ValueError("digest_time must look like 09:00")
    if isinstance(parsed, (int, float)) and parsed < 0:
        raise ValueError(f"{key} must not be negative")
    _rewrite_toml(home / "config.toml", {key: parsed})


def set_project(sakshi: Path, key: str, value: str) -> None:
    if key == "glossary":
        parsed: object = [term.strip() for term in value.split(",") if term.strip()]
    elif key == "review_before_ledger":  # new meetings hold their ledger items for the user's review
        if value not in {"true", "false"}:
            raise ValueError("review_before_ledger must be true or false")
        parsed = value == "true"
    elif key in PROJECT_CHOICES:
        if value not in PROJECT_CHOICES[key]:
            raise ValueError(f"{key} must be one of {sorted(PROJECT_CHOICES[key])}")
        parsed = value
    else:
        raise ValueError(f"unknown project setting {key!r}")
    _rewrite_toml(sakshi / "project.toml", {key: parsed})


def set_secret(home: Path, name: str, value: str) -> None:
    """Store a secret in the app home .env (mode 0600), replacing any previous value."""
    if name not in SECRETS:
        raise ValueError(f"unknown secret {name!r}")
    if not value.strip() or any(c in value.strip() for c in "\r\n\0"):
        raise ValueError("paste the key on its own: one line, nothing else")
    env = home / ".env"
    lines = env.read_text(encoding="utf-8").splitlines() if env.exists() else []
    kept = [line for line in lines if not line.startswith(f"{name}=")]
    home.mkdir(parents=True, exist_ok=True)
    fd = os.open(env, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write("\n".join([*kept, f"{name}={value.strip()}"]) + "\n")
    os.chmod(env, 0o600)


def read_secret(home: Path, name: str) -> str | None:
    """A secret from the app home .env (what Settings saved), else the environment."""
    env = home / ".env"
    if env.exists():
        for line in env.read_text(encoding="utf-8").splitlines():
            if line.startswith(f"{name}=") and line.split("=", 1)[1].strip():
                return line.split("=", 1)[1].strip()
    return os.environ.get(name) or None


def _secret_is_set(home: Path, name: str) -> bool:
    env = home / ".env"
    if not env.exists():
        return False
    return any(line.startswith(f"{name}=") and line.split("=", 1)[1].strip() for line in env.read_text().splitlines())


def claude_status() -> dict:
    binary = find_claude()
    if binary is None:
        return {"found": False, "logged_in": False}
    try:
        out = subprocess.run([binary, "auth", "status"], capture_output=True, text=True, timeout=20, env=_own_login_env()).stdout
        return {"found": True, "logged_in": bool(json.loads(out).get("loggedIn"))}
    except (OSError, subprocess.SubprocessError, ValueError):
        return {"found": True, "logged_in": False}


def status(home: Path) -> dict:
    """Everything the settings screen shows. Never includes secret values."""
    config = load_config(home)
    projects = []
    for registered in load_registry(home):
        try:
            project = load_project(registered.sakshi)
        except FileNotFoundError:
            continue
        projects.append({
            "name": project.name, "path": str(registered.path), "privacy": project.privacy,
            "default_mode": project.default_mode, "glossary": list(project.glossary),
            "review_before_ledger": project.review_before_ledger,
        })
    return {
        "home": str(home),
        "projects": projects,
        "budget_inr": config.monthly_budget_inr,
        "spent_this_month_inr": round(month_spend(home / "spend.jsonl", dt.date.today()), 2),
        "audio_retention_days": config.audio_retention_days,
        "user_names": user_names(home),
        "digest_time": _config_value(home, "digest_time", "09:00"),
        "apex_model_path": config.apex_model_path,
        "live_model_path": config.live_model_path,
        "sarvam_key_set": _secret_is_set(home, "SARVAM_API_KEY"),
        "ai": {"provider": _config_value(home, "ai_provider", "claude"),
               "gemini_model": _config_value(home, "gemini_model", "gemini-2.5-flash-lite"),
               "gemini_key_set": _secret_is_set(home, "GEMINI_API_KEY")},
        "cloud_stt": _config_value(home, "cloud_stt", "sarvam"),
        "deepgram_key_set": _secret_is_set(home, "DEEPGRAM_API_KEY"),
        "respect_mute": bool(_config_value(home, "respect_mute", True)),
        "claude": claude_status(),
        "copilot": {"model": _config_value(home, "copilot_model", "sonnet"),
                    "backends": {"claude": find_claude() is not None, "codex": shutil.which("codex") is not None,
                                 "gemini": _secret_is_set(home, "GEMINI_API_KEY")}},
    }


def edit_meeting(folder: Path, title: str | None = None, description: str | None = None) -> None:
    changes = {}
    if title is not None:
        if not title.strip():
            raise ValueError("title cannot be empty")
        changes["title"] = title.strip()
    if description is not None:
        changes["description"] = description.strip()
    update_meta(folder, **changes)


def _config_value(home: Path, key: str, default):
    path = home / "config.toml"
    data = tomllib.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    return data.get(key, default)


def user_names(home: Path) -> list[str]:
    return list(_config_value(home, "user_names", []))
