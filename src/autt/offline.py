"""Offline by default.

``enforce()`` makes the process offline: Hugging Face is told to use local files only and any Python
socket to a non-loopback address raises ``NetworkBlocked``. The only way back online is the
``allow_network(reason)`` context manager, used for things the user asked for (a model download, an
optional component install, the optional OpenAI API engine).

The guard covers Python sockets in this process. It does not cover code that opens its own sockets
(for example the WebView2 browser engine); scripts/offline_proof.ps1 checks the whole process tree.
"""
from __future__ import annotations

import contextlib
import datetime
import ipaddress
import os
import socket
import sys
import threading
from dataclasses import dataclass
from typing import Any, Iterator

_FLAG_OFFLINE = "HF_HUB_OFFLINE"
_FLAG_TELEMETRY = "HF_HUB_DISABLE_TELEMETRY"
_LOOPBACK_NAMES = {"localhost", "localhost.localdomain"}


class NetworkBlocked(OSError):
    """Raised when something tries to reach the internet while AUTT is offline."""


@dataclass(frozen=True)
class OnlineAction:
    reason: str
    started: datetime.datetime


_lock = threading.RLock()
_enforced = False
_depth = 0
_saved_env: dict[str, str | None] = {}
_actions: list[OnlineAction] = []
_ORIGINAL: dict[str, Any] = {
    "connect": socket.socket.connect,
    "connect_ex": socket.socket.connect_ex,
    "getaddrinfo": socket.getaddrinfo,
    "gethostbyname": socket.gethostbyname,
}
_guard_installed = False


def network_allowed() -> bool:
    """True while an ``allow_network`` block is open, or when ``enforce()`` was never called."""
    with _lock:
        return _depth > 0 or not _enforced


def last_online_action() -> OnlineAction | None:
    with _lock:
        return _actions[-1] if _actions else None


def _is_loopback(host: Any) -> bool:
    if host is None:
        return True
    if isinstance(host, (bytes, bytearray)):
        host = bytes(host).decode("ascii", "ignore")
    if not isinstance(host, str):
        return False
    host = host.strip().strip("[]").split("%")[0].lower()
    if host == "" or host in _LOOPBACK_NAMES:
        return True
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return False
    if address.version == 6 and address.ipv4_mapped is not None:
        address = address.ipv4_mapped
    return address.is_loopback


def check_host(host: Any) -> None:
    """Raise NetworkBlocked unless the host is loopback or a user-approved online action is running."""
    if network_allowed() or _is_loopback(host):
        return
    raise NetworkBlocked(
        f"AUTT is offline, so it did not connect to {host!r}. "
        "Online access is only allowed for downloads and options you start yourself."
    )


def _host_of(family: int, address: Any) -> Any:
    if family not in (socket.AF_INET, socket.AF_INET6):
        return None  # not an internet socket (for example AF_UNIX)
    return address[0] if isinstance(address, tuple) and address else address


def _guarded_connect(self: socket.socket, address: Any):
    check_host(_host_of(self.family, address))
    return _ORIGINAL["connect"](self, address)


def _guarded_connect_ex(self: socket.socket, address: Any):
    check_host(_host_of(self.family, address))
    return _ORIGINAL["connect_ex"](self, address)


def _guarded_getaddrinfo(host, *args, **kwargs):
    check_host(host)
    return _ORIGINAL["getaddrinfo"](host, *args, **kwargs)


def _guarded_gethostbyname(host):
    check_host(host)
    return _ORIGINAL["gethostbyname"](host)


def _install_guard() -> None:
    global _guard_installed
    if _guard_installed:
        return
    socket.socket.connect = _guarded_connect  # type: ignore[method-assign]
    socket.socket.connect_ex = _guarded_connect_ex  # type: ignore[method-assign]
    socket.getaddrinfo = _guarded_getaddrinfo  # type: ignore[assignment]
    socket.gethostbyname = _guarded_gethostbyname  # type: ignore[assignment]
    _guard_installed = True


def _remove_guard() -> None:
    global _guard_installed
    socket.socket.connect = _ORIGINAL["connect"]  # type: ignore[method-assign]
    socket.socket.connect_ex = _ORIGINAL["connect_ex"]  # type: ignore[method-assign]
    socket.getaddrinfo = _ORIGINAL["getaddrinfo"]  # type: ignore[assignment]
    socket.gethostbyname = _ORIGINAL["gethostbyname"]  # type: ignore[assignment]
    _guard_installed = False


def _sync_huggingface(offline: bool) -> None:
    # huggingface_hub reads HF_HUB_OFFLINE once, when it is first imported, so a module that is
    # already loaded has to be updated directly.
    constants = sys.modules.get("huggingface_hub.constants")
    if constants is not None:
        constants.HF_HUB_OFFLINE = offline


def _set_offline_flags() -> None:
    os.environ[_FLAG_OFFLINE] = "1"
    os.environ[_FLAG_TELEMETRY] = "1"
    _sync_huggingface(True)


def enforce() -> None:
    """Make this process offline. Safe to call more than once."""
    global _enforced
    with _lock:
        if not _enforced:
            _saved_env.update({name: os.environ.get(name) for name in (_FLAG_OFFLINE, _FLAG_TELEMETRY)})
        _enforced = True
        _install_guard()
        if _depth == 0:
            _set_offline_flags()
        else:
            os.environ[_FLAG_TELEMETRY] = "1"


@contextlib.contextmanager
def allow_network(reason: str) -> Iterator[None]:
    """Let this process reach the internet for one user-approved action."""
    global _depth
    if not reason or not reason.strip():
        raise ValueError("allow_network needs a reason that can be shown to the user")
    with _lock:
        _depth += 1
        _record(reason)
        if _depth == 1 and _enforced:
            os.environ.pop(_FLAG_OFFLINE, None)
            _sync_huggingface(False)
    try:
        yield
    finally:
        with _lock:
            _depth -= 1
            if _depth == 0 and _enforced:
                _set_offline_flags()


def _record(reason: str) -> None:
    _actions.append(OnlineAction(reason.strip(), datetime.datetime.now()))
    del _actions[:-50]


def record(reason: str) -> None:
    """Note a user-approved online action that runs in another program (such as a build), for the About tab.

    This process stays offline.
    """
    if not reason or not reason.strip():
        raise ValueError("record needs a reason that can be shown to the user")
    with _lock:
        _record(reason)


def reset() -> None:
    """Return the process to its state before ``enforce()``. Used by tests."""
    global _enforced, _depth
    with _lock:
        _remove_guard()
        for name, value in _saved_env.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value
        _saved_env.clear()
        _sync_huggingface(os.environ.get(_FLAG_OFFLINE) in ("1", "true", "TRUE", "yes", "YES", "on", "ON"))
        _enforced = False
        _depth = 0
        _actions.clear()
