import AppKit
import simd

/// Geometry drafts never change the scene document or the physics world.
/// One stroke becomes one analytical height stamp, independent of mouse speed.
final class StudioLandscape: NSObject, NSTextFieldDelegate {
    unowned let editor: NativeStudioDelegate
    init(_ editor: NativeStudioDelegate) { self.editor = editor }

    private var viewport: VenusMetalView? { editor.viewport }
    private var host: SceneEntity? { viewport?.sim.world.entityList.first { $0.kind == "blank_ground" || $0.kind == "terrain" } }
    var active: Bool { editor.tabs?.selectedTabViewItem?.identifier as? String == "landscape" && viewport?.playMode == false }
    let mode = NSPopUpButton()
    let roads = NSPopUpButton()
    let radius = NSTextField(string: "2")
    let amount = NSTextField(string: "1")
    let width = NSTextField(string: "2.4")
    let elevation = NSTextField(string: "0.045")
    let spacing = NSTextField(string: "5")
    let markers = NSButton(checkboxWithTitle: V("Add light posts on both sides"), target: nil, action: nil)
    let note = NSTextField(wrappingLabelWithString: "")
    let counts = NSTextField(labelWithString: "")
    let strengthTitle = NSTextField(labelWithString: "")
    let applyButton = NSButton()
    let proposalButton = NSButton()
    private var roadIDs: [String] = []
    private var linkedMarkers: [[String:Any]] = []
    private(set) var roadID: String?
    private(set) var points: [Vec2] = []
    private(set) var activeIndex: Int?
    private var dragging = false
    private var base = 0
    private var patchPreviews:[(DrawItem,MeshData)]=[]
    private var cursor: Vec2?
    private var generation = 0
    private var originalGround: (DrawItem, MeshData)?
    private var roadPreview: (SceneEntity, DrawItem)?
    private var hiddenRoad: (DrawItem, Bool)?
    private var profile: [String: Any]?
    private var isRoad: Bool { mode.indexOfSelectedItem == 3 }
    private var brushRadius: Float { number(radius, 0.1...100) ?? 2 }
    private var corridorWidth: Float { number(width, 0.4...30) ?? 2.4 }
    private var roadHeight: Float { number(elevation, 0.01...0.5) ?? 0.045 }
    private var groundOffset: Vec3 { host?.worldTransform.translationVec ?? .zero }
    private var drawing: Bool { !points.isEmpty || cursor != nil }
    var showGuides: Bool { active && drawing }

