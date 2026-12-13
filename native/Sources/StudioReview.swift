import AppKit
import simd

final class StudioPanel: NSPanel {
    init(_ name: String, width: Int, height: Int) {
        super.init(contentRect: NSRect(x: 0, y: 0, width: width, height: height),
                   styleMask: [.titled, .closable, .utilityWindow], backing: .buffered, defer: false)
        title = name
        appearance = NSAppearance(named: .darkAqua)
        isReleasedWhenClosed = false
        contentView = StudioInspector(frame: NSRect(x: 0, y: 0, width: width, height: height))
        contentView?.wantsLayer = true
        contentView?.layer?.backgroundColor = NSColor(white:0.14,alpha:1).cgColor
        center()
    }

    @discardableResult
    func place<T: NSView>(_ control: T, _ x: Int, _ y: Int, _ w: Int, _ h: Int = 24) -> T {
        control.frame = NSRect(x:x,y:y,width:w,height:h)
        contentView?.addSubview(control)
        return control
    }

    func label(_ text: String, _ x: Int, _ y: Int, _ w: Int, bold: Bool = false) -> NSTextField {
        let l = place(NSTextField(labelWithString:text), x,y,w,20)
        l.font = .systemFont(ofSize: 12, weight: bold ? .semibold : .regular)
        l.textColor = bold ? .labelColor : .secondaryLabelColor
        l.lineBreakMode = .byTruncatingTail
        return l
    }

    @discardableResult
    func button(_ title: String, _ x: Int, _ y: Int, _ w: Int, target: AnyObject, action: Selector) -> NSButton {
        let b = NSButton(title: title, target: target, action: action)
        b.bezelStyle = .rounded
        b.font = .systemFont(ofSize: 12)
        return place(b, x,y,w,28)
    }
}

extension NativeStudioDelegate {
    @objc func showReview() { review.open() }
}

final class StudioReview: NSObject, NSTableViewDataSource, NSTableViewDelegate {
    unowned let editor: NativeStudioDelegate
    init(_ editor: NativeStudioDelegate) { self.editor = editor }

    private(set) var panel: StudioPanel?
    private let picker = NSPopUpButton()
    let camera = NSPopUpButton()
    let before = NSImageView(), after = NSImageView()
    let table = NSTableView()
    private let details = NSTextView()
    private var captions: [NSTextField] = []
    private var title: NSTextField!
    private var counts: NSTextField!
    private var state: NSTextField!
    private var routes: NSTextField!
    private var hashLabel: NSTextField!
    private(set) var acceptButton: NSButton!
    private(set) var rejectButton: NSButton!
    private(set) var refreshButton: NSButton!
    private var proposals: [[String: Any]] = []
    private(set) var selected: [String: Any] = [:]
    private var changes: [[String: Any]] { selected["changes"] as? [[String: Any]] ?? [] }
    private var views: [[String: Any]] { selected["views"] as? [[String: Any]] ?? [] }
    var proposalID: String { jsonStr(selected["proposal_id"]) }
    private var status: String { jsonStr(selected["status"]) }
    private var base: Int { jsonInt(selected["base_revision"]) }
    private let names = ["pending":V("In Review"),"stale":V("Base conflict"),"accepted":V("Accepted"),"rejected":V("Rejected"),"failed":V("Not passed")]

