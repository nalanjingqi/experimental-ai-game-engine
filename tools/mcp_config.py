"""Print local Venus MCP settings or verify the selected workspace over stdio."""
import argparse
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
PROTOCOL = "2025-11-25"


def server(manifest, language):
    return {"command": sys.executable,
            "args": ["-B", str(ROOT / "venus"), "--lang", language,
                     "--project", str(manifest), "mcp"]}


def configuration(entry, kind):
    if kind == "codex":
        # JSON strings and arrays here are valid TOML basic strings and arrays.
        return "[mcp_servers.venus]\n" + "\n".join(
            key + " = " + json.dumps(value, ensure_ascii=False) for key, value in entry.items())
    return json.dumps({"mcpServers": {"venus": entry}}, ensure_ascii=False, indent=2)


def check(entry, manifest):
    messages = [
        dict(id=1, method="initialize", params=dict(protocolVersion=PROTOCOL, capabilities={},
              clientInfo={"name": "venus-check", "version": "1.0"})),
        dict(method="notifications/initialized"),
        dict(id=2, method="ping"),
        dict(id=3, method="tools/list"),
        dict(id=4, method="tools/call", params={"name": "project.describe", "arguments": {}}),
    ]
    data = "".join(json.dumps({"jsonrpc": "2.0", **item}) + "\n" for item in messages)
    proc = subprocess.run([entry["command"], *entry["args"]], input=data, encoding="utf-8",
                          capture_output=True, timeout=45)
    if proc.returncode:
        raise ValueError((proc.stderr or proc.stdout or "Startup failed").strip()[:600])
    replies = [json.loads(line) for line in proc.stdout.splitlines()]
    if (len(replies) != 4 or {row.get("id") for row in replies} != {1, 2, 3, 4}
            or not all(row.get("jsonrpc") == "2.0" and "result" in row for row in replies)):
        raise ValueError("Invalid MCP responses")
    result = {row["id"]: row["result"] for row in replies}
    hello = result[1]
    if hello["protocolVersion"] != PROTOCOL or "tools" not in hello["capabilities"] or result[2] != {}:
        raise ValueError("MCP initialization or ping failed")
    tools = result[3]["tools"]
    names = {tool["name"] for tool in tools}
    expected = {"project.describe", "scene.propose", "frame.capture", "atlas.plan", "model.generate"}
    if not expected <= names or len(names) != len(tools):
        raise ValueError("Incomplete or duplicated tools")
    response = result[4]["structuredContent"]
    if result[4].get("isError") or not response.get("ok"):
        raise ValueError("project.describe failed")
    project = response["result"]
    if Path(project["project"]).resolve() != manifest:
        raise ValueError("The MCP server opened a different workspace")
    return {"ok": True, "server": hello["serverInfo"], "protocol": PROTOCOL, "tools": len(names),
            "scene": project["scene"], "revision": project["revision"]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", type=Path, default=ROOT, help="Workspace folder or Venus.venus file")
    parser.add_argument("--lang", default="en", choices=("en", "zh-Hans"))
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--format", choices=("json", "codex"), default="json")
    group.add_argument("--check", action="store_true", help="Run a local MCP session and print diagnostics")
    args = parser.parse_args()
    path = args.project.expanduser().resolve()
    manifest = path / "Venus.venus" if path.is_dir() else path
    try:
        doc = json.loads(manifest.read_bytes())
        if not isinstance(doc, dict) or doc.get("format") != "venus.workspace/1":
            raise ValueError("Expected a Venus.venus manifest")
        if not (manifest.parent / doc["scene"]).is_file():
            raise ValueError("Workspace scene is missing")
        entry = server(manifest, args.lang)
        if args.check:
            print(json.dumps(check(entry, manifest), ensure_ascii=False, indent=2))
        else:
            print(configuration(entry, args.format))
    except (OSError, TypeError, KeyError, ValueError, subprocess.TimeoutExpired) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
