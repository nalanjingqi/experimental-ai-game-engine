import Foundation
import simd

// ============================================================================
// Fast Triangle Mesh BVH (for Terrain, Paths, GLB Trimeshes)
// ============================================================================

final class MeshBVH {
    struct Tri {
        var a: Vec3, b: Vec3, c: Vec3
        var normal: Vec3
        var bounds: AABB
        var centroid: Vec3
    }

    struct Node {
        var bounds: AABB
        var left: Int
        var right: Int
        var start: Int
        var count: Int
    }

    var tris: [Tri] = []
    var nodes: [Node] = []

    init(mesh: MeshData) {
        let triCount = mesh.indices.count / 3
        tris.reserveCapacity(triCount)
        for t in 0..<triCount {
            let i0 = Int(mesh.indices[t * 3])
            let i1 = Int(mesh.indices[t * 3 + 1])
            let i2 = Int(mesh.indices[t * 3 + 2])
            if i0 >= mesh.vertices.count || i1 >= mesh.vertices.count || i2 >= mesh.vertices.count { continue }
            let a = mesh.vertices[i0].position
            let b = mesh.vertices[i1].position
            let c = mesh.vertices[i2].position
            let cr = simd_cross(b - a, c - a)
            if simd_length_squared(cr) < 1e-12 { continue }
            var bb = AABB.empty
            bb.expand(a); bb.expand(b); bb.expand(c)
            tris.append(Tri(a: a, b: b, c: c, normal: simd_normalize(cr), bounds: bb, centroid: (a + b + c) * (1.0 / 3.0)))
        }
        if !tris.isEmpty {
            nodes.reserveCapacity(tris.count * 2)
            _ = buildNode(start: 0, count: tris.count)
        }
    }

    private func buildNode(start: Int, count: Int) -> Int {
        var bounds = AABB.empty
        var centBounds = AABB.empty
        for i in start..<(start + count) {
            bounds.merge(tris[i].bounds)
            centBounds.expand(tris[i].centroid)
        }
        let myIdx = nodes.count
        nodes.append(Node(bounds: bounds, left: -1, right: -1, start: start, count: count))
        if count <= 8 { return myIdx }
        let ext = centBounds.size
        let axis: Int = (ext.x >= ext.y && ext.x >= ext.z) ? 0 : (ext.y >= ext.z ? 1 : 2)
        if ext[axis] < 1e-5 { return myIdx }
        let midVal = centBounds.center[axis]
        var i = start, j = start + count - 1
        while i <= j {
            if tris[i].centroid[axis] < midVal { i += 1 }
            else { tris.swapAt(i, j); j -= 1 }
        }
        let leftCount = i - start
        if leftCount == 0 || leftCount == count {
            let half = count / 2
            nodes[myIdx].count = 0
            nodes[myIdx].left = buildNode(start: start, count: half)
            nodes[myIdx].right = buildNode(start: start + half, count: count - half)
            return myIdx
        }
        nodes[myIdx].count = 0
        nodes[myIdx].left = buildNode(start: start, count: leftCount)
        nodes[myIdx].right = buildNode(start: start + leftCount, count: count - leftCount)
        return myIdx
    }

    func raycast(origin: Vec3, dir: Vec3, maxT: Float, doubleSided: Bool = true) -> (t: Float, normal: Vec3)? {
        guard !nodes.isEmpty else { return nil }
        let invDir = Vec3(
            abs(dir.x) > 1e-8 ? 1.0 / dir.x : 1e8,
            abs(dir.y) > 1e-8 ? 1.0 / dir.y : 1e8,
            abs(dir.z) > 1e-8 ? 1.0 / dir.z : 1e8
        )
        var bestT = maxT
        var bestN = Vec3(0, 1, 0)
        var hit = false
        var stack = [0]
        stack.reserveCapacity(64)
        while let ni = stack.popLast() {
            let node = nodes[ni]
            if !rayIntersectsAABB(origin, invDir, node.bounds, bestT) { continue }
            if node.count > 0 {
                for idx in node.start..<(node.start + node.count) {
                    let tr = tris[idx]
                    if let t = rayTriangle(origin, dir, tr.a, tr.b, tr.c, doubleSided: doubleSided), t >= 0 && t < bestT {
                        bestT = t
                        bestN = simd_dot(tr.normal, dir) > 0 ? -tr.normal : tr.normal
                        hit = true
                    }
                }
            } else {
                if node.left >= 0 { stack.append(node.left) }
                if node.right >= 0 { stack.append(node.right) }
            }
        }
        return hit ? (bestT, bestN) : nil
    }

    func querySphere(center: Vec3, radius: Float, callback: (Tri) -> Void) {
        guard !nodes.isEmpty else { return }
        let sb = AABB(min: center - Vec3(repeating: radius), max: center + Vec3(repeating: radius))
        var stack = [0]
        stack.reserveCapacity(64)
        while let ni = stack.popLast() {
            let node = nodes[ni]
            if !node.bounds.intersects(sb) { continue }
            if node.count > 0 {
                for idx in node.start..<(node.start + node.count) {
                    if tris[idx].bounds.intersects(sb) { callback(tris[idx]) }
                }
            } else {
                if node.left >= 0 { stack.append(node.left) }
                if node.right >= 0 { stack.append(node.right) }
            }
        }
    }
}

// ============================================================================
// Primitive Ray & Contact Geometry Helpers
// ============================================================================

@inline(__always) func rayIntersectsAABB(_ o: Vec3, _ invD: Vec3, _ b: AABB, _ maxT: Float) -> Bool {
    let t1 = (b.min - o) * invD
    let t2 = (b.max - o) * invD
    let tmin = simd_reduce_max(simd_min(t1, t2))
    let tmax = simd_reduce_min(simd_max(t1, t2))
    return tmax >= max(0.0, tmin) && tmin <= maxT
}

