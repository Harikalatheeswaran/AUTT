from __future__ import annotations

import pytest

from autt import models, setup_cmd


@pytest.fixture(autouse=True)
def models_root(monkeypatch, tmp_path):
    monkeypatch.setenv("AUTT_MODELS_DIR", str(tmp_path / "models"))
    return tmp_path / "models"


class Spy:
    def __init__(self, fail: Exception | None = None):
        self.calls: list[str] = []
        self.fail = fail

    def __call__(self, spec, progress=None):
        self.calls.append(spec.id)
        if self.fail:
            raise self.fail
        folder = models.model_path(spec)
        folder.mkdir(parents=True)
        for name in spec.required_files:
            (folder / name).write_bytes(b"x")
        if progress:
            progress(1.0, "done")
        return folder


def run(argv, answer="y", spy=None):
    lines: list[str] = []
    spy = spy or Spy()
    code = setup_cmd.run(argv, download=spy, ask=lambda prompt: answer, out=lines.append)
    return code, spy, "\n".join(lines)


def test_yes_downloads_the_default_model_and_says_it_is_the_only_online_step():
    code, spy, output = run(["--yes"])
    assert code == 0 and spy.calls == ["parakeet-v3-int8"]
    assert "671 MB" in output and "only" in output.lower() and "offline" in output.lower()


def test_asks_first_when_not_given_yes():
    code, spy, output = run([], answer="y")
    assert code == 0 and spy.calls == ["parakeet-v3-int8"]


def test_declining_downloads_nothing_and_reports_incomplete_setup():
    code, spy, output = run([], answer="n")
    assert code == 1 and spy.calls == []
    assert "not downloaded" in output.lower()


def test_already_downloaded_means_nothing_to_do():
    spy = Spy()
    run(["--yes"], spy=spy)
    code, spy2, output = run(["--yes"])
    assert code == 0 and spy2.calls == []
    assert "already" in output.lower()


def test_model_can_be_chosen():
    code, spy, _ = run(["--model", "faster-whisper-base", "--yes"])
    assert code == 0 and spy.calls == ["faster-whisper-base"]


def test_the_confirmation_names_the_host_the_model_really_comes_from():
    _, _, hub = run(["--model", "faster-whisper-base", "--yes"])
    _, _, direct = run(["--model", "openai-whisper-base", "--yes"])
    assert "huggingface.co" in hub and "openaipublic.azureedge.net" in direct and "huggingface" not in direct


def test_unknown_model_lists_the_choices():
    code, spy, output = run(["--model", "nope", "--yes"])
    assert code == 2 and spy.calls == []
    assert "parakeet-v3-int8" in output


def test_list_shows_every_model_with_size_and_status():
    code, spy, output = run(["--list"])
    assert code == 0 and spy.calls == []
    for spec in models.catalog():
        assert spec.id in output
    assert "not downloaded" in output.lower()


def test_download_failure_is_reported_without_a_traceback():
    code, _, output = run(["--yes"], spy=Spy(fail=models.ModelDownloadError("Could not download: wifi dropped")))
    assert code == 1 and "wifi dropped" in output
