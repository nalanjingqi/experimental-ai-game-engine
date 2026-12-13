import Foundation
import simd

// Metal's clip space is -w..w in XY and 0..w in Z, including orthographic passes.
struct VenusFrustum {
    private var planes: [Vec4]
    init(_ matrix: Mat4) {
        let (x,y,z,w) = matrix.transpose.columns
        planes = [w+x,w-x,w+y,w-y,z,w-z]
    }
    func sees(_ box: AABB) -> Bool {
        guard box.isValid else { return true }
        for p in planes {
            let support = Vec4(p.x >= 0 ? box.max.x : box.min.x, p.y >= 0 ? box.max.y : box.min.y,
                               p.z >= 0 ? box.max.z : box.min.z, 1)
            if simd_dot(support,p) < -0.00001 { return false }
        }
        return true
    }
}

private extension DrawItem {
    func cullBounds() -> AABB {
        if let (m,b) = staticLocalBounds, worldTransform == m, nodeName == "PrimitiveMesh" { return b }
        var b = mesh.localBounds
        if !instances.isEmpty {
            if let memo = instanceBounds { b = memo }
            else {
                b = .empty
                for m in instances { b.merge(mesh.localBounds.transformed(m)) }
                instanceBounds = b
            }
        }
        // Allow for GPU-only motion before and after the model transform.
        if material.motionType != 0 || material.isWater {
            let allowance = Vec3(repeating: max(2,abs(material.uvScale.x)*2))
            b.min -= allowance; b.max += allowance
        }
        let transformed = b.transformed(worldTransform)
        if nodeName == "PrimitiveMesh" { staticLocalBounds = (worldTransform, transformed) }
        return transformed
    }

    // Decorative placements inherit the host's material and pick ID, never a physics body.
    // Bucket once into 24m tiles. A tile can be rejected before touching any GPU instances.
    func decorations(_ entity: SceneEntity) -> [DrawItem] {
        if let groups = decorationGroups { return groups }
        guard let rows = entity.raw["decorations"] as? [[NSNumber]], !rows.isEmpty else {
            decorationGroups = []
            return []
        }
        var groups: [DrawItem] = [], keys: [SIMD2<Int>:Int] = [:]
        for row in rows where row.count >= 5 {
            let p = Vec3(row[0].floatValue,row[1].floatValue,row[2].floatValue)
            let yaw = row[3].floatValue, scale = row[4].floatValue
            guard simd_length_squared(p) < 1e12, yaw.isFinite, scale > 0, scale < 10000 else { continue }
            let key = SIMD2(Int(floorf(p.x/24)),Int(floorf(p.z/24)))
            let index = keys[key] ?? groups.count
            if index == groups.count {
                keys[key] = index
                let group = DrawItem(entityId:entityId,pickCode:pickCode,mesh:mesh,material:material)
                group.castShadow = castShadow
                groups.append(group)
            }
            let placement = Mat4.translation(p) * Mat4.rotationY(deg2rad(yaw)) * Mat4.scale(Vec3(repeating:scale))
            groups[index].instances.append(placement * localTransform)
        }
        var cluster = AABB.empty
        for group in groups {
            cluster.merge(group.cullBounds())
            decorationCount += group.instances.count
        }
        decorationCluster = cluster
        decorationGroups = groups
        return groups
    }
}

private struct PrimitiveSignature: Hashable {
    let shape: String, dimensions: Vec3, indices: Int
}

private struct RenderBatchKey: Hashable {
    var mesh: ObjectIdentifier
    var material: MaterialSpec
    var shadows: Bool
}

private final class PendingInstances {
    var matrices: [Mat4] = []
    var codes: [UInt32] = []
    func append(_ di: DrawItem) {
        if di.instances.isEmpty {
            matrices.append(di.worldTransform)
            codes.append(di.pickCode)
        } else {
            matrices.append(contentsOf:di.instances)
            codes.append(contentsOf:repeatElement(di.pickCode,count:di.instances.count))
        }
    }
}

private struct RenderBatch {
    var slots: [RenderBatchKey:Int] = [:]
    var items: [DrawItem] = []
    var merged: [Int:PendingInstances] = [:]

