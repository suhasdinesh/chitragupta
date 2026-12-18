"""First-run setup: check the Mac, then fetch and convert the models Chitragupta runs locally.

Models live in <app home>/models (Apex and Nemotron are converted to MLX on this Mac) or the Hugging Face cache
(Qwen3.5, used as is). Every step is idempotent: a model whose weights are present is skipped, conversions write to a
temporary folder that is renamed only when complete, and a failed step doesn't stop the others. Progress is reported
as Step events (JSON lines for the app's setup assistant).
"""

import datetime as dt
import json
import os
import platform
import queue
import shutil
import subprocess
import threading
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Callable, Iterator

from chitragupta.settings import _rewrite_toml

ENGINE_DIR = Path(__file__).resolve().parents[2]
MIN_FREE_GB = 12
POLL_S = 2.0


@dataclass(frozen=True)
class Model:
    key: str
    title: str
    repo: str
    folder: str      # under <home>/models; "" = used straight from the Hugging Face cache
    weights: str     # file whose presence means the model is installed
    size_gb: float   # roughly what is downloaded, for progress


MODELS = (
    Model("apex", "Hinglish transcription after meetings (Whisper Apex)", "Oriserve/Whisper-Hindi2Hinglish-Apex",
          "hinglish-apex-mlx", "weights.safetensors", 3.2),
    Model("nemotron", "Live Hinglish captions (Nemotron)", "addyo07/nemotron-3.5-0.6b-hinglish",
          "nemotron-hinglish-mlx", "model.safetensors", 2.6),
    Model("judge", "Live nudges (Qwen3.5-4B)", "mlx-community/Qwen3.5-4B-MLX-4bit", "qwen3.5-4b-mlx",
          "model.safetensors", 2.9),  # in the app's models folder: a cache clean-up can't take it
)


@dataclass(frozen=True)
class Step:
    id: str
    state: str  # running | done | failed
    detail: str = ""
    progress: float | None = None

    def json(self) -> str:
        return json.dumps({"type": "step", **asdict(self)}, ensure_ascii=False)


def check_mac(machine: str | None = None, macos: str | None = None, free_gb: float | None = None,
              need_gb: float = MIN_FREE_GB) -> dict:
    machine = machine or platform.machine()
    macos = macos or platform.mac_ver()[0] or "0"
    if free_gb is None:
        free_gb = shutil.disk_usage(Path.home()).free / 1e9
    problems = []
    if machine != "arm64":
        problems.append("Chitragupta needs a Mac with Apple Silicon (M1 or later); its speech models run on MLX.")
    if int(macos.split(".")[0] or 0) < 26:
        problems.append(f"Chitragupta needs macOS 26 or later (this Mac has {macos}) to record meeting audio.")
    if free_gb < need_gb:
        problems.append(f"Free up disk space: setup needs about {need_gb:.0f} GB (this Mac has {free_gb:.0f} GB free).")
    return {"ok": not problems, "problems": problems, "machine": machine, "macos": macos, "free_gb": round(free_gb, 1)}


def models_dir(home: Path) -> Path:
    return home / "models"


CONFIG_KEYS = {"apex": "apex_model_path", "nemotron": "live_model_path"}


def model_ready(home: Path, model: Model, cached: Callable[[str], bool] | None = None) -> bool:
    if not model.folder:
        return (cached or hf_cached)(model.repo)
    if (models_dir(home) / model.folder / model.weights).is_file():
        return True
    configured = _configured_path(home, model)  # e.g. a developer's own converted copy
    return configured is not None and (configured / model.weights).is_file()


def _configured_path(home: Path, model: Model) -> Path | None:
    import tomllib

    config = home / "config.toml"
    key = CONFIG_KEYS.get(model.key)
    if not key or not config.exists():
        return None
    value = tomllib.loads(config.read_text(encoding="utf-8")).get(key)
    return Path(value).expanduser() if value else None


def _hf_cache() -> Path:
    return Path(os.environ.get("HF_HUB_CACHE") or Path(os.environ.get("HF_HOME", Path.home() / ".cache" / "huggingface")) / "hub")


def hf_cached(repo: str) -> bool:
    """The repo's weights are in the Hugging Face cache (any snapshot)."""
    snapshots = _hf_cache() / f"models--{repo.replace('/', '--')}" / "snapshots"
    return any(f.exists() for f in snapshots.glob("*/*.safetensors"))


def write_model_paths(home: Path) -> None:
    """Point config.toml at the converted models (other settings are kept; a working configured copy wins)."""
    home.mkdir(parents=True, exist_ok=True)
    changes = {}
    for model in MODELS:
        key = CONFIG_KEYS.get(model.key)
        configured = _configured_path(home, model)
        if key and not (configured and (configured / model.weights).is_file()):
            changes[key] = str(models_dir(home) / model.folder)
    if changes:
        _rewrite_toml(home / "config.toml", changes)