func rayTriangle(_ o: Vec3, _ d: Vec3, _ a: Vec3, _ b: Vec3, _ c: Vec3, doubleSided: Bool) -> Float? {
    let e1 = b - a, e2 = c - a
    let h = simd_cross(d, e2)
    let det = simd_dot(e1, h)
    if doubleSided {
        if abs(det) < 1e-7 { return nil }
    } else if det < 1e-7 {
        return nil
    }
    let invDet = 1.0 / det
    let s = o - a
    let u = invDet * simd_dot(s, h)
    if u < -1e-5 || u > 1.0 + 1e-5 { return nil }
    let q = simd_cross(s, e1)
    let v = invDet * simd_dot(d, q)
    if v < -1e-5 || u + v > 1.0 + 1e-5 { return nil }
    let t = invDet * simd_dot(e2, q)
    return t >= 0 ? t : nil
}

func rayBox(_ o: Vec3, _ d: Vec3, _ half: Vec3, _ maxT: Float) -> (Float, Vec3)? {
    var tmin: Float = 0, tmax = maxT
    var hitN = Vec3(0, 1, 0)
    for axis in 0..<3 {
        let da = d[axis], oa = o[axis], h = half[axis]
        if abs(da) < 1e-8 {
            if oa < -h || oa > h { return nil }
        } else {
            var t1 = (-h - oa) / da
            var t2 = (h - oa) / da
            var nSign: Float = -1
            if t1 > t2 { swap(&t1, &t2); nSign = 1 }
            if t1 > tmin {
                tmin = t1
                hitN = .zero
                hitN[axis] = nSign
            }
            tmax = min(tmax, t2)
            if tmin > tmax { return nil }
        }
    }
    return tmin >= 0 && tmin <= maxT ? (tmin, hitN) : nil
}

func raySphere(_ o: Vec3, _ d: Vec3, _ r: Float, _ maxT: Float) -> (Float, Vec3)? {
    let a = simd_dot(d, d)
    let b = simd_dot(o, d)
    let c = simd_dot(o, o) - r * r
    let disc = b * b - a * c
    if disc < 0 { return nil }
    let t = (-b - sqrtf(disc)) / a
    if t >= 0 && t <= maxT {
        let p = o + d * t
        return (t, simd_length_squared(p) > 1e-8 ? simd_normalize(p) : Vec3(0, 1, 0))
    }
    return nil
}

func rayCylinder(_ o: Vec3, _ d: Vec3, _ r: Float, _ h: Float, _ maxT: Float) -> (Float, Vec3)? {
    let hy = h * 0.5
    var bestT = maxT
    var bestN = Vec3(0, 1, 0)
    var hit = false
    // Side
    let a = d.x * d.x + d.z * d.z
    let b = o.x * d.x + o.z * d.z
    let c = o.x * o.x + o.z * o.z - r * r
    if a > 1e-8 {
        let disc = b * b - a * c
        if disc >= 0 {
            let t = (-b - sqrtf(disc)) / a
            if t >= 0 && t < bestT {
                let y = o.y + d.y * t
                if abs(y) <= hy {
                    bestT = t
                    bestN = simd_normalize(Vec3(o.x + d.x * t, 0, o.z + d.z * t))
                    hit = true
                }
            }
        }
    }
    // Caps
    if abs(d.y) > 1e-8 {
        for sgn in [Float(-1), Float(1)] {
            let yCap = sgn * hy
            let t = (yCap - o.y) / d.y
            if t >= 0 && t < bestT {
                let px = o.x + d.x * t, pz = o.z + d.z * t
                if px * px + pz * pz <= r * r {
                    bestT = t
                    bestN = Vec3(0, sgn, 0)
                    hit = true
                }
            }
        }
    }
    return hit ? (bestT, bestN) : nil
}

func rayCapsule(_ o: Vec3, _ d: Vec3, _ r: Float, _ h: Float, _ maxT: Float) -> (Float, Vec3)? {
    let cylH = max(0, h - 2 * r)
    var bestT = maxT
    var bestN = Vec3(0, 1, 0)
    var hit = false
    if cylH > 0, let ch = rayCylinder(o, d, r, cylH, bestT) {
        bestT = ch.0; bestN = ch.1; hit = true
    }
    for sgn in [Float(-1), Float(1)] {
        let c = Vec3(0, sgn * cylH * 0.5, 0)
        if let sh = raySphere(o - c, d, r, bestT) {
            bestT = sh.0; bestN = sh.1; hit = true
        }
    }
    return hit ? (bestT, bestN) : nil
}

func closestPointOnTriangle(_ p: Vec3, _ a: Vec3, _ b: Vec3, _ c: Vec3) -> Vec3 {
    let ab = b - a, ac = c - a, ap = p - a
    let d1 = simd_dot(ab, ap), d2 = simd_dot(ac, ap)
    if d1 <= 0 && d2 <= 0 { return a }
    let bp = p - b
    let d3 = simd_dot(ab, bp), d4 = simd_dot(ac, bp)
    if d3 >= 0 && d4 <= d3 { return b }
    let vc = d1 * d4 - d3 * d2
    if vc <= 0 && d1 >= 0 && d3 <= 0 {
        return a + ab * (d1 / (d1 - d3))
    }
    let cp = p - c
    let d5 = simd_dot(ab, cp), d6 = simd_dot(ac, cp)
    if d6 >= 0 && d5 <= d6 { return c }
    let vb = d5 * d2 - d1 * d6
    if vb <= 0 && d2 >= 0 && d6 <= 0 {
        return a + ac * (d2 / (d2 - d6))
    }
    let va = d3 * d6 - d5 * d4
    if va <= 0 && (d4 - d3) >= 0 && (d5 - d6) >= 0 {
        return b + (c - b) * ((d4 - d3) / ((d4 - d3) + (d5 - d6)))
    }
    let denom = 1.0 / (va + vb + vc)
    let v = vb * denom, w = vc * denom
    return a + ab * v + ac * w
}

