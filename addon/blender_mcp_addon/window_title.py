# SPDX-FileCopyrightText: 2026 Blender MCP contributors
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""Show the listening port on this process's Windows document windows."""

__all__ = ("start", "stop")

import ctypes
import os
import re
import sys
from ctypes import wintypes

import bpy

_PORT_PROPERTY = "BlenderMCP.ListeningPort.v1"
_WINDOW_CLASS = "GHOST_WindowClass"
_DOCUMENT_TITLE = re.compile(r".+ - Blender(?: .*)?\Z")
_REFRESH_SECONDS = 0.5
_port: int | None = None


if sys.platform == "win32":
    _user32 = ctypes.WinDLL("user32", use_last_error=True)
    _user32.FindWindowExW.argtypes = (wintypes.HWND, wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR)
    _user32.FindWindowExW.restype = wintypes.HWND
    _user32.GetWindowThreadProcessId.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.DWORD))
    _user32.GetWindowThreadProcessId.restype = wintypes.DWORD
    _user32.GetWindowTextLengthW.argtypes = (wintypes.HWND,)
    _user32.GetWindowTextLengthW.restype = ctypes.c_int
    _user32.GetWindowTextW.argtypes = (wintypes.HWND, wintypes.LPWSTR, ctypes.c_int)
    _user32.GetWindowTextW.restype = ctypes.c_int
    _user32.SetWindowTextW.argtypes = (wintypes.HWND, wintypes.LPCWSTR)
    _user32.SetWindowTextW.restype = wintypes.BOOL
    _user32.GetPropW.argtypes = (wintypes.HWND, wintypes.LPCWSTR)
    _user32.GetPropW.restype = wintypes.HANDLE
    _user32.SetPropW.argtypes = (wintypes.HWND, wintypes.LPCWSTR, wintypes.HANDLE)
    _user32.SetPropW.restype = wintypes.BOOL
    _user32.RemovePropW.argtypes = (wintypes.HWND, wintypes.LPCWSTR)
    _user32.RemovePropW.restype = wintypes.HANDLE


def _refresh(port: int | None) -> None:
    pid = os.getpid()
    window_pid = wintypes.DWORD()
    window = _user32.FindWindowExW(None, None, _WINDOW_CLASS, None)
    while window:
        if _user32.GetWindowThreadProcessId(window, ctypes.byref(window_pid)) and window_pid.value == pid:
            previous = _user32.GetPropW(window, _PORT_PROPERTY)
            buffer = ctypes.create_unicode_buffer(_user32.GetWindowTextLengthW(window) + 1)
            _user32.GetWindowTextW(window, buffer, len(buffer))
            title = buffer.value
            base_title = title.removesuffix(" [MCP:{:d}]".format(previous)) if previous else title
            if port is None:
                if previous:
                    _user32.RemovePropW(window, _PORT_PROPERTY)
                    if base_title != title:
                        _user32.SetWindowTextW(window, base_title)
            elif _DOCUMENT_TITLE.fullmatch(base_title):
                if previous != port:
                    _user32.SetPropW(window, _PORT_PROPERTY, port)
                tagged_title = "{:s} [MCP:{:d}]".format(base_title, port)
                if tagged_title != title:
                    _user32.SetWindowTextW(window, tagged_title)
        window = _user32.FindWindowExW(None, window, _WINDOW_CLASS, None)


def _refresh_timer() -> float | None:
    if _port is None:
        return None
    _refresh(_port)
    return _REFRESH_SECONDS


def start(port: int) -> None:
    global _port
    if sys.platform != "win32":
        return
    _port = port
    _refresh(port)
    if not bpy.app.timers.is_registered(_refresh_timer):
        bpy.app.timers.register(_refresh_timer, first_interval=_REFRESH_SECONDS, persistent=True)


def stop() -> None:
    global _port
    if _port is None:
        return
    _port = None
    if bpy.app.timers.is_registered(_refresh_timer):
        bpy.app.timers.unregister(_refresh_timer)
    _refresh(None)
