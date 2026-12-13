# MCP 工具索引

[English](../docs/tools.md) · [接入指南](mcp.zh-Hans.md) · [中文首页](README.zh-Hans.md)

下表列出标准服务器的 82 个工具。可通过 `tools/list` 查询完整的 `inputSchema`。部分工具按操作类型要求额外参数。

## 工程与构建

| 工具 | 必填参数 | 功能 |
| --- | --- | --- |
| `build.export` | `output` | 将当前工作区导出为独立可玩的 macOS .app 或 .zip 文件。随游戏打包已用资源。同步目录建议选择 .zip。 |
| `project.audit` | — | 只读检查玩法、模型完整性、导出依赖及指定预算。spatial 可检测 AABB 重叠、悬空与下沉，返回样例和计数。模型三角面按实例累计，模型字节按内容去重。 |
| `project.create` | `directory`, `name` | 创建可独立保存、打开的Venus工程。template 可选 blank（极简空白）、sandbox（可塑地形+第三人称可玩角色）或 station（Station样片）；open=true 时立即切换当前会话。 |
| `project.describe` | — | 列出场景、修订、机位、单位、可用操作与工具定义。 |
| `project.open` | `project` | 在当前会话（含长驻 MCP 会话）动态切换活动Venus工程。可传入工程目录或 Venus.venus 路径。 |
| `release.audit` | — | 按实际依赖生成本机构建与外部分发检查，列出阻塞原因。 |

## 创作计划与审核

| 工具 | 必填参数 | 功能 |
| --- | --- | --- |
| `creation.list` | — | 列出本机当前工程的创作会话。 |
| `creation.offer` | `run_id`, `request_id`, `plan` | 提交完整候选或有限修复，逐组声明依赖，至少包含一条含断言的实走路线和两个机位。保存差异、截图与轨迹。 |
| `creation.resume` | `run_id` | 读取或继续任务。status 只读。run 复用检查点，rebase 按新基线重验。可取消指定候选，extend 由主持人追加预算。 |
| `creation.start` | `brief` | 建立隔离创作副本与依赖图。procedural 在本地制作可走灰盒，external 用受限 MCP 接收外部决策。不会修改正式场景。 |
| `review.compare` | `run_id` | 复核两至三份候选的结构、证据、代价、风险和基线状态。 |
| `review.submit` | `run_id`, `variant` | 将指定候选或依赖闭包重新验证并送工作台审阅。另需 scene.accept 确认才会修改正式场景。 |

## 场景与历史

| 工具 | 必填参数 | 功能 |
| --- | --- | --- |
| `scene.accept` | `proposal_id` | 复核基线与候选摘要，原子提交待审方案。已接受的方案可幂等重试。 |
| `scene.apply` | `base_revision`, `request_id`, `operations` | 原子批量修改场景与玩法逻辑。支持 set、translate、rotate、bind、replace_model（保留实体 ID 替换工程模型）、add_crate、add_primitive、add_light、add_path、update_path、model_lock、add_player、terrain_sculpt、duplicate_entity、remove_entity、camera_set、camera_remove，以及玩法操作 component_set/component_remove（interactable/trigger_zone/collectible/mover/rotator/patrol_npc/audio_emitter/vfx_emitter）、gameplay_set（变量与 HUD）、rule_set/rule_remove（事件-条件-动作规则）、script_set/script_remove（经沙箱与原生 JavaScriptCore 编译器校验的自定义 JavaScript 脚本）。支持预览、幂等重试与回退。 |
| `scene.compose` | `base_revision`, `request_id`, `action` | 面向 AI 的设计尺度高层场景编排（单次原子提交、支持 dry_run 与整批回退）：scatter（区域散布植被/道具并自动避让道路、障碍与陡坡）、place_on_surface（精准贴面/堆叠到实体顶部/自动寻找可达平坡并可按法线倾斜）、arrange（直线/网格/环形/沿路两侧布阵）、align（批量贴地修复悬空下沉/轴对齐/等距分布/统一朝向目标）、clear_sightline（自动识别并侧移或隐藏遮挡机位到地标视线的物体）。 |
| `scene.history` | — | 按修订号倒序分页获取请求、内容哈希和变更摘要，可选返回完整变更，用于协同排查和回退。 |
| `scene.proposals` | — | 不带 ID 列出本工程的修改方案，带 ID 返回方案详情、变更、证据和试玩结果。 |
| `scene.propose` | `base_revision`, `request_id` | 在独立快照里顺序执行场景事务，保存可审阅的差异、前后对照图、资源预算和自行指定的试玩。失败不得接受。用 from_proposal 加新请求号在当前修订上重新预览。 |
| `scene.query` | — | 查询实体材质、完整 3D 变换、层级、可编辑字段或河谷环境 env.valley。 |
| `scene.reject` | `proposal_id` | 拒绝候选方案，保留审阅证据，不修改场景。 |
| `scene.revert` | `base_revision`, `request_id`, `to_revision` | 将场景恢复到 to_revision，生成一个新修订并保留完整历史。 |
| `scene.spatial` | — | 在真实 3D 物理与渲染空间中执行空间感知查询：bounds 返回世界 3D AABB/尺寸/离地高度/碰撞状态；nearby 按半径查邻近物体与表面间距；overlaps 自动检测穿模、悬空与下沉；line_of_sight 发射线检视视线遮挡；ground 批量采样地形高程与坡度。 |
| `scene.transaction` | `base_revision`, `request_id`, `steps` | 按顺序在同一场景快照内执行多步编辑、资源放置和编排，整体预检、提交或回退。每步 op 为工具名，其余参数直接放在同级。dry_run 时可用 preview 拍摄候选帧。正式提交可指定 expected_sha256 校验候选内容。 |

