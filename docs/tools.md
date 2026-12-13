# MCP tool reference

[Simplified Chinese](../locales/tools.zh-Hans.md) · [Setup](mcp.md) · [Overview](../README.md)

The standard server exposes 82 tools. Request `tools/list` to inspect the full `inputSchema`. Some operations require additional arguments depending on the selected action.

## Projects and builds

| Tool | Required arguments | Purpose |
| --- | --- | --- |
| `build.export` | `output` | Export the game and referenced assets as a standalone macOS .app or .zip. Prefer .zip for synced folders. |
| `project.audit` | — | Audit gameplay, models, export dependencies and budgets. Enable spatial checks for overlap and ground contact. Triangle counts include instances. Bytes count unique models. |
| `project.create` | `directory`, `name` | Create a portable blank, sandbox (terrain and playable character) or station project. Set open=true to switch immediately. |
| `project.describe` | — | Describe scenes, revisions, cameras, units, operations and tool schemas. |
| `project.open` | `project` | Switch active project in this CLI or MCP session using a folder or Venus.venus file. |
| `release.audit` | — | Inspect dependencies and blockers for local builds and external distribution. |

## Planning and review

| Tool | Required arguments | Purpose |
| --- | --- | --- |
| `creation.list` | — | List local creation sessions for this project. |
| `creation.offer` | `run_id`, `request_id`, `plan` | Submit a candidate or repair with group dependencies, a route with assertions and two cameras. Save changes, images and traces. |
| `creation.resume` | `run_id` | Read status, run from checkpoints, rebase and retest, or cancel a candidate. Hosts can extend budgets. |
| `creation.start` | `brief` | Create a sandbox and dependency graph. Use procedural for local drafts or external for restricted MCP decisions. The main scene stays intact. |
| `review.compare` | `run_id` | Compare structure, evidence, cost, risks and baseline for two or three candidates. |
| `review.submit` | `run_id`, `variant` | Retest a candidate or dependency closure for Studio review. Use scene.accept to commit. |

## Scenes and history

| Tool | Required arguments | Purpose |
| --- | --- | --- |
| `scene.accept` | `proposal_id` | Check base and candidate hashes, then commit the pending proposal atomically. Accepted requests are idempotent. |
| `scene.apply` | `base_revision`, `request_id`, `operations` | Apply atomic scene and gameplay edits. Set transforms and bindings, replace models, add objects and paths, sculpt terrain, edit cameras, components, HUD, rules and sandboxed JavaScript. Supports preview, retries and rollback. |
| `scene.compose` | `base_revision`, `request_id`, `action` | Compose a scene atomically with scatter, place_on_surface, arrange, align and clear_sightline. Supports dry_run and rollback. |
| `scene.history` | — | Page through requests, hashes and changes by descending revision. Include full changes for collaboration and rollback. |
| `scene.proposals` | — | List proposals or pass an ID to inspect changes, evidence and tests. |
| `scene.propose` | `base_revision`, `request_id` | Preview a transaction on an isolated snapshot. Review differences, screenshots, budgets and tests. Failed proposals cannot be accepted. Rebase via from_proposal and a fresh request ID. |
| `scene.query` | — | Inspect materials, transforms, hierarchy, editable fields or env.valley. |
| `scene.reject` | `proposal_id` | Reject a proposal and keep review evidence. Preserve the scene. |
| `scene.revert` | `base_revision`, `request_id`, `to_revision` | Restore to_revision as a new revision while retaining history. |
| `scene.spatial` | — | Query world bounds, nearby objects, overlaps, floating and buried objects, line_of_sight or ground elevations and slopes. |
| `scene.transaction` | `base_revision`, `request_id`, `steps` | Apply ordered operations to one snapshot. Set op to the tool name with inline parameters. Preview dry_run frames and verify expected_sha256 on commit. |

## Terrain and streaming