    mutating func add(_ di: DrawItem) {
        guard let resource = di.mesh.resource, (di.instances.isEmpty || di.worldTransform == .identity),
              simd_determinant(di.worldTransform) > 0 else {
            items.append(di)
            return
        }
        let key = RenderBatchKey(mesh:ObjectIdentifier(resource), material:di.material, shadows:di.castShadow)
        guard let slot = slots[key] else {
            slots[key] = items.count
            items.append(di)
            return
        }
        if let group = merged[slot] { group.append(di); return }
        let group = PendingInstances()
        group.append(items[slot])
        group.append(di)
        merged[slot] = group
    }

    mutating func finish() {
        for (slot, group) in merged {
            let first = items[slot]
            let di = DrawItem(entityId:first.entityId,pickCode:first.pickCode,mesh:first.mesh,material:first.material)
            di.castShadow = first.castShadow
            di.instances = group.matrices
            di.instanceCodes = group.codes
            items[slot] = di
        }
        merged.removeAll()
    }
}

struct VenusDrawLists {
    fileprivate var scene = RenderBatch(), shadow = RenderBatch(), farShadow = RenderBatch()
    var alpha: [DrawItem] = [], water: [DrawItem] = []
    var colorProxy:[DrawItem]?
    var opaque: [DrawItem] { scene.items }
    var casters: [DrawItem] { shadow.items }
    var farCasters: [DrawItem] { farShadow.items }
    var lodByID: [String:Int] = [:]
    var considered = 0, culled = 0, offscreenCasters = 0, decorations = 0, visibleInstances = 0
    var stats: [String:Int] {
        ["candidates":considered, "culled":culled, "offscreen_casters":offscreenCasters,
         "decorations":decorations,"visible_instances":visibleInstances,"opaque_batches":colorProxy?.count ?? scene.items.count, "merged_distant_draws":scene.items.count-(colorProxy?.count ?? scene.items.count),
         "near_shadow_batches":shadow.items.count,"far_shadow_batches":farShadow.items.count,
         "distant_entities":lodByID.count]
    }
}

final class VenusDrawPlanner {
    private var primitives: [PrimitiveSignature:MeshResource] = [:]
    private let culling = ProcessInfo.processInfo.environment["VENUS_CULL"] != "0"
    private let lod = ProcessInfo.processInfo.environment["VENUS_LOD"] != "0"
    let low = ProcessInfo.processInfo.environment["VENUS_QUALITY"] == "low"

    private let buildings = DistantBuildings()
    func reset() { primitives.removeAll(); buildings.reset() }

    // Cache the reduced geometry on the immutable resource, not on a transform or frame ID.
    // Border and UV seams of cutouts, animated and translucent surfaces are left untouched.
    private func proxy(_ src: MeshData, _ resource: MeshResource) -> MeshData? {
        if resource.lodEvaluated { return resource.distantMesh }
        resource.lodEvaluated = true
        guard src.indices.count >= 240, src.vertices.count <= 200000, src.localBounds.isValid else { return nil }
        let extent = simd_max(src.localBounds.size,Vec3(repeating:0.0001))
        var map: [SIMD3<Int32>:UInt32] = [:], remap: [UInt32] = [], vertices: [VertexGPU] = [], indices: [UInt32] = []
        for v in src.vertices {
            let p = (v.position - src.localBounds.min) / extent
            guard simd_length_squared(p) < 4 else { return nil }
            let key = SIMD3<Int32>((p * 8).rounded(.toNearestOrAwayFromZero))
            let dst = map[key] ?? UInt32(vertices.count)
            if Int(dst) == vertices.count { vertices.append(v); map[key] = dst }
            remap.append(dst)
        }
        for t in stride(from:0,to:src.indices.count-2,by:3) {
            let a=remap[Int(src.indices[t])], b=remap[Int(src.indices[t+1])], c=remap[Int(src.indices[t+2])]
            if a != b && b != c && a != c { indices.append(a); indices.append(b); indices.append(c) }
        }
        guard !indices.isEmpty, indices.count * 5 < src.indices.count * 4 else { return nil }
        var mesh = MeshData(vertices:vertices,indices:indices)
        mesh.resource = MeshResource()
        resource.distantMesh = mesh
        return mesh
    }

