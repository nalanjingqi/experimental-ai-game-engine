<h1 align="center">试验性ai游戏引擎</h1>

<p align="center">
  <strong>Venus Engine 3.0 · Experimental AI Game Engine</strong><br>
  Lightweight 3D engine · Fully AI-driven creation<br>
  <a href="locales/README.zh-Hans.md">简体中文</a> · <a href="#get-started">Quick start</a> · <a href="docs/mcp.md">MCP</a> · <a href="docs/tools.md">82 tools</a> · <a href="LICENSE">MIT</a>
</p>

<p align="center">
  <a href="docs/windglass/overlook.webp"><img width="100%" src="docs/windglass/reach.webp" alt="Windglass Reach. A cartographer looks across a waterfall as windmills, a golden orrery and a red cape move in the wind."></a><br>
  <sub><strong>Windglass Reach · 风璃海岬</strong> · Metal · 8 s loop · <a href="docs/windglass/overlook.webp">1080p still</a></sub>
</p>

<p align="center">
  <a href="docs/windglass/coast.webp"><img width="32%" src="docs/windglass/coast.webp" alt="The windmills and red roofs above the western shore"></a>
  <a href="docs/windglass/tide.webp"><img width="32%" src="docs/windglass/tide.webp" alt="Veilfall and the aqueduct seen from water level"></a>
  <a href="docs/windglass/ring.webp"><img width="32%" src="docs/windglass/ring.webp" alt="The observatory and its suspended crystal above the village"></a>
</p>

**Give an agent a goal and let it work inside the engine.** It can edit the world, identify an object at a screen pixel, play a route, fix a failed interaction and show you the result. The entire workflow can run through tools. You can also open Studio on an Apple silicon Mac and take over at any point.

维纳斯引擎让 AI 从设计、搭景到试玩、修正，直接操作三维世界。查看[中文介绍与实测数据](locales/README.zh-Hans.md)或[接入本地 MCP](locales/mcp.zh-Hans.md)。

<details>
<summary>Behind the shot · 46 mesh groups, 9 cameras, 1,456,387 triangles</summary>

An AI agent wrote the geometry and camera scripts for this original environment. The near flowers and the distant observatory move at different speeds as the camera advances. A script turns the sails, bends the cape and moves the water before each capture. Venus rendered 192 frames at 24 fps. The inline WebP plays at 12 fps.

The views above come from the native Metal renderer. This is a scripted camera study. The repository includes the [captures](docs/windglass/), while the scene project and its models stay separate. The playable starter is **Windmill Station**.

</details>

## How an AI agent builds a game

The agent makes the design decisions. Venus gives it a way to act on them and measure the outcome. The same [82 tools](docs/tools.md) are available through the CLI and the standard local MCP server. Your client supplies the language model. Venus itself needs no model download, API key or listening web server.

| What the agent needs to know | What it can do in Venus |
| --- | --- |
| Where can a path go? | Read the revision, player and cameras with `project.describe` and `scene.query`. Use `scene.spatial` to check slope, overlap and lines of sight. |
| What should change together? | Group a path, bridge, sign and rule in `scene.transaction`. Preview the edits against a specific revision before committing. |
| What does the player see? | `frame.capture` returns color, depth and object IDs. `frame.pick` maps a screen pixel back to the object and its material, so the agent can identify a tree obscuring a landmark. |
| Does the level work? | Drive the character with `playtest.run`. Check that a rule fired or a quest variable changed. With `playtest.session`, the simulation pauses between decisions so the agent can choose its next input. |
| Which version should ship? | Compare views, routes and costs with `review.compare`. Retest the selected draft with `review.submit`. A pending proposal leaves the active scene intact. `scene.accept` checks the baseline before applying it. |

### One brief, two playable routes

> Build a trail to a golden lighthouse. Keep the player and add a sign that responds to interaction.

We ran the [included brief](examples/brief.json) with seed 41 in a fresh sandbox. The local procedural planner generated both layouts. Each returned three views and a native playtest.

| Draft | Distance travelled | Sign rule | Player reached the target |
| --- | ---: | --- | --- |
| A · Direct path | 17.2 m | Passed | Passed |
| B · Curved path | 24.6 m | Passed | Passed |