    func build() -> NSView {
        let scroll = NSScrollView(frame: NSRect(x: 0, y: 0, width: 260, height: 600))
        scroll.hasVerticalScroller = true
        scroll.autohidesScrollers = true
        let pane = StudioInspector(frame: NSRect(x: 0, y: 0, width: 260, height: 563))
        pane.autoresizingMask = [.width]
        scroll.documentView = pane
        func add(_ field: NSControl, _ x: Int, _ y: Int, _ w: Int, _ h: Int = 24) {
            field.frame = NSRect(x: x, y: y, width: w, height: h)
            field.font = .systemFont(ofSize: 12)
            pane.addSubview(field)
        }
        func button(_ b: NSButton, _ title: String, _ x: Int, _ y: Int, _ w: Int, _ sel: Selector) {
            b.title = title; b.target = self; b.action = sel; b.bezelStyle = .rounded
            add(b, x, y, w, 28)
        }
        func row(_ label: NSTextField, _ input: NSTextField, _ y: Int) {
            add(label, 13, y + 3, 115)
            add(input, 128, y, 79)
            input.delegate = self
            input.target = self
            input.action = #selector(rebuild)
            input.alignment = .right
        }
        add(NSTextField(labelWithString: V("Tool")), 13, 16, 44)
        mode.addItems(withTitles: [V("Raise"), V("Lower"), V("Flatten"), V("Road")])
        mode.target = self; mode.action = #selector(modeChanged)
        add(mode, 60, 11, 151)
        add(note, 13, 46, 201, 61)
        note.textColor = .secondaryLabelColor
        row(NSTextField(labelWithString: V("Radius m")), radius, 115)
        row(strengthTitle, amount, 144)
        roads.target = self; roads.action = #selector(roadChanged)
        add(roads, 9, 182, 203, 27)
        row(NSTextField(labelWithString: V("Width m")), width, 217)
        row(NSTextField(labelWithString: V("Lift m")), elevation, 246)
        markers.target = self; markers.action = #selector(rebuild)
        add(markers, 12, 280, 198)
        row(NSTextField(labelWithString: V("Spacing m")), spacing, 309)
        button(NSButton(), V("Remove Point"), 9, 346, 100, #selector(removePoint))
        button(NSButton(), V("Cancel  Esc"), 110, 346, 101, #selector(cancel))
        add(counts, 13, 382, 197)
        counts.textColor = .secondaryLabelColor
        button(proposalButton, V("Preview 3 Views…"), 9, 410, 204, #selector(propose))
        button(applyButton, V("Apply to Scene"), 9, 444, 204, #selector(commit))
        applyButton.bezelColor = .controlAccentColor
        let tip = NSTextField(wrappingLabelWithString: V("Draw with left click. Right click orbits.\nRelease to preview. Apply to save.\nSwitching tools or tabs clears drafts."))
        add(tip, 13, 481, 201, 73)
        tip.textColor = .secondaryLabelColor
        return scroll
    }

    private func number(_ field: NSTextField, _ range: ClosedRange<Float>) -> Float? {
        guard let n = Float(field.stringValue.trimmingCharacters(in: .whitespaces)), range.contains(n) else { return nil }
        return n
    }

    func refresh() {
        cancel()
        roadIDs = editor.allEntities.filter { jsonStr($0["kind"]) == "path" }.map { jsonStr($0["id"]) }
        roads.removeAllItems()
        roads.addItem(withTitle: V("＋ New Road"))
        for id in roadIDs {
            roads.addItem(withTitle: jsonStr(editor.entityIndex[id]?["name"], id) + " · " + id)
        }
        if let index = roadIDs.firstIndex(of: editor.selectedId) {
            roads.selectItem(at: index + 1)
            mode.selectItem(at: 3)
        } else if host?.kind != "blank_ground" { mode.selectItem(at: 3) }
        modeChanged()
    }

    @objc func modeChanged() {
        let chosen = roads.indexOfSelectedItem
        cancel()
        if chosen >= 0 { roads.selectItem(at: chosen) }
        let ground = host?.kind == "blank_ground"
        for i in 0...2 { mode.item(at: i)?.isEnabled = ground }
        mode.autoenablesItems = false
        radius.isEnabled = !isRoad
        amount.isEnabled = !isRoad
        strengthTitle.stringValue = [V("Height m"), V("Depth m"), V("Target Y m"), V("Brush m")][mode.indexOfSelectedItem]
        for c in [roads as NSControl, width, elevation, markers, spacing] { c.isEnabled = isRoad }
        if isRoad {
            note.stringValue = V("Click to add. Drag points to shape.\n⇧ click inserts. Select a road to edit in place.")
            roadChanged()
        } else {
            note.stringValue = ground ? V("Drag across the ground.\nStrokes do not stack. Adjust radius and height after release.") : V("Open a project with editable terrain.")
        }
        updateControls()
    }

    @objc func roadChanged() {
        let idx = roads.indexOfSelectedItem - 1
        cancel()
        if idx >= 0 { roads.selectItem(at: idx + 1) }
        guard roadIDs.indices.contains(idx) else { return }
        let id = roadIDs[idx]
        guard let e = editor.entityIndex[id], let path = e["path"] as? [String: Any] else { return }
        // Native path points are authored in world XZ before the entity's TRS.
        // A transformed path would require inverse projection onto its local terrain.
        guard e["parent"] == nil, NativeStudioDelegate.transforms(e) == NativeStudioDelegate.transforms([:]) else {
            roads.selectItem(at: 0)
            editor.showError(V("Reset parent and transforms before editing roads"))
            return
        }
        roadID = id
        linkedMarkers = editor.allEntities.filter { row in
            let tags = row["tags"] as? [String] ?? []
            return jsonStr(row["id"]).hasPrefix("studio.marker.") && tags.contains(id) && tags.contains("road_marker") &&
                   row["parent"] == nil && jsonStr(row["kind"]) == "primitive"
        }
        if !linkedMarkers.isEmpty {
            markers.title = V("Sync {0} posts", linkedMarkers.count)
            markers.state = .on
        }
        points = (path["points_xz"] as? [Any] ?? []).map { jsonVec2($0) }
        width.stringValue = String(jsonFloat(path["width_m"], 2.4))
        elevation.stringValue = String(jsonFloat(path["elevation_offset_m"], 0.045))
        rebuild()
    }

    private func updateControls() {
        let ready = isRoad ? points.count >= 2 : !points.isEmpty && host?.kind == "blank_ground"
        counts.stringValue = "\(isRoad ? V("Control points") : V("Samples")) \(points.count) / 128  ·  rev \(base)"
        applyButton.isEnabled = ready
        proposalButton.isEnabled = ready
        spacing.isEnabled = isRoad && markers.state == .on && linkedMarkers.isEmpty
        editor.overlay.invalidate()
    }

    @objc func cancel() {
        restorePreview()
        base = editor.revision
        points = []
        dragging = false
        activeIndex = nil
        cursor = nil
        roadID = nil
        linkedMarkers = []
        markers.state = .off
        markers.title = V("Add light posts on both sides")
        if roads.numberOfItems > 0 { roads.selectItem(at: 0) }
        updateControls()
    }

    private func restorePreview() {
        generation += 1
        profile = nil
        if !patchPreviews.isEmpty {
            for (item,mesh) in patchPreviews {item.mesh=mesh}
            patchPreviews.removeAll()
            viewport?.renderer.resetWorldCaches()
        }
        if let (item, mesh) = originalGround { item.mesh = mesh; viewport?.renderer.resetWorldCaches() }
        if let (owner, item) = roadPreview { owner.drawItems.removeAll { $0 === item }; viewport?.renderer.resetWorldCaches() }
        if let (item, wasVisible) = hiddenRoad { item.visible = wasVisible }
        originalGround = nil
        roadPreview = nil
        hiddenRoad = nil
    }

    private func ray(_ pt: NSPoint) -> Vec2? {
        guard let mv = viewport, let ground = host, mv.bounds.contains(pt) else { return nil }
        let u = Float(pt.x / mv.bounds.width) * 2 - 1
        let v = (Float(pt.y / mv.bounds.height) * 2 - 1) * (mv.isFlipped ? -1 : 1)
        let cam = mv.editorCam
        let aspect = Float(mv.bounds.width / max(mv.bounds.height,1))
        let proj = Mat4.perspectiveRH_ZO(fovYDeg: cam.fov, aspect: aspect, near: VenusProjection.near, far: VenusProjection.far)
        let inverse = simd_inverse(proj * Mat4.lookAt(eye: cam.position, target: cam.target))
        let clip = inverse * Vec4(u, v, 1, 1)
        let far = Vec3(clip.x, clip.y, clip.z) / clip.w
        let excluded = Set(mv.sim.world.entityList.compactMap { e -> String? in
            if e.id == ground.id || (e.kind == "blank_ground" && jsonInt(e.raw["layer"]) == 0) {return nil}
            return e.id
        })
        guard let hit = PhysicsEngine.raycast(world: mv.sim.world, from: cam.position, to: far, exclude: excluded) else { return nil }
        return Vec2(hit.position.x, hit.position.z)
    }

    private func surface(_ p: Vec2) -> Vec3 {
        let y = viewport?.sim.world.surfaceHeight(p.x, p.y) ?? 0
        return Vec3(p.x, y + (isRoad ? roadHeight : 0), p.y)
    }

    func hover(_ point: NSPoint) {
        guard active, !isRoad, !dragging else { return }
        cursor = ray(point)
        editor.overlay.invalidate()
    }

    @discardableResult func down(_ point: NSPoint, insert: Bool) -> Bool {
        guard active else { return false }
        guard !editor.inspectorDirty, !editor.isProcessing else { editor.showError(V("Save properties or wait for the current task")); return true }
        guard let hit = ray(point) else { editor.showError(V("Draw on the ground")); return true }
        if isRoad {
            let pt = editor.overlay.convert(point, from: viewport)
            let near = points.indices.compactMap { i -> (Int, Double)? in
                guard let screen = editor.overlay.project(surface(points[i])) else { return nil }
                return (i, hypot(screen.x - pt.x, screen.y - pt.y))
            }.min { $0.1 < $1.1 }
            if let near, near.1 < 12 {
                activeIndex = near.0
            } else if points.count < 128 {
                let idx = insert && points.count >= 2 ? nearestSegment(hit) + 1 : points.count
                points.insert(hit, at: idx)
                activeIndex = idx
            } else { editor.showError(V("Roads allow up to 128 control points")); return true }
        } else {
            guard host?.kind == "blank_ground" else { editor.showError(V("No editable terrain")); return true }
            restorePreview()
            points = [hit]
            cursor = hit
        }
        dragging = true
        updateControls()
        return true
    }

    func drag(_ pt: NSPoint) {
        guard dragging, let hit = ray(pt) else { return }
        if isRoad, let i = activeIndex, points.indices.contains(i) { points[i] = hit }
        else if let last = points.last, simd_distance(last, hit) > 0.025 {
            if points.count < 128 { points.append(hit) } else { points[127] = hit }
            cursor = hit
        }
        updateControls()
    }

    func up() {
        guard dragging else { return }
        dragging = false
        rebuild()
    }

    @objc func removePoint() {
        guard !points.isEmpty else { return }
        points.remove(at: activeIndex ?? points.count - 1)
        activeIndex = points.indices.last
        rebuild()
    }

    private func distance(_ p: Vec2, to i: Int) -> Float {
        let a = points[i], d = points[i+1] - a
        let t = clampf(simd_dot(p - a,d) / max(1e-9,simd_length_squared(d)), 0, 1)
        return simd_distance(p, a + t*d)
    }

    private func nearestSegment(_ p: Vec2) -> Int {
        (0..<(points.count-1)).min { distance(p, to: $0) < distance(p, to: $1) } ?? 0
    }

    func controlTextDidEndEditing(_ obj: Notification) { rebuild() }

    // For a polyline use one ridge / valley / flatten_path. Overlapping dabs
    // would otherwise amplify a stroke when mouse sampling frequency increases.
    private var tiles:[SceneEntity] {
        viewport?.sim.world.entityList.filter{$0.kind=="blank_ground" && jsonInt($0.raw["layer"])==0} ?? []
    }
    private func overlap() -> [SceneEntity] {
        guard let p=points.first,let rad=number(radius,0.1...100) else {return []}
        var lo=p,hi=p
        for q in points {lo=simd_min(lo,q);hi=simd_max(hi,q)}
        let reach=Vec2(repeating:rad+(mode.indexOfSelectedItem==2 ? max(0.1,rad*0.35):0))
        return tiles.filter { e in
            let at=e.worldTransform.translationVec
            let center=Vec2(at.x,at.z)
            let spec=e.raw["terrain"] as? [String:Any]
            let half=jsonVec2(spec?["size_m"],Vec2(80,80))*0.5+reach
            return all((center+half) .>= lo) && all((center-half) .<= hi)
        }
    }
    private func stamp(relativeTo tile:SceneEntity?=nil) -> [String: Any]? {
        let idx = mode.indexOfSelectedItem
        guard (0...2).contains(idx), let first = points.first, let radius = number(self.radius, 0.1...100),
              let h = number(amount, idx == 2 ? -100...100 : 0.01...100) else { return nil }
        let off = tile?.worldTransform.translationVec ?? groundOffset
        let many = points.count > 1
        var value: [String: Any] = ["type": (many ? ["ridge","valley","flatten_path"] : ["hill","basin","flatten"])[idx]]
        if many {
            value["points_xz"] = points.map { [$0.x - off.x, $0.y - off.z] }
            value["width_m"] = 2 * radius
        } else {
            value["center_xz"] = [first.x - off.x, first.y - off.z]
            value["radius_m"] = radius
        }
        value[["height_m","depth_m","target_y_m"][idx]] = idx == 2 ? h - off.y : h
        if idx == 2 { value["blend_m"] = max(0.1, radius * 0.35) }
        return value
    }

    private func pathSpec() -> [String: Any]? {
        guard points.count >= 2, let w = number(width, 0.4...30), let lift = number(elevation, 0.01...0.5) else { return nil }
        guard zip(points,points.dropFirst()).allSatisfy({ simd_distance($0,$1) > 0.01 }) else { return nil }
        return ["points_xz": points.map { [$0.x,$0.y] }, "width_m": w, "elevation_offset_m": lift]
    }

    @objc func rebuild() {
        restorePreview()
        updateControls()
        guard let mv = viewport, let ground = host, !points.isEmpty else { return }
        if isRoad {
            guard var path = pathSpec() else { return }
            if let id = roadID, let old = mv.sim.world.entities[id] {
                if let step = (old.raw["path"] as? [String: Any])?["subdivide_m"] { path["subdivide_m"] = step }
                if let item = old.drawItems.first {
                    hiddenRoad = (item, item.visible)
                    item.visible = false
                }
            }
            let mesh = MeshBuilder.pathRibbon(path, surfaceHeight: mv.sim.world.surfaceHeight)
            var material = MaterialSpec()
            material.baseColor = Vec4(0.09, 0.55, 0.67, 1)
            material.doubleSided = true
            let item = DrawItem(entityId: ground.id, pickCode: ground.pickCode, mesh: mesh, material: material)
            item.localTransform = simd_inverse(ground.worldTransform)
            item.castShadow = false
            ground.drawItems.append(item)
            roadPreview = (ground,item)
        } else if tiles.count>1 {
            let token=generation
            let jobs=overlap().compactMap { e -> (DrawItem,[String:Any])? in
                guard let item=e.drawItems.first,let add=stamp(relativeTo:e),var t=e.raw["terrain"] as? [String:Any] else {return nil}
                t["stamps"]=(t["stamps"] as? [[String:Any]] ?? [])+[add]
                return (item,t)
            }
            DispatchQueue.global(qos:.userInitiated).async { [weak self] in
                let built=jobs.map{($0.0,TerrainMath.buildMesh($0.1))}
                DispatchQueue.main.async { [weak self] in
                    guard let self,self.generation==token,self.host === ground else {return}
                    for (item,mesh) in built {self.patchPreviews.append((item,item.mesh));item.mesh=mesh}
                    self.viewport?.renderer.resetWorldCaches()
                    self.editor.overlay.invalidate()
                }
            }
        } else if let stamp = stamp(), let item = ground.drawItems.first {
            var terrain = ground.raw["terrain"] as? [String: Any] ?? [:]
            terrain["stamps"] = (terrain["stamps"] as? [[String: Any]] ?? []) + [stamp]
            let input = terrain
            let token = generation
            DispatchQueue.global(qos: .userInitiated).async { [weak self] in
                let mesh = TerrainMath.buildMesh(input)
                DispatchQueue.main.async { [weak self] in
                    guard let self, self.generation == token, self.host === ground else { return }
                    self.originalGround = (item,item.mesh)
                    item.mesh = mesh
                    self.profile = input
                    self.viewport?.renderer.resetWorldCaches()
                    self.editor.overlay.invalidate()
                }
            }
        }
    }
}

extension StudioLandscape {
    private func markerPoints() -> [Vec2] {
        guard isRoad, points.count >= 2, markers.state == .on else { return [] }
        if !linkedMarkers.isEmpty {
            // Keep every linked ID and material. Re-distribute pairs at
            // equal arc lengths, allowing extra candidate positions near bends.
            let length = zip(points,points.dropFirst()).reduce(Float(0)) { $0 + simd_distance($1.0,$1.1) }
            let count = linkedMarkers.count
            for extra in 0...4 {
                let step = max(0.5,length / Float(max(1,(count+1)/2 - 1 + extra)))
                let posts = positions(step:step)
                if posts.count >= count { return Array(posts.prefix(count)) }
            }
            return []
        }
        guard let step = number(spacing, 0.75...100) else { return [] }
        return positions(step:step)
    }

    private func positions(step: Float) -> [Vec2] {
        var result: [Vec2] = []
        var next: Float = 0
        let r = corridorWidth * 0.5
        for i in 0..<(points.count-1) {
            let d = points[i + 1] - points[i], len = simd_length(d)
            guard len > 0.01 else { continue }
            let tangent = d/len
            let side = Vec2(-tangent.y,tangent.x) * (r + 0.8)
            while next <= len + 0.0001 {
                let center = points[i] + next * tangent
                for p in [center - side, center + side] {
                    // Reject the inside of hairpins and posts that would crowd another one.
                    if distance(p, to: nearestSegment(p)) < r + 0.45 { continue }
                    if result.contains(where: { simd_distance($0,p) < 0.5 }) { continue }
                    result.append(p)
                    if result.count == 128 { return result }
                }
                next += step
            }
            next -= len
        }
        return result
    }

    func draw(on overlay: StudioOverlay) {
        guard showGuides else { return }
        let centerline = NSBezierPath()
        let off = groundOffset
        var connect = false
        for (i,p) in points.enumerated() {
            var v = surface(p)
            if let profile { v.y = TerrainMath.heightAt(profile,p.x - off.x,p.y - off.z) + off.y }
            guard let screen = overlay.project(v) else { connect = false; continue }
            if connect { centerline.line(to: screen) } else { centerline.move(to: screen) }
            connect = true
            if isRoad || i == points.count-1 {
                let size: CGFloat = i == activeIndex ? 7 : 5
                let dot = NSBezierPath(ovalIn: NSRect(x: screen.x-size, y: screen.y-size, width: size*2, height: size*2))
                (i == activeIndex ? NSColor.systemYellow : NSColor.white).setFill()
                dot.fill()
                NSColor.black.setStroke()
                dot.stroke()
            }
        }
        NSColor.black.withAlphaComponent(0.6).setStroke()
        centerline.lineWidth = 4
        centerline.stroke()
        NSColor.systemCyan.setStroke()
        centerline.lineWidth = 2
        centerline.stroke()
        if let cursor, !isRoad {
            let ring = NSBezierPath()
            var first = true
            for i in 0...48 {
                let angle = Float(i) * (.pi / 24)
                let p = cursor + brushRadius * Vec2(cosf(angle),sinf(angle))
                if let screen = overlay.project(surface(p)) {
                    if first { ring.move(to: screen) } else { ring.line(to: screen) }
                    first = false
                }
            }
            ring.lineWidth = 2
            ring.stroke()
        }
        for post in markerPoints() {
            if let p = overlay.project(surface(post)) {
                NSColor.systemOrange.setFill()
                NSBezierPath(ovalIn: NSRect(x:p.x-4,y:p.y-4,width:8,height:8)).fill()
            }
        }
    }

    func operations() -> [[String: Any]]? {
        guard base == editor.revision, !editor.isProcessing, !editor.inspectorDirty else {
            editor.showError(V("Revision changed, pending edits or task in progress. Check and retry.")); return nil
        }
        guard let ground = host else { editor.showError(V("No editable ground")); return nil }
        if isRoad {
            guard var path = pathSpec() else { editor.showError(V("Use two distinct points, width 0.4–30 m and height 0.01–0.5 m")); return nil }
            let id = roadID ?? "studio.road." + UUID().uuidString.prefix(10)
            path["op"] = roadID == nil ? "add_path" : "update_path"
            path["id"] = id
            if roadID == nil { path["name"] = V("Road {0}", roadIDs.count + 1) }
            var ops: [[String: Any]] = [path]
            let posts = markerPoints()
            if markers.state == .on && posts.isEmpty {
                editor.showError(linkedMarkers.isEmpty ? V("No placement. Check corners, width and spacing (0.75–100 m).") :
                    V("Road too short for existing posts. Extend or disable sync and adjust manually."))
                return nil
            }
            let prefix = "studio.marker." + UUID().uuidString.prefix(10)
            for (i, post) in posts.enumerated() {
                if linkedMarkers.indices.contains(i) {
                    let old = linkedMarkers[i], at = jsonVec2(old["at"])
                    let delta = surface(post) - surface(at)
                    ops.append(["op":"set","id":jsonStr(old["id"]),"field":"transform.offset_m",
                                "value":[delta.x,delta.y,delta.z]])
                    continue
                }
                ops.append(["op": "add_primitive", "id": "\(prefix).\(i)", "name": V("Post {0}", i+1), "shape": "cylinder",
                            "radius_m": 0.12, "height_m": 0.8, "collision": "none", "at_xz": [post.x,post.y], "tags":["road_marker",id],
                            "material": ["base_color":"#B7995C","emission_color":"#FFC16C","emission_energy":0.75]])
            }
            return ops
        }
        guard ground.kind == "blank_ground", let spec = stamp() else {
            editor.showError(V("Draw on terrain. Radius 0.1–100 m, strength 0.01–100 m, target ±100 m"))
            return nil
        }
        if tiles.count>1 {
            var ops=[[String:Any]]()
            for tile in overlap() {
                guard let s=stamp(relativeTo:tile) else {return nil}
                ops.append(["op":"terrain_sculpt","mode":"append","id":tile.id,"stamps":[s]])
            }
            guard !ops.isEmpty else {editor.showError(V("Stroke misses loaded terrain"));return nil}
            return ops
        }
        return [["op":"terrain_sculpt","mode":"append","id":ground.id,"stamps":[spec]]]
    }

    @objc func commit() {
        guard let ops = operations() else { return }
        let id = jsonStr(ops[0]["id"])
        if editor.apply(ops, message: isRoad ? V("Saved road and {0} posts", ops.count - 1) : V("Applied terrain stroke"), select: [id], base: base) {
            cancel()
        }
    }

    @objc func propose() {
        guard let ops = operations() else { return }
        let params: [String: Any] = [
            "title": isRoad ? V("Road · {0} points", points.count) : V("Terrain {0} · {1} samples", mode.titleOfSelectedItem ?? "", points.count),
            "base_revision": base, "request_id": "studio-" + UUID().uuidString,
            "steps": [["op":"scene.apply", "operations":ops] as [String: Any]]
        ]
        editor.runBackground("scene.propose", params, activity: V("Generate Comparison")) { owner, proposal in
            owner.landscape.cancel()
            owner.showTab(0)
            owner.review.open(id: jsonStr(proposal["proposal_id"]))
        }
    }
}