## 地形与流式加载

| 工具 | 必填参数 | 功能 |
| --- | --- | --- |
| `world.bake` | — | 烘焙指定分区及依赖为独立场景快照。 |
| `world.biome` | `center_xz`, `radius_m`, `brush` | 按坡度、高度、邻水、道路和保护区约束播种。默认预览，可清除同一笔刷的自动对象。 |
| `world.checkpoint` | `path` | 核对 F5 存档与当前世界身份。按迁移映射转换实体 ID，兼容时只写入新副本。 |
| `world.exchange` | `action`, `path` | 离线导出可审阅的版本化操作包，或重验后合并。 |
| `world.layers` | — | 检查楼层、入口、返回路径与实际导出时的按需加载数据量。 |
| `world.lock` | — | 本机多客户端资源和分区协作锁。查看、申请或释放锁。 |
| `world.migrate` | `directory` | 将当前旧场景复制成 2.3 分区工程，保留原始文件与外观种子。 |
| `world.patch` | `base_revision`, `request_id` | 一次发布操作组或世界空间地形笔刷。提供读取对象及分区版本允许无关编辑合并。 |
| `world.query` | — | 按范围、层、ID、GUID 或标签分区查询。游标固定在同一世界修订。 |
| `world.revert` | `base_revision`, `request_id`, `to_revision` | 恢复目标世界内容，发布为新修订。 |
| `world.route` | `goal_xz` | 搜索区域入口与玩法连接，返回待实走的行动路径和能力条件。 |
| `world.stream` | — | 在世界空间预取相邻分区，按内存预算和钉住区域安全卸载。 |
| `world.summary` | — | 世界修订、分区拓扑、地标、依赖、保护范围与未知区域。 |

## 区域与任务

