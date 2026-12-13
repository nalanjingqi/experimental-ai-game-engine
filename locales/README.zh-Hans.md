<h1 align="center">试验性ai游戏引擎</h1>

<p align="center">
  <strong>维纳斯引擎 3.0 · Venus Engine</strong><br>
  轻量级三维引擎，支持纯 AI 驱动的游戏创作<br>
  <a href="../README.md">English</a> · <a href="#首次启动">快速开始</a> · <a href="mcp.zh-Hans.md">MCP</a> · <a href="tools.zh-Hans.md">82 个工具</a> · <a href="../LICENSE">MIT</a>
</p>

<p align="center">
  <a href="../docs/windglass/overlook.webp"><img width="100%" src="../docs/windglass/reach.webp" alt="风璃海岬。测绘师站在花坡上远眺瀑布，风车和星环缓缓旋转，橙色披风随风扬起。"></a><br>
  <sub><strong>风璃海岬 · Windglass Reach</strong> · Metal 实机循环 · 8 秒 · <a href="../docs/windglass/overlook.webp">1080p 截图</a></sub>
</p>

<p align="center">
  <a href="../docs/windglass/coast.webp"><img width="32%" src="../docs/windglass/coast.webp" alt="海岸上的红顶村庄与风车"></a>
  <a href="../docs/windglass/tide.webp"><img width="32%" src="../docs/windglass/tide.webp" alt="在水面仰望垂纱瀑布和引水桥"></a>
  <a href="../docs/windglass/ring.webp"><img width="32%" src="../docs/windglass/ring.webp" alt="观星塔上的金色星环与悬浮晶石"></a>
</p>

**你给出目标，AI 在引擎里动手制作。** 它可以设计路线、搭建场景、查看画面、操控角色试玩，再根据失败原因修改方案。整个过程可以通过工具调用完成，你也可以随时在 Apple 芯片 Mac 上打开编辑器接手。

<details>
<summary>《风璃海岬》是怎样制作的 · 46 组模型，9 个机位，1,456,387 个三角面</summary>

AI 编写了这组原创场景的几何生成和摄影脚本。镜头从花坡向前推进，近处的花草和远处的观星塔产生视差。每次拍摄前，脚本都在三维空间里更新风车叶片、披风和水流。维纳斯引擎按每秒 24 帧输出了 192 帧画面，页面动图以每秒 12 帧播放。

上方展示的是原生 Metal 渲染器拍摄的场景短片与截图。仓库只收录了[展示画面](../docs/windglass/)，场景工程和模型单独保存。首次打开编辑器时，可直接试玩的是随仓库提供的**风车驿站**。

</details>

## 纯 AI 驱动的创作流程

AI 负责设计和决策，引擎负责执行、渲染和验证。命令行与标准 MCP 服务提供同一套 [82 个工具](tools.zh-Hans.md)。语言模型由你选择的客户端提供。引擎本身无需下载模型、配置 API 密钥或开放网络端口。

| AI 要解决的问题 | 可以怎样操作 |
| --- | --- |
| 这条路应该修在哪里？ | 用 `project.describe` 和 `scene.query` 读取场景版本、玩家和机位。用 `scene.spatial` 查询坡度、重叠和视线遮挡。 |
| 桥、路牌和交互规则如何一起修改？ | 用 `scene.transaction` 把多步修改放进同一份场景快照，先预览，再按版本提交，避免只改了一半。 |
| 玩家看得见目标吗？ | `frame.capture` 同时返回彩色画面、深度和物体编号。若灯塔被挡住，AI 可以用 `frame.pick` 点查一个像素，找出遮挡它的树和对应材质。 |
| 关卡真的能走通吗？ | 用 `playtest.run` 驱动角色移动，检查是否触发规则、改变任务变量。也可以用 `playtest.session` 逐步操作，模拟会在两次决策之间暂停。 |
| 哪个方案值得保留？ | 用 `review.compare` 比较画面、路线和资源开销。`review.submit` 重新测试选中的方案并生成待审提案。`scene.accept` 核对基准版本后才会写入主场景。 |

### 同一份需求，跑出两条路线

> 修一条通往金色灯塔的小路，保留玩家角色，沿途放置一块可以互动的路牌。

我们在新建的沙盒中运行了[仓库自带的需求文件](../examples/brief.json)，使用种子 41。离线程序化规划器生成了两个布局，每个方案都返回三张视图和一次原生试玩结果。

| 候选方案 | 角色实际行走距离 | 路牌规则触发 | 到达目标 |
| --- | ---: | --- | --- |
| A · 直路 | 17.2 米 | 通过 | 通过 |
| B · 弯路 | 24.6 米 | 通过 | 通过 |

