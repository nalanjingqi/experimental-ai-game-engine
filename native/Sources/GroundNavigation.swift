import Foundation
import simd

private func horizontal(_ p: Vec3) -> Vec2 { Vec2(p.x, p.z) }

/// Local 2.5D walkable grid. Edges are sampled on actual collision surfaces,
/// including different elevations at the same XZ (bridges/underpasses).
private final class GroundPlanner {
    let sim: NativeGameSim
    let exclude: Set<String>
    let radius = VenusActionProfile.shared.capsuleRadiusM
    let height = VenusActionProfile.shared.standingHeightM
    let step: Float = 0.26
    let drop: Float = 0.28
    let slopeNormal = cosf(deg2rad(48))
    let spacing: Float = 0.40
    // Exhaust the standard 80 m ground before reporting no path. Larger
    // searches have a hard budget and return search_limit, never no_path.
    let nodeLimit = 48000
    var expanded = 0
    var firstBlock: [String:Any]?
    var limited = false

    init(_ sim: NativeGameSim, actorId: String) {
        self.sim = sim
        self.exclude = [actorId]
    }

    private func blocked(_ point: Vec3, _ id: String, _ reason: String) -> Vec3? {
        if firstBlock == nil {
            firstBlock = ["position_m": v3Array(point), "entity": id, "reason": reason]
        }
        return nil
    }

    private func support(_ xz: Vec2, above y: Float, padding: Float = 0.045) -> Vec3? {
        let here = Vec3(xz.x, y, xz.y)
        guard let hit = PhysicsEngine.raycast(world: sim.world, from: here + Vec3(0, step + 0.005, 0),
                                               to: here - Vec3(0, drop + 0.001, 0), exclude: exclude, layerMask: 1 | 8) else {
            return blocked(here, "", "missing_ground")
        }
        let foot = hit.position
        if hit.t < 0.0049 || foot.y < y - drop - 0.0001 {
            return blocked(foot, hit.entityId, "step_height")
        }
        if hit.normal.y < slopeNormal { return blocked(foot, hit.entityId, "slope") }
        if sim.world.entities[hit.entityId]?.isRigid == true { return blocked(foot, hit.entityId, "dynamic_floor") }
        let fluid = sim.physics.sampleFluid(at: foot + Vec3(0, 0.25, 0))
        if fluid.inFluid && fluid.surfaceY - foot.y >= 0.95 { return blocked(foot, fluid.entityId, "deep_water") }

        // Allow the leading foot to rise by one tread. Check everything above
        // that band, with a small lateral margin for rounded turns. Keep the
        // true top at standing height so we never plan through a low lintel.
        let r = radius + padding
        let lower = r + step, upper = max(lower, height - r)
        for dy in [lower, (lower + upper) * 0.5, upper] {
            let contacts = PhysicsEngine.collideSphere(world: sim.world, center: foot + Vec3(0, dy, 0),
                                                        radius: r, exclude: exclude)
            if let contact = contacts.first(where: { $0.penetration > 0.001 }) {
                let overhead = contact.normal.y < -0.45 || contact.position.y > foot.y + upper + 0.01
                return blocked(contact.position, contact.entityId, overhead ? "headroom" : "obstacle")
            }
        }
        return foot
    }

    /// Validate the whole edge. A straight line of sight at eye height alone
    /// would cut corners, cross gaps, and falsely walk off tall ledges.
    private func edge(_ a: Vec3, _ b: Vec2, tolerance: Float = 0) -> Vec3? {
        let delta = b - horizontal(a)
        let length = simd_length(delta)
        guard length.isFinite && length <= 1024 else { limited = true; return nil }
        let count = max(1, Int(ceilf(length / 0.16)))
        var point = a
        for i in 1...count {
            let xz = horizontal(a) + delta * (Float(i) / Float(count))
            guard let next = support(xz, above: point.y) else {
                // A solid target need only be approached within reach.
                if tolerance > 0 && simd_distance(horizontal(point), b) <= tolerance - 0.025 { return point }
                return nil
            }
            point = next
        }
        return point
    }

