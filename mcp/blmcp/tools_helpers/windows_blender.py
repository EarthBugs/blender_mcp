# SPDX-FileCopyrightText: 2026 Blender MCP contributors
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""Read the Blender document windows visible on the local Windows desktop."""

__all__ = ("BlenderWindow", "list_windows")

import ctypes
import ntpath
import re
import sys
from ctypes import wintypes
from typing import NamedTuple

# Shared with the separately installed Blender add-on.
_PORT_PROPERTY = "BlenderMCP.ListeningPort.v1"
_WINDOW_CLASS = "GHOST_WindowClass"
_DOCUMENT_TITLE = re.compile(r"(?:\* )?(.+) - Blender(?: [^\r\n]*)?\Z")
_TITLE_PORT = re.compile(r" \[MCP:[0-9]+\]\Z")
_TITLE_FILEPATH = re.compile(r" \[((?:[a-zA-Z]:[\\/]|\\\\).*)\]\Z")


class BlenderWindow(NamedTuple):
    pid: int
    filename: str | None
    port: int | None


if sys.platform == "win32":
    _user32 = ctypes.WinDLL("user32", use_last_error=True)
    _user32.FindWindowExW.argtypes = (wintypes.HWND, wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR)
    _user32.FindWindowExW.restype = wintypes.HWND
    _user32.IsWindowVisible.argtypes = (wintypes.HWND,)
    _user32.IsWindowVisible.restype = wintypes.BOOL
    _user32.GetWindowThreadProcessId.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.DWORD))
    _user32.GetWindowThreadProcessId.restype = wintypes.DWORD
    _user32.GetWindowTextLengthW.argtypes = (wintypes.HWND,)
    _user32.GetWindowTextLengthW.restype = ctypes.c_int
    _user32.GetWindowTextW.argtypes = (wintypes.HWND, wintypes.LPWSTR, ctypes.c_int)
    _user32.GetWindowTextW.restype = ctypes.c_int
    _user32.GetPropW.argtypes = (wintypes.HWND, wintypes.LPCWSTR)
    _user32.GetPropW.restype = wintypes.HANDLE


def _filename(document: str) -> str | None:
    path = _TITLE_FILEPATH.search(document)
    if path is not None:
        return ntpath.basename(path[1])
    if document.casefold().endswith(".blend"):
        return document
    # An unsaved file has a translated title and no path or extension.
    return None


def list_windows() -> list[BlenderWindow]:
    if sys.platform != "win32":
        return []
    by_pid: dict[int, BlenderWindow] = {}
    pid = wintypes.DWORD()
    window = _user32.FindWindowExW(None, None, _WINDOW_CLASS, None)
    while window:
        if _user32.IsWindowVisible(window) and _user32.GetWindowThreadProcessId(window, ctypes.byref(pid)):
            buffer = ctypes.create_unicode_buffer(_user32.GetWindowTextLengthW(window) + 1)
            _user32.GetWindowTextW(window, buffer, len(buffer))
            title = _DOCUMENT_TITLE.fullmatch(_TITLE_PORT.sub("", buffer.value))
            if title is not None:
                port = _user32.GetPropW(window, _PORT_PROPERTY)
                if port is not None and not 1 <= port <= 65535:
                    port = None
                previous = by_pid.get(pid.value)
                if previous is None or (previous.port is None and port is not None):
                    by_pid[pid.value] = BlenderWindow(pid.value, _filename(title[1]), port)
        window = _user32.FindWindowExW(None, window, _WINDOW_CLASS, None)
    return sorted(by_pid.values())