| Tool | Required arguments | Purpose |
| --- | --- | --- |
| `world.bake` | — | Bake cells and dependencies to a standalone snapshot. |
| `world.biome` | `center_xz`, `radius_m`, `brush` | Scatter by slope, height, water, roads and protected areas. Preview first or remove prior brush instances. |
| `world.checkpoint` | `path` | Check F5 save compatibility and map IDs during migration. Write a new copy only when compatible. |
| `world.exchange` | `action`, `path` | Export a versioned patch for review or revalidate and merge offline. |
| `world.layers` | — | Inspect floors, entrances, return routes and on-demand export size. |
| `world.lock` | — | Inspect, acquire or release local locks for assets and cells. |
| `world.migrate` | `directory` | Copy a legacy scene to a partitioned project. Preserve original files and appearance seed. |
| `world.patch` | `base_revision`, `request_id` | Commit grouped edits or world terrain stamps. Supply read and cell versions to merge unrelated edits. |
| `world.query` | — | Query cells by bounds, floor, ID, GUID or tag. Cursors pin a single revision. |
| `world.revert` | `base_revision`, `request_id`, `to_revision` | Restore world content in a new revision. |
| `world.route` | `goal_xz` | Find region entrances and gameplay links. Return planned actions and abilities. |
| `world.stream` | — | Prefetch nearby cells and evict by memory budget while preserving pinned cells. |
| `world.summary` | — | Describe world revision, topology, landmarks, dependencies, protections and unknown areas. |

## Regions and quests

| Tool | Required arguments | Purpose |
| --- | --- | --- |
| `adventure.create` | `directory` | Create a two-level world with editable Blender assets and nonlinear quests. Verify completion and saves before writing to an unused path. |
| `adventure.plan` | — | Plan islands, quests and routes from a brief, seed and anchors for port, tower and seal1 to seal4. |
| `adventure.route` | — | Plan native movement and interactions using quest dependencies and exclusions. |
| `adventure.verify` | — | Play the route. Verify floor transitions, saves, variables, triggers and outcome. Return trace and failed actions. |
| `atlas.create` | `directory` | Build a partitioned project with terrain, roads, models and quests. Test all endings natively before saving to a new folder. |
| `atlas.inspect` | — | Read the blueprint, revision, quest states and reachable routes. |
| `atlas.plan` | — | Plan regions and check reachable branches. Omit atlas for a sample plan.atlas to customize for atlas.create. |
| `atlas.revise` | `base_revision`, `request_id`, `atlas_changes` | Move sites or edit roads, story and gates. Preview all endings. Commit with the same inputs, dry_run=false and expected_sha256. |
| `atlas.route` | — | Plan a cross-region route. Specify an ending or exclude blocked sites. |
| `atlas.verify` | — | Run cross-region travel and verify saves, quests, gate order and ending. |
| `story.create` | `directory` | Create an editable story project in a new folder after native ending and save tests. |
| `story.inspect` | — | Inspect current quests, landmarks, rule consistency, reachable states and endings. |
| `story.plan` | — | Plan valley quests. Check dependencies, exclusions, dead ends and shortest routes. Customize with story. |
| `story.revise` | `request_id`, `base_revision`, `story` | Revise the story in place. Test all endings. Commit with dry_run=false and preview hash. |
| `story.route` | — | Plan controller actions by ending ID and sites to avoid. |
| `story.verify` | — | Test all endings or one ending. Verify variables, exclusions, passages, save recovery and text. |

## Assets and animation

| Tool | Required arguments | Purpose |
| --- | --- | --- |
| `animation.query` | — | Search local clips. Use player scope for commands, states and events or project scope for all banks. |
| `animation.rigs` | — | List rigs or request one by name for parent indices and rest poses. |
| `animation.sample` | `name`, `frame` | Sample parent-local transforms and events by clip name and frame. Supports fractional frames and single bones. |
| `asset.describe` | `id` | Inspect source path, checksum, format and properties. Use include_thumbnail for MCP previews. |
| `asset.export_texture` | `id`, `output` | Export a library texture as PNG at base level. |
| `asset.place` | `base_revision`, `request_id`, `asset` | Place a library asset with ID, position, rotation, scale, parent and collision or assign a material or texture to target. |
| `asset.remove` | `base_revision`, `request_id`, `entity` | Remove an instance or detach a library material. |
| `asset.search` | — | Use category=model for project models. Filter library assets by tags, category, size, duration and exclusions. Enable include_details for metrics or contact_sheet for MCP previews. |

