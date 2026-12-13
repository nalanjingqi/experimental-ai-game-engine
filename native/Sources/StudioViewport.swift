import AppKit
import simd

/// Only the editor draws projected selection guides. Game renders, diagnostic
/// captures and the object-ID buffer stay untouched.
final class StudioOverlay: NSView {
    weak var landscape: StudioLandscape?
    func project(_ p: Vec3) -> NSPoint? {
        let v = viewProjection * Vec4(p.x, p.y, p.z, 1)
        guard v.w > 0.12 && v.z <= v.w else { return nil }
        return NSPoint(x: CGFloat(0.5 + v.x / v.w * 0.5) * bounds.width,
                       y: CGFloat(0.5 + v.y / v.w * 0.5) * bounds.height)
    }

    var boundsList: [AABB] = []
    var viewProjection = Mat4.identity
    var dirty = true
    override func hitTest(_ point: NSPoint) -> NSView? { nil }
    func invalidate() { dirty = true }

    override func draw(_ dirtyRect: NSRect) {
        super.draw(dirtyRect)
        if landscape?.active == true { landscape?.draw(on: self); return }
        guard !boundsList.isEmpty else { return }
        let lines = NSBezierPath()
        for box in boundsList {
            let corners = (0..<8).map { i -> NSPoint? in
                let p = Vec4(i & 1 == 0 ? box.min.x : box.max.x, i & 2 == 0 ? box.min.y : box.max.y,
                             i & 4 == 0 ? box.min.z : box.max.z, 1)
                let q = viewProjection * p
                guard q.w > 0.12, q.z <= q.w else { return nil }
                return NSPoint(x: CGFloat(0.5 + q.x / q.w * 0.5) * bounds.width,
                               y: CGFloat(0.5 + q.y / q.w * 0.5) * bounds.height)
            }
            for i in 0..<8 {
                for bit in [1,2,4] where i & bit == 0 {
                    if let a = corners[i], let b = corners[i | bit] {
                        lines.move(to: a)
                        lines.line(to: b)
                    }
                }
            }
        }
        NSColor.black.withAlphaComponent(0.42).setStroke()
        lines.lineWidth = 2.7
        lines.stroke()
        NSColor(srgbRed: 1, green: 0.81, blue: 0.32, alpha: 0.97).setStroke()
        lines.lineWidth = 1.15
        lines.stroke()
    }
}

struct StudioMovement {
    struct Initial {
        let entity: SceneEntity
        let start: Vec3
        let inverseParent: Mat4
    }
    let initial: [Initial]
    let point: NSPoint
    let horizontal, vertical: Vec3
    let base: Int
    var delta = Vec3.zero
}

extension NativeStudioDelegate {
    var gridStep: Float { [0, 0.1, 0.25, 0.5, 1.0, 2.0][max(0,gridPopup.indexOfSelectedItem)] }

    func boundsForSelection() -> [AABB] {
        guard let w = viewport?.sim.world else { return [] }
        return selectedIds.compactMap { id in
            guard let e = w.entities[id] else { return nil }
            let b = w.entityWorldAABB(e)
            if b.isValid { return b }
            let p = e.worldTransform.translationVec
            return AABB(min: p - Vec3(repeating: 0.18), max: p + Vec3(repeating: 0.18))
        }
    }

    func updateOverlay() {
        guard let mv = viewport else { return }
        overlay.isHidden = mv.playMode || (!landscape.active && selectedIds.isEmpty)
        guard !overlay.isHidden else { return }
        let cam = mv.editorCam
        let aspect = Float(mv.bounds.width / max(mv.bounds.height, 1))
        let vp = Mat4.perspectiveRH_ZO(fovYDeg: cam.fov, aspect: aspect, near: VenusProjection.near, far: VenusProjection.far) *
                 Mat4.lookAt(eye: cam.position, target: cam.target)
        if overlay.dirty || vp != overlay.viewProjection {
            overlay.viewProjection = vp
            if overlay.dirty { overlay.boundsList = boundsForSelection() }
            overlay.dirty = false
            overlay.needsDisplay = true
        }
    }

