# Blender MCP

[English](readme.md) · **简体中文**

## 概览

Blender MCP 是一个轻量的 Blender MCP 服务。它让 AI 客户端通过自然语言使用 Blender 的 Python API、查询文档并检查场景。

这个项目从 [Blender Lab 的 Blender MCP](https://projects.blender.org/lab/blender_mcp) fork 而来，新增了端口自动避让和 Windows 多实例路由。上游的通用说明见 [Blender Lab 文档](https://www.blender.org/lab/mcp-server/)。

项目分为两个通过 TCP 连接的组件：

- **Blender 扩展**运行在 Blender 进程内，负责监听端口并执行请求。
- **MCP 服务**是 MCP 客户端启动的 `blender-mcp` 进程。它提供工具，并把调用转给目标 Blender。

```text
MCP 客户端  ← MCP/stdio →  blender-mcp  ← TCP →  Blender 扩展
```

## Blender 扩展

扩展源码在 `addon/blender_mcp_addon/`。可以在 Blender 的插件偏好设置中配置监听地址、起始端口、自动启动和轮询间隔，也可以手动启动或停止监听。图形界面实例先尝试配置端口，遇到端口占用就顺延寻找可用端口。这个过程只改变当前实例的实际监听端口。

在 Windows 上，Blender 的工程窗口标题会显示实际端口，例如 `[MCP:5002]`。打开或另存工程后，标记会跟随标题更新。停止监听后，标记会消失。插件偏好设置也会显示实际监听地址和端口。

图形界面中的 MCP 服务支持延迟返回。后台 Blender 的调用会同步完成。

在仓库根目录打包扩展：

```
blender --command extension build --source-dir addon/blender_mcp_addon
```

在 Blender「偏好设置 → 获取扩展」中从磁盘安装生成的 `mcp-*.zip`，启用 MCP 插件，并按 Blender 的要求打开「允许联网」。

## Python MCP 服务

服务源码在 `mcp/blmcp/`。请安装同一份源码中的 Blender 扩展和 Python 服务。在 MCP 客户端要使用的 Python 环境里，从仓库根目录运行：

```
python -m pip install ./mcp
```

将 MCP 客户端的 stdio 启动命令指向该环境里的 `blender-mcp` 可执行文件。

工具位于 `mcp/blmcp/tools/`，并在服务启动时自动注册。`_toolcode.py` 是发给 Blender 执行的代码。通用辅助逻辑在 `mcp/blmcp/tools_helpers/`，提示词及 Blender Python API 和用户手册在 `mcp/blmcp/data/`。完整工具列表见 [readme_tools.rst](readme_tools.rst)。

### 连接到指定 Blender 实例

在同一台 Windows 电脑上使用 stdio 时：

1. 在需要控制的 Blender 窗口中启动 MCP。
2. 调用 `list_blender_instances` 查看实例总数、进程 PID、`.blend` 文件名和实际端口。未保存工程的文件名为 `null`。没有通过本 fork 公布监听端口的窗口仍会列出，状态为 `not_running`，端口为 `null`。已公布端口但暂时没有响应的实例显示 `unreachable`。
3. 调用 `use_blender_instance(port=5002, pid=1234)` 选定后续实时工具要使用的实例。PID 可省略，传入列表中的 PID 能在选择时核对端口是否仍属于同一个 Blender。只有一个监听实例时，首次调用实时工具可以自动选中它。实例退出或重启后，旧选择会被拒绝，即使同一个端口已被另一实例使用。

同一 Blender 进程打开多个窗口时计为一个实例。要连接指定的后台 Blender，或跳过桌面发现，可以将 `BLENDER_MCP_HOST` 和 `BLENDER_MCP_PORT` 指向目标监听地址，再以 `blender-mcp --fixed-endpoint` 启动服务。HTTP、远程连接及非 Windows 桌面使用配置好的单一地址，HTTP 会话不提供交互式切换。

## 维护与验证

通过 `upstream` 远端获取 Blender Lab 的更新。保留 fork 的定制提交，合并前查看上游对监听、工具路由和扩展启停的改动。在受支持的环境中运行 `make test`。

在 Windows 上，安装 Python MCP 服务的依赖，将 `BLENDER_BIN` 指向 Blender 5.1 或更新版本，再运行 `python tests/test_windows_multi_instance.py`。脚本会在临时配置里安装扩展，使用一次性的 `.blend` 文件测试多实例端口分配、标题栏、实例发现和端口复用。发布时一并验证 Blender 扩展及 Python 服务。
