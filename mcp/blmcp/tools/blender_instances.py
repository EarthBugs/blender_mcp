# SPDX-FileCopyrightText: 2026 Blender MCP contributors
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""Tools for inspecting and selecting a Blender instance."""

__all__ = ("register",)

from blmcp.tools_helpers import connection
from mcp.server.fastmcp import FastMCP  # pylint: disable=import-error,no-name-in-module
from mcp.types import ToolAnnotations  # pylint: disable=import-error,no-name-in-module


def register(mcp: FastMCP) -> None:
    @mcp.tool(
        annotations=ToolAnnotations(
            title="List Blender Instances",
            readOnlyHint=True,
        )
    )
    def list_blender_instances() -> dict[str, object]:
        """
        List Windows Blender instances with their project filenames, PIDs and MCP ports.

        Includes GUI instances without an available MCP listener. Check this
        list before acting when the intended project or selection is unclear.
        With HTTP, a remote host or a non-Windows desktop, checks the configured endpoint.
        """
        return connection.list_blender_instances()

    @mcp.tool(
        annotations=ToolAnnotations(
            title="Use Blender Instance",
            destructiveHint=False,
        )
    )
    def use_blender_instance(port: int, pid: int | None = None) -> dict[str, object]:
        """
        Select the Blender instance on this port for subsequent live tools in this stdio session.

        Use the port and PID from list_blender_instances. The optional PID guards
        against a port being reassigned between listing and selecting. A selection
        will not follow a port when its listener exits or the port is reused.
        """
        return connection.use_blender_instance(port, pid)
