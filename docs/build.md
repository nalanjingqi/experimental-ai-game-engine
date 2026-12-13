# Build and verification

[Overview](../README.md) · [Asset inventory](assets.md)

## Development host

The native engine targets Apple silicon macOS. Use the full Xcode toolchain with the Metal compiler, Python 3.9 or newer, and a graphical session for Studio and render tests. Run these commands in the repository root to check the tools.

```sh
python3 --version
xcrun --find swiftc
xcrun --find metal
xcrun --find metallib
```

The CLI and the portable tests use the Python standard library. The checkout includes the starter models. For model generation, Blender reimport and the full regression suite, install Blender in Applications or point `VENUS_BLENDER` to its executable. The sample set was generated with Blender 5.2.1. For video recording, make `ffmpeg` available on the command line or install `imageio-ffmpeg` for the Python interpreter running Venus.

## Build from source

```sh
make test
make all
make studio
```

- `make test` audits source paths, inventory hashes and text files, then runs the public checkout and language tests. Run it on an unchanged starter project.
- `make all` compiles the runtime under `native/build`, the Metal library and the launcher under `desktop/build`.
- `make studio` launches the editor on Windmill Station. Use `./venus --project ../FirstValley studio` to open an existing workspace.
- `make regression` builds the binaries, runs the portable checks and creates a timestamped report in `build`. It exercises graphics, Studio, Blender, gameplay, transactions, proposals, the CLI and MCP. The separate app checks below require a packaged editor.

`PYTHON` selects the interpreter for Makefile recipes. The executable `./venus` uses `python3` on your `PATH`. For the optional compressed Blender audit, install `zstandard` in the active Python environment and run `python3 -B tools/check_public.py --deep`.

Keep experiments in a separate workspace. A change to `Station/station.json`, even a valid scene edit, changes its reviewed hash. The local library database, scene locks, caches and native binaries are generated on demand.

## Standalone editor

The editor bundle needs a relocatable arm64 CPython 3.12 tree containing `bin/python3.12`. The packager looks for a local uv installation of CPython 3.12, then tries the active base prefix. You can specify the path explicitly.

```sh
make app PYTHON_HOME="/path/to/relocatable/cpython3.12"
python3 -B tools/verify_release.py ../VenusReport --app "build/Venus Engine.app"
```

Choose new output paths. The test writes `report.json` and per-test logs in the report directory. It checks the editor signature, CLI, MCP, model workflow and a game export. The bundle is ad hoc signed for local testing. Signing for distribution and notarization are separate steps.

To supply an optional standalone FFmpeg binary or choose another output path, invoke the packager directly.

```sh
python3 -B tools/build_studio.py --python-home "/path/to/relocatable/cpython3.12" \
  --output "../Local Studio.app" --ffmpeg "/path/to/ffmpeg"
```

Studio and exported games carry the [engine license](../LICENSE) at `Contents/Resources/Engine/LICENSE`. The same file is included in game ZIP archives. Keep the license with the engine when repackaging a build.

The source checkout excludes the Python and FFmpeg binaries. Review the notices for the runtime and any optional dependencies you package. The Python notice is under [desktop/licenses](../desktop/licenses/).
