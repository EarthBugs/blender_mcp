# Blender MCP

**English** · [简体中文](readme.zh-CN.md)

## Overview

A lightweight MCP (Model Context Protocol) server for Blender.
It offers a natural language interface with Blender's Python API,
improving access to documentation, and allowing users to explore
and understand complex setups.

This fork of [Blender Lab's Blender MCP](https://projects.blender.org/lab/blender_mcp)
adds automatic port selection and Windows multi-instance routing.

Read the documentation at [blender.org/lab/mcp-server](https://www.blender.org/lab/mcp-server/)

----

The project is deliberately small, maintainable, and does no more than
necessary. It has two components that communicate over a TCP socket:

- A **Blender add-on** that runs inside Blender and executes requests.
- An **MCP server** that runs as a separate process, launched by the
  MCP client (e.g. [Llama.cpp](https://projects.blender.org/lab/blender_mcp/wiki/Llama.cpp)).

The data flow is:
```
MCP Client  ⇐ MCP/stdio ⇒  blender-mcp  ⇐ TCP socket ⇒  Blender Add-on
```


## Blender Add-on

Located in ``addon/blender_mcp_addon/``.

A Blender extension that allows the MCP server to communicate with a
running Blender instance. It must be installed and enabled for any of
the MCP tools to work.

The add-on provides a preferences panel for configuring the host, starting port,
and an optional auto-start setting. An interactive Blender tries the configured
port first and uses the next available port if it is occupied. The preference
stays the same. On Windows, each Blender document window shows its actual port
at the end of the title, for example `[MCP:5002]`. The tag follows file changes
and disappears when the listener stops.

To package the add-on from this checkout, run:

```
blender --command extension build --source-dir addon/blender_mcp_addon
```

Install the generated `mcp-*.zip` in Blender's Extensions preferences, enable
the MCP add-on, and enable Blender's Online Access as required by the bridge.

### Functionality Overview

Note that this is intended to be a fairly minimal add-on.

Connectivity
   - Auto-start (optional), is non-blocking any issues can be viewed from the preferences.
   - Configurable polling intervals (active and idle rates) from preferences to avoid excessive overhead.
   - Client timeout protection - stalled connections are evicted.
   - Start/stop operators accessible from the preferences panel.
   - Deferred responses are supported only by the interactive add-on server;
     background mode requires requests to complete synchronously and rejects deferred results.




## MCP Server

Located in ``mcp/blmcp/``, installed as a Python package with the
entry point ``blender-mcp``.

An MCP client launches this process and communicates with it over
stdio. The server connects to the add-on's TCP socket to relay
requests to Blender.

``mcp/blmcp/data/``
   Data files bundled with the package.

   - ``prompts.yml`` provides instructions sent to the LLM at
     connection time.
   - ``api/`` contains Blender Python API reference in RST format.
   - ``manual/`` contains Blender user manual excerpts in RST format.

``mcp/blmcp/tools/``
   Each tool is a single module, auto-discovered at startup.
   Modules ending in ``_toolcode`` contain code that runs inside
   Blender (sent to the add-on for execution) and are skipped during
   discovery.

``mcp/blmcp/tools_helpers/``
   Shared utilities used by tools. Tools should not import from each
   other; shared logic lives here instead.


### Tools

See [readme_tools.rst](readme_tools.rst) for the tools the MCP server exposes.

### Connect to the intended Blender instance

Use the add-on and Python server from the same checkout. Install the Python
server in your MCP host's Python environment with `python -m pip install ./mcp`.
Set the host's stdio command to that environment's `blender-mcp` executable.

With a local Windows desktop and stdio:

1. Start MCP in each Blender you want to control.
2. Call `list_blender_instances` to see the process IDs, open `.blend` filenames,
   and listening ports. Unsaved projects have a null filename. Blender windows
   without a listener advertised by this fork appear with status `not_running`
   and a null port. A listener that does not respond to discovery is
   `unreachable` until Blender responds again.
3. Call `use_blender_instance(port=5002, pid=1234)` to target a project for
   subsequent live tools. The optional PID verifies that the port still belongs
   to the Blender you saw in the list. If only one listener is available, the
   first live call can select it automatically. The selected listener stays
   pinned until you select another. A stale selection is rejected if the
   listener restarts or the port is reused.

The Windows window list counts one instance per process on the current desktop.
To connect to a specific background bridge or bypass desktop discovery, start
`blender-mcp --fixed-endpoint` with `BLENDER_MCP_HOST` and `BLENDER_MCP_PORT`
set to that listener. HTTP, remote hosts, and non-Windows desktops use the
configured endpoint. HTTP has no interactive selection.

### Maintenance

Fetch new Blender Lab changes from the `upstream` remote. Keep the fork's
changes on its branch and review upstream changes to the bridge, tools,
and add-on startup before integrating them. Run `make test` where supported.
On Windows, install the Python server requirements, set `BLENDER_BIN` to
Blender 5.1 or newer, and run `python tests/test_windows_multi_instance.py`
before releasing the add-on and server together. The test builds and installs
the extension into a temporary profile and uses disposable .blend files.
