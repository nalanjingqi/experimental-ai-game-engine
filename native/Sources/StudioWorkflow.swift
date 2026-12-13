import AppKit
import Foundation
import UniformTypeIdentifiers

// Capture all paths before crossing to a worker. Never reuse another project's
// scene override when a document is opened in the same Studio process.
private struct StudioCommand {
    let python, cli, project, scene: String

    func run(_ tool: String, _ params: [String: Any]) -> [String: Any] {
        let proc = Process()
        proc.executableURL = URL(fileURLWithPath: python)
        var env = ProcessInfo.processInfo.environment
        if env["VENUS_PROJECT"] != project { env.removeValue(forKey: "VENUS_LIBRARY") }
        env["VENUS_PROJECT"] = project
        env["VENUS_SCENE"] = scene
        proc.environment = env
        proc.arguments = [cli, "--project", project, tool, "-"]
        let request = Pipe(), response = Pipe()
        proc.standardInput = request
        proc.standardOutput = response
        // Warnings and Blender status must never become part of JSON stdout.
        proc.standardError = FileHandle.standardError
        do {
            let payload = try JSONSerialization.data(withJSONObject: params)
            try proc.run()
            try request.fileHandleForWriting.write(contentsOf: payload)
            try request.fileHandleForWriting.close()
            let data = response.fileHandleForReading.readDataToEndOfFile()
            proc.waitUntilExit()
            if let obj = try? JSONSerialization.jsonObject(with: data) as? [String: Any] { return obj }
            return ["ok": false, "error": ["message": V("{0} failed with exit code {1}", tool, proc.terminationStatus)]]
        } catch {
            try? request.fileHandleForWriting.close()
            return ["ok": false, "error": ["message": error.localizedDescription]]
        }
    }
}

extension NativeStudioDelegate {
    private var command: StudioCommand {
        StudioCommand(python: pythonPath, cli: cliPath, project: projectPath, scene: scenePath)
    }

    func api(_ tool: String, _ params: [String: Any]) -> [String: Any] {
        command.run(tool, params)
    }

    func result(_ response: [String: Any]) -> [String: Any]? {
        guard jsonBool(response["ok"]), let payload = response["result"] as? [String: Any] else {
            let error = response["error"] as? [String: Any] ?? [:]
            showError([jsonStr(error["message"], V("Operation incomplete")), jsonStr(error["hint"])].filter { !$0.isEmpty }.joined(separator: " · "))
            return nil
        }
        return payload
    }

    func runBackground(_ tool: String, _ params: [String: Any], activity: String,
                       done: @escaping (NativeStudioDelegate, [String: Any]) -> Void) {
        guard !insideAppBundle(scenePath), !insideAppBundle(projectPath) else { showError(V("Bundled projects are read-only")); return }
        guard !isProcessing else { showError(V("A task is running")); return }
        let job = command
        isProcessing = true
        mapPopup.isEnabled = false
        notify(activity + "…")
        DispatchQueue.global(qos: .userInitiated).async { [weak self] in
            let response = job.run(tool, params)
            DispatchQueue.main.async { [weak self] in
                guard let self else { return }
                self.isProcessing = false
                self.mapPopup.isEnabled = true
                self.review.syncStatus()
                self.sources.syncStatus()
                guard job.scene == self.scenePath else { return }
                guard let payload = self.result(response) else {
                    if tool == "scene.propose" { self.review.showFailure(self.statusLabel.stringValue) }
                    if ["model.adopt","model.reimport"].contains(tool) { self.sources.showFailure(self.statusLabel.stringValue) }
                    return
                }
                done(self, payload)
            }
        }
    }

    func notify(_ text: String) {
        statusLabel.stringValue = text
        statusLabel.toolTip = text
        statusLabel.textColor = .secondaryLabelColor
    }

    func showError(_ text: String) {
        notify(text)
        statusLabel.textColor = .systemOrange
    }

