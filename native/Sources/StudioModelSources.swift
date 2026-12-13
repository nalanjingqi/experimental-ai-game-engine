import AppKit

extension NativeStudioDelegate {
    @objc func showSources() { sources.open() }

    func placeSource(_ item: [String:Any]) {
        let model = jsonStr(item["id"])
        let ids = item["source_ids"] as? [String] ?? []
        guard ids.count > 1 else { placeAsset(model, provenance:item); return }
        let dialog = NSAlert()
        dialog.messageText = V("Choose Model Source")
        dialog.informativeText = V("This runtime model has multiple sources. Choose one to track.")
        let picker = NSPopUpButton(frame:NSRect(x:0,y:0,width:420,height:26),pullsDown:false)
        let manifest = result(api("model.sources",["include_unused":true]))?["items"] as? [[String:Any]] ?? []
        for (i,id) in ids.enumerated() {
            let entry = manifest.first { jsonStr($0["source_id"]) == id }
            picker.addItem(withTitle:"\(i+1) · " + jsonStr(entry?["path"],id))
        }
        dialog.accessoryView = picker
        dialog.addButton(withTitle:V("Place"))
        dialog.addButton(withTitle:V("Cancel"))
        guard dialog.runModal() == .alertFirstButtonReturn, ids.indices.contains(picker.indexOfSelectedItem) else { return }
        placeAsset(model,provenance:["source_id":ids[picker.indexOfSelectedItem]])
    }

    func replaceWithSource(_ result: [String:Any], id: String, scope: String = "selected", base: Int) -> Bool {
        guard let asset = result["asset"] as? String else { showError(V("No model versions available")); return false }
        var op: [String:Any] = ["op":"replace_model","id":id,"asset":asset,"scope":scope]
        op["source_id"] = result["source_id"]
        op["version"] = result["version"]
        return apply([op],message:scope == "selected" ? V("Instance replaced") : V("Unlocked instances updated"),select:[id],base:base)
    }
}

final class StudioModelSources: NSObject {
    unowned let editor: NativeStudioDelegate
    init(_ editor: NativeStudioDelegate) { self.editor = editor }
    private(set) var panel: StudioPanel?
    private(set) var source: [String:Any] = [:]
    private var entityID = ""
    private var base = -1
    private var title: NSTextField!
    private var status: NSTextField!
    private var link: NSTextField!
    private var origin: NSTextField!
    private var stats: NSTextField!
    private var tips: NSTextField!
    let versions = NSPopUpButton()
    let scope = NSPopUpButton()
    private(set) var lockButton: NSButton!
    private(set) var reimportButton: NSButton!
    private(set) var versionButton: NSButton!
    private var replaceButton: NSButton!
    private var adoptButton: NSButton!
    private var blenderButton: NSButton!
    private var versionsList: [[String:Any]] { source["versions"] as? [[String:Any]] ?? [] }
    private var locked: Bool { jsonBool(source["locked"]) }
    private var batch: Bool { scope.indexOfSelectedItem == 1 }
    private var selectedScope: String { batch ? "unlocked" : "selected" }
    private var current: Bool {
        editor.revision == base && editor.selectedId == entityID && editor.selectedModel != nil &&
            !editor.inspectorDirty && !editor.isProcessing && editor.viewport?.playMode == false
    }

