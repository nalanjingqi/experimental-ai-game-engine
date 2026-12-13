import Foundation
import simd

// ============================================================================
// GPU Struct Mirrors (exact alignment with VenusShaders.metal)
// ============================================================================

struct VertexGPU {
    var position: Vec3
    var normal: Vec3
    var uv: Vec2
    var uv2: Vec2
    var color: Vec4
    var tangent: Vec4
}

struct PointLightGPU {
    var posRange: Vec4 = .zero
    var colorEnergy: Vec4 = .zero
    var dirSpot: Vec4 = Vec4(0, -1, 0, -2)
}

struct FrameUniformsGPU {
    var viewProj: Mat4 = .identity
    var view: Mat4 = .identity
    var invViewProj: Mat4 = .identity
    var shadowViewProj: Mat4 = .identity
    var farShadowViewProj: Mat4 = .identity
    var cameraPos: Vec4 = .zero
    var sunDirEnergy: Vec4 = Vec4(0.4, 0.8, 0.4, 1.0)
    var sunColorShadow: Vec4 = Vec4(1, 0.96, 0.88, 1.0)
    var ambientColor: Vec4 = Vec4(0.75, 0.85, 0.92, 0.5)
    var fogColorDensity: Vec4 = Vec4(0.7, 0.82, 0.84, 0.0)
    var fogRange: Vec4 = Vec4(42, 122, 0.82, 0)
    var skyZenith: Vec4 = Vec4(0.1, 0.35, 0.7, 1)
    var skyHorizon: Vec4 = Vec4(0.65, 0.82, 0.82, 1)
    var skyLower: Vec4 = Vec4(0.5, 0.6, 0.5, 1)
    var cloudLight: Vec4 = Vec4(1, 0.98, 0.9, 1)
    var cloudShade: Vec4 = Vec4(0.6, 0.7, 0.75, 1)
    var hemiGroundColor: Vec4 = Vec4(0.32, 0.36, 0.24, 0.45)
    var shadowTint: Vec4 = Vec4(0.24, 0.38, 0.56, 0.32)
    var yFogColor: Vec4 = Vec4(0.68, 0.86, 0.78, 0.28)
    var yFogParams: Vec4 = Vec4(2.0, 48.0, 0.55, 0.0)
    var atmoParams: Vec4 = Vec4(1.0, 12.0, 0.78, 0.22)
    var cloudBacklight: Vec4 = Vec4(1.0, 0.92, 0.72, 1.2)
    var postParams: Vec4 = Vec4(1.05, 1.175, 1.15, 0.14)
    var postParams2: Vec4 = Vec4(0.42, 0.55, 0.0, 0.12)
    var sunScreen: Vec4 = Vec4(0.5, 0.5, 0.0, 0.0)
    var windParams: Vec4 = Vec4(1, 0, 0, 0)
    var creekParams: Vec4 = Vec4(0, 0, 0, 1.25)
    var rainParams: Vec4 = .zero
    var bedOrigin: Vec4 = .zero
    var waveGrid: Vec4 = .zero
    var dropGrid: Vec4 = .zero
    var stones: (Vec4, Vec4, Vec4, Vec4, Vec4, Vec4, Vec4, Vec4, Vec4, Vec4, Vec4, Vec4) =
        (.zero, .zero, .zero, .zero, .zero, .zero, .zero, .zero, .zero, .zero, .zero, .zero)
    var contacts: (Vec4, Vec4, Vec4, Vec4, Vec4, Vec4, Vec4, Vec4, Vec4, Vec4, Vec4, Vec4) =
        (.zero, .zero, .zero, .zero, .zero, .zero, .zero, .zero, .zero, .zero, .zero, .zero)
    var recentRates: (Vec4, Vec4, Vec4, Vec4, Vec4) = (.zero, .zero, .zero, .zero, .zero)
    var lights: (
        PointLightGPU, PointLightGPU, PointLightGPU, PointLightGPU,
        PointLightGPU, PointLightGPU, PointLightGPU, PointLightGPU,
        PointLightGPU, PointLightGPU, PointLightGPU, PointLightGPU,
        PointLightGPU, PointLightGPU, PointLightGPU, PointLightGPU
    ) = (
        PointLightGPU(), PointLightGPU(), PointLightGPU(), PointLightGPU(),
        PointLightGPU(), PointLightGPU(), PointLightGPU(), PointLightGPU(),
        PointLightGPU(), PointLightGPU(), PointLightGPU(), PointLightGPU(),
        PointLightGPU(), PointLightGPU(), PointLightGPU(), PointLightGPU()
    )
}

