from __future__ import annotations

import sys
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parent.parent / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))


@pytest.fixture(autouse=True)
def _restore_offline_state():
    # offline.enforce() patches process-wide state (env vars, sockets); undo it after every test.
    yield
    offline = sys.modules.get("autt.offline")
    if offline is not None:
        offline.reset()
