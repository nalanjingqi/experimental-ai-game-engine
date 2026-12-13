# Authoring with Venus

[Overview](../README.md) · [Build the runtime](build.md) · [Starter assets](assets.md)

## Work in your own project

Build with `make all` and choose an unused directory beside the checkout. Run each command from the repository root. If you followed the quick start, skip the first command and reuse First Valley.

```sh
./venus project.create '{"name":"First Valley","directory":"../FirstValley","template":"sandbox"}'
./venus --project ../FirstValley project.describe
./venus --project ../FirstValley creation.start @examples/brief.json
```

The CLI accepts one JSON object, a `@file.json` argument or `-` for standard input. Check `ok` before reading `result`. The supplied [brief](../examples/brief.json) asks for a lighthouse trail with an interactive sign. Its procedural backend works offline. Planning records the baseline revision, goals, constraints and variant IDs in a local session.

## Compare candidates before applying an edit

Copy `result.run_id` from the planning response into `RUN`. You can recover the ID with `creation.list`.

```sh
RUN='replace-with-the-returned-run-id'
./venus --project ../FirstValley creation.resume "{\"run_id\":\"$RUN\",\"action\":\"run\",\"mode\":\"draft\"}"
./venus --project ../FirstValley review.compare "{\"run_id\":\"$RUN\"}"
```

Inspect the camera views, route checks, affected objects and costs for each candidate. If you choose variant A, submit it for a fresh test on the project baseline. Copy `result.proposal_id` from the response into `PROPOSAL`.

```sh
./venus --project ../FirstValley review.submit "{\"run_id\":\"$RUN\",\"variant\":\"A\"}"
PROPOSAL='replace-with-the-returned-proposal-id'
./venus --project ../FirstValley scene.proposals "{\"proposal_id\":\"$PROPOSAL\"}"
```

A pending proposal leaves the live scene unchanged. After reviewing the evidence, apply it with the command below. To decline it, substitute `scene.reject` for `scene.accept`. If the scene changed during review, rebase and check the new evidence first.

```sh
./venus --project ../FirstValley scene.accept "{\"proposal_id\":\"$PROPOSAL\"}"
./venus --project ../FirstValley studio
```

For explicit edits, `scene.propose` accepts a base revision, a request ID, transaction steps and optional views or routes. Use `scene.proposals` to inspect the result before accepting it.

## Generate and test a region graph

The [atlas example](../examples/atlas.json) searches for a four-region hub. Inspect `result.plan.atlas` to customize the graph and pass it as `atlas` to `atlas.create`. A separate default three-region example follows the plan command.

```sh
./venus atlas.plan @examples/atlas.json
./venus atlas.create '{"directory":"../RiverAtlas","seed":300}'
./venus --project ../RiverAtlas atlas.verify
./venus --project ../RiverAtlas frame.capture '{"camera":"view.sky.1","width":960,"height":540}'
./venus --project ../RiverAtlas camera.clearance
```

The capture response identifies the frame directory. Inspect its RGB image and use `frame.pick` to identify visible entities. The clearance tool samples the center ray against terrain on the camera's floor. It reports suggested operations for obstructions. Trees and buildings still need a visual check.

## Bring in a model

In Studio, use **Project → Import GLB or Blender…**. Keep the editable source and inspect the preview and dimensions. Use **Project → Model Sources and Versions…** to review versions before replacing geometry. Scripts can use `blender.import`, `model.source` and `model.reimport`. Keep personal models in your project directory, outside this checkout.

## Connect an AI client

See the [MCP setup guide](mcp.md) for client settings and a connection test. Choose **Project → Copy AI / MCP Configuration** in Studio for the active workspace. For a client that accepts a command and arguments, use the absolute path to `venus` as its executable and pass the following arguments with the absolute path to your project.

```sh
./venus --lang en --project ../FirstValley mcp
```

The MCP server reads JSON-RPC messages from standard input and writes responses to standard output. The client can discover the tools with `tools/list`. The regular server includes operations that change files. Connect clients you trust and work on a separate project when trying new agents.

Choose `--lang zh-Hans` for Simplified Chinese descriptions. The schema, tool names and IDs remain stable. `VENUS_LANG` sets a process override. Studio stores its preference in `~/Library/Application Support/Venus Engine/Language.txt`. Tests can set `VENUS_SETTINGS_DIR` to isolate preferences.
