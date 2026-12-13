# 连接 MCP 客户端

[English](../docs/mcp.md) · [82 个工具](tools.zh-Hans.md) · [中文首页](README.zh-Hans.md)

维纳斯引擎提供本地 [MCP 标准输入输出服务](https://modelcontextprotocol.io/specification/2025-11-25/basic/transports)。客户端启动引擎子进程，通过标准输入输出交换 JSON-RPC 消息。无需开放网络端口，也无需为引擎申请 API 密钥。大语言模型由客户端提供。

## 验证连接

在源码根目录运行以下命令。如果已经创建了 First Valley，可跳过第二条命令。

```sh
make all
./venus project.create '{"directory":"../FirstValley","name":"First Valley","template":"sandbox"}'
python3 -B tools/mcp_config.py --project ../FirstValley --lang zh-Hans --check
```

成功时会返回 `"ok": true`、场景 ID、当前修订号和工具数量。检查程序会启动服务，完成握手、连通性检查和工具发现，再调用 `project.describe` 核对工程路径。`make mcp-check` 可用风车驿站同时验证中英文连接。

## 选择客户端

在工作台中选择 **工程 → 复制 AI / MCP 配置**，可以复制当前工程的 JSON 配置。也可以从源码生成配置。脚本会解析本机 Python、启动器和工程的完整路径，输出到终端，不会改写客户端已有的设置。

### 使用 mcpServers 的客户端

```sh
python3 -B tools/mcp_config.py --project ../FirstValley --lang zh-Hans --format json
```

将输出中的 `venus` 项合并到[客户端配置](https://modelcontextprotocol.io/docs/develop/connect-local-servers)的 `mcpServers` 下，保留已有的其他服务。重新加载客户端并为本工程启用 Venus。

### Codex

```sh
python3 -B tools/mcp_config.py --project ../FirstValley --lang zh-Hans --format codex
```

将生成的 `[mcp_servers.venus]` 段落合并到 [Codex 的 TOML 配置](https://developers.openai.com/codex/config-reference/)中。已有同名段落时请替换它，避免重复定义。保存后重启客户端。需要英文工具说明时改用 `--lang en`。

### 自定义客户端

可执行文件与参数数组需要分开传递。也可以在终端启动服务。

```sh
./venus --lang zh-Hans --project ../FirstValley mcp
```

此时服务会等待输入。每条 JSON-RPC 2.0 消息占一行。协商 `2025-11-25` 或 `2025-06-18` 协议版本后，发送 `notifications/initialized`，再调用 `tools/list` 和 `tools/call`。检查响应中的 `isError` 和 `structuredContent`，部分工具还会返回图片。

## 第一次使用

1. 让 AI 调用 `project.describe`，列出可用机位和当前修订号，确认工程无误。
2. 指定可用机位，让 AI 调用 `frame.capture` 拍摄 960 × 540 画面。渲染需要原生构建。
3. 要求 AI 基于当前修订号用 `scene.propose` 提交预览。查看修改内容和截图后，用 `scene.accept` 接受，或用 `scene.reject` 拒绝。

标准服务可以切换工程、写入文件、运行测试并导出游戏。启动时选择的工程只是初始工作区。请只连接可信客户端，为写入操作保留确认步骤。口头要求 AI 只预览不会限制其工具权限。

## 常见问题

| 现象 | 处理方法 |
| --- | --- |
| 命令行启动后没有输出 | `mcp` 正在等待客户端输入。使用 `--check` 可以执行一次连接检查并自动退出。 |
| 客户端无法启动引擎 | 移动项目、源码或 Python 环境后需要重新生成配置。请保留参数数组。 |
| 找不到工程 | 用 `--project` 指向目录或 `Venus.venus` 文件，并检查清单引用的场景是否存在。 |
| 截图或建模失败 | 执行 `make all`，再检查 [Xcode、Metal 和 Blender 环境](../docs/build.md)。 |
| 工具语言未改变 | 确认 `--lang` 参数，重新生成配置并重启客户端。 |

生成的配置可能含有本机用户名和工程路径，请保存在本地。
