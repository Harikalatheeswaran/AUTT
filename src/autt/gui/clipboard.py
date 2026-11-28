"""Put text on the Windows clipboard with the Win32 API (no extra package).

The page copies with ``navigator.clipboard`` first; this is the fallback when that throws.
"""
from __future__ import annotations

import sys
import time

CF_UNICODETEXT = 13
GMEM_MOVEABLE = 0x0002


class ClipboardError(OSError):
    """The clipboard could not be written. The message is safe to show."""


def _win32():
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    # Explicit types: the defaults truncate 64-bit handles and pointers.
    user32.OpenClipboard.argtypes = [wintypes.HWND]
    user32.OpenClipboard.restype = wintypes.BOOL
    user32.EmptyClipboard.restype = wintypes.BOOL
    user32.CloseClipboard.restype = wintypes.BOOL
    user32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
    user32.SetClipboardData.restype = wintypes.HANDLE
    kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
    kernel32.GlobalAlloc.restype = wintypes.HGLOBAL
    kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalLock.restype = ctypes.c_void_p
    kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalUnlock.restype = wintypes.BOOL
    kernel32.GlobalFree.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalFree.restype = wintypes.HGLOBAL
    return ctypes, user32, kernel32


def copy_text(text: str, *, attempts: int = 10) -> None:
    """Replace the clipboard with ``text``. Retries briefly because another program may hold the clipboard."""
    if sys.platform != "win32":
        raise ClipboardError("Copying from Python is only built for Windows.")
    if not isinstance(text, str):
        raise ClipboardError("Only text can be copied.")
    ctypes, user32, kernel32 = _win32()
    data = (text + "\0").encode("utf-16-le")

    for _ in range(attempts):
        if user32.OpenClipboard(None):
            break
        time.sleep(0.02)
    else:
        raise ClipboardError("Another program is using the clipboard. Try Copy again.")
    try:
        user32.EmptyClipboard()
        handle = kernel32.GlobalAlloc(GMEM_MOVEABLE, len(data))
        if not handle:
            raise ClipboardError("Windows could not reserve memory for the clipboard.")
        pointer = kernel32.GlobalLock(handle)
        if not pointer:
            kernel32.GlobalFree(handle)
            raise ClipboardError("Windows could not reserve memory for the clipboard.")
        ctypes.memmove(pointer, data, len(data))
        kernel32.GlobalUnlock(handle)
        if not user32.SetClipboardData(CF_UNICODETEXT, handle):
            kernel32.GlobalFree(handle)  # on success Windows owns the memory; on failure it is still ours
            raise ClipboardError("Windows refused the clipboard text.")
    finally:
        user32.CloseClipboard()
