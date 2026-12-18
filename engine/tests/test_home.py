import tomllib

from chitragupta.home import ensure_gitignored, load_registry, register_project


def test_register_project_creates_sakshi_and_registry_entry(tmp_path):
    home, folder = tmp_path / "home", tmp_path / "acme"
    folder.mkdir()
    project = register_project(home, folder)
    assert project.name == "acme" and project.sakshi == folder / ".sakshi"
    assert (folder / ".sakshi" / "meetings").is_dir()
    assert tomllib.loads((folder / ".sakshi" / "project.toml").read_text())["name"] == "acme"
    assert [p.path for p in load_registry(home)] == [folder]


def test_register_is_idempotent_and_keeps_existing_project_toml(tmp_path):
    home, folder = tmp_path / "home", tmp_path / "acme"
    folder.mkdir()
    register_project(home, folder)
    (folder / ".sakshi" / "project.toml").write_text('name = "acme"\nglossary = ["Sam"]\n')
    register_project(home, folder, name="ignored-second-time")
    assert len(load_registry(home)) == 1
    assert "Sam" in (folder / ".sakshi" / "project.toml").read_text()


def test_gitignore_is_created_or_appended_once(tmp_path):
    assert ensure_gitignored(tmp_path) is True
    assert (tmp_path / ".gitignore").read_text() == ".sakshi/\n"
    assert ensure_gitignored(tmp_path) is False

    other = tmp_path / "repo"
    other.mkdir()
    (other / ".gitignore").write_text("node_modules")  # no trailing newline
    ensure_gitignored(other)
    assert (other / ".gitignore").read_text() == "node_modules\n.sakshi/\n"


def test_empty_registry(tmp_path):
    assert load_registry(tmp_path) == ()
