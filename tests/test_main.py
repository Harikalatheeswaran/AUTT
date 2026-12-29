from __future__ import annotations

import sys
from importlib import import_module

import pytest

from autt import app_build, doctor, setup_cmd
from autt.audio import AudioDeviceOption
from autt.session import Event

main = import_module("autt.main")


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("parakeet", "parakeet"),
        ("faster-whisper", "faster-whisper"),
        ("openai-whisper", "openai-whisper"),
        ("openai-api", "openai-api"),
        ("offline", "parakeet"),
        ("api", "openai-api"),
    ],
)
def test_cli_engine_names_and_legacy_aliases(value, expected):
    args = main.parse_args(["--cli", "--engine", value])
    assert args.cli
    assert args.engine == expected


def test_cli_keeps_the_uv_argument_separator_compatibility():
    args = main.parse_args(["--cli", "--", "--max-seconds", "1200"])
    assert args.max_seconds == 1200


def test_max_seconds_must_be_positive():
    with pytest.raises(SystemExit):
        main.parse_args(["--cli", "--max-seconds", "0"])


def test_cli_dispatch_does_not_import_or_start_gui(monkeypatch):
    monkeypatch.setattr(main, "run_cli", lambda args: 17)
    monkeypatch.setattr(main, "_run_gui", lambda: pytest.fail("GUI dispatcher was called"))
    monkeypatch.delitem(sys.modules, "autt.gui.app", raising=False)  # other test files import it while collecting

    assert main.main(["--cli"]) == 17
    assert "autt.gui.app" not in sys.modules


def test_default_dispatcher_opens_the_gui(monkeypatch):
    gui_app = import_module("autt.gui.app")
    monkeypatch.setattr(gui_app, "run", lambda: 7)

    assert main.main([]) == 7


def test_main_turns_on_the_offline_guard_before_any_mode(monkeypatch):
    calls = []
    monkeypatch.setattr(main.offline, "enforce", lambda: calls.append("enforce"))
    monkeypatch.setattr(doctor, "run", lambda argv: calls.append("doctor") or 0)

    assert main.main(["doctor"]) == 0
    assert calls == ["enforce", "doctor"]


def test_setup_and_doctor_subcommands_dispatch_without_parsing_cli_flags(monkeypatch):
    monkeypatch.setattr(setup_cmd, "run", lambda argv: 11 if argv == ["--list"] else 12)
    monkeypatch.setattr(doctor, "run", lambda argv: 21 if argv == ["--help"] else 22)

    assert main.main(["setup", "--list"]) == 11
    assert main.main(["doctor", "--help"]) == 21


def test_rebuild_goes_to_the_app_build_with_its_options_and_opens_no_window(monkeypatch):
    calls = []
    monkeypatch.setattr(app_build, "main", lambda argv: calls.append(argv) or 9)
    monkeypatch.setattr(main, "_run_gui", lambda: pytest.fail("--rebuild opened the window"))

    assert main.main(["--rebuild", "--icon", "logo.png"]) == 9
    assert calls == [["--rebuild", "--prepare", "--icon", "logo.png"]]


@pytest.mark.parametrize("argv", [["doctor"], ["setup"], ["--cli"], ["--rebuild"]])
def test_the_packaged_window_sends_terminal_commands_to_autt_cli_exe(monkeypatch, argv):
    shown = []
    monkeypatch.setattr(sys, "stdout", None)  # how Windows starts a program built without a console
    monkeypatch.setattr(sys, "stderr", None)
    monkeypatch.setattr(main, "message_box", shown.append)
    monkeypatch.setattr(doctor, "run", lambda argv: pytest.fail("doctor ran without a console"))
    monkeypatch.setattr(setup_cmd, "run", lambda argv: pytest.fail("setup ran without a console"))
    monkeypatch.setattr(main, "run_cli", lambda args: pytest.fail("the terminal interface ran without a console"))

    try:
        assert main.main(argv) == 2
    finally:
        if sys.stdout is not None:
            sys.stdout.close()  # the os.devnull sink main() opened
    assert len(shown) == 1 and "autt-cli.exe" in shown[0]


def test_autt_cli_exe_opens_the_terminal_interface_without_the_cli_flag(monkeypatch, tmp_path):
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(tmp_path / "autt-cli.exe"))
    monkeypatch.setattr(main, "run_cli", lambda args: 5 if args.cli else 6)
    monkeypatch.setattr(main, "_run_gui", lambda: pytest.fail("autt-cli.exe opened the window"))

    assert main.main([]) == 5


def test_cli_uses_session_and_closes_engine_without_opening_a_real_device(monkeypatch):
    lifecycle = []

    class FakeEngine:
        def load(self):
            lifecycle.append("load")

        def close(self):
            lifecycle.append("close")

    class FakeListener:
        def start(self):
            lifecycle.append("listener-start")

        def stop(self):
            lifecycle.append("listener-stop")

    class FakeSession:
        def __init__(self, source, engine, language, on_event, **kwargs):
            lifecycle.append(("session-created", language, kwargs["max_seconds"]))
            self.on_event = on_event

        def start(self):
            lifecycle.append("session-start")
            self.on_event(Event("status", text="listening"))
            self.on_event(Event("partial", text="hello"))
            self.on_event(Event("final", text="hello"))
            self.on_event(Event("stopped", text="hello"))

        def stop(self):
            lifecycle.append("session-stop")
            return "hello"

    device = AudioDeviceOption("Test microphone", "M", "microphone", "mic", 1, 16000)
    engine = FakeEngine()
    monkeypatch.setattr(main, "_select_device", lambda args: device)
    monkeypatch.setattr(main.registry, "get_engine", lambda name, model_id=None: engine)
    monkeypatch.setattr(main, "TranscriptionSession", FakeSession)
    monkeypatch.setattr(main, "SoundcardSource", lambda selected: selected)
    monkeypatch.setattr(main, "create_stop_listener", lambda key, event: FakeListener())
    monkeypatch.setattr(main.console, "input", lambda *args, **kwargs: "")

    assert main.run_cli(main.parse_args(["--cli", "--language", "en", "--max-seconds", "42"])) == 0
    assert ("session-created", "en", 42) in lifecycle
    assert lifecycle[-3:] == ["session-stop", "listener-stop", "close"]


def test_openai_api_requires_confirmation_before_engine_creation(monkeypatch):
    messages = []
    monkeypatch.setattr(main, "_select_device", lambda args: object())
    monkeypatch.setattr(main.console, "input", lambda prompt: "no")
    monkeypatch.setattr(main.console, "print", messages.append)
    monkeypatch.setattr(
        main.registry,
        "get_engine",
        lambda *args, **kwargs: pytest.fail("online engine must not be created before consent"),
    )

    assert main.run_cli(main.parse_args(["--cli", "--engine", "openai-api"])) == 1
    assert any("cancelled" in str(message).lower() for message in messages)