// ============================================================================
// Surface Physics (Wetness & Dynamic Friction)
// ============================================================================

struct SurfaceSpec {
    var profile: String
    var wetnessSource: String
    var dryFriction: Float
    var wetFriction: Float
    var extra: [String: Any]
}

final class SurfacePhysics {
    var catalog: [String: Any]
    var surfaces: [String: SurfaceSpec] = [:]
    var wetnessWood: Float = 0
    var wetnessMud: Float = 0

    init() {
        self.catalog = ResourcePaths.profileJSON("surface_profiles.json")
    }

    func configure(doc: [String: Any]) {
        surfaces.removeAll()
        let kindsMap = catalog["kinds"] as? [String: Any] ?? [:]
        let profilesMap = catalog["profiles"] as? [String: Any] ?? [:]
        for raw in (doc["entities"] as? [[String: Any]] ?? []) {
            let id = jsonStr(raw["id"])
            let kind = jsonStr(raw["kind"])
            guard let profName = kindsMap[kind] as? String, !profName.isEmpty,
                  var spec = profilesMap[profName] as? [String: Any] else { continue }
            if let phys = raw["physics"] as? [String: Any] {
                for (k, v) in phys { spec[k] = v }
            }
            surfaces[id] = SurfaceSpec(
                profile: profName,
                wetnessSource: jsonStr(spec["wetness_source"], "mud"),
                dryFriction: jsonFloat(spec["dry_friction"], 0.8),
                wetFriction: jsonFloat(spec["wet_friction"], 0.5),
                extra: spec
            )
        }
    }

    func sample(wood: Float, mud: Float) {
        wetnessWood = wood
        wetnessMud = mud
    }

    func moisture(_ id: String) -> Float {
        guard let s = surfaces[id] else { return 0 }
        return s.wetnessSource == "wood" ? wetnessWood : wetnessMud
    }

    func friction(_ id: String) -> Float {
        guard let s = surfaces[id] else { return 1.0 }
        return lerpf(s.dryFriction, s.wetFriction, moisture(id))
    }

    func tractionAcceleration(_ id: String, braking: Bool) -> Float {
        9.81 * friction(id) * (braking ? 1.55 : 1.8)
    }

    func describe(_ id: String) -> [String: Any] {
        guard let s = surfaces[id] else { return [:] }
        var out = s.extra
        out["profile"] = s.profile
        out["wetness"] = Double(moisture(id))
        out["friction"] = Double(friction(id))
        return out
    }
}

// ============================================================================
// RayHit & Native Physics Engine
// ============================================================================

struct RayHit {
    var t: Float
    var position: Vec3
    var normal: Vec3
    var entityId: String
}

struct SlideContact {
    var position: Vec3
    var normal: Vec3
    var penetration: Float
    var entityId: String
}

final class PhysicsEngine {
    static func raycast(world: VenusWorld, from: Vec3, to: Vec3, exclude: Set<String> = [], layerMask: UInt32 = 0xFFFF) -> RayHit? {
        let diff = to - from
        let dist = simd_length(diff)
        if dist < 1e-6 { return nil }
        let dir = diff / dist
        var best: RayHit? = nil
        var bestT = dist

        for ent in world.activeIndex?.ray(from: from, to: to) ?? world.entityList {
            if exclude.contains(ent.id) || !world.isVisibleInTree(ent) { continue }
            for col in ent.colliders {
                if !col.enabled || (col.layer & layerMask) == 0 { continue }
                let worldM = ent.worldTransform * col.localTransform
                let invM = simd_inverse(worldM)
                let lo = invM.transformPoint(from)
                let ldRaw = invM.transformDir(dir)
                let scaleFactor = simd_length(ldRaw)
                if scaleFactor < 1e-8 { continue }
                let ld = ldRaw / scaleFactor
                let maxLocalT = bestT * scaleFactor

                let localHit: (Float, Vec3)?
                switch col.kind {
                case .box(let half):
                    localHit = rayBox(lo, ld, half, maxLocalT)
                case .sphere(let r):
                    localHit = raySphere(lo, ld, r, maxLocalT)
                case .cylinder(let r, let h):
                    localHit = rayCylinder(lo, ld, r, h, maxLocalT)
                case .capsule(let r, let h):
                    localHit = rayCapsule(lo, ld, r, h, maxLocalT)
                case .trimesh(let bvh):
                    localHit = bvh.raycast(origin: lo, dir: ld, maxT: maxLocalT, doubleSided: true)
                }

                if let (lt, ln) = localHit {
                    let wt = lt / scaleFactor
                    if wt >= 0 && wt < bestT {
                        bestT = wt
                        let wp = from + dir * wt
                        var wn = worldM.normalMatrix.transformDir(ln)
                        wn = simd_length_squared(wn) > 1e-8 ? simd_normalize(wn) : Vec3(0, 1, 0)
                        best = RayHit(t: wt, position: wp, normal: wn, entityId: ent.id)
                    }
                }
            }
        }
        return best
    }

