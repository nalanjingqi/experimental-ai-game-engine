# Starter assets

[Overview](../README.md) · [SHA-256 inventory](starter-assets.sha256)

The checkout ships a small, self-contained library for the editor, command line and regression tests. All example meshes come from the geometric recipes and the TrailBot generator in this repository. No external game library, extraction tools, scanned model collection or download step is needed.

| Location | Contents | Source |
| --- | --- | --- |
| [engine/kit24](../engine/kit24/) | A beacon, two trees, a bridge, a pavilion, a boat and a ring. Four include a lower-detail variant. | [Primitive recipes](../engine/modules23.py) and [Blender builder](../tools/build_kit.py) |
| [ArtLibrary/Starter](../ArtLibrary/Starter/) | Six prop meshes with rendered previews, five synthesized chimes, a tiled slate texture and a material | [Starter generator](../tools/starter_art.py) using the checked-in kit |
| [ArtLibrary/Rigs](../ArtLibrary/Rigs/) and [Animation](../ArtLibrary/Animation/) | TrailBot, its skeleton, motion curves, clip index and state data | [Motion generator](../tools/starter_motion.py) |
| [Station](../Station/) | Windmill Station scene, environment, movement and physics settings | Text fixtures for the engine's built-in geometry and simulation |
| [beacon.png](beacon.png) | Native Metal capture of the Mist Beacon | Tidal Isles sample, `view.tower` |
| [Windglass Reach](windglass/) | Four static WebPs and an eight-second loop for both READMEs | A separate original 46-mesh environment captured with Venus Metal |

The Windglass images are documentation media. The source scene, its models and the Blender project are separate from the starter library. The four stills come from the `origin`, `coast`, `tide` and `ring` cameras. The loop uses a scripted camera move and animated geometry, rendered at 24 fps and encoded for the web at 12 fps. The game exporter does not bundle these images.

The kit stores editable Blender files, recipes, model history and optimized GLB exports. Copies of the exported meshes appear in the source records and the runtime directories so that reimport and version history work without the original build directory.

## Reproduce the examples

Run from the checkout after `make all`. Use fresh directories outside the repository. Blender is needed for the first command. The third command reads the checked-in kit and renders previews with the native engine.

```sh
python3 -B tools/build_kit.py ../VenusKit
python3 -B tools/starter_motion.py ../VenusLibrary
python3 -B tools/starter_art.py ../VenusLibrary
```

Blender metadata and renderer versions can change the bytes of a regenerated file. Compare geometry, materials, previews and source paths before updating reviewed assets.

## Inspect a release

Run `make audit` to verify the hashes of the starter directories and binary files, check embedded GLB references and inspect text for unexpected paths and credential patterns. Run `python3 -B tools/check_public.py --deep` with the Python `zstandard` package to inspect compressed Blender contents as well.

The inventory covers the shipped sample files. The checks skip local build products, caches and the generated library database. Review new files, their origin and the staged Git diff before distributing a modified checkout. Keep private projects and imported assets in a separate directory.