The curved route added 7.4 m of walking. Both passed all four assertions. Submitting A for review left the live scene at revision 0. [Reproduce the comparison](docs/authoring.md#compare-candidates-before-applying-an-edit).

<details>
<summary>Let your model design the alternatives</summary>

The example above runs offline. For model-authored drafts, start an `external` run from a trusted host. Connect the agent to a separate MCP process scoped to that run. From the repository root, after creating First Valley, run the following commands.

```sh
RUN=$(./venus --project ../FirstValley creation.start \
  '{"brief":"Design a direct path and a scenic path to an interactive beacon.","backend":"external","variants":2}' \
  | python3 -c 'import json,sys; print(json.load(sys.stdin)["result"]["run_id"])') &&
printf 'VENUS_CREATION_RUN=%s\n' "$RUN" &&
VENUS_CREATION_RUN="$RUN" ./venus --project ../FirstValley mcp
```

The first command prints the run variable. The last command starts a stdio server that waits for an MCP client. For a client-managed process, use the printed variable and the same project in the launch settings. This restricted session exposes 16 tools, including `creation.context` and `creation.offer`. The agent can submit a plan with grouped edits, camera views and a route with assertions, inspect failures and offer a repair. Project switching, acceptance and export stay with the host.

The [standard MCP configuration](docs/mcp.md) has broader write access. Use it with a trusted client. A request to preview changes alone does not enforce isolation.

</details>

## What makes Venus lightweight

Venus compiles its own Swift runtime and Metal shaders. The CLI, MCP server and portable tests use the Python standard library. The editor opens the supplied examples without Blender. Install Blender for model generation and editable reimports, and FFmpeg for video encoding.

| What we measured | Size | Scope |
| --- | ---: | --- |
| Engine source | **1.84 MiB** | CLI, Python engine and native build script, Swift and Metal sources, including the launcher |
| Native build | **3.65 MiB** | `VenusEngine`, `default.metallib` and the `Venus` launcher combined |
| Example game ZIP | **1.65 MiB** | Compressed [River Atlas](#build-a-world) export with seed 300, three regions and eight referenced dependencies |

Sizes are rounded measurements on an Apple M4 with Xcode 27.2. The first two exclude sample assets, documentation media, development tools and a bundled Python interpreter. They do not measure total download size, installed Studio size or RAM. Game size varies with content.

<details>
<summary>Check the numbers on your Mac</summary>

From a Git clone, run `make all` and the [River Atlas commands](#build-a-world), including the ZIP export. The totals below are in bytes. Divide each by 1,048,576 for MiB.

```sh
git ls-files -z -- venus 'engine/*.py' 'native/*.py' 'native/*.swift' 'native/*.metal' 'desktop/*.swift' | xargs -0 wc -c | tail -1
wc -c native/build/VenusEngine native/build/default.metallib desktop/build/Venus
wc -c ../RiverAtlas.zip
```

</details>

The engine also limits how much content it needs at once. `world.stream` can prefetch nearby cells and evict unpinned cells under a memory budget. Imported models use SHA-256 IDs. `project.audit` counts triangles per instance and bytes per unique model, so placing a second copy has a visible geometry cost without duplicating the mesh file. The [game exporter](engine/distribution.py) collects referenced assets and leaves the editor, source history and unused versions behind.

## From one model to an open world

- **Model and reuse.** An agent can combine arches, tubes and lathed shapes in `model.generate`, then specify materials, bevels, arrays and boolean operations. The Blender workflow produces an editable source file, a recipe and a runtime GLB. After changing a bridge pier, preview the new version and choose which instances to update.
- **Shape the landscape.** Use `world.patch` to edit terrain across cells. Then scatter vegetation with `world.biome` using slope, elevation and water levels while preserving roads and protected areas.
- **Test quests and travel.** `story.plan` checks branches, prerequisites and dead ends. `atlas.route` plans travel across regions. `atlas.verify` runs native checks for quest order, save recovery and endings.

## Get started

Use an Apple silicon Mac with Xcode, the Metal compiler and Python 3.9 or newer. The supplied fixtures work offline. Use the [build guide](docs/build.md) to check prerequisites.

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

The [sample brief](examples/brief.json) requests two routes to a lighthouse. Copy the returned `result.run_id` into `RUN`.

```sh
RUN='replace-with-the-returned-run-id'
./venus --project ../FirstValley creation.resume "{\"run_id\":\"$RUN\",\"action\":\"run\",\"mode\":\"draft\"}"
./venus --project ../FirstValley review.compare "{\"run_id\":\"$RUN\"}"
```

Use the [authoring walkthrough](docs/authoring.md) to submit, accept or reject a candidate.

## Build a world

```sh
./venus atlas.plan @examples/atlas.json
./venus atlas.create '{"directory":"../RiverAtlas","seed":300}'
./venus --project ../RiverAtlas atlas.verify
./venus --project ../RiverAtlas studio
```

The first command ranks candidate layouts for a four-region world. The other commands create and test the default three-region story. In our run, the native verifier checked all three endings and restored a save on each route. After `make all`, export to a new path. Use `.app` in place of `.zip` for an unpacked game.

```sh
./venus --project ../RiverAtlas build.export '{"output":"../RiverAtlas.zip"}'
```

<details>
<summary>Included sample art · Mist Beacon</summary>

![Mist Beacon in Tidal Isles](docs/beacon.png)

A native capture from `view.tower` using the [included procedural assets](docs/assets.md).

</details>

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

This source checkout excludes private model collections, API keys and prebuilt applications.

## License

Venus Engine is available under the [MIT License](LICENSE). You can use it in commercial and closed-source games. Keep the copyright and permission notices with copies or substantial portions of the engine. Studio and exported games include the license at `Contents/Resources/Engine/LICENSE`.

Third-party components retain their own terms. The [Python notice](desktop/licenses/Python.txt) applies to the optional bundled interpreter. Review the licenses of any assets and dependencies you add.