# ---- installers -------------------------------------------------------------------------------------------------

def _into(home: Path, model: Model, build: Callable[[Path], None]) -> None:
    """Build into a temporary folder, then rename: a half-finished conversion never looks installed."""
    final = models_dir(home) / model.folder
    tmp = final.with_name(final.name + ".partial")
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.parent.mkdir(parents=True, exist_ok=True)
    build(tmp)
    if final.exists():
        shutil.rmtree(final)
    tmp.rename(final)
    # The original download is only needed for conversion: dropping it saves ~3 GB per model.
    shutil.rmtree(_hf_cache() / f"models--{model.repo.replace('/', '--')}", ignore_errors=True)


def install_apex(home: Path) -> None:
    from chitragupta.convert import convert_whisper

    model = next(m for m in MODELS if m.key == "apex")
    _into(home, model, lambda out: convert_whisper(model.repo, out))


def install_nemotron(home: Path) -> None:
    """mlx-audio's converter reads the NeMo checkpoint with PyTorch, which is only borrowed for this step."""
    model = next(m for m in MODELS if m.key == "nemotron")
    uv = os.environ.get("UV") or shutil.which("uv")
    if not uv:
        raise RuntimeError("uv not found to run the Nemotron converter")

    def build(out: Path) -> None:
        result = subprocess.run(
            [uv, "run", "--quiet", "--project", str(ENGINE_DIR), "--with", "torch", "--with", "pyyaml", "python", "-m",
             "mlx_audio.stt.models.nemotron_asr.convert", "--nemo-path", model.repo, "--mlx-path", str(out)],
            capture_output=True, text=True)
        if result.returncode != 0:
            raise RuntimeError((result.stderr.strip().splitlines() or ["conversion failed"])[-1])

    _into(home, model, build)


def install_judge(home: Path) -> None:
    from huggingface_hub import snapshot_download

    model = next(m for m in MODELS if m.key == "judge")
    snapshot_download(model.repo, local_dir=models_dir(home) / model.folder)


def default_installers(home: Path) -> dict[str, Callable[[], None]]:
    return {"apex": lambda: install_apex(home), "nemotron": lambda: install_nemotron(home),
            "judge": lambda: install_judge(home)}


# ---- running setup ------------------------------------------------------------------------------------------------

def _downloaded_gb(home: Path, model: Model) -> float:
    """What has landed so far: the model's Hugging Face cache plus any partial conversion."""
    roots = [_hf_cache() / f"models--{model.repo.replace('/', '--')}"]
    if model.folder:
        roots.append(models_dir(home) / (model.folder + ".partial"))
    total = 0
    for root in roots:
        if root.exists():
            total += sum(f.stat().st_size for f in root.rglob("*") if f.is_file() and not f.is_symlink())
    return total / 1e9


def _run_with_progress(home: Path, model: Model, install: Callable[[], None]) -> Iterator[Step]:
    errors: queue.Queue = queue.Queue()
    worker = threading.Thread(target=lambda: _capture(install, errors), daemon=True)
    started = time.monotonic()
    worker.start()
    while worker.is_alive():
        worker.join(POLL_S)
        if worker.is_alive():
            got = _downloaded_gb(home, model)
            progress = min(0.97, got / model.size_gb) if model.size_gb else None
            minutes = int((time.monotonic() - started) // 60)
            yield Step(model.key, "running", f"{got:.1f} of ~{model.size_gb:.1f} GB · {minutes} min", progress)
    if not errors.empty():
        raise errors.get()


def _capture(install: Callable[[], None], errors: queue.Queue) -> None:
    try:
        install()
    except Exception as error:  # surfaced to the caller's generator
        errors.put(error)


def run_setup(home: Path, installers: dict[str, Callable[[], None]] | None = None,
              cached: Callable[[str], bool] | None = None) -> Iterator[Step]:
    installers = installers or default_installers(home)
    for model in MODELS:
        if model_ready(home, model, cached):
            yield Step(model.key, "done", "Already installed", 1.0)
            continue
        yield Step(model.key, "running", "Starting…", 0.0)
        try:
            yield from _run_with_progress(home, model, installers[model.key])
            yield Step(model.key, "done", "Installed", 1.0)
        except Exception as error:  # reported; the other models still install
            yield Step(model.key, "failed", f"{type(error).__name__}: {error}"[:300])
    write_model_paths(home)
    stamp = dt.datetime.now().astimezone().isoformat(timespec="seconds")
    _rewrite_toml(home / "config.toml", {"setup_checked_at": stamp})
    yield Step("config", "done", "Settings updated", 1.0)
