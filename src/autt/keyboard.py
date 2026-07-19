from __future__ import annotations

import threading
from typing import Callable

from pynput import keyboard


class KeyboardStopError(Exception):
    """Raised when keyboard listener fails to initialize."""


def create_stop_listener(stop_key: str, stop_event: threading.Event) -> keyboard.Listener:
    """Create a pynput listener that sets stop_event when the configured key is pressed."""
    normalized_key = stop_key.lower()

    def on_press(key: keyboard.Key | keyboard.KeyCode) -> None:
        try:
            if isinstance(key, keyboard.Key):
                if normalized_key == "esc" and key == keyboard.Key.esc:
                    stop_event.set()
                return
            if isinstance(key, keyboard.KeyCode) and key.char is not None:
                if key.char.lower() == normalized_key:
                    stop_event.set()
        except Exception:
            pass

    try:
        listener = keyboard.Listener(on_press=on_press)
        listener.daemon = True
        return listener
    except Exception as exc:
        raise KeyboardStopError("Unable to start keyboard listener.") from exc