    func switchProject(project: String, scene: String) {
        cancelMove()
        showTab(0)
        review.close()
        sources.close()
        selectedIds.removeAll()
        doc = [:]
        inspectorDirty = false
        inspectorStale = false
        beforePlay = nil
        entitySearchField.stringValue = ""
        projectPath = project
        scenePath = scene
        ResourcePaths.activeProjectManifest = projectPath
        let library = jsonStr(readJSONDict(project)?["library"], "ArtLibrary")
        let local = URL(fileURLWithPath: project).deletingLastPathComponent().appendingPathComponent(library)
        ResourcePaths.activeLibraryRoot = FileManager.default.fileExists(atPath: local.path) ? local.path : ResourcePaths.engineRoot + "/ArtLibrary"
        viewport?.loadScene(path: scenePath, playMode: false)
        onSearchAssets()
    }

    func syncCameraMenu() {
        guard let mv = viewport else { return }
        let idx = mv.sim.world.cameras.firstIndex { $0.id == mv.editorCam.id }
        mv.cameraIndex = idx ?? -1
        cameraPopup.selectItem(at: idx ?? -1)
        if idx == nil {
            if cameraPopup.numberOfItems == mv.sim.world.cameras.count { cameraPopup.addItem(withTitle: V("Free View")) }
            cameraPopup.selectItem(at: mv.sim.world.cameras.count)
        } else if cameraPopup.numberOfItems > mv.sim.world.cameras.count {
            cameraPopup.removeItem(at: mv.sim.world.cameras.count)
        }
    }

    func refreshFromDoc(_ d: [String: Any]) {
        let incoming = jsonInt(d["revision"])
        let external = !programmaticReload && (doc.isEmpty || revision != incoming)
        if external {
            // Follow the revision restored by a revert instead of undoing the
            // previous undo. New edits and external writes invalidate redo.
            let history = d["history"] as? [[String: Any]] ?? []
            var cursor = incoming
            var trail: [Int] = []
            while cursor > 0 && history.indices.contains(cursor - 1) {
                let receipt = history[cursor - 1]["receipt"] as? [String: Any] ?? [:]
                if let restored = receipt["restores_revision"] as? Int, restored < cursor, restored >= 0 {
                    cursor = restored
                } else {
                    cursor -= 1
                    trail.append(cursor)
                }
            }
            undoStack = Array(trail.reversed())
            redoStack = []
        }
        doc = d
        revLabel.stringValue = "rev \(revision)"
        window?.title = "Venus Engine 3.0 · \(jsonStr(d["name"], V("Untitled")))"
        playToggleBtn.title = viewport?.playMode == true ? V("■ Stop") : V("▶ Play")
        cameraPopup.removeAllItems()
        for c in (viewport?.sim.world.cameras ?? []) {
            cameraPopup.addItem(withTitle: "\(c.name) [\(c.id)]")
        }
        syncCameraMenu()
        entityIndex.removeAll(keepingCapacity: true)
        for e in allEntities { entityIndex[jsonStr(e["id"])] = e }
        if external && inspectorDirty { inspectorStale = true }
        onFilterEntities()
        if landscape.active { landscape.refresh() }
        review.syncStatus()
        if inspectorStale { showError(V("Scene changed externally. Edits preserved. Reload properties before editing.")) }
        if let error = viewport?.sim.world.modelLoadErrors.first { showError(V("Failed to load model ") + error) }
    }