| 工具 | 必填参数 | 功能 |
| --- | --- | --- |
| `adventure.create` | `directory` | 生成含可编辑 Blender 资产、双层世界和非线性任务的新工程。经原生通关并验证存档后发布到空路径。 |
| `adventure.plan` | — | 从创作意图、种子和地标锚点生成群岛地形方案、任务图与路线。anchors 支持 port、tower、seal1 至 seal4。 |
| `adventure.route` | — | 按当前工程的任务依赖和避让约束选择路线，返回原生移动与交互动作。 |
| `adventure.verify` | — | 实走当前地图。核验跨层往返、读档、变量、点亮机关及终局。输出轨迹和失败动作。 |
| `atlas.create` | `directory` | 把蓝图编译成含地形、道路、模型与任务的分区项目，原生逐结局验收后写入新目录。 |
| `atlas.inspect` | — | 读取可复用的当前蓝图、版本、任务状态空间与各条可达路线。 |
| `atlas.plan` | — | 规划多区域世界并证明分支可达。省略 atlas 可取得示例 plan.atlas，改写后交给 atlas.create。 |
| `atlas.revise` | `base_revision`, `request_id`, `atlas_changes` | 批量移动地点、修改道路控制点、改写故事或门。默认预演所有结局。提交需原参数、dry_run=false 和预览的 expected_sha256。 |
| `atlas.route` | — | 生成可实走的跨区路径，可指定 ending 或避开 blocked 中的地点。 |
| `atlas.verify` | — | 实际运行跨区路线，核验存档恢复、任务、进出顺序和结局。 |
| `story.create` | `directory` | 生成可编辑的山谷故事工程，全部结局经原生实走与存读档验证后发布至新目录。 |
| `story.inspect` | — | 读取当前故事的任务定义与地标，检查规则是否同步、可达状态和结局。 |
| `story.plan` | — | 生成山谷任务蓝图，检查依赖、互斥、无法完成的选择，计算每个结局的最短路。story 可替换预设。 |
| `story.revise` | `request_id`, `base_revision`, `story` | 改写现有分支故事，保留场景。默认仅预览，提交需 dry_run=false 及预览哈希。所有结局须通过实走。 |
| `story.route` | — | 按结局 ID 与地点避让要求，在当前工程上生成可交给原生控制器的动作序列。 |
| `story.verify` | — | 默认逐个实走所有结局，核验任务变量、互斥分支、通道、存档恢复与终局文案。可指定单个结局。 |

## 资源与动画

| 工具 | 必填参数 | 功能 |
| --- | --- | --- |
| `animation.query` | — | 查询本地骨骼动画目录。player 可按原名查询命令、状态节点与事件，project 检索全项目各动画包。 |
| `animation.rigs` | — | 查询本地骨架目录。指定名称返回父索引和每根骨骼的静止姿态。 |
| `animation.sample` | `name`, `frame` | 按原动作名和帧号采样父骨骼空间变换与原始事件。可指定骨名并使用小数帧。 |
| `asset.describe` | `id` | 返回资源源路径、校验值、派生格式及属性。在 MCP 中传入 include_thumbnail=true 可直接回传资产预览图。 |
| `asset.export_texture` | `id`, `output` | 将美术库中的基础层纹理导出为 PNG。 |
| `asset.place` | `base_revision`, `request_id`, `asset` | 放置库资源（支持自定义 id、at_xz/at_xyz、rotation_deg、scale、parent、collision），或用 target 将材质/贴图赋到现有实体。 |
| `asset.remove` | `base_revision`, `request_id`, `entity` | 从场景移除资源实例，或解除现有物体的库材质。 |
| `asset.search` | — | 指定 category=model 搜索当前工程的自有模型。默认在共享美术库按类别、名称、标签、排除词、尺寸/时长筛选查找资源。支持 include_details 返回物理尺寸/面数/时长摘要，支持 contact_sheet=true 生成多图拼合预览表并在 MCP 内嵌回传。 |

## 模型与 Blender