    /// Depenetrate a sphere against all colliders in world (used for CharacterBody capsule sweep).
    static func collideSphere(world: VenusWorld, center: Vec3, radius: Float, exclude: Set<String> = [], layerMask: UInt32 = 1 | 8) -> [SlideContact] {
        var contacts: [SlideContact] = []
        for ent in world.activeIndex?.sphere(center: center, radius: radius) ?? world.entityList {
            if exclude.contains(ent.id) || !world.isVisibleInTree(ent) { continue }
            for col in ent.colliders {
                if !col.enabled || (col.layer & layerMask) == 0 { continue }
                let worldM = ent.worldTransform * col.localTransform
                let invM = simd_inverse(worldM)
                let lc = invM.transformPoint(center)
                // Approximate uniform/max scale for radius in local space
                let sx = simd_length(Vec3(worldM.columns.0.x, worldM.columns.0.y, worldM.columns.0.z))
                let sy = simd_length(Vec3(worldM.columns.1.x, worldM.columns.1.y, worldM.columns.1.z))
                let sz = simd_length(Vec3(worldM.columns.2.x, worldM.columns.2.y, worldM.columns.2.z))
                let minScale = max(min(sx, min(sy, sz)), 1e-4)
                let lr = radius / minScale

                switch col.kind {
                case .box(let half):
                    let clamped = simd_clamp(lc, -half, half)
                    let diff = lc - clamped
                    let d2 = simd_length_squared(diff)
                    if d2 < lr * lr {
                        let d = sqrtf(d2)
                        var ln: Vec3
                        var pen: Float
                        if d > 1e-5 {
                            ln = diff / d
                            pen = (lr - d) * minScale
                        } else {
                            // Inside box: push along shallowest axis
                            let dists = half - simd_abs(lc)
                            if dists.y <= dists.x && dists.y <= dists.z {
                                ln = Vec3(0, lc.y >= 0 ? 1 : -1, 0); pen = (dists.y + lr) * sy
                            } else if dists.x <= dists.z {
                                ln = Vec3(lc.x >= 0 ? 1 : -1, 0, 0); pen = (dists.x + lr) * sx
                            } else {
                                ln = Vec3(0, 0, lc.z >= 0 ? 1 : -1); pen = (dists.z + lr) * sz
                            }
                        }
                        let wn = simd_normalize(worldM.normalMatrix.transformDir(ln))
                        contacts.append(SlideContact(position: worldM.transformPoint(clamped), normal: wn, penetration: pen, entityId: ent.id))
                    }
                case .sphere(let sr):
                    let d = simd_length(lc)
                    if d < sr + lr {
                        let ln = d > 1e-5 ? (lc / d) : Vec3(0, 1, 0)
                        let wn = simd_normalize(worldM.normalMatrix.transformDir(ln))
                        contacts.append(SlideContact(position: worldM.transformPoint(ln * sr), normal: wn, penetration: (sr + lr - d) * minScale, entityId: ent.id))
                    }
                case .cylinder(let cr, let ch):
                    let hy = ch * 0.5
                    let cy = clampf(lc.y, -hy, hy)
                    let radial = Vec2(lc.x, lc.z)
                    let rd = simd_length(radial)
                    let clampedR = rd > cr ? (radial / rd * cr) : radial
                    let closest = Vec3(clampedR.x, cy, clampedR.y)
                    let diff = lc - closest
                    let d = simd_length(diff)
                    if d < lr {
                        let ln = d > 1e-5 ? (diff / d) : Vec3(0, 1, 0)
                        let wn = simd_normalize(worldM.normalMatrix.transformDir(ln))
                        contacts.append(SlideContact(position: worldM.transformPoint(closest), normal: wn, penetration: (lr - d) * minScale, entityId: ent.id))
                    }
                case .capsule(let cr, let ch):
                    let halfSeg = max(0, ch * 0.5 - cr)
                    let segPt = Vec3(0, clampf(lc.y, -halfSeg, halfSeg), 0)
                    let diff = lc - segPt
                    let d = simd_length(diff)
                    if d < cr + lr {
                        let ln = d > 1e-5 ? (diff / d) : Vec3(0, 1, 0)
                        let wn = simd_normalize(worldM.normalMatrix.transformDir(ln))
                        contacts.append(SlideContact(position: worldM.transformPoint(segPt + ln * cr), normal: wn, penetration: (cr + lr - d) * minScale, entityId: ent.id))
                    }
                case .trimesh(let bvh):
                    bvh.querySphere(center: lc, radius: lr) { tri in
                        let q = closestPointOnTriangle(lc, tri.a, tri.b, tri.c)
                        let diff = lc - q
                        let d2 = simd_length_squared(diff)
                        if d2 < lr * lr {
                            let d = sqrtf(d2)
                            var ln = d > 1e-5 ? (diff / d) : tri.normal
                            if ln.y < 0 && tri.normal.y > 0.2 { ln = tri.normal }
                            let wn = simd_normalize(worldM.normalMatrix.transformDir(ln))
                            contacts.append(SlideContact(position: worldM.transformPoint(q), normal: wn, penetration: (lr - d) * minScale, entityId: ent.id))
                        }
                    }
                }
            }
        }
        return contacts
    }

