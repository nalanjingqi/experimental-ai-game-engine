# Connect an MCP client

[Simplified Chinese](../locales/mcp.zh-Hans.md) · [82 tools](tools.md) · [Authoring walkthrough](authoring.md) · [Home](../README.md)

Venus runs a local [stdio MCP server](https://modelcontextprotocol.io/specification/2025-11-25/basic/transports). The client starts a subprocess and exchanges JSON-RPC messages through pipes. No web port, hosted service or engine API key is needed. Your AI client supplies the model.

## Verify the connection

Run these commands at the repository root. If you already created First Valley, skip `project.create`.

```sh
make all
./venus project.create '{"directory":"../FirstValley","name":"First Valley","template":"sandbox"}'
python3 -B tools/mcp_config.py --project ../FirstValley --check
```

Look for `"ok": true`, the scene ID, revision and tool count. The check performs initialization, a ping, tool discovery and a `project.describe` call. It verifies the manifest path. Use `make mcp-check` to test both languages against Windmill Station.

## Choose a client

Studio can copy JSON for the active workspace from **Project → Copy AI / MCP Configuration**. Alternatively, generate the command and argument array from the checkout. The helper resolves the current Python interpreter and project to absolute paths. It prints settings to stdout and leaves existing client files untouched.

### Clients using mcpServers

```sh
python3 -B tools/mcp_config.py --project ../FirstValley --format json
```

Merge the `venus` entry under `mcpServers` in your [local client configuration](https://modelcontextprotocol.io/docs/develop/connect-local-servers). Keep other servers intact. Reload the client and enable Venus for this project.

### Codex

```sh
python3 -B tools/mcp_config.py --project ../FirstValley --format codex
```

Merge the generated `[mcp_servers.venus]` section into your [Codex configuration](https://developers.openai.com/codex/config-reference/). Replace an existing Venus section to avoid duplicate TOML tables. Restart the client after saving. Add `--lang zh-Hans` to the generator for Chinese tool descriptions.

### Custom clients

Use the executable and argument array as separate fields. For a manual launch, run the following command.

```sh
./venus --lang en --project ../FirstValley mcp
```

The server waits for input. Use newline-delimited JSON-RPC 2.0 messages. Negotiate `2025-11-25` or `2025-06-18`, send `notifications/initialized`, then use `tools/list` and `tools/call`. Inspect `isError` and `structuredContent`. Some calls also return inline images.

## First tasks

1. Ask the client to read `project.describe`, list cameras and report the current revision. Confirm the project before editing.
2. Ask for `frame.capture` from an available camera at 960 × 540. Rendering requires the native build.
3. Ask for a `scene.propose` preview using that revision. Inspect the differences and evidence. Use `scene.accept` only after review, or `scene.reject` to decline.

The standard server can switch projects, write files, run tests and export builds. The selected project is the starting workspace. Connect trusted clients and keep confirmation enabled for changes. A prompt requesting a preview does not enforce read-only access.

## Troubleshooting

| Symptom | Action |
| --- | --- |
| The terminal appears idle | A server launched with `mcp` waits for a client. Use the helper with `--check` for a finite test. |
| Client cannot launch Venus | Regenerate settings after moving a checkout, workspace or Python environment. Keep paths in separate arguments. |
| A project is missing | Pass its folder or `Venus.venus` file to `--project`. Check the scene referenced in that file. |
| Capture or modeling fails | Run `make all`. Check [Xcode, Metal and Blender prerequisites](build.md). |
| Tool descriptions are in the wrong language | Regenerate with `--lang en` or `--lang zh-Hans` and reload the client. |

Generated configurations may contain local account and project paths. Keep them out of Git.