## Models and Blender

| Tool | Required arguments | Purpose |
| --- | --- | --- |
| `blender.export` | — | Convert a self-contained GLB path or project asset into an editable .blend copy. |
| `blender.import` | `path` | Open a trusted .blend offline with automatic scripts disabled. Bake visible geometry at the current frame as a static GLB. The source stays intact. |
| `blender.status` | — | Check local Blender bridge and modeling budgets. |
| `model.adopt` | `asset` | Register a legacy Models/Blender .blend, GLB and recipe.json. Preview with dry_run and choose path for ambiguous matches. Scene stays intact. |
| `model.batch` | `source_ids` | Preview and reimport project sources. Validate hashes and update unlocked instances in one revision. |
| `model.generate` | `name`, `parts` | Generate a static Y-up model in meters. Use size_m for box, radius_m and height_m for cylinders and cones, radius_m for sphere, tube_m for torus, inner_radius_m, radius_m and depth_m for arch, rising radius-height pairs in profile_m for lathe, points_m and radius_m for tube. Supports materials, bevels, arrays and booleans. Returns asset, glb, blend and recipe. Set dry_run to validate. |
| `model.import` | `path` | Validate a self-contained static GLB and import by SHA-256. Place result.asset with asset.place or replace with scene.apply replace_model. Use dry_run for validation. |
| `model.module` | `kind` | Generate an original Blender module with sockets, bounds and detail levels. |
| `model.provenance` | `source_id` | Record source and rights as unverified, owned, licensed or restricted. Only model metadata changes. |
| `model.reimport` | `source_id` | Validate and version a project .blend or GLB. Use expected_sha256 to detect changes. Apply with replace_model to selected or unlocked instances. |
| `model.snap` | `moving`, `target`, `moving_socket`, `target_socket` | Align sockets on two static models on the same floor. Preview offset and scene.apply operations by default. |
| `model.source` | — | Inspect logical model, version, source state, path and history by id or source_id. No reimport. |
| `model.sources` | — | List model provenance, rights and warnings. Use include_unused for unused sources. |

## Cameras and testing

| Tool | Required arguments | Purpose |
| --- | --- | --- |
| `camera.clearance` | — | Check terrain clearance per floor and suggest camera_set corrections. Excludes trees and buildings. Read only. |
| `frame.capture` | — | Render RGB, entity IDs, linear depth and optional occlusion or water layers. Select a camera, position and target, focus or view preset. |
| `frame.capture_grid` | — | Capture multiple views or an orbit in one PNG contact sheet. MCP includes the image. |
| `frame.pick` | `frame`, `x`, `y` | Inspect entity, historical material, source, color and depth at a pixel measured from the top left. |
| `logic.validate` | — | Audit variables, HUD, components, rules, asset references and scripts. Return errors, warnings and gameplay summary. |
| `physics.probe` | `origin_m` | Probe downward for contact, normal, entity, wetness and friction. Use slide to measure speed and distance for a 1 kg test body in fixed weather. |
| `playtest.explore` | `goal_xz` | Drive native movement, climbing, gliding and interactions from spawn. Record failures and saves. |
| `playtest.run` | — | Run real input on Station routes or use a custom route in any project. Use move_to with ground or direct navigation. Assert variables, outcomes, events, rules and motion. |
| `playtest.session` | `action` | Start, step, observe, reset, stop or list playtest sessions. Physics pauses between decisions. Send input or move_to and request MCP screenshots. |