    private func setup() {
        let p = StudioPanel(V("Model Sources"),width:552,height:384)
        panel = p
        title = p.label("",16,18,406,bold:true)
        p.button(V("Refresh Sources"),430,11,107,target:self,action:#selector(open))
        status = p.label("",16,47,520,bold:true)
        link = p.label("",16,75,520)
        link.isSelectable = true
        link.lineBreakMode = .byTruncatingMiddle
        origin = p.label("",16,99,520)
        stats = p.label("",16,123,520)
        blenderButton = p.button(V("Edit in Blender"),12,151,152,target:self,action:#selector(editSource))
        replaceButton = p.button(V("Relink File…"),168,151,146,target:self,action:#selector(relink))
        lockButton = p.button(V("Lock Instance"),325,151,213,target:self,action:#selector(toggleLock))
        _ = p.label(V("Scope"),16,201,82,bold:true)
        scope.addItems(withTitles:[V("This instance"),V("All unlocked instances")])
        scope.target = self; scope.action = #selector(syncStatus)
        p.place(scope,95,194,278,28)
        reimportButton = p.button(V("Reimport"),376,194,162,target:self,action:#selector(reimportSource))
        _ = p.label(V("Versions"),16,240,82,bold:true)
        adoptButton = p.button(V("Find Legacy Blender Sources…"),95,233,443,target:self,action:#selector(adopt))
        p.place(versions,95,233,278,28)
        versionButton = p.button(V("Use Version"),376,233,162,target:self,action:#selector(useVersion))
        tips = p.place(NSTextField(wrappingLabelWithString:""),16,277,520,42)
        tips.font = .systemFont(ofSize:12)
        let instructions = p.place(NSTextField(wrappingLabelWithString:V("Reimport reads saved files. Relink creates an independent source. Lock pins the runtime version while the shared source stays editable.")),16,329,520,49)
        instructions.font = .systemFont(ofSize:11)
        instructions.textColor = .secondaryLabelColor
    }

    func close() {
        panel?.orderOut(nil)
        source = [:]
        entityID = ""
    }

    @objc func open() {
        guard editor.selectedModel != nil, editor.viewport?.playMode == false else {
            editor.showError(V("Select a placed project model"))
            return
        }
        if panel == nil { setup() }
        if entityID != editor.selectedId { scope.selectItem(at:0) }
        entityID = editor.selectedId
        base = editor.revision
        guard let info = editor.result(editor.api("model.source",["id":entityID])) else { close(); return }
        source = info
        title.stringValue = jsonStr(source["name"],entityID) + "  ·  " + entityID
        title.toolTip = title.stringValue
        let labels = ["legacy":V("Legacy model without a linked source"),"clean":V("Synced"),"modified":V("Source modified"),
                      "missing":V("Source missing"),"invalid":V("Source validation failed")]
        let name = jsonStr(source["status"])
        status.stringValue = V("{0} · Instance v{1} · Latest v{2} · {3}", labels[name] ?? name, jsonInt(source["version"],1), jsonInt(source["latest_version"],1), locked ? V("Locked") : V("Not locked"))
        status.textColor = name == "clean" && !jsonBool(info["outdated"]) ? .systemGreen : .systemOrange
        link.stringValue = jsonStr(info["path"],jsonStr(info["asset"]))
        link.toolTip = link.stringValue
        origin.stringValue = V("Source {0} · Rights {1} · {2}", jsonStr(info["origin"],V("Unrecorded")), jsonStr(info["rights"],"unverified"), jsonStr(info["blender_version"]))
        stats.stringValue = V("References {0} · Locked {1} · {2}", jsonInt(info["references"]), jsonInt(info["locked_count"]), jsonStr(info["source_id"],V("Unregistered")))
        stats.toolTip = stats.stringValue + "\n" + jsonStr(info["logical_id"])
        versions.removeAllItems()
        for row in versionsList {
            versions.addItem(withTitle: "v\(jsonInt(row["version"]))    " + jsonStr(row["asset"]).prefix(24))
        }
        if versions.numberOfItems > 0 { versions.selectItem(at:versions.numberOfItems-1) }
        adoptButton.isHidden = name != "legacy"
        versions.isHidden = !adoptButton.isHidden
        versionButton.isHidden = !adoptButton.isHidden
        lockButton.title = locked ? V("Unlock Version") : V("Lock Version")
        syncStatus()
        panel?.makeKeyAndOrderFront(nil)
    }

    @objc func syncStatus() {
        guard panel != nil else { return }
        let writable = current && (batch ? jsonInt(source["references"]) > jsonInt(source["locked_count"]) : !locked)
        let hasFile = ["clean","modified"].contains(jsonStr(source["status"]))
        let count = jsonInt(source["references"]) - jsonInt(source["locked_count"])
        adoptButton.isEnabled = current && !locked
        lockButton.isEnabled = current
        replaceButton.isEnabled = current && !locked
        blenderButton.isEnabled = current && (source["blend"] != nil || !locked)
        reimportButton.isEnabled = writable && hasFile
        versionButton.isEnabled = writable && versions.numberOfItems > 0
        tips.stringValue = !current ? V("Scene, selection or task changed. Refresh sources.") :
            !writable ? V("Instance locked. Unlock or select another instance.") :
            !hasFile ? V("Source unavailable. Relink a file or create a Blender copy from the GLB.") :
            batch ? V("Update up to {0} references in one revision. Locked versions stay pinned.", count) :
            V("Only update {0}. Preserve ID, hierarchy and gameplay.", entityID)
    }

    @objc private func editSource() {
        guard current else { syncStatus(); return }
        panel?.orderOut(nil)
        editor.onBlender()
    }

    @objc private func relink() {
        guard current && !locked else { syncStatus(); return }
        panel?.orderOut(nil)
        editor.onReplace()
    }

    @objc func toggleLock() {
        guard current else { syncStatus(); return }
        let op: [String:Any] = ["op":"model_lock","id":entityID,"locked":!locked]
        if editor.apply([op],message:locked ? V("Unlocked") : V("Locked"),base:base) { open() }
        else { tips.stringValue = editor.statusLabel.stringValue }
    }

    @objc func useVersion() {
        let idx = versions.indexOfSelectedItem
        guard current, versionsList.indices.contains(idx) else { syncStatus(); return }
        var chosen = versionsList[idx]
        chosen["source_id"] = source["source_id"]
        if editor.replaceWithSource(chosen,id:entityID,scope:selectedScope,base:base) { open() }
        else { tips.stringValue = editor.statusLabel.stringValue }
    }

    func showFailure(_ text: String) {
        guard panel?.isVisible == true else { return }
        tips.stringValue = text
        tips.toolTip = text
    }

    @objc private func adopt() {
        guard current, !locked, let asset = editor.selectedModel else { return }
        guard let result = editor.result(editor.api("model.adopt",["asset":asset,"dry_run":true])) else {
            showFailure(editor.statusLabel.stringValue); return
        }
        let paths = (result["candidates"] as? [[String:Any]] ?? []).compactMap { $0["path"] as? String }
        guard !paths.isEmpty else {
            showFailure(V("No matching Blender source, model and recipe. Relink manually.")); return
        }
        let dialog = NSAlert()
        dialog.messageText = V("Register legacy source and link to this instance?")
        dialog.informativeText = V("Confirm source. The engine will validate it and leave other instances intact.")
        let picker = NSPopUpButton(frame:NSRect(x:0,y:0,width:420,height:28),pullsDown:false)
        picker.addItems(withTitles:paths)
        dialog.accessoryView = picker
        dialog.addButton(withTitle:V("Register and Link"))
        dialog.addButton(withTitle:V("Cancel"))
        guard dialog.runModal() == .alertFirstButtonReturn, current, let path = picker.titleOfSelectedItem else { return }
        let previous = base, target = entityID
        editor.runBackground("model.adopt",["asset":asset,"path":path],activity:V("Validating legacy source")) { owner, result in
            guard !owner.inspectorDirty, owner.revision == previous, owner.selectedId == target else {
                owner.sources.showFailure(V("Source registered. Scene or selection changed, so no instance was linked."))
                return
            }
            if owner.replaceWithSource(result,id:target,base:previous) { owner.sources.open() }
            else { owner.sources.showFailure(owner.statusLabel.stringValue) }
        }
        syncStatus()
    }

    @objc func reimportSource() {
        guard current, let id = source["source_id"] as? String, let sha = source["current_sha256"] as? String else {
            syncStatus(); return
        }
        let target = entityID, previous = base, policy = selectedScope
        editor.runBackground("model.reimport",["source_id":id,"expected_sha256":sha],activity:V("Validating and reimporting model")) { owner, result in
            guard !owner.inspectorDirty, owner.revision == previous, owner.selectedId == target else {
                owner.showError(V("Registered version. Revision or selection changed, so no instance was replaced."))
                return
            }
            if owner.replaceWithSource(result,id:target,scope:policy,base:previous) { owner.sources.open() }
            else { owner.sources.tips.stringValue = owner.statusLabel.stringValue }
        }
        syncStatus()
        if editor.isProcessing { tips.stringValue = V("Reading source and validating model…") }
    }
}
