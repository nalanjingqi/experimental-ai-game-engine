import AppKit
import simd

// Extended UI checks operate only on the disposable project in tests/studio.py.
extension NativeStudioDelegate {
    func featureChecks(_ checks: inout [String:Bool]) {
        guard let view = viewport, let win = window, let output = smokeOut,
              ProcessInfo.processInfo.environment["VENUS_STUDIO_DRAFT_TEST"] == "1" else { return }
        let initial = revision
        let samples = (0..<20).map { i in Vec3(-4.75 + Float(i)*0.5, 0, 1) }
        let camera = CameraSpec(id:"editor",name:V("Terrain Test"),position:Vec3(0,16,0),target:.zero,fov:55)
        func aim() {
            view.setEditorCamera(camera)
            overlay.invalidate()
            updateOverlay()
        }
        func click(_ button: NSButton) {
            _ = button.sendAction(button.action,to:button.target)
        }
        func waitForTask() -> Bool {
            let end = Date().addingTimeInterval(30)
            while isProcessing && Date() < end {
                RunLoop.current.run(until: Date().addingTimeInterval(0.02))
            }
            return !isProcessing
        }
        func send(_ type: NSEvent.EventType, _ point: Vec3, flags: NSEvent.ModifierFlags = []) {
            guard let screen = overlay.project(point),
                  let event = NSEvent.mouseEvent(with:type,location:overlay.convert(screen,to:nil),
                           modifierFlags:flags,timestamp:ProcessInfo.processInfo.systemUptime,windowNumber:win.windowNumber,
                           context:nil,eventNumber:1,clickCount:1,pressure:1) else { return }
            switch type {
            case .leftMouseDown: view.mouseDown(with:event)
            case .leftMouseDragged: view.mouseDragged(with:event)
            case .leftMouseUp: view.mouseUp(with:event)
            default: break
            }
        }
        func stroke() {
            send(.leftMouseDown, samples[0])
            for p in samples.dropFirst() { send(.leftMouseDragged,p) }
            send(.leftMouseUp,samples[19])
        }
        func screenshot(_ panel: NSWindow?, _ name: String) -> Bool {
            guard let root = panel?.contentView, let img = root.bitmapImageRepForCachingDisplay(in: root.bounds) else { return false }
            root.layoutSubtreeIfNeeded()
            root.cacheDisplay(in:root.bounds,to:img)
            let path = URL(fileURLWithPath:output).appendingPathComponent(name)
            do {
                guard let data = img.representation(using:.png,properties:[:]) else { return false }
                try data.write(to:path)
                return true
            } catch { return false }
        }
        let scene = URL(fileURLWithPath:scenePath)
        let bytes = try? Data(contentsOf:scene)
        click(tabButtons[2])
        landscape.mode.selectItem(at:0)
        landscape.modeChanged()
        aim()
        stroke()
        checks["brush_20_samples"] = landscape.points.count == 20
        if let key = NSEvent.keyEvent(with:.keyDown,location:.zero,modifierFlags:[],timestamp:0,
                                      windowNumber:win.windowNumber,context:nil,characters:"\u{1b}",
                                      charactersIgnoringModifiers:"\u{1b}",isARepeat:false,keyCode:53) {
            view.keyDown(with:key)
        }
        checks["brush_esc_no_write"] = landscape.points.isEmpty && (try? Data(contentsOf:scene)) == bytes
        stroke()
        click(landscape.applyButton)
        checks["brush_one_revision"] = revision == initial + 1
        view.loadScene(path:scenePath,playMode:false)
        checks["brush_reload_1cm"] = samples.allSatisfy { abs(view.sim.world.surfaceHeight($0.x,$0.z) - 1) < 0.01 }
        onUndo()
        checks["brush_undo"] = samples.allSatisfy { abs(view.sim.world.surfaceHeight($0.x,$0.z)) < 0.01 }
        click(tabButtons[2])
        landscape.mode.selectItem(at:2)
        landscape.modeChanged()
        landscape.amount.stringValue = "0.4"
        aim()
        send(.leftMouseDown,.zero); send(.leftMouseUp,.zero)
        click(landscape.applyButton)
        checks["flatten_applied"] = abs(view.sim.world.surfaceHeight(0,0)-0.4) < 0.01
        onUndo()
        click(tabButtons[2])
        landscape.mode.selectItem(at:3)
        landscape.modeChanged()
        landscape.markers.state = .on
        landscape.spacing.stringValue = "4"
        aim()
        let controls = [Vec3(-5,0,0),Vec3(0,0,0),Vec3(5,0,0)]
        for p in controls { send(.leftMouseDown,p); send(.leftMouseUp,p) }
        let beforeRoad = revision
        click(landscape.applyButton)
        let id = selectedId
        checks["road_created"] = revision == beforeRoad + 1 && jsonStr(entityIndex[id]?["kind"]) == "path"
        let markers = allEntities.filter { ($0["tags"] as? [String] ?? []).contains("road_marker") }
        checks["road_marker_clearance"] = !markers.isEmpty && markers.allSatisfy { abs(jsonVec2($0["at"]).y) >= 1.65 }
        click(tabButtons[2])
        landscape.width.stringValue = "3.5"
        aim()
        send(.leftMouseDown,.zero)
        send(.leftMouseDragged,Vec3(0,0,2))
        send(.leftMouseUp,Vec3(0,0,2))
        let update = landscape.operations()
        checks["road_control_drag"] = landscape.points.count == 3 && abs(landscape.points[1].y - 2) < 0.01 &&
            jsonStr(update?.first?["op"]) == "update_path"
        let baseline = try? Data(contentsOf:scene)
        click(landscape.proposalButton)
        checks["proposal_created"] = waitForTask() && !review.proposalID.isEmpty &&
            jsonStr(review.selected["status"]) == "pending" && (try? Data(contentsOf:scene)) == baseline
        guard checks["proposal_created"] == true else {
            print("STUDIO_PROPOSAL_ERROR " + statusLabel.stringValue)
            _ = mutate("scene.revert",["to_revision":initial],message:V("Restore Terrain Test"))
            return
        }
        var images = 0
        for i in 0..<review.camera.numberOfItems {
            review.camera.selectItem(at:i)
            review.changeCamera()
            if review.before.image != nil && review.after.image != nil { images += 1 }
        }
        checks["proposal_three_pairs"] = images == 3
        checks["proposal_review_panel"] = screenshot(review.panel,"review.png")
        review.table.selectRowIndexes([0],byExtendingSelection:false)
        review.locate()
        checks["proposal_locates_change"] = selectedId == id && review.table.numberOfRows > 0
        click(review.rejectButton)
        checks["proposal_reject_no_write"] = jsonStr(review.selected["status"]) == "rejected" &&
            (try? Data(contentsOf:scene)) == baseline
        click(review.refreshButton)
        checks["proposal_regenerated"] = waitForTask() && jsonStr(review.selected["status"]) == "pending"
        let external = api("scene.apply",["base_revision":revision,"request_id":UUID().uuidString,
            "operations":[["op":"set","id":id,"field":"name","value":V("External Rename")]]])
        let conflict = try? Data(contentsOf:scene)
        click(review.acceptButton)
        checks["proposal_conflict"] = jsonBool(external["ok"]) && (try? Data(contentsOf:scene)) == conflict && !review.acceptButton.isEnabled
        view.loadScene(path:scenePath,playMode:false)
        click(review.refreshButton)
        checks["proposal_rebase"] = waitForTask() && review.acceptButton.isEnabled
        let beforeAccept = revision
        let hash = jsonStr(review.selected["content_sha256"])
        click(review.acceptButton)
        let actual = result(api("project.describe",[:]))
        checks["proposal_atomic_accept"] = revision == beforeAccept + 1 && hash == jsonStr(actual?["content_sha256"]) &&
            jsonStr(review.selected["status"]) == "accepted"
        let path = entityIndex[id]?["path"] as? [String:Any]
        checks["road_preserves_id_and_name"] = jsonStr(entityIndex[id]?["name"]) == V("External Rename") && jsonFloat(path?["width_m"]) == 3.5
        checks["road_marker_resync"] = markers.allSatisfy { old in
            guard let current = entityIndex[jsonStr(old["id"])] else { return false }
            let at = jsonVec2(current["at"]), offset = jsonVec3(current["offset_m"])
            let point = at + Vec2(offset.x,offset.z)
            for a in [Vec2(-5,0),Vec2(5,0)] {
                let d = Vec2(0,2) - a
                let t = clampf(simd_dot(point-a,d)/simd_length_squared(d),0,1)
                if simd_distance(point,a + t*d) < 2.19 { return false }
            }
            return true
        }
        review.close()
        onUndo()
        checks["proposal_undo"] = jsonFloat((entityIndex[id]?["path"] as? [String:Any])?["width_m"]) == 2.4
        if ProcessInfo.processInfo.environment["VENUS_STUDIO_MODEL_TEST"] == "1" {
            assetCatPopup.selectItem(withTitle:V("Models"))
            onSearchAssets()
            if assetResults.count == 2 {
                placeSource(assetResults[0])
                sources.open()
                checks["blender_source_reopened"] = jsonStr(sources.source["blend"]).hasSuffix(".blend")
                sources.close()
                // Use an independent source copy created specifically in this
                // temporary project, never its immutable runtime GLB or .blend.
                let root = URL(fileURLWithPath:projectPath).deletingLastPathComponent()
                let paths = assetResults.map { root.appendingPathComponent(jsonStr($0["file"])) }
                if let imported = result(api("model.import",["path":paths[0].path])) {
                    placeAsset(jsonStr(imported["asset"]),provenance:imported)
                    let one = selectedId
                    onDuplicate()
                    let two = selectedId
                    sources.open()
                    click(sources.lockButton)
                    checks["source_locked"] = jsonBool(sources.source["locked"])
                    sources.close()
                    setSelection([one])
                    sources.open()
                    if let editable = sources.source["glb"] as? String,
                       editable.hasSuffix("/" + jsonStr(imported["source_id"]) + ".glb"),
                       let replacement = try? Data(contentsOf:paths[1]) {
                        try? replacement.write(to: URL(fileURLWithPath:editable), options:.atomic)
                        sources.open()
                        checks["source_modified_detected"] = jsonStr(sources.source["status"]) == "modified"
                        sources.scope.selectItem(at:1)
                        sources.syncStatus()
                        let prev = revision
                        click(sources.reimportButton)
                        let finished = waitForTask()
                        let versions = [one,two].map { jsonInt((entityIndex[$0]?["asset"] as? [String:Any])?["version"]) }
                        checks["source_batch_skip_locked"] = finished && versions == [2,1] && revision == prev+1
                        checks["source_panel"] = screenshot(sources.panel,"model_versions.png")
                        sources.versions.selectItem(at:0)
                        click(sources.versionButton)
                        checks["source_prior_version"] = jsonInt(sources.source["version"]) == 1
                    } else { checks["source_batch_skip_locked"] = false }
                } else { checks["source_import"] = false }
            } else { checks["source_assets"] = false }
            sources.close()
        }
        checks["drafts_restore_scene"] = mutate("scene.revert",["to_revision":initial],message:V("Restore Studio Test"))
    }
}