| 工具 | 必填参数 | 功能 |
| --- | --- | --- |
| `blender.export` | — | 把自包含 GLB 的绝对路径 path 或项目模型 asset 转为项目内独立可编辑的 .blend 副本。 |
| `blender.import` | `path` | 在禁用脚本自动执行的离线 Blender 中读取可信 .blend 文件，按当前帧和可见几何烘焙静态 GLB 并入库。不会改写源文件。 |
| `blender.status` | — | 检查本地 Blender 后台桥接程序及建模预算。 |
| `model.adopt` | `asset` | 显式登记 2.1 工程 Models/Blender 目录中的 .blend、同名 GLB 与 recipe.json。dry_run 返回匹配候选，多个候选时需指定 path。登记不会自动修改场景。 |
| `model.batch` | `source_ids` | 预览并批量导回工程内编辑源。提交时校验源摘要，单修订更新未锁定实例。 |
| `model.generate` | `name`, `parts` | 以米为单位，Y 轴向上，生成多部件静态模型并入库。box 用 size_m，cylinder / cone 用 radius_m 和 height_m，sphere 用 radius_m，torus 加 tube_m，arch 用 inner_radius_m、radius_m、depth_m，lathe 用从下至上的 [半径,高度] 数组 profile_m，tube 用 points_m 和 radius_m。支持材质、倒角、阵列、布尔运算（target 为操作体 id，会自动隐藏）。返回 asset、glb、blend、recipe。dry_run 只校验。 |
| `model.import` | `path` | 校验自包含静态 GLB，按 SHA-256 去重并复制到当前工程。用 asset.place 放置 result.asset，或 scene.apply 的 replace_model 原位更新。dry_run 仅预检。 |
| `model.module` | `kind` | 生成有连接点、碰撞尺寸和远近模型的原创 Blender 建筑或生态套件。 |
| `model.provenance` | `source_id` | 记录当前编辑源的出处与授权自述。rights 可选 unverified、owned、licensed、restricted。只更新工程模型来源记录。 |
| `model.reimport` | `source_id` | 显式导回项目内的 .blend 或 GLB 编辑源，校验后登记新版本，保持原场景不变。可传 expected_sha256 防止导入期间误用已更改的源文件。随后用 replace_model 更新所选或所有未锁定实例。 |
| `model.snap` | `moving`, `target`, `moving_socket`, `target_socket` | 将同一层两个静态模型的插槽在世界空间对齐。返回位移和可提交的 scene.apply 操作，默认只预览。 |
| `model.source` | — | 按场景 id 或 source_id 查看逻辑模型、实例版本、源文件状态、可编辑路径和历史。不会自动导回。 |
| `model.sources` | — | 输出可移植的工程模型来源清单、授权记录和警告。include_unused 可包含当前场景未使用的编辑源。 |

## 相机与测试

| 工具 | 必填参数 | 功能 |
| --- | --- | --- |
| `camera.clearance` | — | 按楼层采样机位到目标的地形净空，返回问题机位及可预览的 camera_set 修正。只读，不检查树木或建筑。 |
| `frame.capture` | — | 拍摄 RGB、实体 ID、线性深度及可选单体遮挡/水体分层图。支持预设 camera 或自由机位 view（显式 position+target、focus 自动构图或 overview/top_down/iso 等预设）。由常驻渲染进程极速执行。 |
| `frame.capture_grid` | — | 单次调用拍摄多角度环拍或自定义多机位，并拼合为一张Overview联系表 PNG（MCP 自动内嵌图片），适合 AI 一次检查 3D 物体的全部侧面。 |
| `frame.pick` | `frame`, `x`, `y` | 在已有帧上按左上角原点查询像素对应的实体、历史材质、源文件、颜色与深度。 |
| `logic.validate` | — | 对当前场景的玩法系统执行静态审计：检查变量声明、HUD 计数器、实体组件参数、ECA 规则引用的实体/必需组件/资源以及自定义脚本绑定，返回结构化错误、警告和玩法摘要。 |
| `physics.probe` | `origin_m` | 在场景世界坐标向下检测碰撞。ray 返回接触点、法线、实体、含水量与摩擦系数。slide 冻结指定时刻的天气，在命中面实际发射一公斤试块，返回接触实体、逐时速度和水平滑行距离。 |
| `playtest.explore` | `goal_xz` | 从真实角色出生位置驱动输入逐段行走、攀爬、滑翔或操作机关，记录失败和存档证据。 |
| `playtest.run` | — | 通过真实游戏输入执行自动试玩与验收。move_to 可指定 navigation=ground 寻路绕行，默认 direct 保持原路线。支持Station 11 条内置物理路线，以及适用于任意工程（含空白/沙盒自建游戏）的 route='custom'（通过 actions 编排移动/交互/输入/等待/截图，并通过 assertions 断言变量、通关状态、事件、规则、位移与距离）。 |
| `playtest.session` | `action` | 面向 AI 的交互式实时试玩会话（类似 Gym 环境，在等待决策期间自动暂停物理防漂移）：start 启动、step 注入真实按键或 move_to 导航步进、observe 查询状态并可选截图（MCP 自动内嵌）、reset 热重载最新修改后的场景、stop 结束会话、list 列出活跃会话。 |