    /// CharacterBody3D-style capsule move_and_slide (feet at position, capsule spans [0, height]).
    static func moveCapsule(
        world: VenusWorld,
        position: inout Vec3,
        velocity: inout Vec3,
        radius: Float = 0.29,
        height: Float = 1.55,
        dt: Float,
        floorMaxAngleRad: Float = deg2rad(48.0),
        exclude: Set<String> = [],
        layerMask: UInt32 = 1 | 8,
        canStep: Bool = false
    ) -> (onFloor: Bool, floorEntity: String, hitEntities: [String]) {
        let minFloorNormalY = cosf(floorMaxAngleRad)
        let subSteps = max(1, Int(ceilf(simd_length(velocity) * dt / (radius * 0.5))))
        let subDt = dt / Float(subSteps)
        var onFloor = false
        var floorEntity = ""
        var hitEntities: [String] = []

        for _ in 0..<subSteps {
            let start = position
            position += velocity * subDt
            // Resolve capsule as 3 stacked spheres covering [radius, height - radius]
            let lowerY = radius
            let upperY = max(radius, height - radius)
            let midY = (lowerY + upperY) * 0.5
            let offsets: [Float] = [lowerY, midY, upperY]
            var blockedTread: String?
            for iteration in 0..<3 {
                var maxPen: Float = 0
                for oy in offsets {
                    let c = position + Vec3(0, oy, 0)
                    let contacts = collideSphere(world: world, center: c, radius: radius, exclude: exclude, layerMask: layerMask)
                    // Probe a tread just past the leading edge of the foot. Only a
                    // grounded character can step up, never a falling or jumping one.
                    let forward = Vec3(velocity.x, 0, velocity.z)
                    if canStep && iteration == 0 && oy == lowerY && velocity.y <= 0.1 && velocity.y >= -1.5
                        && simd_length_squared(forward) > 0.01 && contacts.contains(where: {
                            $0.position.y > start.y + 0.012 && $0.normal.y < 0.96 && simd_dot($0.normal, forward) < -0.05
                        }) {
                        let lead = position + simd_normalize(forward) * (radius + 0.025)
                        let probe = Vec3(lead.x, start.y, lead.z)
                        let stepHeight: Float = 0.26
                        if let tread = raycast(world: world, from: probe + Vec3(0, stepHeight + 0.005, 0),
                                               to: probe, exclude: exclude, layerMask: layerMask),
                           tread.normal.y >= minFloorNormalY, tread.position.y > start.y + 0.012,
                           tread.position.y <= start.y + stepHeight, world.entities[tread.entityId]?.isRigid != true {
                            let raised = Vec3(position.x, tread.position.y + 0.001, position.z)
                            let clear = offsets.allSatisfy { offset in
                                !collideSphere(world: world, center: raised + Vec3(0, offset, 0),
                                               radius: radius, exclude: exclude, layerMask: layerMask)
                                    .contains { $0.penetration > 0.002 }
                            }
                            if clear {
                                position = raised
                                velocity.y = 0
                                onFloor = true
                                floorEntity = tread.entityId
                                continue
                            }
                            // A horizontal tread without clearance acts as a wall.
                            // Do not turn forward velocity into lift at its rounded
                            // foot contact, or let the ceiling push us into the step.
                            if tread.normal.y > 0.999 { blockedTread = tread.entityId }
                        }
                    }
                    // Adjacent triangles can report the same contact. Account for
                    // earlier corrections instead of applying duplicate displacements.
                    let originalPosition = position
                    for ct in contacts {
                        var normal = ct.normal
                        var depth = ct.penetration
                        if oy == lowerY, ct.entityId == blockedTread, ct.position.y > start.y + 0.012, normal.y > 0 {
                            let horizontal = Vec3(normal.x, 0, normal.z)
                            let length = simd_length(horizontal)
                            if length > 1e-4 {
                                normal = horizontal / length
                                // Resolve to the sphere's cross-section at the rim.
                                // Keep lateral sliding and the grounded foot height.
                                let dy = c.y - ct.position.y
                                depth = sqrtf(max(0, radius * radius - dy * dy)) - simd_dot(c - ct.position, normal)
                            }
                        }
                        let penetration = depth - max(0, simd_dot(position - originalPosition, normal))
                        if penetration > 0.0005 {
                            position += normal * penetration
                            maxPen = max(maxPen, penetration)
                            let vn = simd_dot(velocity, normal)
                            if vn < 0 {
                                velocity -= normal * vn
                            }
                            if normal.y >= minFloorNormalY {
                                onFloor = true
                                floorEntity = ct.entityId
                            }
                            if !hitEntities.contains(ct.entityId) { hitEntities.append(ct.entityId) }
                        }
                    }
                }
                if maxPen < 0.001 { break }
            }
        }

        // Floor snap check when walking down gentle slopes
        if !onFloor && velocity.y <= 0.1 {
            if let hit = raycast(world: world, from: position + Vec3(0, 0.18, 0), to: position - Vec3(0, 0.35, 0), exclude: exclude, layerMask: layerMask),
               hit.normal.y >= minFloorNormalY {
                let drop = position.y - hit.position.y
                if drop >= -0.02 && drop <= 0.28 {
                    position.y = hit.position.y
                    if velocity.y < 0 { velocity.y = 0 }
                    onFloor = true
                    floorEntity = hit.entityId
                }
            }
        }
        return (onFloor, floorEntity, hitEntities)
    }

    // ========================================================================
    // physics.probe (ray + 1 kg sliding test block)
    // ========================================================================

    static func runPhysicsProbe(world: VenusWorld, options: [String: Any]) -> [String: Any] {
        world.withCollisionIndex { _ in physicsProbe(world: world, options: options) }
    }

    private static func physicsProbe(world: VenusWorld, options: [String: Any]) -> [String: Any] {
        let seconds = jsonFloat(options["time_s"], 0)
        world.sampleTime(seconds)
        let origin = jsonVec3(options["origin_m"], Vec3(0, 5, 0))
        let depth = jsonFloat(options["depth_m"], 25.0)
        let mode = jsonStr(options["mode"], "ray")
        guard let hit = raycast(world: world, from: origin, to: origin + Vec3(0, -depth, 0)) else {
            return ["hit": false, "mode": mode, "time_s": Double(seconds)]
        }
        let ent = world.entities[hit.entityId]
        let friction = world.contact.friction(hit.entityId)
        var result: [String: Any] = [
            "hit": true,
            "mode": mode,
            "time_s": Double(seconds),
            "entity": hit.entityId,
            "position_m": v3Array(hit.position),
            "normal": v3Array(hit.normal),
            "collider_friction": Double(friction),
            "surface": world.contact.describe(hit.entityId),
        ]
        if let e = ent, e.kind == "crate" {
            result["mass_kg"] = Double(e.massKg)
        }
        if mode == "slide" {
            result["slide"] = runSlide(world: world, hit: hit, options: options)
        }
        return result
    }

