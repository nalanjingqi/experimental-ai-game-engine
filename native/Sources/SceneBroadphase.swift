import Foundation
import simd

/// Top-level immutable BVH over world bounds. Narrow-phase and tie-breaking
/// still run in scene order, including coincident ground and path surfaces.
final class SceneBroadphase {
    private struct Node {
        var bounds: AABB
        var children: (Int, Int)?
        var range: Range<Int>
    }

    private let boxes: [AABB]
    private var indices: [Int]
    private var nodes: [Node] = []

    init(boxes: [AABB]) {
        self.boxes = boxes
        self.indices = boxes.indices.filter { boxes[$0].isValid }
        if !indices.isEmpty {
            _ = build(indices.indices)
        }
    }

    var count: Int { indices.count }

    private func build(_ range: Range<Int>) -> Int {
        var b = AABB.empty
        var centers = AABB.empty
        for slot in range {
            let box = boxes[indices[slot]]
            b.merge(box)
            centers.expand(box.center)
        }
        let i = nodes.count
        nodes.append(Node(bounds: b, children: nil, range: range))
        if range.count > 8 {
            let size = centers.size
            let axis = size.x >= max(size.y, size.z) ? 0 : (size.y >= size.z ? 1 : 2)
            let pivot = centers.center[axis]
            var mid = range.lowerBound
            for slot in range where boxes[indices[slot]].center[axis] < pivot {
                indices.swapAt(slot, mid)
                mid += 1
            }
            // Avoid unbalanced recursion on clustered or coincident geometry.
            if min(mid - range.lowerBound, range.upperBound - mid) < range.count / 8 {
                mid = range.lowerBound + range.count / 2
            }
            let left = build(range.lowerBound..<mid)
            let right = build(mid..<range.upperBound)
            nodes[i].children = (left, right)
        }
        return i
    }

    func query(_ area: AABB, after: Int = -1, ordered: Bool = true) -> [Int] {
        collect(after: after, ordered: ordered) { $0.intersects(area) }
    }

    func querySegment(_ from: Vec3, _ to: Vec3) -> [Int] {
        let delta = to - from
        let slack = Vec3(repeating: 0.001)
        if delta.x == 0 && delta.z == 0 {
            return query(AABB(min: simd_min(from, to) - slack, max: simd_max(from, to) + slack))
        }
        // A diagonal segment through a city should not select every object
        // inside its bounding rectangle. Test normalized t in [0, 1].
        let inv = Vec3(abs(delta.x) > 1e-8 ? 1 / delta.x : 1e8,
                       abs(delta.y) > 1e-8 ? 1 / delta.y : 1e8,
                       abs(delta.z) > 1e-8 ? 1 / delta.z : 1e8)
        return collect(after: -1, ordered: true) { box in
            rayIntersectsAABB(from, inv, AABB(min: box.min - slack, max: box.max + slack), 1)
        }
    }

    private func collect(after: Int, ordered: Bool, test: (AABB) -> Bool) -> [Int] {
        guard !nodes.isEmpty else { return [] }
        var stack = [0]
        var hits: [Int] = []
        while let i = stack.popLast() {
            let node = nodes[i]
            if !test(node.bounds) { continue }
            if let (left, right) = node.children {
                stack.append(right)
                stack.append(left)
            } else {
                for slot in node.range {
                    let j = indices[slot]
                    if j > after && test(boxes[j]) { hits.append(j) }
                }
            }
        }
        if ordered { hits.sort() }
        return hits
    }
}

final class CollisionCandidates {
    let tree: SceneBroadphase
    private let entities: [SceneEntity]
    private var radiusFactor: Float = 1
    var rays = 0
    var rayCandidates = 0
    var overlapCandidates = 0
    var detailedRows = 0

    init(world: VenusWorld) {
        entities = world.entityList
        var boxes: [AABB] = []
        boxes.reserveCapacity(entities.count)
        for ent in entities {
            var box = AABB.empty
            for col in ent.colliders {
                let matrix = ent.worldTransform * col.localTransform
                let half: Vec3
                switch col.kind {
                case .sphere(let r): half = Vec3(repeating: r)
                case .box(let h): half = h
                case .capsule(let r, let h): half = Vec3(r, max(r, h * 0.5), r)
                case .cylinder(let r, let h): half = Vec3(r, h * 0.5, r)
                case .trimesh(let bvh):
                    if let root = bvh.nodes.first { box.merge(root.bounds.transformed(matrix)) }
                    half = .zero
                }
                if half != .zero { box.merge(AABB(min: -half, max: half).transformed(matrix)) }
                // The existing sphere narrow phase scales by the smallest basis
                // length, so use a conservative radius even with parent shear.
                let x = matrix.columns.0.xyz_vec3, y = matrix.columns.1.xyz_vec3, z = matrix.columns.2.xyz_vec3
                let minScale = max(1e-4, min(simd_length(x), min(simd_length(y), simd_length(z))))
                radiusFactor = max(radiusFactor, sqrtf(simd_reduce_max(x*x + y*y + z*z)) / minScale)
            }
            boxes.append(box)
        }
        tree = SceneBroadphase(boxes: boxes)
    }

    func ray(from: Vec3, to: Vec3) -> [SceneEntity] {
        let records = tree.querySegment(from, to)
        rays += 1
        rayCandidates += records.count
        return records.map { entities[$0] }
    }

    func sphere(center: Vec3, radius: Float) -> [SceneEntity] {
        let pad = Vec3(repeating: radius * radiusFactor + 0.001)
        return tree.query(AABB(min: center - pad, max: center + pad)).map { entities[$0] }
    }
}

extension VenusWorld {
    /// Scope acceleration to a read-only snapshot. A simulation tick never
    /// retains this active index; edited transforms invalidate the cached tree.
    func withCollisionIndex<T>(_ body: (CollisionCandidates) -> T) -> T {
        let previous = activeIndex
        let index = cachedIndex ?? CollisionCandidates(world: self)
        activeIndex = index
        cachedIndex = index
        defer { activeIndex = previous }
        return body(index)
    }
}