    func make(_ world: VenusWorld, uniforms u: FrameUniformsGPU, height: Int,
              only: UInt32 = 0, archive: Bool = false) -> VenusDrawLists {
        let main = VenusFrustum(u.viewProj), near = VenusFrustum(u.shadowViewProj), far = VenusFrustum(u.farShadowViewProj)
        let camera = Vec3(u.cameraPos.x,u.cameraPos.y,u.cameraPos.z)
        let focal = Float(height) * simd_length(u.viewProj.transpose.columns.1.xyz_vec3) * 0.5
        var out = VenusDrawLists()
        func emit(_ item: DrawItem, authored: Bool, decoration: Bool) {
            let b = item.cullBounds()
            let visible = !culling || main.sees(b)
            let opaque = !item.material.isWater && item.material.alphaMode != "BLEND"
            let cast = opaque && item.castShadow && only == 0
            let nearShadow = cast && (!culling || near.sees(b))
            let farShadow = cast && (!culling || far.sees(b))
            out.considered += 1
            if decoration { out.decorations += item.instances.count }
            if !visible {
                out.culled += 1
                guard nearShadow || farShadow else { return }
                out.offscreenCasters += 1
            }
            var di = item
            if lod && !authored && item.material.alphaMode == "OPAQUE" && opaque && item.boneName == nil &&
                item.material.motionType == 0 && item.instances.isEmpty && item.mesh.indices.count >= 240,
                let resource = item.mesh.resource {
                let depth = simd_dot(u.viewProj.transpose.columns.3,Vec4(b.center,1))
                let pixels = focal * b.size.max() / max(depth,0.01)
                let threshold: Float = low ? 52 : 22
                item.distant = pixels < threshold * (item.distant ? 1.15 : 0.85)
                if item.distant, let reduced = proxy(item.mesh,resource) {
                    di = DrawItem(entityId:item.entityId,pickCode:item.pickCode,mesh:reduced,material:item.material)
                    di.worldTransform = item.worldTransform
                    di.castShadow = item.castShadow
                    out.lodByID[di.entityId] = 1
                }
            }
            if visible {
                out.visibleInstances += max(1,di.instances.count)
                if di.material.isWater { out.water.append(di) }
                else if opaque { out.scene.add(di) }
                else { out.alpha.append(di) }
            }
            if nearShadow { out.shadow.add(di) }
            if farShadow { out.farShadow.add(di) }
        }
        for ent in world.entityList where (only == 0 || ent.pickCode == only) && !ent.drawItems.isEmpty && world.isVisibleInTree(ent) {
            if lod && !ent.distantItems.isEmpty {
                let distance = simd_distance(camera,ent.worldTransform.translationVec)
                ent.useDistantItems = distance > ent.lodDistance * (ent.useDistantItems ? 0.90 : 1.1)
            }
            if ent.useDistantItems { out.lodByID[ent.id] = 1 }
            let list = ent.useDistantItems ? ent.distantItems : ent.drawItems
            for di in list where di.visible {
                if ent.useDistantItems { di.worldTransform = ent.worldTransform * di.localTransform }
                if di.mesh.resource == nil && di.nodeName == "PrimitiveMesh" {
                    let shape = jsonStr((ent.raw["primitive"] as? [String:Any])?["shape"],"box")
                    let key = PrimitiveSignature(shape:shape,dimensions:di.mesh.localBounds.size,indices:di.mesh.indices.count)
                    let resource = primitives[key] ?? MeshResource()
                    primitives[key] = resource
                    di.mesh.resource = resource
                }
                emit(di, authored:!ent.distantItems.isEmpty, decoration:false)
                if ent.raw["decorations"] != nil {
                    let groups = di.decorations(ent)
                    if culling, let cluster = di.decorationCluster,
                       !main.sees(cluster) && !near.sees(cluster) && !far.sees(cluster) {
                        out.decorations += di.decorationCount
                        out.considered += groups.count
                        out.culled += groups.count
                        continue
                    }
                    for group in groups {
                        group.material = di.material
                        emit(group,authored:true,decoration:true)
                    }
                }
            }
        }
        out.scene.finish()
        if only == 0 { out.colorProxy=buildings.color(out.opaque,levels:out.lodByID) }
        out.shadow.finish()
        out.farShadow.finish()
        if archive {
            for ent in world.entityList where out.lodByID[ent.id] == nil { out.lodByID[ent.id] = 0 }
        }
        return out
    }
}