    private struct Cell: Hashable {
        let x, z, level: Int
    }

    private struct Item {
        let cell: Cell
        let cost, estimate: Float
        let sequence: Int
        func before(_ other: Item) -> Bool {
            if estimate != other.estimate { return estimate < other.estimate }
            if cost != other.cost { return cost > other.cost }
            return sequence < other.sequence
        }
    }

    private struct Frontier {
        var heap: [Item] = []
        mutating func insert(_ item: Item) {
            var i = heap.count
            heap.append(item)
            while i > 0 && item.before(heap[(i - 1) / 2]) {
                heap[i] = heap[(i - 1) / 2]
                i = (i - 1) / 2
            }
            heap[i] = item
        }
        mutating func pop() -> Item? {
            guard let first = heap.first else { return nil }
            let tail = heap.removeLast()
            if !heap.isEmpty {
                var i = 0
                while 2 * i + 1 < heap.count {
                    var j = 2 * i + 1
                    if j + 1 < heap.count && heap[j + 1].before(heap[j]) { j += 1 }
                    if !heap[j].before(tail) { break }
                    heap[i] = heap[j]
                    i = j
                }
                heap[i] = tail
            }
            return first
        }
    }

    private func simplify(_ points: [Vec3]) -> [Vec3] {
        guard points.count > 2 else { return points }
        var route = [points[0]]
        var i = 0
        while i + 1 < points.count {
            var j = min(points.count - 1, i + 24)
            while j > i + 1 {
                if let end = edge(points[i], horizontal(points[j])), abs(end.y - points[j].y) < 0.10 { break }
                j -= 1
            }
            route.append(points[j])
            i = j
        }
        return route
    }

    func plan(start: Vec3, target: Vec2, tolerance: Float) -> [Vec3]? {
        sim.world.withCollisionIndex { _ in
            guard let origin = support(horizontal(start), above: start.y, padding: 0) else { return nil }
            if let end = edge(origin, target, tolerance: tolerance) { return [origin, end] }
            if limited { return nil }
            let startXZ = horizontal(origin)
            let initial = Cell(x: 0, z: 0, level: 0)
            var frontier = Frontier()
            var positions = [initial: origin]
            var costs: [Cell:Float] = [initial: 0]
            var parent: [Cell:Cell] = [:]
            var sequence = 0
            frontier.insert(Item(cell: initial, cost: 0, estimate: simd_distance(startXZ, target), sequence: 0))
            let directions = [(0,-1), (-1,0), (1,0), (0,1), (-1,-1), (1,-1), (-1,1), (1,1)]
            while let item = frontier.pop() {
                let key = item.cell
                guard costs[key] == item.cost, let position = positions[key] else { continue }
                guard expanded < nodeLimit else { limited = true; return nil }
                expanded += 1
                let distance = simd_distance(horizontal(position), target)
                if distance < tolerance + spacing * 1.5, let end = edge(position, target, tolerance: tolerance) {
                    var reverse = [end]
                    var cursor: Cell? = key
                    while let c = cursor, let point = positions[c] {
                        if simd_distance(point, reverse.last!) > 0.001 { reverse.append(point) }
                        cursor = parent[c]
                    }
                    return simplify(reverse.reversed())
                }
                for (dx, dz) in directions {
                    let x = key.x + dx, z = key.z + dz
                    let point = startXZ + Vec2(Float(x), Float(z)) * spacing
                    let total = item.cost + spacing * (dx == 0 || dz == 0 ? 1 : sqrtf(2))
                    // A one-cell transition cannot cross between two floors
                    // separated by a full standing capsule.
                    let local = Cell(x: x, z: z, level: key.level)
                    if let best = costs[local], best <= total + 0.00001 { continue }
                    guard let next = edge(position, point) else { continue }
                    let cell = Cell(x: x, z: z, level: Int(roundf((next.y - origin.y) / 0.50)))
                    if let best = costs[cell], best <= total + 0.00001 { continue }
                    positions[cell] = next
                    costs[cell] = total
                    parent[cell] = key
                    sequence += 1
                    frontier.insert(Item(cell: cell, cost: total, estimate: total + simd_distance(point, target), sequence: sequence))
                }
            }
            return nil
        }
    }
}