struct DrawUniformsGPU {
    var model: Mat4 = .identity
    var normalMatrix: Mat4 = .identity
    var baseColor: Vec4 = Vec4(1, 1, 1, 1)
    var emission: Vec4 = .zero
    var materialParams: Vec4 = Vec4(0.8, 0, 0.5, 0)
    var customParams: Vec4 = .zero
    var uvTransform: Vec4 = Vec4(1, 1, 0, 0)
    var pickInfo: SIMD4<UInt32> = .zero
    var textureParams: Vec4 = Vec4(1, 1, 0, 0) // normal scale, occlusion strength
}

// ============================================================================
// CPU Mesh, Material, and Scene Node Structures
// ============================================================================

/// A decoded GLB primitive is immutable and can appear on many nodes/entities.
/// Share both Metal buffers and the (more expensive) acceleration structure.
final class MeshResource {
    var distantMesh: MeshData?
    var lodEvaluated = false
    private var bvh: MeshBVH?

    func collision(for mesh: MeshData) -> MeshBVH {
        if let bvh { return bvh }
        let built = MeshBVH(mesh: mesh)
        bvh = built
        return built
    }
}

struct MeshData {
    var resource: MeshResource?

    var vertices: [VertexGPU]
    var indices: [UInt32]
    var localBounds: AABB

    init(vertices: [VertexGPU], indices: [UInt32]) {
        self.vertices = vertices
        self.indices = indices
        var b = AABB.empty
        for v in vertices { b.expand(v.position) }
        self.localBounds = b
    }

    func transformedBounds(_ matrix: Mat4) -> AABB {
        var result = AABB.empty
        // Indexed primitives may reference just part of a shared position stream.
        for index in indices { result.expand(matrix.transformPoint(vertices[Int(index)].position)) }
        return result
    }

    static func computeTangents(vertices: inout [VertexGPU], indices: [UInt32], secondUV: Bool = false) {
        var tan1 = [Vec3](repeating: .zero, count: vertices.count)
        var tan2 = [Vec3](repeating: .zero, count: vertices.count)
        let triCount = indices.count / 3
        for t in 0..<triCount {
            let i0 = Int(indices[t * 3])
            let i1 = Int(indices[t * 3 + 1])
            let i2 = Int(indices[t * 3 + 2])
            if i0 >= vertices.count || i1 >= vertices.count || i2 >= vertices.count { continue }
            let p0 = vertices[i0].position, p1 = vertices[i1].position, p2 = vertices[i2].position
            let w0 = secondUV ? vertices[i0].uv2 : vertices[i0].uv
            let w1 = secondUV ? vertices[i1].uv2 : vertices[i1].uv
            let w2 = secondUV ? vertices[i2].uv2 : vertices[i2].uv
            let e1 = p1 - p0, e2 = p2 - p0
            let du1 = w1.x - w0.x, dv1 = w1.y - w0.y
            let du2 = w2.x - w0.x, dv2 = w2.y - w0.y
            let det = du1 * dv2 - du2 * dv1
            let r: Float = abs(det) > 1e-8 ? (1.0 / det) : 0
            let sdir = (e1 * dv2 - e2 * dv1) * r
            tan1[i0] += sdir
            tan1[i1] += sdir
            tan1[i2] += sdir
            let tdir = (e2 * du1 - e1 * du2) * r
            tan2[i0] += tdir
            tan2[i1] += tdir
            tan2[i2] += tdir
        }
        for i in 0..<vertices.count {
            let n = vertices[i].normal
            var t = tan1[i]
            t = t - n * simd_dot(n, t)
            if simd_length_squared(t) < 1e-6 {
                let up = abs(n.y) < 0.9 ? Vec3(0, 1, 0) : Vec3(1, 0, 0)
                t = simd_cross(up, n)
            }
            let tn = simd_length_squared(t) > 1e-8 ? simd_normalize(t) : Vec3(1, 0, 0)
            let sign: Float = simd_dot(simd_cross(n, tn), tan2[i]) < 0 ? -1 : 1
            vertices[i].tangent = Vec4(tn.x, tn.y, tn.z, sign)
        }
    }
}

enum VenusProjection {
    static let near: Float = 0.12
    static let far: Float = 2048
}