    private static func runSlide(world: VenusWorld, hit: RayHit, options: [String: Any]) -> [String: Any] {
        if hit.normal.y < 0.4 { return ["status": "slope_too_steep"] }
        let dirXZ = jsonVec2(options["direction_xz"], Vec2(0, -1))
        let rawDir = Vec3(dirXZ.x, 0, dirXZ.y)
        let projected = rawDir - hit.normal * simd_dot(rawDir, hit.normal)
        let tangent = simd_length_squared(projected) > 1e-8 ? simd_normalize(projected) : Vec3(0, 0, -1)
        let speed = jsonFloat(options["speed_mps"], 2.5)
        let duration = jsonFloat(options["duration_s"], 3.0)
        let dt: Float = 1.0 / 60.0
        let totalTicks = Int(ceilf(duration / dt))

        var pos = hit.position + Vec3(0, 0.08, 0)
        let initial = pos
        var previous = pos
        var vel = tangent * speed
        var distance: Float = 0
        var stationaryTicks = 0
        var ticks = 0
        var touched: [String] = [hit.entityId]
        var launchSpeed: Float = 0
        var stopTick = 0
        var samples: [[String: Any]] = []
        var status = "time_limit"
        var lastEntity = hit.entityId

        for _ in 0..<totalTicks {
            ticks += 1
            // Ground check directly underneath test block
            let gHit = raycast(world: world, from: pos + Vec3(0, 0.25, 0), to: pos - Vec3(0, 0.5, 0))
            if let g = gHit, pos.y - g.position.y <= 0.14 {
                lastEntity = g.entityId
                if !touched.contains(g.entityId) { touched.append(g.entityId) }
                pos.y = g.position.y + 0.08
                let n = g.normal
                // Remove velocity into surface
                let vn = simd_dot(vel, n)
                if vn < 0 { vel -= n * vn }
                // Tangential gravity + Coulomb friction (mu * g * n.y)
                let grav = Vec3(0, -9.81, 0)
                let gravTan = grav - n * simd_dot(grav, n)
                vel += gravTan * dt
                let mu = world.contact.friction(g.entityId)
                let spd = simd_length(vel)
                let decel = mu * 9.81 * max(n.y, 0.1) * dt
                if spd <= decel {
                    vel = .zero
                } else {
                    vel *= (spd - decel) / spd
                }
            } else {
                vel.y -= 9.81 * dt
            }
            pos += vel * dt
            let velocity = simd_length(vel)
            if ticks == 1 { launchSpeed = velocity }
            distance += hypotf(pos.x - previous.x, pos.z - previous.z)
            previous = pos
            if ticks == 1 || ticks % 6 == 0 {
                samples.append(["t_s": Double(Float(ticks) * dt), "position_m": v3Array(pos), "speed_mps": Double(velocity)])
            }
            if velocity < 0.04 && gHit != nil {
                stationaryTicks += 1
                if stationaryTicks == 1 { stopTick = ticks }
                if stationaryTicks >= 6 { status = "stopped"; break }
            } else {
                stationaryTicks = 0
            }
        }
        return [
            "status": status,
            "mass_kg": 1.0,
            "initial_velocity_mps": v3Array(tangent * speed),
            "first_tick_speed_mps": Double(launchSpeed),
            "final_speed_mps": Double(simd_length(vel)),
            "path_xz_m": Double(distance),
            "start_m": v3Array(initial),
            "end_m": v3Array(pos),
            "elapsed_s": Double(Float(ticks) * dt),
            "stopping_time_s": status == "stopped" ? Double(Float(stopTick) * dt) : NSNull(),
            "contacts": touched,
            "samples": samples,
            "stopped_on_initial_entity": status == "stopped" && lastEntity == hit.entityId,
        ]
    }

    // ========================================================================
    // scene.spatial (bounds, nearby, overlaps, line_of_sight, ground)
    // ========================================================================

    static func groundBelow(world: VenusWorld, x: Float, startY: Float, z: Float, exclude: Set<String> = []) -> (hit: Bool, y: Float, normal: Vec3, entity: String) {
        if let h = raycast(world: world, from: Vec3(x, startY, z), to: Vec3(x, -100, z), exclude: exclude) {
            return (true, h.position.y, h.normal, h.entityId)
        }
        return (false, world.surfaceHeight(x, z), Vec3(0, 1, 0), "")
    }