    @discardableResult
    func mutate(_ tool: String, _ args: [String: Any], message: String,
                select: [String]? = nil, historyStep: Int = 0, base: Int? = nil) -> Bool {
        guard !insideAppBundle(scenePath), !insideAppBundle(projectPath) else { showError(V("Bundled projects are read-only")); return false }
        guard let mv = viewport, !mv.playMode else { showError(V("Stop playing to edit")); return false }
        guard !inspectorStale else { showError(V("Reload properties before editing")); return false }
        var params = args
        let previous = base ?? revision
        params["base_revision"] = previous
        params["request_id"] = "studio-" + UUID().uuidString
        guard let receipt = result(api(tool, params)) else { return false }

        // An external AI may write again between our receipt and disk reload.
        let savedRevision = jsonInt(receipt["revision"])
        let latest = readJSONDict(scenePath)
        let didAdvance = latest == nil || jsonInt(latest?["revision"]) != savedRevision
        let camera = mv.editorCam
        inspectorDirty = false
        if let ids = select {
            entitySearchField.stringValue = ""
            selectedIds = ids
            showTab(0)
        }
        if historyStep < 0 {
            _ = undoStack.popLast()
            redoStack.append(previous)
        } else {
            if historyStep > 0 { _ = redoStack.popLast() } else { redoStack.removeAll() }
            undoStack.append(previous)
        }
        programmaticReload = !didAdvance
        mv.loadScene(path: scenePath, playMode: false)
        programmaticReload = false
        mv.setEditorCamera(camera)
        syncCameraMenu()
        if select != nil, let row = entityTable.selectedRowIndexes.first { entityTable.scrollRowToVisible(row) }
        if let error = mv.sim.world.modelLoadErrors.first { showError(V("Failed to load model ") + error) }
        else { notify("\(message) · rev \(savedRevision)" + (didAdvance ? V(" · Updated externally to rev {0}", revision) : "")) }
        return true
    }

    @discardableResult
    func apply(_ operations: [[String: Any]], message: String, select: [String]? = nil, base: Int? = nil) -> Bool {
        guard !operations.isEmpty else { notify(V("Nothing to save")); return false }
        guard operations.count <= 256 else { showError(V("Select fewer items. Limit 256 changes per edit.")); return false }
        if let v=viewport,v.sim.journeySource != nil,v.sim.floor24 != 0 {
            return mutate("world.patch",["operations":operations,"layer":v.sim.floor24],message:message,select:select,base:base)
        }
        return mutate("scene.apply", ["operations": operations], message: message, select: select, base: base)
    }

    @objc func onUndo() {
        guard let target = undoStack.last else { notify(V("At initial revision")); return }
        mutate("scene.revert", ["to_revision": target], message: V("Reverted to rev {0}", target), historyStep: -1)
    }

    @objc func onRedo() {
        guard let target = redoStack.last else { notify(V("Nothing to redo")); return }
        mutate("scene.revert", ["to_revision": target], message: V("Restored rev {0}", target), historyStep: 1)
    }