struct MaterialSpec: Hashable {
    var baseColor: Vec4 = Vec4(1, 1, 1, 1) // linear RGBA
    var roughness: Float = 0.8
    var metallic: Float = 0.0
    var emissionColor: Vec3 = .zero        // linear RGB
    var emissionEnergy: Float = 0.0
    var alphaMode: String = "OPAQUE"       // OPAQUE, MASK, BLEND
    var alphaCutoff: Float = 0.5
    var doubleSided: Bool = false
    var isFieldShader: Bool = false
    var isWater: Bool = false
    var libraryGrain: Bool = false
    var surfaceKind: Int = 0
    var motionType: Int = 0                // 0 none, 1 grass, 2 pennant, 3 creek
    var wettable: Int = 0                  // 0 none, 1 wood, 2 soil
    var wetness: Float = 0.0
    var uvScale: Vec2 = Vec2(1, 1)
    var uvOffset: Vec2 = .zero
    var normalScale: Float = 1
    var occlusionStrength: Float = 1
    var secondUVMask: UInt32 = 0 // bit per image slot, base/normal/rough/metal/AO/emission

    // Texture cache keys (relative to ArtLibrary or embedded glb key)
    var albedoKey: String? = nil
    var normalKey: String? = nil
    var roughnessKey: String? = nil
    var metallicKey: String? = nil
    var aoKey: String? = nil
    var emissionKey: String? = nil
    var isBeaconGlass: Bool = false
    var isLampGlass: Bool = false
    var shadingClass: UInt32 = 0           // 0=world/arch, 1=character/cel, 2=foliage/grass, 3=cloth, 4=terrain/rock, 5=emissive
}

final class DrawItem {
    var entityId: String
    var pickCode: UInt32
    var nodeName: String
    var mesh: MeshData
    var material: MaterialSpec
    var localTransform: Mat4
    var worldTransform: Mat4 = .identity
    var instances: [Mat4] = [] {
        didSet { instanceVersion &+= 1; instanceBounds = nil }
    }
    var instanceVersion: UInt64 = 0
    var instanceCodes: [UInt32] = []
    var instanceBounds: AABB?
    var decorationGroups: [DrawItem]?
    var decorationCluster: AABB?
    var decorationCount = 0
    var staticLocalBounds: (Mat4,AABB)?
    var distant = false
    var visible: Bool = true
    var castShadow: Bool = true
    var boneName: String? = nil
    var boneLocalOffset: Mat4 = .identity
    var tightBounds = false
    private var cachedBounds: (Mat4, AABB)?

    func worldBounds() -> AABB {
        guard tightBounds else { return mesh.localBounds.transformed(worldTransform) }
        if let (m, bounds) = cachedBounds, m == worldTransform { return bounds }
        let bounds = mesh.transformedBounds(worldTransform)
        cachedBounds = (worldTransform, bounds)
        return bounds
    }

    init(entityId: String, pickCode: UInt32, nodeName: String = "", mesh: MeshData, material: MaterialSpec, localTransform: Mat4 = .identity) {
        self.entityId = entityId
        self.pickCode = pickCode
        self.nodeName = nodeName
        self.mesh = mesh
        self.material = material
        self.localTransform = localTransform
    }
}

struct LightItem {
    var entityId: String
    var isSpot: Bool
    var color: Vec3         // linear RGB
    var energy: Float
    var range: Float
    var spotAngleDeg: Float
    var localPosition: Vec3
    var visible: Bool = true
}

struct CameraSpec {
    var id: String
    var name: String
    var position: Vec3
    var target: Vec3
    var fov: Float

    func toDict() -> [String: Any] {
        [
            "id": id,
            "name": name,
            "position": v3Array(position),
            "target": v3Array(target),
            "fov": Double(fov),
        ]
    }
}

final class SceneEntity {
    var id: String
    var name: String
    var kind: String
    var pickCode: UInt32
    var tags: [String]
    var raw: [String: Any]
    var parentId: String? = nil
    var authoredPosition: Vec3 = .zero
    var position: Vec3 = .zero
    var rotationRad: Vec3 = .zero
    var orientationQuat: Quat? = nil
    var scale: Vec3 = Vec3(1, 1, 1)
    var visible: Bool = true
    var worldTransform: Mat4 = .identity
    var drawItems: [DrawItem] = []
    var distantItems: [DrawItem] = []
    var lodDistance: Float = 96
    var useDistantItems = false
    var lights: [LightItem] = []
    var colliders: [ColliderShape] = []
    var isRigid: Bool = false
    var massKg: Float = 10.0

    init(raw: [String: Any]) {
        self.raw = raw
        self.id = jsonStr(raw["id"])
        self.name = jsonStr(raw["name"], self.id)
        self.kind = jsonStr(raw["kind"])
        self.pickCode = UInt32(clamping: jsonInt(raw["pick_code"]))
        self.tags = (raw["tags"] as? [Any])?.compactMap { $0 as? String } ?? []
        self.parentId = raw["parent"] as? String
        self.visible = jsonBool(raw["visible"], true)
    }

