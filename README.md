# 试验性ai游戏引擎

**Experimental AI Game Engine · Venus Engine 3.0**

[中文说明](locales/README.zh-Hans.md) · [English quick start](#get-started) · [MCP 接入](locales/mcp.zh-Hans.md) · [MCP setup](docs/mcp.md) · [MIT](LICENSE)

维纳斯引擎是一款面向 Apple 芯片 Mac 的实验性 3D 游戏引擎。你可以让 AI 设计路线、放置模型、拍摄游戏画面并运行试玩，再在编辑器中比较候选方案，决定是否应用修改。

Venus is an experimental 3D game engine for Apple silicon Macs. Use Studio, the command line or a local MCP client to build a world. An agent can propose a change, capture several views and play through a route. Review the results in Studio before accepting a proposal.

![雾灯塔 · Mist Beacon in the Tidal Isles sample](docs/beacon.png)

*引擎实机渲染 · Native Metal capture from the `view.tower` camera, using the included [procedural assets](docs/assets.md).*

| 起点 · Start here | 简体中文 | English |
| --- | --- | --- |
| Studio | [安装、启动与切换语言](locales/README.zh-Hans.md) | [Build and run](docs/build.md) |
| AI | [连接本地 MCP 服务](locales/mcp.zh-Hans.md) | [Connect an MCP client](docs/mcp.md) |
| API | [82 个工具与必填参数](locales/tools.zh-Hans.md) | [82 tools and required arguments](docs/tools.md) |
| Workflow | [创建工程与测试世界](locales/README.zh-Hans.md#新建项目) | [Plan, review and apply an edit](docs/authoring.md) |

## Get started

Use an Apple silicon Mac with Xcode, the Metal compiler and Python 3.9 or newer. The supplied fixtures work offline. Blender is optional for opening the examples and required for generating and reimporting editable models.

Clone the source and start Studio. To run in Chinese, select **Language → Simplified Chinese** after launch.

```sh
git clone https://github.com/nalanjingqi/experimental-ai-game-engine.git
cd experimental-ai-game-engine
make test
make studio
```

You can also open `Launch Studio.command` in Finder. The first build compiles the Swift runtime, Metal shaders and app launcher. The default project is **Windmill Station**. Use **Project → Open Project** to switch projects.

To begin with your own editable terrain and playable character, choose an unused directory outside the checkout.

```sh
./venus project.create '{"name":"First Valley","directory":"../FirstValley","template":"sandbox"}'
./venus --project ../FirstValley studio
```

## Connect AI tools

In Studio, choose **Project → Copy AI / MCP Configuration**. You can also generate settings from the command line. The examples below use First Valley from the previous step.

```sh
make mcp-check
python3 -B tools/mcp_config.py --project ../FirstValley --check
python3 -B tools/mcp_config.py --project ../FirstValley --format json
python3 -B tools/mcp_config.py --project ../FirstValley --format codex
```

The server runs locally over standard input and output. It exposes editing and export operations. Only connect trusted clients. Keep the generated settings on your own machine. The local server and procedural examples work without an API key. To use a language model, connect your own client.

Try this request after connecting.

> Call `project.describe` and `scene.query`. Identify the player and one available camera, then take a screenshot with `frame.capture`. Leave the scene unchanged.

## Choose a language

Studio starts in English. Choose **Language → Simplified Chinese** or **Language → English**. Save drafts first. Studio asks before restarting and reopens the active project. The choice persists locally. Use `--lang` to override it for a single process.

```sh
./venus --lang en --help
./venus --lang zh-Hans --help
./venus --lang en --project ../FirstValley project.describe
```

Tool names, arguments, IDs, project files and asset paths stay in English. Language selection changes interface text and tool descriptions. User-authored text remains as written.

## Plan a scene

```sh
./venus --project ../FirstValley creation.start @examples/brief.json
```

The [sample brief](examples/brief.json) plans a short trail to a lighthouse. Follow the [authoring walkthrough](docs/authoring.md) to generate two drafts and compare them before committing either one.

## Build a world

```sh
./venus atlas.plan @examples/atlas.json
./venus atlas.create '{"directory":"../RiverAtlas","seed":300}'
./venus --project ../RiverAtlas atlas.verify
./venus --project ../RiverAtlas studio
```

The first command ranks candidate layouts for a four-region world. The other commands create and test the default three-region story. For a standalone game, use `./venus --project ../RiverAtlas build.export '{"output":"../RiverAtlas.app"}'` after `make all`. The output path must be new.

| Area | Entry points |
| --- | --- |
| Scene editing | `scene.query`, `scene.apply`, `scene.compose`, `scene.transaction` |
| AI planning and review | `creation.start`, `review.compare`, `scene.propose`, `scene.accept` |
| Terrain, roads and streaming | `world.patch`, `world.biome`, `world.stream`, `world.layers` |
| Blender and model history | `model.generate`, `blender.import`, `model.source`, `model.reimport` |
| Quest graphs and travel | `adventure.plan`, `story.verify`, `atlas.route`, `atlas.revise` |
| Rendering and validation | `frame.capture`, `frame.pick`, `playtest.run`, `project.audit` |
| Local MCP server | `./venus --lang en --project ../FirstValley mcp` |

## Repository layout

- [engine](engine/) contains Python tools, world compilation, validation, history and packaging.
- [native](native/) contains Swift, AppKit, Metal, JavaScriptCore, physics and gameplay.
- [desktop](desktop/) contains the application launcher and third-party runtime notices.
- [Station](Station/), [ArtLibrary](ArtLibrary/) and [the modular kit](engine/kit24/) contain the reviewed examples. See [asset origins](docs/assets.md).
- [locales](locales/) contains Simplified Chinese text. English lives in the source.
- [tests](tests/) and [tools](tools/) contain regression suites, sample generators and release checks.

This is a source checkout. No API keys, private model collections, installed applications or version history are included.

## License

Venus Engine is available under the [MIT License](LICENSE). You can use it in commercial and closed-source games. Keep the copyright and permission notices with copies or substantial portions of the engine. Studio and exported games include the license at `Contents/Resources/Engine/LICENSE`.

Third-party components retain their own terms. The [Python notice](desktop/licenses/Python.txt) applies to the optional bundled interpreter. Review the licenses of any assets and dependencies you add.
