"""First-run setup on Linux: check the machine, then fetch and convert the after-meeting model.

The Mac runs Apex with MLX; Linux runs the same weights with faster-whisper, so setup downloads the Hugging Face
checkpoint and converts it to CTranslate2 (int8-ready float16) in <app home>/models/hinglish-apex-ct2. The converter
needs transformers and a CPU build of torch only for that step, borrowed with `uv run --with` like the Mac borrows
torch for Nemotron. Live captions and nudges come later (phase 3), so they aren't installed here yet.

Same Step events and idempotence as setup.py: a present model is skipped; conversions land in a .partial folder that
is renamed only when complete.
"""

import datetime as dt
import os
import platform
import shutil
import subprocess
from pathlib import Path
from typing import Callable, Iterator

from chitragupta.settings import _rewrite_toml
from chitragupta.setup import ENGINE_DIR, Model, Step, _into, _run_with_progress, models_dir

MIN_FREE_GB = 10
TORCH_CPU_INDEX = "https://download.pytorch.org/whl/cpu"
MODELS = (
    Model("apex", "Hinglish transcription after meetings (Whisper Apex)", "Oriserve/Whisper-Hindi2Hinglish-Apex",
          "hinglish-apex-ct2", "model.bin", 3.2),
)
CONFIG_KEYS = {"apex": "apex_model_path"}
COPY_FILES = ("tokenizer.json", "preprocessor_config.json")


def check_system(machine: str | None = None, free_gb: float | None = None, need_gb: float = MIN_FREE_GB,
                 which: Callable[[str], str | None] = shutil.which) -> dict:
    """What would stop Chitragupta working on this machine, in plain words."""
    machine = machine or platform.machine()
    if free_gb is None:
        free_gb = shutil.disk_usage(Path.home()).free / 1e9
    problems = []
    if machine not in {"x86_64", "aarch64", "arm64"}:
        problems.append(f"Chitragupta runs on 64-bit Intel/AMD or ARM computers (this one is {machine}).")
    if not which("pw-record"):
        problems.append("PipeWire isn't available (pw-record not found): install pipewire-bin to record meetings.")
    if not which("ffmpeg"):
        problems.append("ffmpeg isn't installed: run `sudo apt install ffmpeg`.")
    if free_gb < need_gb:
        problems.append(f"Free up disk space: setup needs about {need_gb:.0f} GB ({free_gb:.0f} GB free).")
    return {"ok": not problems, "problems": problems, "machine": machine, "free_gb": round(free_gb, 1),
            "gpu": _gpu_name()}


def _gpu_name() -> str | None:
    """An NVIDIA GPU faster-whisper can use, if any (else transcription runs on the CPU)."""
    if not shutil.which("nvidia-smi"):
        return None
    try:
        out = subprocess.run(["nvidia-smi", "--query-gpu=name", "--format=csv,noheader"], capture_output=True,
                             text=True, timeout=10).stdout.strip()
        return out.splitlines()[0] if out else None
    except (OSError, subprocess.SubprocessError):
        return None


def _configured_path(home: Path, model: Model) -> Path | None:
    import tomllib

    config = home / "config.toml"
    key = CONFIG_KEYS.get(model.key)
    if not key or not config.exists():
        return None
    value = tomllib.loads(config.read_text(encoding="utf-8")).get(key)
    return Path(value).expanduser() if value else None


def model_ready(home: Path, model: Model) -> bool:
    if (models_dir(home) / model.folder / model.weights).is_file():
        return True
    configured = _configured_path(home, model)
    return configured is not None and (configured / model.weights).is_file()


def write_model_paths(home: Path) -> None:
    home.mkdir(parents=True, exist_ok=True)
    changes = {}
    for model in MODELS:
        configured = _configured_path(home, model)
        if not (configured and (configured / model.weights).is_file()):
            changes[CONFIG_KEYS[model.key]] = str(models_dir(home) / model.folder)
    if changes:
        _rewrite_toml(home / "config.toml", changes)


def convert_command(repo: str, out: Path, uv: str) -> list[str]:
    """CTranslate2's converter with transformers and CPU-only torch borrowed for this one run."""
    return [uv, "run", "--quiet", "--project", str(ENGINE_DIR), "--with", "transformers>=4.40",
            "--with", "torch", "--index", TORCH_CPU_INDEX, "--index-strategy", "unsafe-best-match",
            "ct2-transformers-converter", "--model", repo, "--output_dir", str(out),
            "--quantization", "float16", "--copy_files", *COPY_FILES, "--force"]


def install_apex(home: Path, run=subprocess.run) -> None:
    model = MODELS[0]
    uv = os.environ.get("UV") or shutil.which("uv")
    if not uv:
        raise RuntimeError("uv not found to run the model converter")

    def build(out: Path) -> None:
        result = run(convert_command(model.repo, out, uv), capture_output=True, text=True)
        if result.returncode != 0:
            raise RuntimeError((result.stderr.strip().splitlines() or ["conversion failed"])[-1])
        if not (out / model.weights).is_file():
            raise RuntimeError("conversion finished without model.bin")

    _into(home, model, build)


def default_installers(home: Path) -> dict[str, Callable[[], None]]:
    return {"apex": lambda: install_apex(home)}


def run_setup(home: Path, installers: dict[str, Callable[[], None]] | None = None) -> Iterator[Step]:
    installers = installers or default_installers(home)
    for model in MODELS:
        if model_ready(home, model):
            yield Step(model.key, "done", "Already installed", 1.0)
            continue
        yield Step(model.key, "running", "Starting…", 0.0)
        try:
            yield from _run_with_progress(home, model, installers[model.key])
            yield Step(model.key, "done", "Installed", 1.0)
        except Exception as error:  # reported; setup can be run again
            yield Step(model.key, "failed", f"{type(error).__name__}: {error}"[:300])
    write_model_paths(home)
    _rewrite_toml(home / "config.toml", {"setup_checked_at": dt.datetime.now().astimezone().isoformat(timespec="seconds")})
    yield Step("config", "done", "Settings updated", 1.0)