    private func setup() {
        let p = StudioPanel(V("AI Review"), width: 922, height: 614)
        panel = p
        p.place(picker, 12, 10, 531, 27)
        picker.target = self; picker.action = #selector(selectProposal)
        p.button(V("Refresh List"), 546, 10, 87, target: self, action: #selector(reload))
        p.place(camera, 642, 10, 267, 27)
        camera.target = self; camera.action = #selector(changeCamera)
        title = p.label("", 16, 47, 440, bold: true)
        state = p.label("", 462, 47, 446, bold: true)
        state.alignment = .right
        for (i,v) in [before,after].enumerated() {
            p.place(v,16 + i*450, 71,440,225)
            v.wantsLayer = true
            v.layer?.backgroundColor = NSColor.black.cgColor
            v.imageScaling = .scaleProportionallyUpOrDown
            captions.append(p.label("",16 + i*450,302,440,bold:true))
        }
        let scroll = p.place(NSScrollView(),16,330,440,161)
        scroll.hasVerticalScroller = true
        table.frame = scroll.bounds
        table.rowHeight = 24
        table.headerView = nil
        table.columnAutoresizingStyle = .uniformColumnAutoresizingStyle
        let column = NSTableColumn(identifier: NSUserInterfaceItemIdentifier("change"))
        column.width = 415
        table.addTableColumn(column)
        table.dataSource = self; table.delegate = self
        table.target = self; table.action = #selector(locate)
        scroll.documentView = table

        let diff = p.place(NSScrollView(),466,330,440,161)
        diff.hasVerticalScroller = true
        details.frame = diff.bounds
        details.autoresizingMask = [.width]
        details.isEditable = false
        details.isVerticallyResizable = true
        details.textContainer?.widthTracksTextView = true
        details.font = .monospacedSystemFont(ofSize: 11, weight: .regular)
        details.textContainerInset = NSSize(width: 6,height: 6)
        diff.documentView = details
        counts = p.label("",16,499,890,bold:true)
        routes = p.label("",16,523,890)
        hashLabel = p.label("",16,547,890)
        p.button(V("Locate"), 12,573,91,target:self,action:#selector(locate))
        p.button(V("Copy Report"), 107,573,91,target:self,action:#selector(copyReport))
        refreshButton = p.button(V("Preview Latest"), 469,573,182,target:self,action:#selector(regenerate))
        rejectButton = p.button(V("Reject"),655,573,88,target:self,action:#selector(reject))
        acceptButton = p.button(V("Accept Changes"),747,573,164,target:self,action:#selector(accept))
        acceptButton.bezelColor = .controlAccentColor
    }

    func close() {
        panel?.orderOut(nil)
        selected = [:]
        proposals.removeAll()
        before.image = nil; after.image = nil
    }

    func open(id: String = "") {
        guard editor.viewport?.playMode == false else { editor.showError(V("Stop playing before review")); return }
        if panel == nil { setup() }
        panel?.makeKeyAndOrderFront(nil)
        guard let list = editor.result(editor.api("scene.proposals", ["limit":100])) else { fail(); return }
        proposals = list["items"] as? [[String: Any]] ?? []
        picker.removeAllItems()
        for (i,p) in proposals.enumerated() {
            let label = names[jsonStr(p["status"])] ?? V("Unknown")
            picker.addItem(withTitle: "\(i+1) · \(label) · \(jsonStr(p["title"],V("Scene Edit")))  r\(jsonInt(p["base_revision"]))")
        }
        if let index = proposals.firstIndex(where: { jsonStr($0["proposal_id"]) == id }) { picker.selectItem(at:index) }
        selectProposal()
    }

    @objc func reload() { open(id: proposalID) }

    private func fail() {
        display([:])
        state.stringValue = editor.statusLabel.stringValue
        state.textColor = .systemOrange
    }

    @objc func selectProposal() {
        let i = picker.indexOfSelectedItem
        guard proposals.indices.contains(i) else { display([:]); return }
        let id = jsonStr(proposals[i]["proposal_id"])
        guard let value = editor.result(editor.api("scene.proposals", ["proposal_id":id])) else { fail(); return }
        display(value)
    }

    private func display(_ data: [String: Any]) {
        selected = data
        let checks = selected["checks"] as? [String: Any] ?? [:]
        let metrics = checks["metrics"] as? [String: Any] ?? [:]
        let tests = selected["playtests"] as? [[String:Any]] ?? []
        let issues = (data["issues"] as? [[String:Any]] ?? checks["errors"] as? [[String:Any]] ?? []) + (checks["warnings"] as? [[String:Any]] ?? [])
        let baseline = data["baseline_metrics"] as? [String: Any] ?? [:]
        let repairs = (data["repairs"] as? [Any] ?? []).count
        func metric(_ key: String) -> String {
            func format(_ row: [String:Any]) -> String {
                guard let n = row[key] as? NSNumber else { return "—" }
                return key == "dependency_bytes" ? String(format:"%.2f", n.doubleValue/1048576) : n.stringValue
            }
            let old = format(baseline), new = format(metrics)
            return old == new ? new : old + " → " + new
        }
        title.stringValue = jsonStr(data["title"], data.isEmpty ? V("No proposals. Generate one in Terrain or submit through AI.") : V("Proposal"))
        title.toolTip = title.stringValue
        camera.removeAllItems()
        for (i,v) in views.enumerated() { camera.addItem(withTitle: "\(i+1) · " + jsonStr(v["label"],V("Camera"))) }
        changeCamera()
        counts.stringValue = data.isEmpty ? "" : V("{0} changes · {1} entities · {2} triangles · {3} MiB · {4} issues · {5} repairs", changes.count, metric("entities"), metric("model_triangles"), metric("dependency_bytes"), issues.count, repairs)
        counts.toolTip = counts.stringValue
        let summary = tests.enumerated().map { i,t in
            V("Route {0} ", i+1) + (jsonBool(t["ok"]) ? V("Passed") : jsonStr(t["reason"],V("Not passed"))) + String(format:" %.1f m",jsonFloat(t["distance_m"]))
        }.joined(separator:"   ")
        let messages = issues.map { issue -> String in
            let code = jsonStr(issue["code"])
            switch code {
            case "budget_exceeded": return V("{0} over budget {1} / {2}", jsonStr(issue["metric"]), jsonInt(issue["actual"]), jsonInt(issue["limit"]))
            case "visibility_below_limit": return V("Camera {0} has insufficient visible pixels", jsonInt(issue["view"])+1)
            case "playtest_failed": return V("Route {0} failed", jsonInt(issue["route_index"])+1)
            default: return jsonStr(issue["message"],code)
            }
        }.joined(separator:" · ")
        routes.stringValue = data.isEmpty ? "" : [summary.isEmpty ? V("No playtest route") : summary,messages].filter { !$0.isEmpty }.joined(separator:"   ·   ")
        routes.toolTip = routes.stringValue
        routes.textColor = status == "failed" ? .systemOrange : .secondaryLabelColor
        hashLabel.stringValue = data.isEmpty ? "" : V("Candidate SHA-256") + " " + jsonStr(data["content_sha256"],V("Unavailable"))
        hashLabel.isSelectable = true
        table.deselectAll(nil)
        table.reloadData()
        details.string = ""
        if !changes.isEmpty { table.selectRowIndexes([0],byExtendingSelection:false); showDiff() }
        syncStatus()
    }

    func syncStatus() {
        guard panel != nil else { return }
        let stale = status == "stale" || (status == "pending" && editor.revision != base)
        let statusName = stale ? V("Base changed. Preview again.") : names[status] ?? V("Unknown")
        state.stringValue = selected.isEmpty ? "" : V("{0} · Base r{1} · Current r{2}", statusName, base, editor.revision)
        state.toolTip = state.stringValue
        state.textColor = stale || status == "failed" ? .systemOrange : .labelColor
        acceptButton.isEnabled = !stale && status == "pending" && !editor.isProcessing
        rejectButton.isEnabled = ["pending","failed","stale"].contains(status) && !editor.isProcessing
        refreshButton.isEnabled = !selected.isEmpty && !editor.isProcessing
    }

    @objc func changeCamera() {
        for (i, pair) in [("before",before),("after",after)].enumerated() {
            let (name,control) = pair
            let idx = camera.indexOfSelectedItem
            let path = views.indices.contains(idx) ? jsonStr(views[idx][name]) : ""
            control.image = path.isEmpty ? nil : NSImage(contentsOfFile:path)
            control.toolTip = path.isEmpty ? V("No image") : path
            let info = views.indices.contains(idx) ? views[idx] : [:]
            let visibility = info[name + "_visibility"] as? [String:Any] ?? [:]
            let baseTitle = i == 0 ? V("Before") : V("Candidate")
            var caption = baseTitle
            if let target = info["target"] as? String {
                caption += V("   ·   {0} visible {1} px", target, jsonInt(visibility["visible_pixels"]))
                if let minimum = info["min_visible_pixels"] as? Int { caption += V("   ·   Min {0} px", minimum) }
            }
            captions[i].stringValue = caption
            captions[i].toolTip = caption
            captions[i].textColor = i == 1 && !jsonBool(info["passed"],true) ? .systemOrange : .labelColor
        }
    }

    func numberOfRows(in tableView: NSTableView) -> Int { changes.count }
    func tableView(_ tableView: NSTableView, viewFor tableColumn: NSTableColumn?, row: Int) -> NSView? {
        guard changes.indices.contains(row) else { return nil }
        let change = changes[row]
        let text = "\(jsonStr(change["id"]))    ·    \(jsonStr(change["field"]))"
        let label = NSTextField(labelWithString:text)
        label.font = .systemFont(ofSize: 12)
        label.lineBreakMode = .byTruncatingMiddle
        label.toolTip = text
        return label
    }

    func tableViewSelectionDidChange(_ notification: Notification) {
        showDiff()
    }

    private func showDiff() {
        guard changes.indices.contains(table.selectedRow) else { return }
        let item = changes[table.selectedRow]
        func pretty(_ x: Any?) -> String {
            guard let x, !(x is NSNull) else { return V("None") }
            guard let data = try? JSONSerialization.data(withJSONObject:x, options:[.prettyPrinted,.sortedKeys,.fragmentsAllowed]),
                  let s = String(data:data,encoding:.utf8) else { return "—" }
            return s
        }
        details.string = V("Before\n") + pretty(item["before"]) + V("\n\nAfter\n") + pretty(item["after"])
        details.scrollToBeginningOfDocument(nil)
    }

    @objc func locate() {
        guard let mv = editor.viewport, !mv.playMode, changes.indices.contains(table.selectedRow), !editor.inspectorDirty else { return }
        let item = changes[table.selectedRow], id = jsonStr(item["id"])
        if editor.entityIndex[id] != nil {
            editor.entitySearchField.stringValue = ""
            editor.onFilterEntities()
            editor.setSelection([id])
            editor.onFocus()
        } else {
            // New entities are absent from the live scene. Aim at their proposed
            // placement without instantiating anything in the active project.
            let change = changes.first { jsonStr($0["id"]) == id && jsonStr($0["field"]) == "$entity" } ?? item
            guard let value = (change["after"] as? [String: Any]) ?? (change["before"] as? [String: Any]),
                  let e = value["entity"] as? [String: Any] else {
                editor.notify(V("No individual coordinates")); return
            }
            let pts = (e["path"] as? [String: Any])?["points_xz"] as? [Any] ?? []
            let xz = jsonVec2(pts.isEmpty ? e["at"] : pts[pts.count / 2])
            let parent = mv.sim.world.entities[jsonStr(e["parent"])]
            let y = jsonFloat(e["at_y"], parent == nil ? mv.sim.world.surfaceHeight(xz.x,xz.y) : 0)
            let local = Vec3(xz.x,y,xz.y) + jsonVec3(e["offset_m"])
            let target = parent?.worldTransform.transformPoint(local) ?? local
            editor.setSelection([])
            mv.setEditorCamera(CameraSpec(id:"editor",name:V("Proposal Location"),position:target + Vec3(6,6,8),target:target,fov:50))
            editor.syncCameraMenu()
            editor.notify(V("Preview · {0} is outside the current scene", id))
        }
        panel?.orderBack(nil)
        editor.window?.makeKeyAndOrderFront(nil)
    }

    @objc private func copyReport() {
        guard !selected.isEmpty else { return }
        NSPasteboard.general.clearContents()
        NSPasteboard.general.setString(stringifyJSON(selected), forType:.string)
    }

    func showFailure(_ text: String) {
        guard panel?.isVisible == true else { return }
        state.stringValue = text
        state.toolTip = text
        state.textColor = .systemOrange
    }

    @objc func regenerate() {
        guard !proposalID.isEmpty else { return }
        let params: [String:Any] = ["from_proposal":proposalID, "base_revision":editor.revision, "request_id":"studio-" + UUID().uuidString]
        editor.runBackground("scene.propose", params, activity:V("Preview Latest Scene")) { studio, data in
            studio.review.open(id:jsonStr(data["proposal_id"]))
        }
        syncStatus()
        if editor.isProcessing { state.stringValue = V("Regenerating preview…") }
    }

    @objc func accept() {
        guard !editor.inspectorDirty, !editor.isProcessing, !proposalID.isEmpty, status == "pending",
              editor.revision == base else {
            editor.showError(V("Resolve unsaved changes or preview latest revision"))
            syncStatus()
            return
        }
        let id = proposalID
        let ok = editor.mutate("scene.accept",["proposal_id":id],message:V("Proposal accepted"),base:base)
        let error = editor.statusLabel.stringValue
        open(id:id)
        if !ok { showFailure(error) }
    }

    @objc func reject() {
        guard !proposalID.isEmpty && !editor.isProcessing else { return }
        let id = proposalID
        guard editor.result(editor.api("scene.reject",["proposal_id":id])) != nil else { return }
        open(id:id)
        editor.notify(V("Proposal rejected. Scene unchanged."))
    }
}