弯路多走了 7.4 米。两条路都通过了四项断言。把 A 送审后，主场景仍然停留在第 0 版。[复现这次对比](#新建项目)

<details>
<summary>让自己的 AI 模型设计候选方案</summary>

上面的示例可以离线复现。需要 AI 自主设计时，先由可信的宿主启动 `external` 创作任务，再让智能体连接只服务于这次任务的 MCP 进程。创建下文的 First Valley 工程后，可在源码目录运行以下命令。

```sh
RUN=$(./venus --project ../FirstValley creation.start \
  '{"brief":"Design a direct path and a scenic path to an interactive beacon.","backend":"external","variants":2}' \
  | python3 -c 'import json,sys; print(json.load(sys.stdin)["result"]["run_id"])') &&
printf 'VENUS_CREATION_RUN=%s\n' "$RUN" &&
VENUS_CREATION_RUN="$RUN" ./venus --project ../FirstValley mcp
```

第一段命令会打印任务环境变量。最后一条命令启动通过标准输入输出通信的服务，等待客户端连接。实际接入时，在客户端的进程启动配置中使用打印出的变量和同一工程路径。这个受限会话提供 16 个工具。智能体可用 `creation.context` 读取任务，使用 `creation.offer` 提交成组的编辑、拍摄机位和带断言的试玩路线，检查失败原因后再提交修正。切换工程、批准提案和导出游戏的操作由宿主保留。

[标准 MCP 配置](mcp.zh-Hans.md)拥有更广的写入权限，只应连接可信客户端。提示词中的“仅预览”不会从权限上限制写入。

</details>

## 轻量化体现在哪里

维纳斯直接编译 Swift 原生运行时和 Metal 着色器。命令行、本地 MCP 服务和基础测试只依赖 Python 标准库。打开内置示例无需安装 Blender。生成模型和重新导入可编辑模型时再安装 Blender，录制视频时再接入 FFmpeg。

| 测量对象 | 体积 | 统计范围 |
| --- | ---: | --- |
| 引擎源码 | **1.84 MiB** | 命令行入口、Python 引擎与原生构建脚本、Swift 和 Metal 源码，包含启动器 |
| 原生构建产物 | **3.65 MiB** | `VenusEngine`、`default.metallib` 和 `Venus` 启动器三者合计 |
| 示例游戏压缩包 | **1.65 MiB** | [River Atlas](#新建项目) 三区域示例，种子 300，ZIP 内包含 8 项引用依赖 |

实测环境为 Apple M4、Xcode 27.2，体积取近似值。前两项不含示例资产、文档媒体、开发工具或打包的 Python 解释器。它们与仓库下载量、完整编辑器安装体积和运行内存是不同的指标。游戏包大小随内容变化。

<details>
<summary>在自己的 Mac 上复测体积</summary>

在 Git 克隆目录中执行 `make all`，完成下文的 [River Atlas 创建](#新建项目)和 [ZIP 导出](#打包和测试)。这些命令以字节计数，除以 1,048,576 得到 MiB。

```sh
git ls-files -z -- venus 'engine/*.py' 'native/*.py' 'native/*.swift' 'native/*.metal' 'desktop/*.swift' | xargs -0 wc -c | tail -1
wc -c native/build/VenusEngine native/build/default.metallib desktop/build/Venus
wc -c ../RiverAtlas.zip
```

</details>

在开放世界中，`world.stream` 可预取附近的分区，并按内存预算移出未固定的分区。导入的模型用 SHA-256 标识内容。`project.audit` 按实例统计三角面，按唯一模型统计字节数。同一棵树再放一次，你可以看到几何开销增加，网格文件仍只存一份。[游戏导出器](../engine/distribution.py)收集实际引用的资源，把编辑器、建模历史和未使用的版本留在开发环境里。

## 从一个模型到开放世界

- **建模与复用**　AI 可用 `model.generate` 组合拱门、管线和旋转体，设置材质、倒角、阵列和布尔运算。Blender 生成可编辑的源文件、建模配方和运行时 GLB。修改桥墩后，先预览新版本，再选择更新哪些实例。
- **地形与植被**　用 `world.patch` 修改一组地形分区，再让 `world.biome` 根据坡度、高度和水面散布植被，避开道路与保护区域。
- **任务与旅行**　`story.plan` 检查分支、前置条件和死路。`atlas.route` 可规划跨区域路线，`atlas.verify` 在原生运行时验证任务顺序、存档恢复和结局。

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

第二条命令生成创作计划。把输出中的 `result.run_id` 填入下面的 `RUN`，即可复现上面的灯塔路线对比。后续送审、应用和拒绝操作见[创作指南](../docs/authoring.md)。

```sh
RUN='替换为返回的任务编号'
./venus --project ../FirstValley creation.resume "{\"run_id\":\"$RUN\",\"action\":\"run\",\"mode\":\"draft\"}"
./venus --project ../FirstValley review.compare "{\"run_id\":\"$RUN\"}"
```

### 多区域世界与任务

第一条命令比较四区域世界的布局。后面三条命令创建、验证并打开独立的三区域示例 River Atlas。实测验证器跑通了三个结局，每条路线都恢复过一次存档。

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

<details>
<summary>随仓库提供的示例美术 · 雾灯塔</summary>

![潮汐群岛示例中的雾灯塔](../docs/beacon.png)

使用[内置程序化资产](../docs/assets.md)，从 `view.tower` 机位拍摄的引擎实机画面。

</details>


- [引擎工具](../engine/) 和 [原生运行时](../native/) 包含场景编辑、模型制作、世界生成、渲染和试玩功能。
- [示例工程](../Station/)、[资源库](../ArtLibrary/) 和 [模块化模型套件](../engine/kit24/) 采用随源码提供的程序化示例资源。资源清单见 [SHA-256 校验文件](../docs/starter-assets.sha256)。
- [简体中文词库](zh-Hans.json) 集中存放翻译。英文原文位于源码中。

## 开源许可证

维纳斯引擎采用 [MIT 许可证](../LICENSE)，可用于商业和闭源游戏。分发引擎副本或其中的实质性部分时，请保留版权和许可声明。工作台及导出的游戏会在 `Contents/Resources/Engine/LICENSE` 中附带许可全文。

第三方组件适用各自的许可条款。[Python 声明](../desktop/licenses/Python.txt) 适用于可选打包的解释器。请单独核对自行添加的资源和依赖项的许可。
