# 试验性ai游戏引擎

**维纳斯引擎 3.0 · Experimental AI Game Engine**

[English](../README.md) · [MCP 接入](mcp.zh-Hans.md) · [82 个工具](tools.zh-Hans.md) · [创作指南](../docs/authoring.md) · [构建和验证](../docs/build.md) · [示例资源来源](../docs/assets.md) · [MIT 许可证](../LICENSE)

维纳斯引擎面向 macOS，提供三维场景编辑器、命令行和本地 MCP 服务。脚本和 AI 客户端可以调用同一套 82 个工具，生成场景方案、预览修改、运行试玩并提交审核。

![引擎在潮汐群岛示例中渲染的灯塔](../docs/beacon.png)

## 首次启动

准备一台 Apple 芯片的 Mac，安装 Xcode、Metal 编译工具和 Python 3.9 或更高版本。在终端中下载源码、运行检查并启动编辑器。如果已经下载了项目，进入项目目录后从 `make test` 开始。

```sh
git clone https://github.com/nalanjingqi/experimental-ai-game-engine.git
cd experimental-ai-game-engine
make test
make studio
```

也可以在访达中双击 `Launch Studio.command`。首次启动会编译原生运行时、着色器和启动器。打开自带的风车驿站示例无需 Blender。生成新模型或重新导入可编辑的 Blender 文件时需要安装 Blender。

## 切换语言

默认界面为英文。保存草稿，停止试玩并等待当前任务完成。选择 **Language → Simplified Chinese**，确认重启后会重新打开当前项目。切回英文时选择 **语言 → English**。选择会保存在本机，未保存的草稿和视图设置不会随重启保留。

命令行可临时指定语言。界面和工具说明随语言变化，工具名、参数、资源路径和项目格式保持一致。用户编写的对白、名称和其他内容会按原文保存。

```sh
./venus --lang zh-Hans --help
./venus --lang en --help
```

## 新建项目

以下示例使用源码目录旁边的新文件夹。请保留仓库中的示例工程，方便运行资源完整性检查。

```sh
./venus project.create '{"name":"First Valley","directory":"../FirstValley","template":"sandbox"}'
./venus --lang zh-Hans --project ../FirstValley creation.start @examples/brief.json
./venus --lang zh-Hans --project ../FirstValley studio
```

第二条命令生成创作计划，返回的 `run_id` 可用于继续制作候选场景和审核。也可以先比较四区域世界布局，再创建并验证一个默认的三区域世界。

```sh
./venus atlas.plan @examples/atlas.json
./venus atlas.create '{"directory":"../RiverAtlas","seed":300}'
./venus --project ../RiverAtlas atlas.verify
./venus --project ../RiverAtlas studio
```

## 连接 AI 客户端

在编辑器中选择 **工程 → 复制 AI / MCP 配置**，或者在终端中运行以下命令，检查服务后选择一种配置格式。

```sh
make mcp-check
python3 -B tools/mcp_config.py --project ../FirstValley --lang zh-Hans --check
python3 -B tools/mcp_config.py --project ../FirstValley --lang zh-Hans --format json
python3 -B tools/mcp_config.py --project ../FirstValley --lang zh-Hans --format codex
```

配置会引用本机的工程路径。请将输出合并到你信任的客户端中，并保留原有的其他服务配置。引擎的程序化示例和本地 MCP 服务无需 API 密钥。使用大语言模型时，由你选择的客户端提供模型。

连接后可以让 AI 先执行一次只读检查。

> 调用 `project.describe` 和 `scene.query`，找到玩家和一个可用机位，用 `frame.capture` 截图。保持场景不变。

详见 [MCP 接入指南](mcp.zh-Hans.md) 与 [完整工具索引](tools.zh-Hans.md)。

## 打包和测试

`make all` 编译原生运行时、Metal 着色器和启动器。完成构建后，可运行以下命令，将上面的多区域工程导出为本地可运行的游戏。请选择新的输出路径。

```sh
./venus --project ../RiverAtlas build.export '{"output":"../RiverAtlas.zip"}'
```

`make regression` 会在有图形会话和 Blender 的 Mac 上运行扩展回归测试。独立编辑器打包还需要可迁移的 arm64 CPython 3.12，详见 [构建文档](../docs/build.md)。

## 源码与示例

- [引擎工具](../engine/) 和 [原生运行时](../native/) 包含场景编辑、模型制作、世界生成、渲染和试玩功能。
- [示例工程](../Station/)、[资源库](../ArtLibrary/) 和 [模块化模型套件](../engine/kit24/) 采用随源码提供的程序化示例资源。资源清单见 [SHA-256 校验文件](../docs/starter-assets.sha256)。
- [简体中文词库](zh-Hans.json) 集中存放翻译。英文原文位于源码中。

## 开源许可证

维纳斯引擎采用 [MIT 许可证](../LICENSE)，可用于商业和闭源游戏。分发引擎副本或其中的实质性部分时，请保留版权和许可声明。工作台及导出的游戏会在 `Contents/Resources/Engine/LICENSE` 中附带许可全文。

第三方组件适用各自的许可条款。[Python 声明](../desktop/licenses/Python.txt) 适用于可选打包的解释器。请单独核对自行添加的资源和依赖项的许可。
