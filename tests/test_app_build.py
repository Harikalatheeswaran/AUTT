"""The standalone-app build (autt.app_build), with PyInstaller and the model download replaced by fakes."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from autt import app_build, models, paths
from autt.app_build import BuildOptions, Estimate

REPO = Path(__file__).resolve().parent.parent


def have_model(spec: models.ModelSpec) -> Path:
    folder = paths.models_dir() / spec.folder
    folder.mkdir(parents=True, exist_ok=True)
    for name in spec.required_files:
        (folder / name).write_bytes(b"model")
    return folder


class FakePyInstaller:
    """Writes two small exes where PyInstaller would, or fails with ``code``."""

    def __init__(self, code: int = 0) -> None:
        self.code = code
        self.calls: list[tuple[list[str], dict, str]] = []

    def __call__(self, command: list[str], *, env: dict, cwd: str) -> subprocess.CompletedProcess:
        self.calls.append((command, env, cwd))
        if self.code == 0:
            app = Path(command[command.index("--distpath") + 1]) / app_build.APP_FOLDER
            (app / "_internal").mkdir(parents=True, exist_ok=True)
            (app / "AUTT.exe").write_bytes(b"x" * 1000)
            (app / "autt-cli.exe").write_bytes(b"x" * 1000)
        return subprocess.CompletedProcess(command, self.code)


@pytest.fixture
def isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("AUTT_MODELS_DIR", str(tmp_path / "models"))
    monkeypatch.setattr(app_build, "free_mb", lambda folder: 10**6)
    monkeypatch.setattr(app_build, "tools_installed", lambda: True)
    return tmp_path


@pytest.mark.parametrize(("options", "system", "expected"), [
    (BuildOptions(), "linux", "works on Windows only"),
    (BuildOptions(models=("tiny",)), "win32", "Unknown model: tiny."),
    (BuildOptions(models=("openai-whisper-base",)), "win32", "needs the openai-whisper libraries (torch)"),
    (BuildOptions(icon=Path("logo.gif")), "win32", "must be a .ico, .png, .jpg or .jpeg file"),
    (BuildOptions(icon=Path("no-such-logo.png")), "win32", "Icon not found"),
    (BuildOptions(models=("openai-whisper-base",), openai_whisper=True), "win32", None),
])
def test_a_build_that_cannot_work_is_refused_in_words(options, system, expected):
    reason = app_build.problem(options, system=system)
    assert reason is None if expected is None else expected in reason


def test_a_packaged_app_cannot_build_itself(monkeypatch):
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    assert "source folder" in app_build.problem(BuildOptions(), system="win32")


def test_the_size_estimate_learns_the_app_size_from_the_last_build(tmp_path, monkeypatch):
    monkeypatch.setenv("AUTT_MODELS_DIR", str(tmp_path / "models"))
    monkeypatch.setattr(app_build, "torch_mb", lambda: 600)
    monkeypatch.setattr(app_build, "whisper_installed", lambda: False)
    options = BuildOptions(models=("openai-whisper-base",), openai_whisper=True, out_dir=tmp_path)
    model_mb = models.get_spec("openai-whisper-base").size_mb

    assert app_build.estimate(options) == Estimate(app_build.BASE_MB, 600, model_mb, model_mb + 600)

    info = tmp_path / app_build.APP_FOLDER / app_build.INFO_FILE
    info.parent.mkdir()
    info.write_text(json.dumps({"app_bytes": 410_000_000, "openai_whisper": False}), encoding="utf-8")
    assert app_build.base_mb(options) == 410
    info.write_text(json.dumps({"app_bytes": 1_010_000_000, "openai_whisper": True}), encoding="utf-8")
    assert app_build.base_mb(options) == 410  # torch is counted on its own, not inside the app size
    info.write_text("not json", encoding="utf-8")
    assert app_build.base_mb(options) == app_build.BASE_MB


def test_the_window_builds_through_uv_without_reinstalling_the_running_autt(tmp_path):
    icon = tmp_path / "logo.ico"
    options = BuildOptions(models=("openai-whisper-base",), openai_whisper=True, icon=icon)

    command = app_build.uv_command(options, uv="uv.exe")

    assert command[:7] == ["uv.exe", "run", "--no-sync", "python", str(REPO / "scripts" / "build.py"), "--prepare", "--yes"]
    assert command[7:] == ["--model", "openai-whisper-base", "--with-openai-whisper", "--icon", str(icon)]


def test_a_build_downloads_then_packs_then_copies_the_models_and_records_them(isolated):
    out_dir, icon = isolated / "out", isolated / "logo.png"
    icon.write_bytes(b"png")
    spec = models.get_spec("parakeet-v3-int8")
    downloaded, lines, pyinstaller = [], [], FakePyInstaller()

    def download(chosen, progress):
        cache = have_model(chosen) / ".cache"
        cache.mkdir()
        (cache / "huggingface.lock").write_bytes(b"lock")
        downloaded.append(chosen.id)
        progress(1.0, "done")

    code = app_build.main(
        ["--model", spec.id, "--icon", str(icon), "--out", str(out_dir), "--yes"],
        out=lines.append, run=pyinstaller, download=download, clock=iter([0.0, 42.0]).__next__,
    )

    assert code == 0, lines
    assert downloaded == [spec.id]
    command, env, cwd = pyinstaller.calls[0]
    assert command[:4] == [sys.executable, "-m", "PyInstaller", str(REPO / "scripts" / "autt.spec")]
    assert command[command.index("--distpath") + 1] == str(out_dir) and cwd == str(REPO)
    assert json.loads(env["AUTT_BUILD_OPTIONS"]) == {"icon": str(icon.resolve()), "openai_whisper": False}

    shipped = out_dir / "AUTT" / "models" / spec.folder
    assert all((shipped / name).read_bytes() == b"model" for name in spec.required_files)
    assert not (shipped / ".cache").exists()
    info = json.loads((out_dir / "AUTT" / "build-info.json").read_text(encoding="utf-8"))
    assert info["models"] == [spec.id] and info["icon"] == "logo.png" and info["openai_whisper"] is False
    assert info["app_bytes"] == 2000 and info["models_bytes"] == 5 * len(spec.required_files)
    text = "\n".join(lines)
    for step in ("Step 1 of 3", "Step 2 of 3", "Step 3 of 3", "Done in 42 s.", "AUTT.exe", "autt-cli.exe"):
        assert step in text


def test_without_yes_it_asks_before_downloading_and_builds_nothing_on_no(isolated):
    lines, pyinstaller = [], FakePyInstaller()

    code = app_build.main(
        ["--model", "faster-whisper-base", "--out", str(isolated / "out")],
        out=lines.append, ask=lambda prompt: "n", run=pyinstaller,
        download=lambda *args: pytest.fail("a model was downloaded without asking"),
    )

    assert code == 1 and pyinstaller.calls == []
    assert lines[-1] == "Nothing was built."


def test_a_failed_pyinstaller_run_says_to_close_the_running_app(isolated):
    lines = []

    code = app_build.main(["--out", str(isolated / "out")], out=lines.append, run=FakePyInstaller(code=1))

    assert code == 1
    assert lines[-2] == "PyInstaller stopped with exit code 1. Its messages are above."
    assert "close AUTT.exe and autt-cli.exe" in lines[-1]
    assert not (isolated / "out" / "AUTT" / app_build.INFO_FILE).exists()


@pytest.mark.parametrize("prepare", [[], ["--prepare"]])
def test_it_stops_before_packing_when_the_disk_is_too_full(isolated, monkeypatch, prepare):
    monkeypatch.setattr(app_build, "free_mb", lambda folder: 100)
    lines, pyinstaller = [], FakePyInstaller()

    assert app_build.main(["--out", str(isolated / "out"), *prepare], out=lines.append, run=pyinstaller) == 1
    needed = round(app_build.BASE_MB * app_build.DISK_HEADROOM)
    assert lines[-1] == f"Not enough free disk space: the build needs about {needed} MB but only 100 MB is free."
    assert pyinstaller.calls == []


def test_openai_whisper_must_be_installed_first_and_the_message_says_how(isolated, monkeypatch):
    monkeypatch.setattr(app_build, "whisper_installed", lambda: False)
    lines = []

    code = app_build.main(["--with-openai-whisper", "--out", str(isolated / "out")], out=lines.append,
                          run=lambda *args, **kwargs: pytest.fail("PyInstaller ran without torch"))

    assert code == 2
    assert "--prepare" in lines[-1] and "--with-openai-whisper" in lines[-1]


@pytest.mark.parametrize("with_whisper", [False, True])
def test_preparation_installs_dependencies_without_replacing_autt_or_removing_extras(isolated, monkeypatch, with_whisper):
    monkeypatch.setattr(app_build, "find_uv", lambda: "uv.exe")
    prepared, commands, pyinstaller = [], [], FakePyInstaller()
    monkeypatch.setattr(app_build, "tools_installed", lambda: bool(prepared))
    monkeypatch.setattr(app_build, "whisper_installed", lambda: bool(prepared))

    def run(command, **kwargs):
        commands.append(command)
        if command[1] == "sync":
            prepared.append(True)
            return subprocess.CompletedProcess(command, 0)
        return pyinstaller(command, **kwargs)

    args = ["--prepare", "--out", str(isolated / "out")]
    if with_whisper:
        args.append("--with-openai-whisper")
    assert app_build.main(args, out=lambda line: None, run=run) == 0
    expected = ["uv.exe", "sync", "--locked", "--group", "build", "--no-install-project", "--inexact"]
    assert commands[0] == expected + (["--extra", "whisper-legacy"] if with_whisper else [])
    assert commands[1][1:3] == ["-m", "PyInstaller"]


def test_a_failed_dependency_preparation_never_starts_pyinstaller(isolated, monkeypatch):
    monkeypatch.setattr(app_build, "find_uv", lambda: "uv.exe")
    commands, lines = [], []

    def run(command, **kwargs):
        commands.append(command)
        return subprocess.CompletedProcess(command, 7)

    assert app_build.main(["--prepare"], out=lines.append, run=run) == 1
    assert len(commands) == 1 and commands[0][1] == "sync"
    assert lines[-1] == "Build dependencies could not be prepared (uv exit code 7)."


def previous_build(out_dir: Path) -> Path:
    app = out_dir / "AUTT"
    (app / "_internal").mkdir(parents=True)
    (app / "AUTT.exe").write_bytes(b"old")
    (app / "_internal" / "stale.dll").write_bytes(b"old")
    (out_dir / ".work").mkdir()
    (out_dir / "notes.txt").write_text("mine", encoding="utf-8")
    return app


def test_rebuild_deletes_the_previous_build_before_packing_and_nothing_else(isolated):
    out_dir, pyinstaller = isolated / "out", FakePyInstaller()
    app = previous_build(out_dir)
    left_when_packing = []

    def run(command, **kwargs):
        left_when_packing.extend(sorted(item.name for item in out_dir.iterdir()))
        return pyinstaller(command, **kwargs)

    assert app_build.main(["--rebuild", "--out", str(out_dir)], out=lambda line: None, run=run) == 0
    assert left_when_packing == ["notes.txt"]
    assert (app / "AUTT.exe").stat().st_size == 1000 and not (app / "_internal" / "stale.dll").exists()


def test_rebuild_works_when_there_is_no_previous_build(isolated):
    assert app_build.main(["--rebuild", "--out", str(isolated / "out")], out=lambda line: None, run=FakePyInstaller()) == 0
    assert (isolated / "out" / "AUTT" / "AUTT.exe").is_file()


def test_rebuild_keeps_the_previous_build_when_the_new_one_cannot_start(isolated):
    app, pyinstaller = previous_build(isolated / "out"), FakePyInstaller()

    code = app_build.main(["--rebuild", "--model", "faster-whisper-base", "--out", str(isolated / "out")],
                          out=lambda line: None, ask=lambda prompt: "n", run=pyinstaller)

    assert code == 1 and pyinstaller.calls == []
    assert (app / "AUTT.exe").read_bytes() == b"old" and (app / "_internal" / "stale.dll").exists()


def test_rebuild_deletes_nothing_while_the_previous_app_is_in_use(isolated):
    app, pyinstaller, lines = previous_build(isolated / "out"), FakePyInstaller(), []

    with (app / "AUTT.exe").open("rb"):  # Windows locks the files of a running program in the same way
        code = app_build.main(["--rebuild", "--out", str(isolated / "out")], out=lines.append, run=pyinstaller)

    assert code == 1 and pyinstaller.calls == []
    assert "Close AUTT.exe and autt-cli.exe" in lines[-1]
    assert (app / "AUTT.exe").exists() and (app / "_internal" / "stale.dll").exists()


def test_rebuild_refuses_to_delete_a_folder_that_is_not_an_autt_build(isolated):
    source = isolated / "projects" / "AUTT"  # --out pointed at the parent of a source folder that is called AUTT
    source.mkdir(parents=True)
    (source / "pyproject.toml").write_text("mine", encoding="utf-8")
    pyinstaller, lines = FakePyInstaller(), []

    assert app_build.main(["--rebuild", "--out", str(source.parent)], out=lines.append, run=pyinstaller) == 2
    assert pyinstaller.calls == [] and (source / "pyproject.toml").exists()
    assert "does not look like an AUTT build" in lines[-1]


def test_the_build_script_runs_from_a_plain_python():
    result = subprocess.run([sys.executable, str(REPO / "scripts" / "build.py"), "--help"],
                            capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert result.returncode == 0, result.stderr
    assert "--with-openai-whisper" in result.stdout and "--icon" in result.stdout


def test_the_gui_build_command_is_accepted_by_uv():
    uv = app_build.find_uv()
    if uv is None:
        pytest.skip("uv is not installed")
    result = subprocess.run(
        [*app_build.uv_command(BuildOptions(), uv=uv), "--help"],
        cwd=REPO, capture_output=True, text=True, encoding="utf-8", timeout=60,
    )
    assert result.returncode == 0, result.stderr
    assert "--icon" in result.stdout