    var localTransform: Mat4 {
        if let q = orientationQuat {
            return Mat4.trs(position: position, rotation: q, scale: scale)
        }
        return Mat4.trs(position: position, eulerRad: rotationRad, scale: scale)
    }
}

// ============================================================================
// Collision Shape Primitives
// ============================================================================

enum ColliderKind {
    case box(halfExtents: Vec3)
    case sphere(radius: Float)
    case cylinder(radius: Float, height: Float)
    case capsule(radius: Float, height: Float)
    case trimesh(MeshBVH)
}

struct ColliderShape {
    var entityId: String
    var localTransform: Mat4
    var kind: ColliderKind
    var layer: UInt32 = 1
    var isBackfaceSolid: Bool = false
    var enabled: Bool = true
}

// ============================================================================
// Profiles & Resource Path Resolver
// ============================================================================

final class ResourcePaths {
    // Studio can change projects inside a process. Workers and bundled games
    // receive the manifest explicitly from the launcher.
    static var activeProjectManifest: String?
    static var projectRoot: URL {
        if let manifest = activeProjectManifest ?? ProcessInfo.processInfo.environment["VENUS_PROJECT"], !manifest.isEmpty {
            let url = URL(fileURLWithPath: manifest)
            return (url.hasDirectoryPath ? url : url.deletingLastPathComponent()).resolvingSymlinksInPath()
        }
        return URL(fileURLWithPath: engineRoot).resolvingSymlinksInPath()
    }

    static func projectModelPath(_ asset: [String: Any]) -> String? {
        guard let sha = asset["sha256"] as? String, sha.utf8.count == 64,
              sha.utf8.allSatisfy({ (48...57).contains($0) || (97...102).contains($0) }),
              asset["id"] as? String == "model." + sha,
              asset["file"] as? String == "Models/" + sha + ".glb" else { return nil }
        let url = projectRoot.appendingPathComponent("Models").appendingPathComponent(sha + ".glb")
        guard url.resolvingSymlinksInPath().path == url.path,
              (try? url.resourceValues(forKeys: [.isRegularFileKey]).isRegularFile) == true else { return nil }
        return url.path
    }

    static var activeLibraryRoot: String?
    static var libraryRoot: String {
        if let activeLibraryRoot, !activeLibraryRoot.isEmpty { return activeLibraryRoot }
        if let env = ProcessInfo.processInfo.environment["VENUS_LIBRARY"], !env.isEmpty {
            return env
        }
        return engineRoot + "/ArtLibrary"
    }

    static var engineRoot: String {
        if let env = ProcessInfo.processInfo.environment["VENUS_ENGINE_HOME"], !env.isEmpty {
            return env
        }
        let exe = URL(fileURLWithPath: CommandLine.arguments[0]).resolvingSymlinksInPath()
        // If running from native/build/VenusEngine -> go up 2 levels
        let parent2 = exe.deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
        if FileManager.default.fileExists(atPath: parent2.appendingPathComponent("ArtLibrary").path) {
            return parent2.path
        }
        // If running from .app/Contents/MacOS/VenusEngine -> ../Resources/Engine
        let bundleEngine = exe.deletingLastPathComponent().deletingLastPathComponent().appendingPathComponent("Resources/Engine")
        if FileManager.default.fileExists(atPath: bundleEngine.path) {
            return bundleEngine.path
        }
        return FileManager.default.currentDirectoryPath
    }

    static var profileDir: String {
        let candidates = [
            engineRoot + "/Station",
            engineRoot + "/profiles",
            engineRoot,
        ]
        for c in candidates {
            if FileManager.default.fileExists(atPath: c + "/surface_profiles.json") {
                return c
            }
        }
        return engineRoot + "/Station"
    }

    static func libraryPath(_ rel: String) -> String? {
        guard !rel.isEmpty, !rel.hasPrefix("/") else { return nil }
        let parts = rel.replacingOccurrences(of: "\\", with: "/").split(separator: "/")
        if parts.contains("..") { return nil }
        for base in [libraryRoot, engineRoot + "/ArtLibrary"] {
            let root = URL(fileURLWithPath: base).resolvingSymlinksInPath()
            let file = root.appendingPathComponent(rel).resolvingSymlinksInPath()
            guard file.path.hasPrefix(root.path + "/"),
                  (try? file.resourceValues(forKeys: [.isRegularFileKey]).isRegularFile) == true else { continue }
            return file.path
        }
        return nil
    }

    static func profileJSON(_ name: String) -> [String: Any] {
        readJSONDict(profileDir + "/" + name) ?? [:]
    }
}
