from __future__ import annotations

import os
import socket
import sys
import threading

import pytest

from autt import offline


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    monkeypatch.delenv("HF_HUB_OFFLINE", raising=False)
    monkeypatch.delenv("HF_HUB_DISABLE_TELEMETRY", raising=False)


def test_enforce_sets_the_flags():
    offline.enforce()
    assert os.environ["HF_HUB_OFFLINE"] == "1"
    assert os.environ["HF_HUB_DISABLE_TELEMETRY"] == "1"
    assert not offline.network_allowed()


def test_allow_network_lifts_and_restores_the_flags():
    offline.enforce()
    with offline.allow_network("download a model"):
        assert "HF_HUB_OFFLINE" not in os.environ
        assert offline.network_allowed()
        assert os.environ["HF_HUB_DISABLE_TELEMETRY"] == "1"  # telemetry stays off even online
    assert os.environ["HF_HUB_OFFLINE"] == "1"
    assert not offline.network_allowed()


def test_flags_are_restored_even_if_the_body_raises():
    offline.enforce()
    with pytest.raises(RuntimeError):
        with offline.allow_network("download a model"):
            raise RuntimeError("boom")
    assert os.environ["HF_HUB_OFFLINE"] == "1"
    assert not offline.network_allowed()


def test_nested_allow_network_only_restores_at_the_outermost_exit():
    offline.enforce()
    with offline.allow_network("outer"):
        with offline.allow_network("inner"):
            pass
        assert offline.network_allowed()
        assert "HF_HUB_OFFLINE" not in os.environ
    assert not offline.network_allowed()


def test_allow_network_needs_a_reason():
    offline.enforce()
    with pytest.raises(ValueError):
        with offline.allow_network("  "):
            pass


def test_reasons_are_recorded_for_the_about_tab():
    offline.enforce()
    assert offline.last_online_action() is None
    with offline.allow_network("download parakeet-v3"):
        pass
    action = offline.last_online_action()
    assert action is not None and action.reason == "download parakeet-v3"


def test_an_online_action_in_another_program_is_recorded_without_lifting_the_guard():
    offline.enforce()
    offline.record("build the AUTT app")
    assert offline.last_online_action().reason == "build the AUTT app"
    assert not offline.network_allowed() and os.environ["HF_HUB_OFFLINE"] == "1"
    with pytest.raises(ValueError):
        offline.record(" ")


def test_huggingface_constant_follows_the_flag():
    # huggingface_hub reads HF_HUB_OFFLINE once at import, so the module constant must be updated too.
    from huggingface_hub import constants

    offline.enforce()
    assert constants.HF_HUB_OFFLINE is True
    with offline.allow_network("download a model"):
        assert constants.HF_HUB_OFFLINE is False
    assert constants.HF_HUB_OFFLINE is True


@pytest.mark.parametrize("host", ["127.0.0.1", "127.5.4.3", "::1", "localhost", "::ffff:127.0.0.1", None, ""])
def test_loopback_is_never_blocked(host):
    offline.enforce()
    offline.check_host(host)


@pytest.mark.parametrize("host", ["8.8.8.8", "93.184.216.34", "example.com", "huggingface.co", "2606:4700::1111"])
def test_outside_hosts_are_blocked_until_allowed(host):
    offline.enforce()
    with pytest.raises(offline.NetworkBlocked):
        offline.check_host(host)
    with offline.allow_network("test"):
        offline.check_host(host)


def test_blocked_error_is_an_oserror_with_a_helpful_message():
    offline.enforce()
    with pytest.raises(OSError) as info:
        offline.check_host("example.com")
    assert "offline" in str(info.value).lower()


def test_socket_connect_to_an_outside_address_is_blocked_without_touching_the_network():
    offline.enforce()
    with pytest.raises(offline.NetworkBlocked):
        socket.create_connection(("8.8.8.8", 53), timeout=1)
    with pytest.raises(offline.NetworkBlocked):
        socket.getaddrinfo("example.com", 443)


def test_loopback_sockets_still_work_while_offline():
    offline.enforce()
    server = socket.socket()
    server.bind(("127.0.0.1", 0))
    server.listen(1)
    port = server.getsockname()[1]
    received = []

    def accept():
        conn, _ = server.accept()
        received.append(conn.recv(5))
        conn.close()

    thread = threading.Thread(target=accept)
    thread.start()
    with socket.create_connection(("127.0.0.1", port), timeout=2) as client:
        client.sendall(b"hello")
    thread.join(2)
    server.close()
    assert received == [b"hello"]


def test_reset_removes_the_guard():
    offline.enforce()
    offline.reset()
    assert "HF_HUB_OFFLINE" not in os.environ
    # With the guard gone the check function still exists but sockets are no longer patched.
    assert socket.socket.connect is offline._ORIGINAL["connect"]


def test_enforce_is_idempotent():
    offline.enforce()
    offline.enforce()
    offline.reset()
    assert socket.socket.connect is offline._ORIGINAL["connect"]
    assert "autt.offline" in sys.modules
