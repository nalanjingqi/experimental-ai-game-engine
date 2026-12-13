import AppKit
import simd

// Invoked only by --smoke-out with the explicit extended-test flag, in a
// disposable blank project prepared by tests/studio.py.
extension NativeStudioDelegate {
    func runEditingChecks(_ checks: inout [String: Bool]) {
        guard let mv = viewport, let window, let smokeOut else { checks["window"] = false; return }
        let base = revision
        let oldCount = allEntities.count
        toolPopup.selectItem(at: 1)
        onCreate()
        let first = selectedId
        checks["primitive_created"] = revision == base + 1 && entityIndex[first]?["kind"] as? String == "primitive"
        guard checks["primitive_created"] == true else { return }
        nameField.stringValue = V("Test Cube")
        vectorFields[0][0].stringValue = "0.123456789"
        vectorFields[1][1].stringValue = "35"
        vectorFields[2][0].stringValue = "2.5"
        onSaveInspector()
        let exact = Self.transforms(entityIndex[first] ?? [:])
        checks["rotation_scale"] = exact[1][1] == 35 && exact[2][0] == 2.5
        let prev = revision
        vectorFields[0][0].stringValue = "nan"
        onSaveInspector()
        checks["invalid_value_blocked"] = revision == prev
        onResetInspector()
        nameField.stringValue = V("Test Cube Two")
        onSaveInspector()
        checks["preserve_precision"] = Self.transforms(entityIndex[first] ?? [:])[0][0] == 0.123456789
        onFocus()
        let cam = mv.editorCam
        checks["selection_overlay"] = !overlay.boundsList.isEmpty && !overlay.isHidden
        onDuplicate()
        let second = selectedId
        checks["duplicated"] = first != second && allEntities.count == oldCount + 2
        checks["persistent_camera"] = mv.editorCam.position == cam.position && mv.editorCam.target == cam.target
        pick(first, extend: true)
        let beforeBatch = revision
        vectorFields[0][2].stringValue = "2"
        vectorFields[1][1].stringValue = "10"
        vectorFields[2][0].stringValue = "2"
        onSaveInspector()
        checks["batch_single_revision"] = revision == beforeBatch + 1 && selectedIds.count == 2 &&
            [first,second].allSatisfy {
                let tr = Self.transforms(entityIndex[$0] ?? [:])
                return tr[0][2] == 2 && tr[1][1] == 45 && tr[2][0] == 5
            }
        onUndo()
        onUndo()
        checks["two_undos"] = entityIndex[second] == nil && entityIndex[first] != nil
        onRedo()
        onRedo()
        checks["two_redos"] = Self.transforms(entityIndex[second] ?? [:])[0][2] == 2
        setSelection([first,second])
        entitySearchField.stringValue = V("Test Cube primitive")
        onFilterEntities()
        checks["tag_filter_keeps_selection"] = filteredEntities.count == 2 && selectedIds.count == 2
        entitySearchField.stringValue = ""
        onFilterEntities()
        setSelection([second])
        parentPopup.selectItem(withTitle: first)
        onSaveInspector()
        checks["parent_order"] = depths[second] == 1 && entityIndex[second]?["parent"] as? String == first
        setSelection([first,second])
        onFocus()
        if let root = window.contentView, let image = root.bitmapImageRepForCachingDisplay(in: root.bounds) {
            root.layoutSubtreeIfNeeded()
            // AppKit's view cache does not include CAMetalLayer contents. Draw
            // this exact viewport again with the offscreen Metal target.
            let frame = URL(fileURLWithPath: smokeOut).appendingPathComponent("studio_selection.png")
            let w = Int(mv.drawableSize.width), h = Int(mv.drawableSize.height)
            let snapshot = NSImageView(frame: mv.bounds)
            if w > 0 && h > 0 && mv.renderer.renderOffscreenPNG(world: mv.sim.world, camera: mv.activeCamera(), width: w, height: h, outputPNG: frame.path) {
                snapshot.image = NSImage(contentsOf: frame)
                snapshot.imageScaling = .scaleAxesIndependently
                mv.addSubview(snapshot, positioned: .below, relativeTo: overlay)
            }
            root.cacheDisplay(in: root.bounds, to: image)
            snapshot.removeFromSuperview()
            let file = URL(fileURLWithPath: smokeOut).appendingPathComponent("studio_panels.png")
            try? image.representation(using: .png, properties: [:])?.write(to: file)
        }
        let beforeDrag = revision
        let start = mv.sim.world.entities[first]?.position
        beginMove(point: .zero, vertical: true)
        updateMove(point: NSPoint(x: 0,y: 100))
        cancelMove()
        checks["drag_cancel"] = revision == beforeDrag && mv.sim.world.entities[first]?.position == start
        gridPopup.selectItem(at: 3)
        beginMove(point: .zero, vertical: true)
        updateMove(point: NSPoint(x: 0,y: 100))
        endMove()
        let shift = Self.transforms(entityIndex[first] ?? [:])[0][1]
        checks["grid_move_root_only"] = revision == beforeDrag + 1 && shift != 0 && (shift * 2).rounded() == shift * 2 &&
            Self.transforms(entityIndex[second] ?? [:])[0][1] == 0
        onDuplicate()
        checks["hierarchy_copy"] = selectedIds.count == 2 && entityIndex[selectedIds.last ?? ""]?["parent"] as? String == selectedId
        deleteEntities(selectedIds, base: revision)
        checks["hierarchy_delete"] = allEntities.count == oldCount + 2 && selectedIds.isEmpty
        setSelection([first])
        alignPopup.selectItem(at: 1)
        onAlign()
        checks["snap_to_ground"] = abs(mv.sim.world.entities[first].map { mv.sim.world.entityWorldAABB($0).min.y } ?? 99) < 0.001
        let cams = mv.sim.world.cameras.count
        saveCamera()
        checks["camera_saved"] = mv.sim.world.cameras.count == cams + 1
        let last = revision
        let edit: [String: Any] = ["op": "set", "id": first, "field": "name", "value": V("External update")]
        let response = api("scene.apply", ["base_revision": last, "request_id": UUID().uuidString, "operations": [edit]])
        nameField.stringValue = V("Unsaved properties")
        inspectorDirty = true
        mv.loadScene(path: scenePath, playMode: false)
        onSaveInspector()
        checks["external_edit_conflict"] = jsonBool(response["ok"]) && revision == last + 1 && inspectorStale &&
            nameField.stringValue == V("Unsaved properties") && jsonStr(entityIndex[first]?["name"]) == V("External update")
        onResetInspector()
        if ProcessInfo.processInfo.environment["VENUS_STUDIO_MODEL_TEST"] == "1" {
            assetCatPopup.selectItem(withTitle: V("Models"))
            onSearchAssets()
            checks["models_search"] = assetResults.count == 2
            if assetResults.count == 2 {
                assetTable.selectRowIndexes(IndexSet(integer: 0), byExtendingSelection: false)
                onPlaceAsset()
                let original = selectedId
                checks["model_place"] = selectedModel == jsonStr(assetResults[0]["id"]) && mv.sim.world.modelLoadErrors.isEmpty
                let replacement = jsonStr(assetResults[1]["id"])
                let ok = apply([["op":"replace_model", "id":original, "asset":replacement]], message:V("Replaced"))
                checks["model_replace"] = ok && selectedId == original && selectedModel == replacement && mv.sim.world.modelLoadErrors.isEmpty
            }
        }
        checks["restore_scene"] = mutate("scene.revert", ["to_revision": base], message: V("Restore Test Project")) &&
            allEntities.count == oldCount && entityIndex[first] == nil
        featureChecks(&checks)
        if let other = ProcessInfo.processInfo.environment["VENUS_STUDIO_SECOND_PROJECT"] {
            let original = projectPath
            let originalRevision = revision
            checks["signed_bundle_guard"] = !openProject(at: "/Applications/Test.app/Contents/Resources/Engine/Venus.venus")
            if openProject(at: other) {
                let entry = (mcpConfiguration()["mcpServers"] as? [String: Any])?["venus"] as? [String: Any]
                let args = entry?["args"] as? [String] ?? []
                checks["mcp_active_project"] = Array(args.suffix(3)) == ["--project", projectPath, "mcp"] &&
                    URL(fileURLWithPath: projectPath).resolvingSymlinksInPath().path == URL(fileURLWithPath: other).resolvingSymlinksInPath().path &&
                    FileManager.default.isExecutableFile(atPath: entry?["command"] as? String ?? "")
                let uv = revision
                toolPopup.selectItem(at: 2)
                onCreate()
                checks["project_switch_target"] = revision == uv + 1 && projectPath != original &&
                    entityIndex[selectedId]?["kind"] as? String == "primitive"
                checks["project_switch_back"] = openProject(at: original) && revision == originalRevision && allEntities.count == oldCount
            } else { checks["project_switch_target"] = false }
        }
    }
}