    @objc func onFocus() {
        guard let mv = viewport, !mv.playMode else { return }
        var b = AABB.empty
        for box in boundsForSelection() { b.merge(box) }
        guard b.isValid else { return }
        var cam = mv.editorCam
        let aspect = Float(mv.bounds.width / max(mv.bounds.height, 1))
        let half = atanf(tanf(deg2rad(cam.fov)*0.5) * max(0.01, min(1, aspect)))
        let distance = clampf(0.60 * simd_length(b.size) / sinf(half), 1.25, 170)
        let direction = simd_normalize(cam.position - cam.target)
        cam.target = b.center
        cam.position = b.center + direction * distance
        cam.id = "editor"
        mv.setEditorCamera(cam)
        syncCameraMenu()
        window?.makeFirstResponder(mv)
        updateOverlay()
        notify(String(format: V("Focused %d · Bounds %.2f × %.2f × %.2f m"), selectedIds.count, b.size.x, b.size.y, b.size.z))
    }

    func beginMove(point: NSPoint, vertical: Bool) {
        guard let mv = viewport, !mv.playMode else { return }
        guard !inspectorDirty else { showError(V("Save or reload properties first")); return }
        let world = mv.sim.world
        let initial: [StudioMovement.Initial] = selectionRoots().compactMap { id in
            guard let entity = world.entities[id] else { return nil }
            let parent = entity.parentId.flatMap { world.entities[$0] }
            return .init(entity: entity, start: entity.position, inverseParent: simd_inverse(parent?.worldTransform ?? .identity))
        }
        guard !initial.isEmpty else { notify(V("Select an entity to move")); return }
        let cam = mv.editorCam
        let forward = simd_normalize(cam.target - cam.position)
        let planar = Vec3(forward.x, 0, forward.z)
        let z = simd_length_squared(planar) > 0.0001 ? simd_normalize(planar) : Vec3(0,0,-1)
        let x = simd_cross(z, Vec3(0,1,0))
        let depth = max(0.5, simd_dot(initial[0].entity.worldTransform.translationVec - cam.position, forward))
        let pixel = 2 * tanf(deg2rad(cam.fov)*0.5) * depth / max(Float(mv.bounds.height), 1)
        let up = vertical ? Vec3(0,1,0) : (forward.y > 0 ? -z : z)
        movement = StudioMovement(initial: initial, point: point, horizontal: vertical ? .zero : x * pixel,
                                  vertical: up * pixel * (mv.isFlipped ? -1 : 1), base: revision)
    }

    func updateMove(point: NSPoint) {
        guard var state = movement, let w = viewport?.sim.world else { return }
        var delta = state.horizontal * Float(point.x - state.point.x) + state.vertical * Float(point.y - state.point.y)
        let step = gridStep
        if step > 0 {
            for i in 0..<3 { delta[i] = (delta[i] / step).rounded() * step }
        }
        state.delta = delta
        movement = state
        for entry in state.initial {
            entry.entity.position = entry.start + entry.inverseParent.transformDir(delta)
        }
        w.updateWorldTransforms()
        overlay.invalidate()
        notify(String(format: V("Preview · Δ X %.2f   Y %.2f   Z %.2f m · Release to save, Esc cancels"), delta.x, delta.y, delta.z))
    }

    func cancelMove() {
        guard let state = movement else { return }
        movement = nil
        for entry in state.initial { entry.entity.position = entry.start }
        viewport?.sim.world.updateWorldTransforms()
        overlay.invalidate()
        notify(V("Move canceled"))
    }

    func endMove() {
        guard let state = movement else { return }
        cancelMove()
        guard simd_length_squared(state.delta) > 1e-10 else { return }
        let ops: [[String: Any]] = state.initial.map { entry in
            let delta = v3Array(entry.inverseParent.transformDir(state.delta))
            let offset = Self.transforms(entry.entity.raw)[0]
            return ["op": "set", "id": entry.entity.id, "field": "transform.offset_m",
                    "value": zip(offset, delta).map(+)]
        }
        apply(ops, message: V("Moved {0} items", ops.count), base: state.base)
    }
}
