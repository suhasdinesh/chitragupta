"""Linux pieces of the engine (paths, faster-whisper transcriber, setup), testable on any platform."""

from pathlib import Path
from types import SimpleNamespace

import numpy as np

from chitragupta import platform_paths, setup_linux
from chitragupta.stt_faster import FasterWhisperTranscriber


def test_linux_paths_follow_xdg(monkeypatch, tmp_path):
    monkeypatch.setattr(platform_paths, "LINUX", True)
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    assert platform_paths.default_app_home() == tmp_path / "data" / "chitragupta"
    dirs = platform_paths.chrome_hosts_dirs()
    assert dirs[0] == tmp_path / "config" / "google-chrome" / "NativeMessagingHosts"
    assert tmp_path / "config" / "chromium" / "NativeMessagingHosts" in dirs
    assert platform_paths.logs_dir() == tmp_path / "state" / "chitragupta"


def test_macos_paths_unchanged(monkeypatch):
    monkeypatch.setattr(platform_paths, "LINUX", False)
    assert platform_paths.default_app_home() == Path.home() / "Library" / "Application Support" / "Chitragupta"
    assert platform_paths.chrome_hosts_dirs()[0].parts[-3:] == ("Google", "Chrome", "NativeMessagingHosts")


def test_app_home_env_still_wins(monkeypatch, tmp_path):
    from chitragupta.home import app_home

    monkeypatch.setenv("CHITRAGUPTA_HOME", str(tmp_path))
    assert app_home() == tmp_path


class FakeModel:
    """Stands in for faster_whisper.WhisperModel: returns one segment per call, with word timings."""

    def __init__(self):
        self.calls = []

    def transcribe(self, audio, **options):
        self.calls.append((len(audio), options))
        words = [SimpleNamespace(start=0.0, end=0.5, word=" Haan"), SimpleNamespace(start=0.6, end=1.2, word=" chalo.")]
        return iter([SimpleNamespace(text=" Haan chalo.", words=words if options["word_timestamps"] else None)]), None


def test_faster_whisper_chunks_and_packed_windows():
    model = FakeModel()
    stt = FasterWhisperTranscriber("", model=model)
    audio = np.zeros(16_000 * 60, dtype=np.float32)
    assert stt.transcribe(audio, [(0.0, 5.0), (10.0, 12.0)], "Glossary: ORB.") == [(0.0, 5.0, "Haan chalo."), (10.0, 12.0, "Haan chalo.")]
    assert model.calls[0][0] == 16_000 * 5 and model.calls[0][1]["initial_prompt"] == "Glossary: ORB."
    progress = []
    out = stt.transcribe_packed(audio, [(0.0, 28.0), (28.0, 56.0)], "", on_window=lambda i, n, u: progress.append((i, n)))
    assert out[0][0] == 0.0 and out[-1][0] == 28.0 and all("Haan" in t for _, _, t in out)
    assert progress == [(1, 2), (2, 2)] and model.calls[-1][1]["initial_prompt"] is None


def test_faster_whisper_needs_a_converted_model(tmp_path):
    import pytest

    with pytest.raises(FileNotFoundError, match="apex_model_path"):
        FasterWhisperTranscriber(str(tmp_path))
    (tmp_path / "model.bin").write_bytes(b"x")
    assert FasterWhisperTranscriber(str(tmp_path)).model_path == str(tmp_path)


def test_check_system_names_what_is_missing():
    report = setup_linux.check_system(machine="x86_64", free_gb=50, which=lambda name: None)
    assert not report["ok"] and any("PipeWire" in p for p in report["problems"]) and any("ffmpeg" in p for p in report["problems"])
    ok = setup_linux.check_system(machine="aarch64", free_gb=50, which=lambda name: f"/usr/bin/{name}")
    assert ok["ok"] and ok["problems"] == []
    assert not setup_linux.check_system(machine="armv7l", free_gb=1, which=lambda n: "/x")["ok"]


def test_convert_command_borrows_cpu_torch():
    cmd = setup_linux.convert_command("Oriserve/Whisper-Hindi2Hinglish-Apex", Path("/m/out"), "/usr/bin/uv")
    assert "ct2-transformers-converter" in cmd and setup_linux.TORCH_CPU_INDEX in cmd
    assert cmd[cmd.index("--output_dir") + 1] == "/m/out" and "tokenizer.json" in cmd


def test_run_setup_installs_then_skips_and_points_config(tmp_path):
    def fake_install():
        folder = tmp_path / "models" / "hinglish-apex-ct2.partial"
        folder.mkdir(parents=True)
        (folder / "model.bin").write_bytes(b"x")
        folder.rename(tmp_path / "models" / "hinglish-apex-ct2")

    steps = list(setup_linux.run_setup(tmp_path, installers={"apex": fake_install}))
    assert [s.state for s in steps if s.id == "apex"][-1] == "done"
    assert "hinglish-apex-ct2" in (tmp_path / "config.toml").read_text()
    again = list(setup_linux.run_setup(tmp_path, installers={"apex": lambda: (_ for _ in ()).throw(AssertionError)}))
    assert again[0].detail == "Already installed"


def test_install_apex_reports_converter_failure(tmp_path, monkeypatch):
    import pytest

    monkeypatch.setenv("UV", "/usr/bin/uv")
    failed = lambda cmd, **k: SimpleNamespace(returncode=1, stderr="OSError: repo not found\n")  # noqa: E731
    with pytest.raises(RuntimeError, match="repo not found"):
        setup_linux.install_apex(tmp_path, run=failed)
    assert not (tmp_path / "models" / "hinglish-apex-ct2").exists()