    static func entitySpatialRecord(world: VenusWorld, ent: SceneEntity, withGround: Bool = true) -> [String: Any] {
        let box = world.entityWorldAABB(ent)
        let hasBox = box.isValid
        let pos = ent.worldTransform.translationVec
        let matrix = ent.worldTransform
        // Preserve parent scale/rotation, including shear, without a lossy TRS decomposition.
        let columns = (0..<4).flatMap { column in (0..<4).map { row in Double(matrix[column][row]) } }
        var rec: [String: Any] = [
            "world_matrix": columns,
            "id": ent.id,
            "name": ent.name,
            "kind": ent.kind,
            "visible": world.isVisibleInTree(ent),
            "parent": ent.parentId ?? NSNull(),
            "position_m": v3Array(pos),
            "rotation_deg": [Double(rad2deg(ent.rotationRad.x)), Double(rad2deg(ent.rotationRad.y)), Double(rad2deg(ent.rotationRad.z))],
            "scale": v3Array(ent.scale),
            "has_bounds": hasBox,
            "has_collider": !ent.colliders.isEmpty,
        ]
        if hasBox {
            let center = box.center
            rec["aabb_min_m"] = v3Array(box.min)
            rec["aabb_max_m"] = v3Array(box.max)
            rec["center_m"] = v3Array(center)
            rec["size_m"] = v3Array(box.size)
            if withGround && !["terrain", "blank_ground", "water", "ridge"].contains(ent.kind) {
                let g = groundBelow(world: world, x: center.x, startY: box.max.y + 0.5, z: center.z, exclude: [ent.id])
                rec["ground_y_m"] = Double(g.y)
                rec["ground_entity"] = g.entity
                rec["height_above_ground_m"] = Double(box.min.y - g.y)
            }
        } else {
            rec["center_m"] = v3Array(pos)
            rec["size_m"] = [0.0, 0.0, 0.0]
            if withGround && ent.kind == "light" {
                let g = groundBelow(world: world, x: pos.x, startY: pos.y + 0.5, z: pos.z)
                rec["ground_y_m"] = Double(g.y)
                rec["height_above_ground_m"] = Double(pos.y - g.y)
            }
        }
        return rec
    }

    static func runSpatial(world: VenusWorld, params: [String: Any]) -> [String: Any] {
        let start = DispatchTime.now().uptimeNanoseconds
        let wasCached = world.cachedIndex != nil
        return world.withCollisionIndex { index in
            index.rays = 0
            index.rayCandidates = 0
            index.overlapCandidates = 0
            index.detailedRows = 0
            var result = spatial(world: world, params: params, index: index)
            result["stats"] = [
                "native_compute_ms": Double(DispatchTime.now().uptimeNanoseconds - start) / 1e6,
                "index_cached": wasCached, "indexed_entities": index.tree.count,
                "ray_count": index.rays, "ray_candidates": index.rayCandidates,
                "overlap_candidates": index.overlapCandidates, "bounds_rows": index.detailedRows,
            ] as [String: Any]
            return result
        }
    }

