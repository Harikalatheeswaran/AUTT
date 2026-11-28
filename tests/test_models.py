from __future__ import annotations

import dataclasses
import fnmatch
import functools
import hashlib
import http.server
import os
import sys
import threading

import pytest

from autt import models, offline

FP32_PARAKEET_FILES = ["encoder-model.onnx", "encoder-model.onnx.data", "decoder_joint-model.onnx"]


@pytest.fixture(autouse=True)
def models_root(monkeypatch, tmp_path):
    monkeypatch.setenv("AUTT_MODELS_DIR", str(tmp_path / "models"))
    return tmp_path / "models"


def _write_required(local_dir, spec):
    for name in spec.required_files:
        (local_dir / name).write_bytes(b"x" * 10)


def good_downloader(repo_id, local_dir, allow_patterns, on_bytes):
    spec = next(s for s in models.catalog() if s.repo_id == repo_id)
    on_bytes(spec.total_bytes // 2)
    _write_required(local_dir, spec)
    (local_dir / ".cache" / "huggingface").mkdir(parents=True)  # metadata the Hub library leaves behind
    on_bytes(spec.total_bytes - spec.total_bytes // 2)


PLENTY = lambda path: 10**12  # noqa: E731


def test_parakeet_is_first_and_int8_only():
    spec = models.catalog()[0]
    assert spec.id == "parakeet-v3-int8" and spec.engine == "parakeet"
    assert spec.repo_id == "istupakov/parakeet-tdt-0.6b-v3-onnx"
    for name in spec.required_files:
        assert any(fnmatch.fnmatch(name, pattern) for pattern in spec.allow_patterns)
    for fp32 in FP32_PARAKEET_FILES:
        assert not any(fnmatch.fnmatch(fp32, pattern) for pattern in spec.allow_patterns)
    assert round(spec.total_bytes / 1e6, 1) == 670.6  # measured in spike S6
    assert spec.license == "CC-BY-4.0"


def test_every_model_has_a_unique_id_and_a_folder_name_that_is_safe():
    ids = [s.id for s in models.catalog()]
    assert len(ids) == len(set(ids))
    assert {"parakeet-v3-int8", "faster-whisper-base", "faster-whisper-small"} <= set(ids)
    assert all(s.id.replace("-", "").replace(".", "").isalnum() for s in models.catalog())


def test_default_model_per_engine():
    assert models.default_model_for("parakeet").id == "parakeet-v3-int8"
    assert models.default_model_for("faster-whisper").id == "faster-whisper-small"
    assert models.default_model_for("openai-api") is None


def test_unknown_model_is_a_clear_error():
    with pytest.raises(models.ModelError):
        models.get_spec("does-not-exist")


def test_openai_whisper_models_are_checksummed_downloads_from_the_official_host():
    specs = [s for s in models.catalog() if s.engine == "openai-whisper"]
    assert {s.id for s in specs} == {"openai-whisper-small", "openai-whisper-base"}
    assert models.default_model_for("openai-whisper").id == "openai-whisper-small"
    for spec in specs:
        assert spec.url.startswith("https://openaipublic.azureedge.net/main/whisper/models/")
        assert len(spec.sha256) == 64 and f"/{spec.sha256}/" in spec.url  # the official URL embeds its checksum
        assert spec.url.endswith("/" + spec.required_files[0])
        assert spec.license == "MIT"


class _Served:
    def __init__(self, root):
        self.root = root
        handler = functools.partial(_Quiet, directory=str(root))
        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    @property
    def base(self):
        return f"http://127.0.0.1:{self.server.server_address[1]}"


class _Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


@pytest.fixture
def served(tmp_path):
    root = tmp_path / "www"
    root.mkdir()
    site = _Served(root)
    yield site
    site.server.shutdown()
    site.server.server_close()


def url_spec(site, payload, claimed_sha256=None):
    base = models.get_spec("openai-whisper-base")
    return dataclasses.replace(
        base,
        url=f"{site.base}/tiny.pt",
        sha256=claimed_sha256 or hashlib.sha256(payload).hexdigest(),
        required_files=("tiny.pt",),
        total_bytes=len(payload),
    )


def test_url_download_fetches_verifies_and_reports_progress(served):
    payload = os.urandom(300_000)
    (served.root / "tiny.pt").write_bytes(payload)
    spec = url_spec(served, payload)
    seen = []
    path = models.download(spec, lambda fraction, text: seen.append(fraction), free_bytes=PLENTY)
    assert (path / "tiny.pt").read_bytes() == payload and models.is_downloaded(spec)
    assert seen[0] == 0.0 and seen[-1] == 1.0 and seen == sorted(seen)
    assert not list(path.parent.glob("*.partial"))


def test_url_download_rejects_a_file_that_fails_its_checksum(served):
    (served.root / "tiny.pt").write_bytes(b"tampered" * 1000)
    spec = url_spec(served, b"what the checksum was made for")
    with pytest.raises(models.ModelDownloadError, match="checksum"):
        models.download(spec, free_bytes=PLENTY)
    assert not models.is_downloaded(spec) and not models.model_path(spec).exists()


def test_url_download_reports_a_missing_file_as_a_download_error(served):
    spec = url_spec(served, b"never uploaded")
    with pytest.raises(models.ModelDownloadError, match="Could not download"):
        models.download(spec, free_bytes=PLENTY)
    assert not models.is_downloaded(spec)


def test_not_downloaded_until_download(models_root):
    spec = models.get_spec("parakeet-v3-int8")
    assert not models.is_downloaded(spec)
    path = models.download(spec, downloader=good_downloader, free_bytes=PLENTY)
    assert path == models_root / spec.folder
    assert models.is_downloaded(spec)


def test_missing_or_empty_required_file_means_not_downloaded(models_root):
    spec = models.get_spec("parakeet-v3-int8")
    models.download(spec, downloader=good_downloader, free_bytes=PLENTY)
    (models_root / spec.folder / "encoder-model.int8.onnx").write_bytes(b"")
    assert not models.is_downloaded(spec)
    (models_root / spec.folder / "encoder-model.int8.onnx").unlink()
    assert not models.is_downloaded(spec)


def test_interrupted_download_is_not_reported_as_downloaded(models_root):
    spec = models.get_spec("parakeet-v3-int8")

    def dies_half_way(repo_id, local_dir, allow_patterns, on_bytes):
        (local_dir / "encoder-model.int8.onnx").write_bytes(b"half")
        raise ConnectionError("wifi dropped")

    with pytest.raises(models.ModelDownloadError) as info:
        models.download(spec, downloader=dies_half_way, free_bytes=PLENTY)
    assert "wifi dropped" in str(info.value)
    assert not models.is_downloaded(spec)
    assert not (models_root / spec.folder).exists()  # nothing half-finished under the real name


def test_a_second_attempt_resumes_in_the_same_partial_folder(models_root):
    spec = models.get_spec("parakeet-v3-int8")
    seen = []

    def first(repo_id, local_dir, allow_patterns, on_bytes):
        seen.append(local_dir)
        (local_dir / "marker").write_text("from first try")
        raise ConnectionError("stop")

    def second(repo_id, local_dir, allow_patterns, on_bytes):
        seen.append(local_dir)
        assert (local_dir / "marker").exists()  # what the first attempt fetched is still there
        good_downloader(repo_id, local_dir, allow_patterns, on_bytes)

    with pytest.raises(models.ModelDownloadError):
        models.download(spec, downloader=first, free_bytes=PLENTY)
    models.download(spec, downloader=second, free_bytes=PLENTY)
    assert seen[0] == seen[1]
    assert models.is_downloaded(spec)
    assert not seen[0].exists()  # the partial folder became the real one


def test_a_download_that_misses_a_required_file_is_rejected(models_root):
    spec = models.get_spec("parakeet-v3-int8")

    def forgets_one(repo_id, local_dir, allow_patterns, on_bytes):
        for name in spec.required_files[1:]:
            (local_dir / name).write_bytes(b"x")

    with pytest.raises(models.ModelDownloadError) as info:
        models.download(spec, downloader=forgets_one, free_bytes=PLENTY)
    assert spec.required_files[0] in str(info.value)
    assert not models.is_downloaded(spec)


def test_download_runs_inside_allow_network_and_only_there():
    offline.enforce()
    spec = models.get_spec("parakeet-v3-int8")
    states = []

    def spy(repo_id, local_dir, allow_patterns, on_bytes):
        states.append(offline.network_allowed())
        good_downloader(repo_id, local_dir, allow_patterns, on_bytes)

    models.download(spec, downloader=spy, free_bytes=PLENTY)
    assert states == [True]
    assert not offline.network_allowed()
    assert offline.last_online_action().reason == "download parakeet-v3-int8"


def test_progress_goes_from_zero_to_one_and_never_backwards():
    spec = models.get_spec("faster-whisper-base")
    seen = []
    models.download(spec, progress=lambda fraction, text: seen.append(fraction),
                    downloader=good_downloader, free_bytes=PLENTY)
    assert seen[0] == 0.0 and seen[-1] == 1.0
    assert seen == sorted(seen)
    assert all(0.0 <= value <= 1.0 for value in seen)


def test_hub_metadata_folder_is_cleaned_up_and_old_files_are_replaced(models_root):
    spec = models.get_spec("parakeet-v3-int8")
    stale = models_root / spec.folder
    stale.mkdir(parents=True)
    (stale / "old-leftover.txt").write_text("from an earlier version")
    path = models.download(spec, downloader=good_downloader, free_bytes=PLENTY)
    assert not (path / ".cache").exists()
    assert not (path / "old-leftover.txt").exists()


def test_not_enough_disk_space_stops_before_downloading():
    spec = models.get_spec("parakeet-v3-int8")
    called = []
    with pytest.raises(models.ModelDownloadError) as info:
        models.download(spec, downloader=lambda *a: called.append(1), free_bytes=lambda path: 100 * 10**6)
    assert "free" in str(info.value).lower() and "MB" in str(info.value)
    assert called == []


def test_remove_deletes_the_model_folder(models_root):
    spec = models.get_spec("parakeet-v3-int8")
    assert models.remove(spec) is False
    models.download(spec, downloader=good_downloader, free_bytes=PLENTY)
    assert models.remove(spec) is True
    assert not models.is_downloaded(spec)
    assert not (models_root / spec.folder).exists()


def test_a_packaged_app_uses_only_a_complete_shipped_model_and_never_removes_it(models_root, tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(tmp_path / "app" / "AUTT.exe"))
    spec = models.get_spec("parakeet-v3-int8")
    shipped = (tmp_path / "app" / "models" / spec.folder).resolve()
    shipped.mkdir(parents=True)
    for name in spec.required_files[:-1]:
        (shipped / name).write_bytes(b"x" * 10)

    assert models.model_path(spec) == models_root / spec.folder  # a half-copied model is not used
    assert not models.is_downloaded(spec)

    (shipped / spec.required_files[-1]).write_bytes(b"x" * 10)
    assert models.model_path(spec) == shipped and models.is_downloaded(spec)
    assert models.remove(spec) is False
    assert all((shipped / name).is_file() for name in spec.required_files)


def test_size_on_disk_counts_the_files(models_root):
    spec = models.get_spec("parakeet-v3-int8")
    assert models.size_on_disk(spec) == 0
    models.download(spec, downloader=good_downloader, free_bytes=PLENTY)
    assert models.size_on_disk(spec) == 10 * len(spec.required_files)