/// Executes through the same virtual stick and 60 Hz controller as manual
/// play. Planning never writes a transform, velocity or gameplay variable.
struct GroundNavigation {
    let ok: Bool
    let reason: String
    let target: Vec2
    let report: [String:Any]

    static func move(sim: NativeGameSim, player: NativePlayerController, targetXZ: Vec2,
                     entity: SceneEntity?, tolerance: Float, ticks: Int, options: [String:Any],
                     tick: () -> Void) -> GroundNavigation {
        let sprint = jsonBool(options["sprint"], false)
        let maxReplans = min(3, max(0, jsonInt(options["max_replans"], 2)))
        let planner = GroundPlanner(sim, actorId: player.actorId)
        var route: [Vec3] = []
        var target = targetXZ
        var plannedTarget = target
        var waypoint = 1, replans = 0, stillTicks = 0
        var previous = player.position
        var bestDistance = Float.greatestFiniteMagnitude
        var slowTicks = 0
        let wasVisible = entity?.visible ?? false
        defer { sim.input.releaseAll(clearEdges: true) }

        func result(_ reason: String) -> GroundNavigation {
            let data: [String:Any] = [
                "mode": "ground", "path_m": route.map(v3Array),
                "first_obstruction": planner.firstBlock as Any? ?? NSNull(),
                "replans": replans, "expanded_nodes": planner.expanded,
                "grid_spacing_m": Double(planner.spacing), "waypoint": min(waypoint, route.count),
            ]
            return GroundNavigation(ok: reason == "reached" || reason == "target_collected",
                                    reason: reason, target: target, report: data)
        }
        for frame in 0...ticks {
            if let e = entity {
                if wasVisible && !e.visible && sim.gameplay?.collectibles.contains(where: { $0.entity == e.id && $0.collected }) == true {
                    return result("target_collected")
                }
                target = horizontal(e.worldTransform.translationVec)
            }
            if player.swimming || player.climbing || player.gliding || player.clambering { return result("stuck") }
            let here = horizontal(player.position)
            if player.onFloor && simd_distance(here, target) <= tolerance { return result("reached") }
            if frame == ticks { return result("timeout") }
            let changedTarget = simd_distance(target, plannedTarget) > 0.25
            if route.isEmpty || stillTicks >= 24 || slowTicks >= 42 || changedTarget {
                if !route.isEmpty {
                    if replans >= maxReplans { return result("stuck") }
                    replans += 1
                }
                guard let path = planner.plan(start: player.position, target: target, tolerance: tolerance), path.count >= 2 else {
                    if planner.limited { return result("search_limit") }
                    return result(replans == 0 ? "no_path" : "stuck")
                }
                route = path
                plannedTarget = target
                waypoint = 1
                stillTicks = 0
                slowTicks = 0
                bestDistance = .greatestFiniteMagnitude
            }
            while waypoint + 1 < route.count && simd_distance(here, horizontal(route[waypoint])) <= 0.115 {
                waypoint += 1
                slowTicks = 0
                bestDistance = .greatestFiniteMagnitude
            }
            let aim = horizontal(route[waypoint])
            let remaining = simd_distance(here, aim)
            if remaining + 0.03 < bestDistance { bestDistance = remaining; slowTicks = 0 }
            else { slowTicks += 1 }
            sim.steerToward(targetXZ: aim, sprint: sprint && remaining > 1.8, autoJump: false,
                            stuckTicks: &stillTicks, lastPos: &previous)
            tick()
            sim.updateStuck(stuckTicks: &stillTicks, lastPos: &previous)
        }
        return result("timeout")
    }
}
