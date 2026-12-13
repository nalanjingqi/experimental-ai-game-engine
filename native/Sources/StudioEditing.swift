import AppKit
import simd

final class StudioInspector: NSView {
    override var isFlipped: Bool { true }
}

extension NativeStudioDelegate: NSSplitViewDelegate, NSTextFieldDelegate {
    func splitView(_ splitView: NSSplitView, constrainMinCoordinate proposedMinimumPosition: CGFloat, ofSubviewAt index: Int) -> CGFloat {
        index == 0 ? 230 : splitView.subviews[0].frame.maxX + 310
    }

    func splitView(_ splitView: NSSplitView, constrainMaxCoordinate proposedMaximumPosition: CGFloat, ofSubviewAt index: Int) -> CGFloat {
        index == 0 ? splitView.subviews[2].frame.minX - 310 : splitView.bounds.width - 301
    }

    private var collisionModes: [String] { ["", "none", "auto", "box", "convex", "trimesh"] }

    func buildInspector(height: CGFloat) -> NSScrollView {
        let scroll = NSScrollView(frame: NSRect(x: 0, y: 0, width: 300, height: height))
        scroll.hasVerticalScroller = true
        scroll.autohidesScrollers = true
        let pane = StudioInspector(frame: NSRect(x: 0, y: 0, width: 300, height: 728))
        pane.autoresizingMask = [.width]
        scroll.documentView = pane

        func label(_ text: String, _ y: Int, _ bold: Bool = false, x: Int = 14, width: Int = 260) -> NSTextField {
            let f = NSTextField(labelWithString: text)
            f.frame = NSRect(x: x, y: y, width: width, height: 19)
            f.font = .systemFont(ofSize: bold ? 13 : 11, weight: bold ? .semibold : .regular)
            f.textColor = bold ? .labelColor : .secondaryLabelColor
            f.lineBreakMode = .byTruncatingTail
            pane.addSubview(f)
            return f
        }
        func button(_ title: String, _ x: Int, _ y: Int, _ width: Int, _ action: Selector, editable: Bool = true) -> NSButton {
            let b = NSButton(title: title, target: self, action: action)
            b.frame = NSRect(x: x, y: y, width: width, height: 28)
            b.bezelStyle = .rounded
            b.font = .systemFont(ofSize: 12)
            pane.addSubview(b)
            if editable { editControls.append(b) }
            return b
        }
        func popup(_ titles: [String], _ x: Int, _ y: Int, _ width: Int, _ action: Selector?, editable: Bool = true) -> NSPopUpButton {
            let p = NSPopUpButton(frame: NSRect(x: x, y: y, width: width, height: 26), pullsDown: false)
            p.font = .systemFont(ofSize: 12)
            p.addItems(withTitles: titles)
            p.target = self
            p.action = action
            pane.addSubview(p)
            if editable { editControls.append(p) }
            return p
        }
        func text(_ x: Int, _ y: Int, _ width: Int) -> NSTextField {
            let f = NSTextField(frame: NSRect(x: x, y: y, width: width, height: 23))
            f.font = .systemFont(ofSize: 12)
            f.delegate = self
            f.target = self
            f.action = #selector(onSaveInspector)
            f.cell?.isScrollable = true
            pane.addSubview(f)
            editControls.append(f)
            return f
        }
        func divider(_ y: Int) {
            let line = NSBox(frame: NSRect(x: 14, y: y, width: 256, height: 1))
            line.boxType = .separator
            pane.addSubview(line)
        }

        _ = button(V("AI Review"), 10, 7, 129, #selector(showReview), editable: false)
        _ = button(V("Model Sources"), 142, 7, 133, #selector(showSources), editable: false)
        toolPopup = popup([V("＋ Add at Center"), V("Box"), V("Sphere"), V("Cylinder"), V("Capsule"), V("Plane"), V("Ramp"),
                           V("Point Light"), V("Spotlight"), V("Physics Crate"), V("Save Camera"), V("Stone Arch…")], 10, 39, 265, #selector(onCreate), editable: false)
        _ = button(V("Import…"), 10, 70, 93, #selector(onImport), editable: false)
        _ = button(V("Replace…"), 105, 70, 70, #selector(onReplace))
        _ = button("→ Blender", 177, 70, 98, #selector(onBlender))
        _ = label(V("GLB / .blend · Retains entity ID"), 101)
        divider(126)

        inspTitle = label(V("Inspector"), 139, true)
        inspInfo = label(V("Select an entity in the list or viewport"), 162)
        nameField = text(14, 186, 257)
        _ = label(V("Parent"), 221, x: 14, width: 51)
        parentPopup = popup([], 66, 215, 210, #selector(onDirty(_:)))
        parentPopup.toolTip = V("Reparenting keeps local transforms. World position may change.")
        visCheck = NSButton(checkboxWithTitle: V("Visible"), target: self, action: #selector(onDirty(_:)))
        visCheck.frame = NSRect(x: 13, y: 250, width: 73, height: 21)
        pane.addSubview(visCheck)
        editControls.append(visCheck)
        _ = label(V("Collision"), 253, x: 90, width: 58)
        collisionPopup = popup([V("Unchanged"), V("None"), V("Automatic"), V("Box"), V("Convex"), V("Mesh")], 148, 247, 128, #selector(onDirty(_:)))

        divider(284)
        _ = label(V("Local Transform"), 296, true)
        for (i, axis) in ["X", "Y", "Z"].enumerated() {
            let field = label(axis, 320, x: 70 + i * 69, width: 60)
            field.alignment = .center
            field.textColor = [NSColor.systemRed, .systemGreen, .systemBlue][i]
        }
        for i in 0..<3 {
            let y = 341 + 30 * i
            vectorLabels.append(label("", y + 4, x: 12, width: 57))
            let fields = (0..<3).map { axis -> NSTextField in
                let f = text(68 + axis * 69, y, 64)
                f.font = .monospacedDigitSystemFont(ofSize: 11.5, weight: .regular)
                f.alignment = .right
                f.toolTip = [V("Offset from initial position in meters"), V("Euler angles in degrees"), V("Axis scale from 0.01 to 100")][i]
                return f
            }
            vectorFields.append(fields)
        }
        gridPopup = popup([V("Free Drag"), "0.1 m", "0.25 m", "0.5 m", "1 m", "2 m"], 10, 438, 117, nil, editable: false)
        gridPopup.toolTip = V("Snap world displacement while dragging. Esc cancels.")
        alignPopup = popup([V("Align & Ground…"), V("Snap to Ground"), V("Center X"), V("Center Y"), V("Center Z"), V("Distribute X"), V("Distribute Z")], 128, 438, 148, #selector(onAlign))
        _ = label(V("⌥ drag move · ⌥⇧ drag lift · Esc cancel"), 470)

        divider(496)
        _ = label(V("Color and roughness"), 510, true)
        colorWell = NSColorWell(frame: NSRect(x: 14, y: 538, width: 56, height: 24))
        colorWell.target = self
        colorWell.action = #selector(onDirty(_:))
        pane.addSubview(colorWell)
        roughSlider = NSSlider(value: 0.8, minValue: 0, maxValue: 1, target: self, action: #selector(onDirty(_:)))
        roughSlider.frame = NSRect(x: 78, y: 540, width: 195, height: 20)
        pane.addSubview(roughSlider)
        editControls += [colorWell, roughSlider]
        saveBtn = button(V("Save  ⌘S"), 10, 575, 167, #selector(onSaveInspector))
        saveBtn.bezelColor = .controlAccentColor
        _ = button(V("Reload"), 179, 575, 96, #selector(onResetInspector))
        divider(617)
        _ = button(V("Focus  F"), 10, 631, 82, #selector(onFocus))
        _ = button(V("Copy  ⌘D"), 94, 631, 91, #selector(onDuplicate))
        _ = button(V("Delete…"), 187, 631, 88, #selector(onDelete))
        _ = label(V("⇧ / ⌘ multi-select · Save in bulk"), 670)
        _ = label(V("Double-click focus · ⌘K camera · ⌘O open"), 691)
        return scroll
    }

    func controlTextDidChange(_ obj: Notification) {
        if let field = obj.object as? NSTextField, field === entitySearchField { onFilterEntities() }
        else { inspectorDirty = true }
    }

    @objc func onDirty(_ sender: NSControl) {
        if sender === colorWell { colorDirty = true }
        if sender === roughSlider { roughDirty = true }
        if sender === visCheck { visDirty = true }
        inspectorDirty = true
    }

    func hierarchyRow(_ e: [String: Any]) -> NSView {
        let id = jsonStr(e["id"])
        let depth = min(depths[id] ?? 0, 8)
        let row = NSView(frame: NSRect(x: 0, y: 0, width: 226, height: 36))
        let title = (depth > 0 ? "↳ " : "") + jsonStr(e["name"], id)
        let visible = jsonBool(e["visible"], true)
        let name = NSTextField(labelWithString: visible ? title : "◌ " + title)
        name.font = .systemFont(ofSize: 12, weight: .medium)
        if !visible { name.textColor = .secondaryLabelColor }
        let subtitle = NSTextField(labelWithString: "\(jsonStr(e["kind"]))  ·  \(id)")
        subtitle.font = .systemFont(ofSize: 10)
        subtitle.textColor = .secondaryLabelColor
        let x = 5 + depth * 12
        name.frame = NSRect(x: x, y: 17, width: 219 - x, height: 17)
        subtitle.frame = NSRect(x: x, y: 1, width: 219 - x, height: 15)
        for field in [name, subtitle] {
            field.lineBreakMode = .byTruncatingTail
            field.autoresizingMask = [.width]
            row.addSubview(field)
        }
        row.toolTip = "\(title)\n" + subtitle.stringValue
        return row
    }

    @objc func onFilterEntities() {
        let terms = entitySearchField.stringValue.lowercased().split(whereSeparator: { $0.isWhitespace })
        let all = allEntities
        var children: [String: [[String: Any]]] = [:]
        for e in all {
            let parent = jsonStr(e["parent"])
            children[entityIndex[parent] != nil ? parent : "", default: []].append(e)
        }
        var ordered: [[String: Any]] = []
        depths.removeAll(keepingCapacity: true)
        var stack = (children[""] ?? []).reversed().map { ($0, 0) }
        while let (e, depth) = stack.popLast() {
            let id = jsonStr(e["id"])
            guard depths[id] == nil else { continue }
            depths[id] = depth
            ordered.append(e)
            if let nodes = children[id] { for child in nodes.reversed() { stack.append((child, depth + 1)) } }
        }
        filteredEntities = terms.isEmpty ? ordered : ordered.filter { e in
            let text = [jsonStr(e["id"]), jsonStr(e["name"]), jsonStr(e["kind"]), jsonStr(e["parent"]),
                        (e["tags"] as? [String] ?? []).joined(separator: " ")].joined(separator: " ").lowercased()
            return terms.allSatisfy { text.contains($0) }
        }
        syncingTable = true
        entityTable.reloadData()
        syncingTable = false
        let visible = Set(filteredEntities.map { jsonStr($0["id"]) })
        setSelection(selectedIds.filter { visible.contains($0) }, scroll: false, keepDraft: true)
    }

    func pick(_ id: String, extend: Bool) {
        var next = extend ? selectedIds : []
        if let i = next.firstIndex(of: id) { next.remove(at: i) }
        else { next.append(id) }
        showTab(0)
        setSelection(next)
        notify(V("{0} selected · F focus · ⌥ drag move · ⌥⇧ drag lift", selectedIds.count))
    }

    func setSelection(_ requested: [String], scroll: Bool = true, keepDraft: Bool = false) {
        let ids = requested.filter { entityIndex[$0] != nil }
        let wanted = Set(ids)
        let retain = keepDraft && inspectorDirty && ids == selectedIds
        if scroll && !entitySearchField.stringValue.isEmpty && !wanted.isSubset(of: Set(filteredEntities.map { jsonStr($0["id"]) })) {
            entitySearchField.stringValue = ""
            onFilterEntities()
        }
        selectedIds = ids
        sources.syncStatus()
        let rows = IndexSet(filteredEntities.indices.filter { wanted.contains(jsonStr(filteredEntities[$0]["id"])) })
        syncingTable = true
        if rows != entityTable.selectedRowIndexes { entityTable.selectRowIndexes(rows, byExtendingSelection: false) }
        syncingTable = false
        if scroll, let first = rows.first { entityTable.scrollRowToVisible(first) }
        statusCount.stringValue = V("{0} / {1} shown · {2} selected", filteredEntities.count, entityIndex.count, ids.count)
        if !retain { onResetInspector() }
        overlay.invalidate()
    }

    static func transforms(_ e: [String: Any]) -> [[Double]] {
        func vector(_ key: String, _ fallback: [Double]) -> [Double] {
            guard let v = e[key] as? [NSNumber], v.count == 3 else { return fallback }
            return v.map(\.doubleValue)
        }
        return [vector("offset_m", [0,0,0]),
                vector("rotation_deg", [0,(e["yaw"] as? NSNumber)?.doubleValue ?? 0,0]),
                vector("scale", [1,1,1])]
    }

    @objc func onResetInspector() {
        let selected = selectedIds.compactMap { entityIndex[$0] }
        let e = selected.first ?? [:]
        let valid = !selected.isEmpty
        let batch = selected.count > 1
        inspectorDirty = false
        inspectorStale = false
        colorDirty = false
        roughDirty = false
        visDirty = false
        editControls.forEach { $0.isEnabled = valid }
        inspTitle.stringValue = batch ? V("Edit {0} items", selected.count) : (valid ? selectedId : V("No selection"))
        inspTitle.toolTip = selectedIds.joined(separator: "\n")
        let comps = (e["components"] as? [[String: Any]] ?? []).map { jsonStr($0["type"]) }
        inspInfo.stringValue = batch ? V("Relative transforms · Only edited materials sync") : valid ? ([jsonStr(e["kind"])] + comps).joined(separator: " · ") : V("Select an entity in the list or viewport")
        nameField.stringValue = batch ? "" : jsonStr(e["name"])
        nameField.isEnabled = valid && !batch
        nameField.placeholderString = batch ? V("Rename disabled for multiple items") : V("Entity name")

        parentPopup.removeAllItems()
        parentPopup.addItems(withTitles: [V("Keep parent"), V("No parent")])
        if valid {
            let chosen = Set(selectedIds)
            for id in entityIndex.keys.sorted() where !chosen.contains(id) {
                parentPopup.addItem(withTitle: id)
                if !batch && id == jsonStr(e["parent"]) { parentPopup.selectItem(withTitle: id) }
            }
            if !batch && e["parent"] == nil { parentPopup.selectItem(at: 1) }
        }

        let shown = selected.filter { jsonBool($0["visible"], true) }.count
        visCheck.allowsMixedState = shown > 0 && shown < selected.count
        visCheck.state = visCheck.allowsMixedState ? .mixed : (shown == 0 ? .off : .on)
        collisionPopup.isEnabled = valid && selected.allSatisfy { ["primitive", "library", "path"].contains(jsonStr($0["kind"])) }
        collisionPopup.selectItem(at: 0)
        if collisionPopup.isEnabled && !batch {
            let mode = jsonStr((e["collision"] as? [String: Any])?["mode"], jsonStr(e["kind"]) == "primitive" ? "auto" : "none")
            collisionPopup.selectItem(at: collisionModes.firstIndex(of: mode) ?? 0)
        }
        let mat = e["material"] as? [String: Any] ?? [:]
        let c = parseHexColorSRGB(jsonStr(mat["base_color"], "#FFFFFF"))
        colorWell.color = NSColor(srgbRed: CGFloat(c.x), green: CGFloat(c.y), blue: CGFloat(c.z), alpha: 1)
        roughSlider.doubleValue = (mat["roughness"] as? NSNumber)?.doubleValue ?? 0.8
        let values = Self.transforms(batch ? [:] : e)
        for i in 0..<3 {
            vectorLabels[i].stringValue = (batch ? [V("Move +m"), V("Turn +°"), V("Scale ×")] : [V("Move m"), V("Turn °"), V("Size")])[i]
            for j in 0..<3 { vectorFields[i][j].stringValue = valid ? String(values[i][j]) : "" }
        }
    }
}

extension NativeStudioDelegate {
    @objc func onSaveInspector() {
        guard !selectedIds.isEmpty else { return }
        let batch = selectedIds.count > 1
        let name = nameField.stringValue.trimmingCharacters(in: .whitespacesAndNewlines)
        if !batch && name.isEmpty { showError(V("Enter an entity name")); return }
        var input = [[Double]]()
        for (index, row) in vectorFields.enumerated() {
            var vector = [Double]()
            for f in row {
                guard let n = Double(f.stringValue.trimmingCharacters(in: .whitespaces)), n.isFinite else {
                    showError(V("Transforms must be finite numbers")); f.selectText(nil); return
                }
                if index == 2 && n <= 0 { showError(V("Scale must be positive")); f.selectText(nil); return }
                vector.append(n)
            }
            input.append(vector)
        }
        guard let rgb = colorWell.color.usingColorSpace(.sRGB) else { showError(V("Cannot convert to sRGB")); return }
        let hex = "#" + [rgb.redComponent, rgb.greenComponent, rgb.blueComponent].map {
            String(format: "%02X", Int((min(max($0, 0), 1) * 255).rounded()))
        }.joined()
        var ops: [[String: Any]] = []
        let roots = Set(selectionRoots())
        for id in selectedIds {
            guard let e = entityIndex[id] else { continue }
            func edit(_ field: String, _ value: Any) {
                ops.append(["op": "set", "id": id, "field": field, "value": value])
            }
            if !batch && name != jsonStr(e["name"]) { edit("name", name) }
            let current = Self.transforms(e)
            if !batch || roots.contains(id) {
                for (i, field) in ["transform.offset_m", "transform.rotation_deg", "transform.scale"].enumerated() {
                    var v = input[i]
                    if batch {
                        for j in 0..<3 { v[j] = i == 2 ? current[i][j] * v[j] : current[i][j] + v[j] }
                    }
                    if v != current[i] { edit(field, v) }
                }
            }
            if visCheck.state != .mixed && (!batch || visDirty) && (visCheck.state == .on) != jsonBool(e["visible"], true) {
                edit("visible", visCheck.state == .on)
            }
            let mat = e["material"] as? [String: Any] ?? [:]
            if (colorDirty || !batch) && hex != jsonStr(mat["base_color"], "#FFFFFF").uppercased() {
                edit("material.base_color", hex)
            }
            if (roughDirty || !batch) && roughSlider.doubleValue != ((mat["roughness"] as? NSNumber)?.doubleValue ?? 0.8) {
                edit("material.roughness", roughSlider.doubleValue)
            }
            if parentPopup.indexOfSelectedItem > 0 {
                let pid = parentPopup.indexOfSelectedItem == 1 ? nil : parentPopup.titleOfSelectedItem
                if pid != e["parent"] as? String { edit("parent", pid as Any? ?? NSNull()) }
            }
            if collisionPopup.isEnabled && collisionPopup.indexOfSelectedItem > 0 {
                let mode = jsonStr((e["collision"] as? [String: Any])?["mode"], jsonStr(e["kind"]) == "primitive" ? "auto" : "none")
                let target = collisionModes[collisionPopup.indexOfSelectedItem]
                if target != mode { edit("collision.mode", target) }
            }
        }
        if ops.isEmpty { onResetInspector() }
        apply(ops, message: V("Saved {0} items", selectedIds.count))
    }

    func selectionRoots() -> [String] {
        let chosen = Set(selectedIds)
        return selectedIds.filter { id in
            var parent = entityIndex[id]?["parent"] as? String
            while let p = parent {
                if chosen.contains(p) { return false }
                parent = entityIndex[p]?["parent"] as? String
            }
            return true
        }
    }

    @objc func onDuplicate() {
        guard !selectedIds.isEmpty else { return }
        var mapping: [String: String] = [:]
        var ops: [[String: Any]] = []
        var copies: [String] = []
        for id in selectedIds.sorted(by: { (depths[$0] ?? 0) < (depths[$1] ?? 0) }) {
            guard let e = entityIndex[id] else { continue }
            let newID = "studio.copy." + UUID().uuidString.prefix(12)
            var op: [String: Any] = ["op": "duplicate_entity", "source_id": id, "id": newID,
                                     "name": String(jsonStr(e["name"], id).prefix(116)) + V(" Copy")]
            if let parent = mapping[jsonStr(e["parent"])] { op["parent"] = parent }
            else { op["offset_delta_m"] = [max(1, gridStep), 0, 0] }
            mapping[id] = newID
            copies.append(newID)
            ops.append(op)
        }
        apply(ops, message: V("Duplicated {0} items", ops.count), select: copies)
    }

    @objc func onDelete() {
        guard !selectedIds.isEmpty && viewport?.playMode == false else { return }
        let ids = selectedIds
        let base = revision
        let dialog = NSAlert()
        dialog.messageText = V("Delete {0} entities?", ids.count)
        dialog.informativeText = ids.prefix(5).joined(separator: "\n") + (ids.count > 5 ? "\n…" : "")
        dialog.addButton(withTitle: V("Cancel"))
        dialog.addButton(withTitle: V("Delete"))
        if dialog.runModal() == .alertSecondButtonReturn {
            deleteEntities(ids, base: base)
        }
    }

    func deleteEntities(_ ids: [String], base: Int) {
        let ordered = ids.sorted { (depths[$0] ?? 0) > (depths[$1] ?? 0) }
        apply(ordered.map { ["op": "remove_entity", "id": $0] }, message: V("Deleted {0} items", ordered.count), select: [], base: base)
    }

    @objc func onAlign() {
        let idx = alignPopup.indexOfSelectedItem
        let title = alignPopup.titleOfSelectedItem ?? ""
        defer { alignPopup.selectItem(at: 0) }
        let ids = selectionRoots()
        guard !ids.isEmpty, idx > 0 else { return }
        if ids.contains(where: { entityIndex[$0]?["parent"] != nil }) {
            showError(V("Align root objects by selecting their parents"))
            return
        }
        var args: [String: Any] = ["action": "align", "ids": ids]
        if idx == 1 { args["snap_to_ground"] = true }
        else if idx < 5 {
            guard ids.count >= 2 else { showError(V("Select at least two independent objects")); return }
            args[["align_x","align_y","align_z"][idx - 2]] = "center"
        } else {
            guard ids.count >= 3 else { showError(V("Select at least three objects to distribute")); return }
            args["distribute_axis"] = idx == 5 ? "x" : "z"
        }
        mutate("scene.compose", args, message: V("Applied ") + title)
    }
}
