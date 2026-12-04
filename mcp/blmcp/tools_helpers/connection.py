# SPDX-FileCopyrightText: 2026 Blender Authors
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""
Socket client for communicating with the Blender add-on.

Used by MCP "tools" that send-code to the Blender add-on.
"""

__all__ = (
    "BlenderSelectionRequired",
    "get_connection_params",
    "list_blender_instances",
    "resolve_blender_target",
    "send_code",
    "set_stdio_mode",
    "use_blender_instance",
)

import ipaddress
import json
import os
import socket
import threading
from concurrent.futures import ThreadPoolExecutor
from typing import NamedTuple

from .windows_blender import BlenderWindow, list_windows

_DEFAULT_HOST = "localhost"
_DEFAULT_PORT = 9876
_TIMEOUT = 300.0
_PROBE_TIMEOUT = 2.5
_RECV_BUFFER_SIZE = 65536
_MAX_INFO_BYTES = 65536


class BlenderSelectionRequired(RuntimeError):
    """More than one Blender listener is available and no target was selected."""


class _Target(NamedTuple):
    host: str
    port: int
    pid: int
    instance_id: str
    filename: str | None


class _Instance(NamedTuple):
    window: BlenderWindow
    target: _Target | None

    def report(self, selection: _Target | None) -> dict[str, object]:
        target = self.target
        if target is not None:
            status = "running"
        elif self.window.port is not None:
            status = "unreachable"
        else:
            status = "not_running"
        return {
            "pid": self.window.pid,
            "filename": self.window.filename if target is None else target.filename,
            "port": self.window.port,
            "status": status,
            "selected": bool(target and selection and target.instance_id == selection.instance_id),
        }


_selection: _Target | None = None
_selection_lock = threading.Lock()
_stdio_mode = True
_fixed_endpoint = False


def get_connection_params() -> tuple[str, int]:
    host = os.environ.get("BLENDER_MCP_HOST", _DEFAULT_HOST)
    port = int(os.environ.get("BLENDER_MCP_PORT", str(_DEFAULT_PORT)))
    return host, port


def set_stdio_mode(enabled: bool, *, fixed_endpoint: bool = False) -> None:
    # Each stdio server belongs to one client. Stateless HTTP must stay on a
    # fixed endpoint so one client cannot change another client's target.
    global _stdio_mode, _fixed_endpoint
    _stdio_mode = enabled
    _fixed_endpoint = fixed_endpoint


def _request(
        host: str,
        port: int,
        data: dict[str, object],
        timeout: float,
        *,
        max_response_bytes: int | None = None,
) -> dict[str, object]:
    request = json.dumps(data) + "\0"

    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.settimeout(timeout)
            sock.connect((host, port))
            sock.sendall(request.encode("utf-8"))

            # Read response until the null byte delimiter.
            buf = bytearray()
            while True:
                chunk = sock.recv(_RECV_BUFFER_SIZE)
                if not chunk:
                    break
                buf.extend(chunk)
                if max_response_bytes is not None and len(buf) > max_response_bytes:
                    raise ConnectionError("Blender instance metadata exceeded the response limit")
                if b"\0" in buf:
                    break
    except ConnectionRefusedError as ex:
        raise ConnectionError(
            "Cannot connect to Blender at {:s}:{:d}. "
            "Ensure Blender is running with the MCP addon enabled and the server started.".format(host, port)
        ) from ex
    except socket.timeout as ex:
        raise ConnectionError(
            "Blender connection timed out at {:s}:{:d}".format(host, port)
        ) from ex
    except OSError as ex:
        # NOTE: intentionally not catching `Exception` here.
        # Callers use `ConnectionError` to trigger a fallback path;
        # a broader catch would mask real bugs as connection failures.
        raise ConnectionError(
            "Socket error communicating with Blender at {:s}:{:d}: {:s}".format(host, port, str(ex))
        ) from ex

    if not buf:
        raise ConnectionError("Empty response from Blender")

    # Parse only up to the first null byte delimiter.
    line, _sep, _rest = buf.partition(b"\0")
    try:
        response = json.loads(line.decode("utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError) as ex:
        raise ConnectionError(
            "Invalid response from Blender at {:s}:{:d}: {:s}".format(host, port, str(ex))
        ) from ex
    if not isinstance(response, dict):
        raise ConnectionError("Expected a JSON object from Blender at {:s}:{:d}".format(host, port))
    return response


def _identify(host: str, port: int, expected_pid: int | None = None) -> _Target | None:
    try:
        response = _request(
            host, port, {"type": "instance_info"}, _PROBE_TIMEOUT, max_response_bytes=_MAX_INFO_BYTES,
        )
    except ConnectionError:
        return None
    result = response.get("result")
    if response.get("status") != "ok" or not isinstance(result, dict):
        return None
    pid = result.get("pid")
    instance_id = result.get("instance_id")
    filepath = result.get("filepath")
    if (
        type(pid) is not int or pid <= 0 or (expected_pid is not None and pid != expected_pid)
        or result.get("port") != port or not isinstance(instance_id, str) or not instance_id
        or not isinstance(filepath, str)
    ):
        return None
    return _Target(host, port, pid, instance_id, os.path.basename(filepath) if filepath else None)


def _loopback(host: str) -> bool:
    if host.lower() == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _discover_instances() -> list[_Instance]:
    host, port = get_connection_params()
    windows = list_windows() if _stdio_mode and not _fixed_endpoint and _loopback(host) else []
    advertised = [window for window in windows if window.port is not None]
    if advertised:
        def probe(window: BlenderWindow) -> _Target | None:
            assert window.port is not None
            return _identify(host, window.port, expected_pid=window.pid)

        with ThreadPoolExecutor(max_workers=min(8, len(advertised))) as executor:
            targets = dict(zip((window.pid for window in advertised), executor.map(probe, advertised), strict=True))
        return [_Instance(window, targets.get(window.pid)) for window in windows]

    # Explicit background bridges and non-Windows hosts have no window properties.
    target = _identify(host, port)
    instances = [_Instance(window, None) for window in windows if target is None or target.pid != window.pid]
    if target is not None:
        instances.append(_Instance(BlenderWindow(target.pid, target.filename, target.port), target))
    return instances


def list_blender_instances() -> dict[str, object]:
    instances = _discover_instances()
    with _selection_lock:
        selection = _selection
    return {
        "count": len(instances),
        "connectable_count": sum(instance.target is not None for instance in instances),
        "selected_port": selection.port if selection else None,
        "instances": [instance.report(selection) for instance in instances],
    }


def use_blender_instance(port: int, pid: int | None = None) -> dict[str, object]:
    global _selection
    if not _stdio_mode:
        raise RuntimeError("Instance selection is for stdio. Configure BLENDER_MCP_PORT for the HTTP server.")
    if not 1 <= port <= 65535:
        raise ValueError("Port must be between 1 and 65535.")
    for instance in _discover_instances():
        target = instance.target
        if target and target.port == port:
            if pid is not None and target.pid != pid:
                raise RuntimeError(
                    "Port {:d} now belongs to Blender PID {:d}, expected {:d}. "
                    "Refresh list_blender_instances before selecting.".format(port, target.pid, pid)
                )
            with _selection_lock:
                _selection = target
            return instance.report(target)
    raise ConnectionError("No verified Blender instance on port {:d}. Call list_blender_instances.".format(port))


def resolve_blender_target() -> _Target:
    global _selection
    with _selection_lock:
        if _selection is not None:
            return _selection
        advertised = [instance for instance in _discover_instances() if instance.window.port is not None]
        if len(advertised) > 1:
            raise BlenderSelectionRequired(
                "Multiple Blender MCP instances are running. Call list_blender_instances, "
                "then use_blender_instance with the port of the intended project."
            )
        if advertised:
            target = advertised[0].target
            if target is not None:
                _selection = target
                return target
    raise ConnectionError("No verified Blender MCP listener. Start the fork's add-on and call list_blender_instances.")


def send_code(code: str, strict_json: bool, *, target: _Target | None = None) -> dict[str, object]:
    """Send code to the selected listener, guarding execution against port reuse."""
    if target is None:
        target = resolve_blender_target()
    recovery = (
        "Call list_blender_instances and select the intended project again."
        if _stdio_mode else "Restart blender-mcp to connect to the listener."
    )
    try:
        response = _request(target.host, target.port, {
            "type": "execute_for_instance",
            "instance_id": target.instance_id,
            "code": code,
            "strict_json": strict_json,
        }, _TIMEOUT)
    except ConnectionError as ex:
        raise ConnectionError("Selected Blender PID {:d} could not be reached. {:s} {:s}".format(
            target.pid, str(ex), recovery,
        )) from ex
    if response.get("status") == "error" and (
        response.get("error_code") == "instance_changed"
        or response.get("message") == "Unknown request type: 'execute_for_instance'"
    ):
        raise RuntimeError("Blender at port {:d} is no longer the selected listener (PID {:d}). {:s}".format(
            target.port, target.pid, recovery,
        ))
    return response