    func installMenus() {
        let bar = NSMenu()
        func menu(_ title: String) -> NSMenu {
            let item = bar.addItem(withTitle: title, action: nil, keyEquivalent: "")
            let m = NSMenu(title: title)
            item.submenu = m
            return m
        }
        let app = menu("Venus Engine")
        app.addItem(withTitle: V("Quit Venus Engine"), action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
        let file = menu(V("Project"))
        file.addItem(withTitle: V("Open Project…"), action: #selector(onOpenProject), keyEquivalent: "o").target = self
        file.addItem(withTitle: V("Save Properties"), action: #selector(onSaveInspector), keyEquivalent: "s").target = self
        file.addItem(withTitle: V("Import GLB or Blender…"), action: #selector(onImport), keyEquivalent: "i").target = self
        file.addItem(withTitle: V("Copy AI / MCP Configuration"), action: #selector(onCopyMCP), keyEquivalent: "").target = self
        file.addItem(withTitle: V("Model Sources and Versions…"), action: #selector(showSources), keyEquivalent: "").target = self
        file.addItem(withTitle: V("Review AI Proposals…"), action: #selector(showReview), keyEquivalent: "r").target = self
        file.addItem(withTitle: V("Project and Spatial Audit…"), action: #selector(onAudit), keyEquivalent: "").target = self
        file.addItem(withTitle: V("Export Standalone Game…"), action: #selector(onExportGame), keyEquivalent: "").target = self
        file.addItem(.separator())
        file.addItem(withTitle: V("Close Window"), action: #selector(NSWindow.performClose(_:)), keyEquivalent: "w")
        let world=menu(V("World"))
        world.addItem(withTitle:V("New Multi-Region World…"),action:#selector(newAtlas30),keyEquivalent:"").target=self
        world.addItem(withTitle:V("Edit Region Map…"),action:#selector(editAtlas30),keyEquivalent:"").target=self
        world.addItem(withTitle:V("Export Region Blueprint…"),action:#selector(saveAtlas30),keyEquivalent:"").target=self
        world.addItem(.separator())
        world.addItem(withTitle:V("New Expedition…"),action:#selector(newAdventure24),keyEquivalent:"").target=self
        world.addItem(withTitle:V("New Branching Story…"),action:#selector(newStory25),keyEquivalent:"").target=self
        world.addItem(withTitle:V("Inspect Quests and Endings…"),action:#selector(inspectStory25),keyEquivalent:"").target=self
        world.addItem(withTitle:V("Edit Story Endings…"),action:#selector(editStory25),keyEquivalent:"").target=self
        world.addItem(withTitle:V("Verify Adventure…"),action:#selector(rehearse24),keyEquivalent:"").target=self
        world.addItem(withTitle:V("Change Floor…"),action:#selector(selectFloor24),keyEquivalent:"").target=self
        world.addItem(withTitle:V("Align Model Sockets…"),action:#selector(snap24),keyEquivalent:"").target=self
        world.addItem(.separator())
        world.addItem(withTitle:V("Creation and Partitions…"),action:#selector(showCreation),keyEquivalent:"j").target=self
        world.addItem(withTitle:V("Copy as Partitioned World…"),action:#selector(upgradeWorld),keyEquivalent:"").target=self
        let edit = menu(V("Edit"))
        edit.addItem(withTitle: V("Undo Scene Revision"), action: #selector(onUndo), keyEquivalent: "z").target = self
        edit.addItem(withTitle: V("Redo Scene Revision"), action: #selector(onRedo), keyEquivalent: "Z").target = self
        edit.addItem(.separator())
        for (label, action, key) in [(V("Cut"), "cut:", "x"), (V("Copy"), "copy:", "c"), (V("Paste"), "paste:", "v"), (V("Select All"), "selectAll:", "a")] {
            edit.addItem(withTitle: label, action: Selector(action), keyEquivalent: key)
        }
        edit.addItem(.separator())
        edit.addItem(withTitle: V("Duplicate Entity"), action: #selector(onDuplicate), keyEquivalent: "d").target = self
        edit.addItem(withTitle: V("Focus Selection"), action: #selector(onFocus), keyEquivalent: "f").target = self
        edit.addItem(withTitle: V("Save Camera"), action: #selector(saveCamera), keyEquivalent: "k").target = self
        installLanguages(menu(V("Language")))
        NSApp.mainMenu = bar
    }

    // Use an argument vector so projects with whitespace and quotes stay intact.
    func mcpConfiguration() -> [String: Any] {
        let app = ProcessInfo.processInfo.environment["VENUS_APP_PATH"]
        let command = app.map { $0 + "/Contents/MacOS/Venus" } ?? pythonPath
        let args = [app == nil ? cliPath : "--cli", "--project", projectPath, "mcp"]
        return ["mcpServers": ["venus": ["command": command, "args": args] as [String: Any]]]
    }

    @objc func onCopyMCP() {
        guard let data = try? JSONSerialization.data(withJSONObject: mcpConfiguration(),
                   options: [.prettyPrinted, .sortedKeys, .withoutEscapingSlashes]),
              let text = String(data: data, encoding: .utf8) else { showError(V("Unable to create MCP configuration")); return }
        let board = NSPasteboard.general
        board.clearContents()
        if board.setString(text, forType: .string) {
            notify(V("Copied project configuration for a local MCP client"))
        } else { showError(V("Could not write clipboard")) }
    }

    @objc func onAudit() {
        runBackground("project.audit", ["spatial": true], activity: V("Checking dependencies and layout")) { studio, report in
            let metrics = report["metrics"] as? [String: Any] ?? [:]
            let errors = report["errors"] as? [[String: Any]] ?? []
            let warnings = report["warnings"] as? [[String: Any]] ?? []
            let panel = NSAlert()
            panel.messageText = V("Project Audit · rev {0}", jsonInt(report["revision"]))
            var lines = [
                V("{0} errors, {1} warnings", errors.count, warnings.count),
                V("{0} entities   {1} lights   {2} triangles", jsonInt(metrics["entities"]), jsonInt(metrics["lights"]), jsonInt(metrics["model_triangles"])),
                String(format: V("%d dependencies, %.2f MiB"), jsonInt(metrics["dependency_count"]), Double(jsonInt(metrics["dependency_bytes"])) / 1048576)
            ]
            if metrics["intersections"] != nil {
                lines.append(V("{0} overlaps   {1} floating   {2} buried", jsonInt(metrics["intersections"]), jsonInt(metrics["floating"]), jsonInt(metrics["sunk"])))
                lines.append(V("Bounding boxes can overlap in assemblies and nested objects."))
            }
            for issue in (errors + warnings).prefix(5) {
                lines.append(jsonStr(issue["code"]) + "  " + jsonStr(issue["message"], jsonStr(issue["entity"])))
            }
            panel.informativeText = lines.joined(separator: "\n")
            panel.addButton(withTitle: V("Close"))
            panel.addButton(withTitle: V("Copy JSON"))
            studio.notify(V("Audit done · {0} errors, {1} warnings", errors.count, warnings.count))
            if panel.runModal() == .alertSecondButtonReturn {
                NSPasteboard.general.clearContents()
                NSPasteboard.general.setString(stringifyJSON(report), forType: .string)
            }
        }
    }

    @objc func onOpenProject() {
        guard !isProcessing else { showError(V("Wait for the current task")); return }
        let picker = NSOpenPanel()
        picker.title = V("Choose a folder or Venus.venus file")
        picker.canChooseDirectories = true
        picker.allowedContentTypes = [UTType(filenameExtension: "venus") ?? .data]
        guard picker.runModal() == .OK, var url = picker.url else { return }
        if url.hasDirectoryPath { url.appendPathComponent("Venus.venus") }
        _ = openProject(at: url.path)
    }

    func insideAppBundle(_ path: String) -> Bool {
        let components = URL(fileURLWithPath: path).resolvingSymlinksInPath().pathComponents
        return zip(components, components.dropFirst()).contains { first, second in
            first.lowercased().hasSuffix(".app") && second == "Contents"
        }
    }

    func openProject(at path: String) -> Bool {
        guard !insideAppBundle(path) else { showError(V("Bundled resources cannot be edited")); return false }
        guard let payload = result(api("project.open", ["project": path])),
              let manifest = payload["project"] as? String, let scene = payload["source"] as? String else { return false }
        guard !insideAppBundle(scene), !insideAppBundle(manifest) else { showError(V("Bundled projects are read-only")); return false }
        let probe = StudioCommand(python: pythonPath, cli: cliPath, project: manifest, scene: scene)
        guard result(probe.run("project.describe", [:])) != nil else { return false }
        if inspectorDirty {
            let dialog = NSAlert()
            dialog.messageText = V("Discard unsaved edits and switch projects?")
            dialog.addButton(withTitle: V("Cancel"))
            dialog.addButton(withTitle: V("Switch"))
            guard dialog.runModal() == .alertSecondButtonReturn else { return false }
        }
        switchProject(project: manifest, scene: scene)
        populateMapChoices()
        notify(V("Opened {0}", manifest))
        if smokeOut == nil, let settings = ProcessInfo.processInfo.environment["VENUS_SETTINGS_DIR"] {
            let folder = URL(fileURLWithPath: settings, isDirectory: true)
            do {
                try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
                try manifest.write(to: folder.appendingPathComponent("LastProject.txt"), atomically: true, encoding: .utf8)
            } catch { showError(V("Opened project. Failed to save recent project ") + error.localizedDescription) }
        }
        if let error = viewport?.sim.world.modelLoadErrors.first { showError(V("Failed to load model ") + error) }
        return true
    }

    @objc func saveCamera() {
        guard let camera = viewport?.editorCam else { return }
        var op = camera.toDict()
        op["id"] = "camera.studio." + UUID().uuidString.prefix(8)
        op["name"] = V("Camera {0}", cameraPopup.numberOfItems + 1)
        op["op"] = "camera_set"
        if apply([op], message: V("Camera saved")), let idx = viewport?.sim.world.cameras.firstIndex(where: { $0.id == jsonStr(op["id"]) }) {
            cameraPopup.selectItem(at: idx)
            onCameraChanged()
        }
    }
}

extension NativeStudioDelegate {
    var selectedModel: String? {
        guard selectedIds.count == 1, let binding = entityIndex[selectedId]?["asset"] as? [String: Any],
              jsonStr(binding["category"]) == "model" else { return nil }
        return binding["id"] as? String
    }

    var placement: [Double] {
        let center = viewport?.editorCam.target ?? .zero
        return [Double(center.x), Double(center.z)]
    }

    func placeAsset(_ asset: String, point: [Double]? = nil, base: Int? = nil, provenance: [String:Any] = [:]) {
        let id = "studio.asset." + UUID().uuidString.prefix(12)
        var args: [String: Any] = ["asset": asset, "id": id, "at_xz": point ?? placement]
        if asset.hasPrefix("model.") {
            args["collision"] = "auto"
            if let source = provenance["source_id"] as? String {
                args["source_id"] = source
                args["version"] = provenance["version"]
            }
        }
        if mutate("asset.place", args, message: V("Model placed"), select: [id], base: base) { onFocus() }
    }

    @objc func onImport() { importModel(replace: false) }
    @objc func onReplace() { importModel(replace: true) }

    func importModel(replace: Bool) {
        guard viewport?.playMode == false else { showError(V("Stop playing first")); return }
        if replace && selectedModel == nil { showError(V("Select a project model to replace")); return }
        let target = replace ? selectedId : nil
        let base = revision
        let picker = NSOpenPanel()
        picker.title = replace ? V("Replace model and keep ID, transform and components") : V("Import at View Center")
        picker.allowedContentTypes = ["glb", "blend"].compactMap { UTType(filenameExtension: $0) }
        guard picker.runModal() == .OK, let url = picker.url else { return }
        let tool = url.pathExtension.lowercased() == "blend" ? "blender.import" : "model.import"
        buildModel(tool, ["path": url.path], base: base, replacing: target)
    }

    func buildModel(_ tool: String, _ args: [String: Any], base: Int, replacing target: String? = nil) {
        let point = placement
        runBackground(tool, args, activity: V("Processing model")) { studio, payload in
            guard let asset = payload["asset"] as? String else { studio.showError(V("Missing model ID")); return }
            guard studio.revision == base, studio.viewport?.playMode == false, !studio.inspectorDirty else {
                studio.showError(V("Scene changed. Model imported without placing. Import again ") + asset)
                return
            }
            if let target {
                _ = studio.replaceWithSource(payload, id: target, base: base)
            } else {
                studio.placeAsset(asset, point: point, base: base, provenance: payload)
            }
        }
    }

    @objc func onBlender() {
        guard let asset = selectedModel else { showError(V("Select an imported project model")); return }
        guard let info = result(api("model.source",["id":selectedId])) else { return }
        if let source = info["blend"] as? String {
            if NSWorkspace.shared.open(URL(fileURLWithPath: source)) {
                notify(V("Opened source") + " " + source + V("· Reimport saved edits from Model Sources"))
            } else { showError(V("Cannot open Blender file ") + source) }
            return
        }
        guard !jsonBool(info["locked"]), !inspectorDirty, viewport?.playMode == false else {
            showError(V("Stop playing, save and unlock version")); return
        }
        let prompt = NSAlert()
        prompt.messageText = V("Create a Blender source?")
        prompt.informativeText = V("No .blend found. Generate one from the GLB and link this instance. Other references stay unchanged.")
        prompt.addButton(withTitle:V("Create and Link"))
        prompt.addButton(withTitle:V("Cancel"))
        let target = selectedId, previous = revision
        guard prompt.runModal() == .alertFirstButtonReturn else { return }
        runBackground("blender.export", ["asset": asset], activity: V("Converting to Blender")) { studio, payload in
            guard let path = payload["blend"] as? String, URL(fileURLWithPath: path).pathExtension == "blend" else {
                studio.showError(V("Missing Blender file"))
                return
            }
            guard !studio.inspectorDirty, studio.selectedId == target, studio.revision == previous else {
                studio.showError(V("Blender copy created. Scene changed. Copy remains unlinked ") + path); return
            }
            guard studio.replaceWithSource(payload,id:target,base:previous) else { return }
            if NSWorkspace.shared.open(URL(fileURLWithPath: path)) {
                studio.notify(V("Opened {0} · Reimport saved edits from Model Sources", path))
            } else {
                NSWorkspace.shared.activateFileViewerSelecting([URL(fileURLWithPath: path)])
                studio.notify(V("Exported ") + path)
            }
        }
    }

    @objc func onCreate() {
        let index = toolPopup.indexOfSelectedItem
        guard index > 0 else { return }
        defer { toolPopup.selectItem(at: 0) }
        guard viewport?.playMode == false else { showError(V("Stop playing first")); return }
        let title = toolPopup.titleOfSelectedItem ?? V("New Object")
        if index == 10 { saveCamera(); return }
        if index == 11 { makeArch(); return }
        let id = "studio.object." + UUID().uuidString.prefix(10)
        var op: [String: Any] = ["id": id, "name": title, "at_xz": placement]
        switch index {
        case 1...6:
            op["op"] = "add_primitive"
            op["shape"] = ["box","sphere","cylinder","capsule","plane","ramp"][index - 1]
        case 7,8:
            op["op"] = "add_light"
            op["light_type"] = index == 7 ? "omni" : "spot"
            op.removeValue(forKey: "at_xz")
            let t = viewport?.editorCam.target ?? .zero
            let y = viewport?.sim.world.surfaceHeight(t.x, t.z) ?? 0
            op["at_xyz"] = [Double(t.x), Double(y + 3), Double(t.z)]
        case 9:
            op["op"] = "add_crate"
        default: return
        }
        apply([op], message: V("Created at center ") + title, select: [id])
    }

    private func makeArch() {
        let dialog = NSAlert()
        dialog.messageText = V("Parametric Stone Arch")
        dialog.informativeText = V("Enter opening, height, width and depth in meters. Blender generates an editable model.")
        let container = NSView(frame: NSRect(x: 0, y: 0, width: 252, height: 112))
        var fields: [NSTextField] = []
        for (i, label) in [V("Opening"), V("Height"), V("Width"), V("Depth")].enumerated() {
            let y = 85 - i * 28
            let l = NSTextField(labelWithString: label)
            l.frame = NSRect(x: 0, y: y, width: 96, height: 22)
            container.addSubview(l)
            let f = NSTextField(frame: NSRect(x: 100, y: y, width: 152, height: 23))
            f.stringValue = ["2.4", "2.2", "0.6", "0.7"][i]
            container.addSubview(f)
            fields.append(f)
        }
        dialog.accessoryView = container
        dialog.addButton(withTitle: V("Generate and Place"))
        dialog.addButton(withTitle: V("Cancel"))
        guard dialog.runModal() == .alertFirstButtonReturn else { return }
        let dims = fields.compactMap { Double($0.stringValue) }
        guard dims.count == 4 && dims.allSatisfy({ $0.isFinite && (0.15...40.0).contains($0) }) else {
            showError(V("Dimensions must be 0.15–40 m")); return
        }
        let (w, h, s, d) = (dims[0], dims[1], dims[2], dims[3])
        let parts: [[String: Any]] = [
            ["shape": "box", "size_m": [s,h,d], "at_xyz": [-(w+s)/2,h/2,0],
             "bevel_m": 0.035, "array": ["count": 2, "step_m": [w+s,0,0]], "material": ["base_color": "#A89B7C"]],
            ["shape": "arch", "inner_radius_m": w/2, "radius_m": w/2+s, "depth_m": d, "at_xyz": [0,h,0],
             "bevel_m": 0.025, "material": ["base_color": "#D2C195"]]
        ]
        buildModel("model.generate", ["name": V("Stone Arch"), "parts": parts], base: revision)
    }
}