    private static func spatial(world: VenusWorld, params: [String: Any], index: CollisionCandidates) -> [String: Any] {
        let mode = jsonStr(params["mode"], "bounds")

        if mode == "bounds" {
            let ids = Set((params["ids"] as? [Any] ?? []).compactMap { $0 as? String })
            let kindFilter = jsonStr(params["kind"])
            let tagFilter = jsonStr(params["tag"])
            let textFilter = jsonStr(params["text"]).lowercased()
            let withGround = jsonBool(params["include_ground"], true)
            let offset = max(0, jsonInt(params["offset"], 0))
            let limit = max(0, jsonInt(params["limit"], 64))
            var total = 0
            var rows: [[String: Any]] = []
            for ent in world.entityList {
                if !ids.isEmpty && !ids.contains(ent.id) { continue }
                if !kindFilter.isEmpty && ent.kind != kindFilter { continue }
                if !tagFilter.isEmpty && !ent.tags.contains(tagFilter) { continue }
                if !textFilter.isEmpty {
                    let hay = "\(ent.id) \(ent.name) \(ent.kind)".lowercased()
                    if !hay.contains(textFilter) { continue }
                }
                if total >= offset && rows.count < limit {
                    rows.append(entitySpatialRecord(world: world, ent: ent, withGround: withGround))
                }
                total += 1
            }
            index.detailedRows = rows.count
            return ["mode": "bounds", "total": total, "offset": offset, "items": rows]
        }

        if mode == "nearby" {
            var origin = Vec3.zero
            var originBox = AABB.empty
            let sourceId = jsonStr(params["entity"])
            if !sourceId.isEmpty {
                guard let se = world.entities[sourceId] else { return ["error": "entity_missing", "id": sourceId] }
                originBox = world.entityWorldAABB(se)
                origin = originBox.isValid ? originBox.center : se.worldTransform.translationVec
            } else {
                origin = jsonVec3(params["origin_m"])
            }
            let radius = jsonFloat(params["radius_m"], 10.0)
            let excludeKinds = Set((params["exclude_kinds"] as? [Any] ?? ["terrain", "blank_ground", "ridge"]).compactMap { $0 as? String })
            var hits: [(Float, [String: Any])] = []
            for ent in world.entityList {
                if ent.id == sourceId || excludeKinds.contains(ent.kind) { continue }
                let box = world.entityWorldAABB(ent)
                let center = box.isValid ? box.center : ent.worldTransform.translationVec
                let centerDist = simd_distance(origin, center)
                let gap: Float = (originBox.isValid && box.isValid) ? aabbGap(originBox, box) : (box.isValid ? pointAABBGap(origin, box) : centerDist)
                if gap <= radius || centerDist <= radius {
                    hits.append((gap, [
                        "id": ent.id,
                        "name": ent.name,
                        "kind": ent.kind,
                        "center_m": v3Array(center),
                        "center_distance_m": Double(centerDist),
                        "surface_gap_m": Double(gap),
                        "has_collider": !ent.colliders.isEmpty,
                    ]))
                }
            }
            hits.sort { $0.0 < $1.0 }
            let limit = max(0, jsonInt(params["limit"], 32))
            return ["mode": "nearby", "origin_m": v3Array(origin), "radius_m": Double(radius), "total": hits.count, "items": hits.prefix(limit).map { $0.1 }]
        }

        if mode == "overlaps" {
            let tol = jsonFloat(params["tolerance_m"], 0.02)
            let floatThresh = jsonFloat(params["float_threshold_m"], 0.08)
            let sinkThresh = jsonFloat(params["sink_threshold_m"], 0.15)
            let includeHierarchy = jsonBool(params["include_hierarchy"], false)
            let targetId = jsonStr(params["entity"])
            if !targetId.isEmpty && world.entities[targetId] == nil {
                return ["error": "entity_missing", "id": targetId]
            }
            let ignored: Set<String> = ["terrain", "blank_ground", "water", "trail", "ridge", "grass", "light"]
            var candidates: [(SceneEntity, AABB)] = []
            var floating: [[String: Any]] = []
            var sunk: [[String: Any]] = []
            for ent in world.entityList {
                if ignored.contains(ent.kind) || !world.isVisibleInTree(ent) { continue }
                let box = world.entityWorldAABB(ent)
                guard box.isValid else { continue }
                candidates.append((ent, box))
                if targetId.isEmpty || ent.id == targetId {
                    let g = groundBelow(world: world, x: box.center.x, startY: box.max.y + 0.5, z: box.center.z, exclude: [ent.id])
                    let h = box.min.y - g.y
                    if h > floatThresh {
                        floating.append(["id": ent.id, "kind": ent.kind, "height_above_ground_m": Double(h), "ground_entity": g.entity])
                    } else if h < -sinkThresh {
                        sunk.append(["id": ent.id, "kind": ent.kind, "depth_below_ground_m": Double(-h), "ground_entity": g.entity])
                    }
                }
            }
            let sampleLimit = max(0, jsonInt(params["sample_limit"], Int.max))
            var intersectionCount = 0
            var intersections: [[String: Any]] = []
            let visualTree = SceneBroadphase(boxes: candidates.map { $0.1 })
            func consider(_ i: Int, _ j: Int) {
                let (ea, ba) = candidates[i], (eb, bb) = candidates[j]
                index.overlapCandidates += 1
                if !includeHierarchy && (world.isAncestor(ea.id, of: eb.id) || world.isAncestor(eb.id, of: ea.id)) { return }
                let inter = ba.intersection(bb)
                let sz = inter.size
                if min(sz.x, min(sz.y, sz.z)) <= tol { return }
                intersectionCount += 1
                if intersections.count >= sampleLimit { return }
                intersections.append([
                    "a": ea.id,
                    "b": eb.id,
                    "overlap_size_m": v3Array(sz),
                    "overlap_volume_m3": Double(inter.volume),
                ])
            }
            if targetId.isEmpty {
                for i in candidates.indices {
                    // Preserve order until the requested sample is full. The
                    // remaining count is independent of traversal order.
                    for j in visualTree.query(candidates[i].1, after: i, ordered: intersections.count < sampleLimit) {
                        consider(i, j)
                    }
                }
            } else if let i = candidates.firstIndex(where: { $0.0.id == targetId }) {
                for j in visualTree.query(candidates[i].1) where i != j {
                    consider(min(i, j), max(i, j))
                }
            }
            return ["mode": "overlaps", "checked_entities": candidates.count, "intersections_count": intersectionCount, "intersections": intersections, "floating": floating, "sunk": sunk]
        }

        if mode == "line_of_sight" {
            var fromPt = Vec3.zero
            var toPt = Vec3.zero
            var exclude = Set<String>()
            if let cid = params["from_camera"] as? String {
                guard let cam = world.cameras.first(where: { $0.id == cid }) else {
                    return ["error": "camera_missing", "camera": cid]
                }
                fromPt = cam.position
            } else if let fid = params["from_entity"] as? String {
                guard let ent = world.entities[fid] else { return ["error": "entity_missing", "id": fid] }
                let b = world.entityWorldAABB(ent)
                fromPt = b.isValid ? b.center : ent.worldTransform.translationVec
                exclude.insert(fid)
            } else {
                fromPt = jsonVec3(params["from_m"])
            }
            if let tid = params["to_entity"] as? String {
                guard let ent = world.entities[tid] else { return ["error": "entity_missing", "id": tid] }
                let b = world.entityWorldAABB(ent)
                toPt = b.isValid ? b.center : ent.worldTransform.translationVec
                exclude.insert(tid)
            } else {
                toPt = jsonVec3(params["to_m"])
            }
            let dist = simd_distance(fromPt, toPt)
            guard let hit = raycast(world: world, from: fromPt, to: toPt, exclude: exclude) else {
                return ["mode": "line_of_sight", "clear": true, "from_m": v3Array(fromPt), "to_m": v3Array(toPt), "distance_m": Double(dist), "hit_entity": NSNull()]
            }
            return [
                "mode": "line_of_sight",
                "clear": false,
                "from_m": v3Array(fromPt),
                "to_m": v3Array(toPt),
                "distance_m": Double(dist),
                "hit_entity": hit.entityId,
                "hit_position_m": v3Array(hit.position),
                "hit_normal": v3Array(hit.normal),
                "hit_distance_m": Double(simd_distance(fromPt, hit.position)),
            ]
        }

        if mode == "ground" {
            let pts = params["points_xz"] as? [Any] ?? []
            var samples: [[String: Any]] = []
            for p in pts {
                let xz = jsonVec2(p)
                let g = groundBelow(world: world, x: xz.x, startY: 200, z: xz.y)
                let slope = rad2deg(acosf(clampf(g.normal.y, -1, 1)))
                samples.append([
                    "xz": [Double(xz.x), Double(xz.y)],
                    "hit": g.hit,
                    "y_m": Double(g.y),
                    "normal": v3Array(g.normal),
                    "slope_deg": Double(slope),
                    "entity": g.entity,
                    "walkable": slope <= 38.0,
                ])
            }
            return ["mode": "ground", "count": samples.count, "samples": samples]
        }

        return ["error": "invalid_mode", "mode": mode]
    }
}
