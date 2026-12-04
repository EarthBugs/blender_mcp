# SPDX-FileCopyrightText: 2026 Blender MCP contributors
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""Exercise the real Windows title bar and multiple Blender MCP endpoints."""

__all__ = ()

import asyncio
import ctypes
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import unittest
from ctypes import wintypes
from datetime import timedelta
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

_REPO = Path(__file__).resolve().parent.parent
_BLENDER = os.environ.get("BLENDER_BIN") or shutil.which("blender")


def _free_pair() -> int:
    for port in range(39000, 49000, 2):
        with socket.socket() as first, socket.socket() as second:
            try:
                first.bind(("127.0.0.1", port))
                second.bind(("127.0.0.1", port + 1))
            except OSError:
                continue
            return port
    raise RuntimeError("No free pair of ports for the Blender test.")


def _titles(pid: int) -> list[str]:
    user32 = ctypes.WinDLL("user32")
    user32.FindWindowExW.argtypes = (wintypes.HWND, wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR)
    user32.FindWindowExW.restype = wintypes.HWND
    user32.GetWindowThreadProcessId.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.DWORD))
    user32.GetWindowTextW.argtypes = (wintypes.HWND, wintypes.LPWSTR, ctypes.c_int)
    actual = wintypes.DWORD()
    buffer = ctypes.create_unicode_buffer(8192)
    titles = []
    window = user32.FindWindowExW(None, None, "GHOST_WindowClass", None)
    while window:
        user32.GetWindowThreadProcessId(window, ctypes.byref(actual))
        if actual.value == pid and user32.GetWindowTextW(window, buffer, len(buffer)):
            titles.append(buffer.value)
        window = user32.FindWindowExW(None, window, "GHOST_WindowClass", None)
    return titles


@unittest.skipUnless(sys.platform == "win32" and _BLENDER, "requires a Windows desktop and BLENDER_BIN")
class TestWindowsMultiInstance(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        assert _BLENDER is not None
        self.blender = _BLENDER
        temp = tempfile.TemporaryDirectory(prefix="blender-mcp-multi-")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.env = os.environ.copy()
        for key, subdir in {
                "BLENDER_USER_RESOURCES": "resources",
                "BLENDER_USER_CONFIG": "config",
                "BLENDER_USER_SCRIPTS": "scripts",
                "BLENDER_USER_EXTENSIONS": "extensions",
                "BLENDER_USER_DATAFILES": "datafiles",
                "TEMP": "temp",
                "TMP": "temp",
        }.items():
            directory = self.root / subdir
            directory.mkdir(exist_ok=True)
            self.env[key] = str(directory)
        self.port = _free_pair()
        self.env.update({
            "BLENDER_MCP_HOST": "127.0.0.1",
            "BLENDER_MCP_PORT": str(self.port),
            "BLENDER_PATH": self.blender,
            "PYTHONPATH": str(_REPO / "mcp"),
            "PYTHONDONTWRITEBYTECODE": "1",
        })

    def _run_blender(self, *args: str) -> None:
        proc = subprocess.run(
            [self.blender, *args],
            env=self.env, capture_output=True, timeout=45, creationflags=subprocess.CREATE_NO_WINDOW,
        )
        self.assertEqual(proc.returncode, 0, (proc.stdout + proc.stderr).decode("utf-8", errors="replace"))

    def _prepare_addon_and_files(self) -> None:
        self._run_blender(
            "--command", "extension", "build",
            "--source-dir=" + str(_REPO / "addon" / "blender_mcp_addon"),
            "--output-dir=" + str(self.root),
        )
        addon_zip, = self.root.glob("mcp-*.zip")
        self._run_blender(
            "--online-mode", "--background", "--factory-startup", "--command",
            "extension", "install-file", str(addon_zip), "--repo", "user_default", "--enable",
        )
        expr = (
            "import bpy; "
            "prefs = bpy.context.preferences.addons['bl_ext.user_default.mcp'].preferences; "
            "prefs.host = '127.0.0.1'; prefs.port = {:d}; prefs.autostart_delay = 0.0; "
            "bpy.ops.wm.save_userpref(); "
            "[bpy.ops.wm.save_as_mainfile(filepath=path) for path in {!r}]"
        ).format(self.port, [str(self.root / name) for name in ("alpha.blend", "beta.blend", "offline.blend")])
        self._run_blender("--online-mode", "--background", "--python-exit-code", "5", "--python-expr", expr)

    def _open(self, filename: str, *, online: bool = True) -> subprocess.Popen[bytes]:
        mode = "--online-mode" if online else "--offline-mode"
        startup = subprocess.STARTUPINFO(dwFlags=subprocess.STARTF_USESHOWWINDOW, wShowWindow=7)
        proc = subprocess.Popen(
            [self.blender, mode, "--window-geometry", "20", "20", "640", "480", str(self.root / filename)],
            env=self.env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            startupinfo=startup, creationflags=subprocess.CREATE_NO_WINDOW,
        )
        self.addCleanup(self._close, proc)
        return proc

    @staticmethod
    def _close(proc: subprocess.Popen[bytes]) -> None:
        if proc.poll() is None:
            proc.terminate()
            proc.wait(timeout=15)

    async def _expect_title(self, proc: subprocess.Popen[bytes], filename: str, port: int | None) -> str:
        stem = Path(filename).stem
        last_titles = []
        for _ in range(120):
            self.assertIsNone(proc.poll(), "Test Blender exited before setting a title")
            last_titles = _titles(proc.pid)
            for title in last_titles:
                if stem in title and (
                    title.endswith(" [MCP:{:d}]".format(port)) if port is not None else " [MCP:" not in title
                ):
                    return title
            await asyncio.sleep(0.25)
        self.fail("Expected title for {!r} on port {!r}, saw {!r}".format(filename, port, last_titles))

    @staticmethod
    async def _call(session: ClientSession, name: str, **arguments: object) -> dict[str, object]:
        reply = await session.call_tool(name, arguments)
        if reply.isError:
            raise RuntimeError(str(reply.content[0].text))
        result = reply.structuredContent
        return result if result is not None else json.loads(reply.content[0].text)

    async def test_desktop_discovery_and_stale_selection(self) -> None:
        print("Building and installing the add-on into temporary Blender preferences.", flush=True)
        await asyncio.to_thread(self._prepare_addon_and_files)
        print("Launching three Blender test windows.", flush=True)
        alpha = self._open("alpha.blend")
        await self._expect_title(alpha, "alpha.blend", self.port)
        beta = self._open("beta.blend")
        await self._expect_title(beta, "beta.blend", self.port + 1)
        offline = self._open("offline.blend", online=False)
        await self._expect_title(offline, "offline.blend", None)

        params = StdioServerParameters(command=sys.executable, args=["-m", "blmcp"], env=self.env)
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write, read_timeout_seconds=timedelta(seconds=15)) as session:
                await session.initialize()
                report = await self._call(session, "list_blender_instances")
                self.assertEqual(report["count"], len(report["instances"]))
                rows = {row["pid"]: row for row in report["instances"]}
                self.assertEqual((rows[alpha.pid]["port"], rows[alpha.pid]["filename"]), (self.port, "alpha.blend"))
                self.assertEqual((rows[beta.pid]["port"], rows[beta.pid]["filename"]), (self.port + 1, "beta.blend"))
                self.assertEqual((rows[offline.pid]["port"], rows[offline.pid]["status"]), (None, "not_running"))
                self.assertEqual(rows[offline.pid]["filename"], "offline.blend")
                read_pid = "import os; result = {'pid': os.getpid()}"
                with self.assertRaisesRegex(RuntimeError, "Multiple Blender MCP"):
                    await self._call(session, "execute_blender_code", code=read_pid)

                await self._call(session, "use_blender_instance", port=self.port + 1, pid=beta.pid)
                self.assertEqual((await self._call(session, "execute_blender_code", code=read_pid))["result"],
                                 {"pid": beta.pid})
                renamed = str(self.root / "beta-renamed.blend")
                await self._call(
                    session, "execute_blender_code",
                    code="import bpy; bpy.ops.wm.save_as_mainfile(filepath={!r}); result = {{}}".format(renamed),
                )
                await self._expect_title(beta, "beta-renamed.blend", self.port + 1)
                rows = (await self._call(session, "list_blender_instances"))["instances"]
                self.assertIn(("beta-renamed.blend", True), [(row["filename"], row["selected"]) for row in rows])

                await self._call(session, "use_blender_instance", port=self.port)
                self.assertEqual((await self._call(session, "execute_blender_code", code=read_pid))["result"],
                                 {"pid": alpha.pid})
                self._close(alpha)
                print("Checking routing after a listener is replaced on the same port.", flush=True)
                replacement = self._open("alpha.blend")
                await self._expect_title(replacement, "alpha.blend", self.port)
                with self.assertRaisesRegex(RuntimeError, "now belongs to Blender PID"):
                    await self._call(session, "use_blender_instance", port=self.port, pid=alpha.pid)
                with self.assertRaisesRegex(RuntimeError, "no longer the selected listener"):
                    await self._call(
                        session, "execute_blender_code",
                        code="import bpy; bpy.context.scene['wrong_instance'] = True; result = {}",
                    )
                await self._call(session, "use_blender_instance", port=self.port)
                guarded = await self._call(
                    session, "execute_blender_code",
                    code="import bpy; result = {'ran': 'wrong_instance' in bpy.context.scene}",
                )
                self.assertEqual(guarded["result"], {"ran": False})
                await self._call(
                    session, "execute_blender_code",
                    code=(
                        "import bpy\n"
                        "def stop_bridge():\n"
                        "    bpy.ops.blmcp.server_stop()\n"
                        "bpy.app.timers.register(stop_bridge, first_interval=0.5)\n"
                        "result = {}\n"
                    ),
                )
                await self._expect_title(replacement, "alpha.blend", None)
                rows = (await self._call(session, "list_blender_instances"))["instances"]
                self.assertIn((replacement.pid, "not_running"),
                              [(row["pid"], row["status"]) for row in rows])

        print("Checking a fixed background endpoint while GUI Blender is still listening.", flush=True)
        with socket.socket() as reserved:
            reserved.bind(("127.0.0.1", 0))
            port = reserved.getsockname()[1]
        headless = subprocess.Popen(
            [
                self.blender, "--background", "--online-mode", str(self.root / "alpha.blend"),
                "--command", "blender_mcp", "--host", "127.0.0.1", "--port", str(port),
            ],
            env=self.env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        self.addCleanup(self._close, headless)
        for _ in range(120):
            self.assertIsNone(headless.poll(), "Test Blender exited before listening")
            try:
                with socket.create_connection(("127.0.0.1", port), timeout=0.2):
                    break
            except (ConnectionRefusedError, TimeoutError):
                await asyncio.sleep(0.25)
        else:
            self.fail("The background Blender did not start listening.")
        params = StdioServerParameters(
            command=sys.executable, args=["-m", "blmcp", "--fixed-endpoint"],
            env={**self.env, "BLENDER_MCP_PORT": str(port)},
        )
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write, read_timeout_seconds=timedelta(seconds=15)) as session:
                await session.initialize()
                report = await self._call(session, "list_blender_instances")
                self.assertEqual([(row["pid"], row["port"]) for row in report["instances"]], [(headless.pid, port)])
                self.assertEqual((await self._call(session, "execute_blender_code", code=read_pid))["result"],
                                 {"pid": headless.pid})


if __name__ == "__main__":
    unittest.main()
