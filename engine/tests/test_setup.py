import json

from chitragupta.setup import MODELS, Step, check_mac, model_ready, run_setup, write_model_paths


def test_mac_check_needs_apple_silicon_macos_26_and_disk():
    ok = check_mac(machine="arm64", macos="26.1", free_gb=40)
    assert ok["ok"] and not ok["problems"]
    bad = check_mac(machine="x86_64", macos="15.6", free_gb=4)
    assert not bad["ok"]
    assert any("Apple Silicon" in p for p in bad["problems"])
    assert any("macOS 26" in p for p in bad["problems"])
    assert any("disk" in p for p in bad["problems"])


def test_a_model_is_ready_only_when_its_weights_are_there(tmp_path):
    apex = next(m for m in MODELS if m.key == "apex")
    folder = tmp_path / "models" / apex.folder
    assert not model_ready(tmp_path, apex)
    folder.mkdir(parents=True)
    (folder / "config.json").write_text("{}")
    assert not model_ready(tmp_path, apex)
    (folder / apex.weights).write_bytes(b"x")
    assert model_ready(tmp_path, apex)


def test_setup_skips_ready_models_and_writes_their_paths(tmp_path):
    for model in MODELS:
        if model.folder:
            folder = tmp_path / "models" / model.folder
            folder.mkdir(parents=True)
            (folder / model.weights).write_bytes(b"x")
    calls = []
    events = list(run_setup(tmp_path, installers={m.key: (lambda m=m: calls.append(m.key)) for m in MODELS},
                            cached=lambda repo: True))
    assert calls == []  # everything was already there
    assert [e.state for e in events if e.id != "config"] == ["done"] * len(MODELS)
    config = (tmp_path / "config.toml").read_text()
    assert str(tmp_path / "models" / "hinglish-apex-mlx") in config
    assert str(tmp_path / "models" / "nemotron-hinglish-mlx") in config


def test_a_failed_step_is_reported_and_the_rest_still_run(tmp_path):
    def boom():
        raise RuntimeError("network down")

    installers = {m.key: (lambda: None) for m in MODELS}
    installers["apex"] = boom
    events = list(run_setup(tmp_path, installers=installers, cached=lambda repo: False))
    apex = [e for e in events if e.id == "apex"]
    assert apex[-1].state == "failed" and "network down" in apex[-1].detail
    assert any(e.id == "judge" and e.state in {"running", "done"} for e in events)


def test_model_paths_keep_other_settings(tmp_path):
    (tmp_path / "config.toml").write_text('monthly_budget_inr = 500\nuser_names = ["Asha"]\n')
    write_model_paths(tmp_path)
    text = (tmp_path / "config.toml").read_text()
    assert "monthly_budget_inr = 500" in text and "Asha" in text and "apex_model_path" in text


def test_steps_serialise_for_the_app():
    assert json.loads(Step("apex", "running", "Downloading", 0.5).json()) == {
        "type": "step", "id": "apex", "state": "running", "detail": "Downloading", "progress": 0.5}
