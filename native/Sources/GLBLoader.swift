import Foundation
import CryptoKit
import simd

// ============================================================================
// Embedded Texture Data Store (for images packed inside .glb files)
// ============================================================================

final class EmbeddedTextureStore {
    static let shared = EmbeddedTextureStore()
    private var images: [String: Data] = [:]
    private let lock = NSLock()

    func store(key: String, data: Data) {
        lock.lock()
        images[key] = data
        lock.unlock()
    }

    func remove(keys: [String]) {
        lock.lock()
        defer { lock.unlock() }
        for key in keys { images.removeValue(forKey: key) }
    }

    func fetch(key: String) -> Data? {
        lock.lock()
        defer { lock.unlock() }
        return images[key]
    }
}

// ============================================================================
// Parsed GLB Scene Representation
// ============================================================================

struct GLBMeshPiece {
    var nodeName: String
    var mesh: MeshData
    var material: MaterialSpec
    var localTransform: Mat4
    var extras: [String: Any]
}

struct GLBScene {
    var pieces: [GLBMeshPiece]
    var namedNodes: [String: Mat4]
    var localBounds: AABB
}

// ============================================================================
// Pure-Swift glTF 2.0 Binary (.glb) Parser
// ============================================================================

private struct GLBFileStamp: Equatable {
    let inode: UInt64
    let size: Int64
    let sec: Int
    let nanos: Int

    init?(_ path: String) {
        var info = stat()
        guard lstat(path, &info) == 0, (info.st_mode & S_IFMT) == S_IFREG,
              info.st_size >= 28, info.st_size <= 256 << 20 else { return nil }
        self.inode = info.st_ino
        self.size = info.st_size
        self.sec = info.st_ctimespec.tv_sec
        self.nanos = info.st_ctimespec.tv_nsec
    }
}

final class GLBLoader {
    static let shared = GLBLoader()
    private typealias Invalid = GLBBinary.Invalid
    private typealias Object = GLBBinary.Object
    private struct Entry {
        let stamp: GLBFileStamp
        let digest: String?
        let scene: GLBScene
        let imageKeys: [String]
    }
    private var cache: [String: Entry] = [:]
    private var usedPaths = Set<String>()

    // Each worker/viewport has a single active world. Keep unchanged geometry
    // across revisions, release removed models and their compressed images.
    func beginScene() { usedPaths.removeAll(keepingCapacity: true) }
    func endScene() {
        for path in cache.keys.filter({ !usedPaths.contains($0) }) { evict(path) }
    }

    private func evict(_ path: String) {
        if let old = cache.removeValue(forKey: path) {
            EmbeddedTextureStore.shared.remove(keys: old.imageKeys)
        }
    }

    func modelsCurrent(_ paths: Set<String>) -> Bool {
        paths.allSatisfy { path in
            guard let cached = cache[path], cached.digest != nil,
                  URL(fileURLWithPath: path).resolvingSymlinksInPath().path == path else { return false }
            return cached.stamp == GLBFileStamp(path)
        }
    }

    func load(path: String, expectedSHA: String? = nil) -> GLBScene? {
        guard let stamp = GLBFileStamp(path) else { return nil }
        usedPaths.insert(path)
        if let cached = cache[path], cached.stamp == stamp, cached.digest == expectedSHA { return cached.scene }
        evict(path)
        do {
            let data = try Data(contentsOf: URL(fileURLWithPath: path))
            guard data.count == stamp.size, GLBFileStamp(path) == stamp else { return nil }
            if let sha = expectedSHA {
                let actual = SHA256.hash(data: data).map { String(format: "%02x", $0) }.joined()
                guard actual == sha else { return nil }
            }
            let source = try GLBBinary(data)
            let sceneTextures = try loadImages(source, path: path)
            let keys = sceneTextures.map { $0.key }
            let materials = try loadMaterials(source, keys: keys, isProjectModel: expectedSHA != nil)
            let meshes = try loadMeshes(source, materials: materials)
            let scene = try buildScene(source, meshes: meshes, tight: expectedSHA != nil)
            // Publish images only after validation of the entire scene.
            for (key, image) in sceneTextures { EmbeddedTextureStore.shared.store(key: key, data: image) }
            cache[path] = Entry(stamp: stamp, digest: expectedSHA, scene: scene, imageKeys: keys)
            return scene
        } catch {
            fputs("Venus GLB: \(URL(fileURLWithPath: path).lastPathComponent) · \(error)\n", stderr)
            return nil
        }
    }

    private func loadImages(_ source: GLBBinary, path: String) throws -> [(key: String, data: Data)] {
        let images = source.root["images"] as? [Object] ?? []
        var output: [(String, Data)] = []
        var remaining = 256 << 20
        for (i, image) in images.enumerated() {
            let data: Data
            if let view = image["bufferView"] as? Int, image["uri"] == nil {
                let range = try source.view(view)
                guard range.count <= remaining else { throw Invalid.budget }
                data = source.bytes.subdata(in: range)
            } else if let uri = image["uri"] as? String, uri.hasPrefix("data:image/"),
                      let comma = uri.firstIndex(of: ","), let decoded = Data(base64Encoded: String(uri[uri.index(after: comma)...])) {
                data = decoded
            } else {
                // Self-contained GLBs never resolve file paths or URLs from JSON.
                throw Invalid.image
            }
            guard data.count <= remaining, data.starts(with: [137,80,78,71,13,10,26,10]) || data.starts(with: [255,216,255]) else {
                throw Invalid.image
            }
            remaining -= data.count
            output.append(("glb://\(path)#img\(i)", data))
        }
        return output
    }

    private func loadMaterials(_ source: GLBBinary, keys: [String], isProjectModel: Bool) throws -> [MaterialSpec] {
        let textures = source.root["textures"] as? [Object] ?? []
        var materials: [MaterialSpec] = []
        for rm in source.root["materials"] as? [Object] ?? [] {
            var m = MaterialSpec()
            var secondUV: UInt32 = 0
            func textureKey(_ info: Any?, mask: UInt32) throws -> String? {
                guard let info else { return nil }
                guard let dict = info as? Object, let index = dict["index"] as? Int, textures.indices.contains(index),
                      let src = textures[index]["source"] as? Int, keys.indices.contains(src) else { throw Invalid.material }
                let uv = jsonInt(dict["texCoord"])
                if uv == 1 { secondUV |= mask }
                else if uv != 0 { throw Invalid.material }
                return keys[src]
            }

            let pbr = rm["pbrMetallicRoughness"] as? Object ?? [:]
            if let bcf = pbr["baseColorFactor"] as? [Any], bcf.count >= 3 {
                let a = bcf.count >= 4 ? jsonFloat(bcf[3], 1) : 1
                m.baseColor = Vec4(jsonFloat(bcf[0], 1), jsonFloat(bcf[1], 1), jsonFloat(bcf[2], 1), a)
            }
            m.metallic = jsonFloat(pbr["metallicFactor"], isProjectModel || pbr["metallicRoughnessTexture"] != nil ? 1 : 0)
            m.roughness = jsonFloat(pbr["roughnessFactor"], 1)
            m.albedoKey = try textureKey(pbr["baseColorTexture"], mask: 1)
            m.roughnessKey = try textureKey(pbr["metallicRoughnessTexture"], mask: 12)
            m.metallicKey = m.roughnessKey
            m.normalKey = try textureKey(rm["normalTexture"], mask: 2)
            m.aoKey = try textureKey(rm["occlusionTexture"], mask: 16)
            m.emissionKey = try textureKey(rm["emissiveTexture"], mask: 32)
            m.secondUVMask = secondUV
            m.normalScale = jsonFloat((rm["normalTexture"] as? Object)?["scale"], 1)
            m.occlusionStrength = jsonFloat((rm["occlusionTexture"] as? Object)?["strength"], 1)
            m.emissionColor = jsonVec3(rm["emissiveFactor"])
            if simd_length_squared(m.emissionColor) > 1e-6 {
                let ext = (rm["extensions"] as? Object)?["KHR_materials_emissive_strength"] as? Object
                m.emissionEnergy = jsonFloat(ext?["emissiveStrength"], 1)
            }
            m.alphaMode = jsonStr(rm["alphaMode"], "OPAQUE")
            m.alphaCutoff = jsonFloat(rm["alphaCutoff"], 0.5)
            m.doubleSided = jsonBool(rm["doubleSided"], false)
            guard (0..<4).allSatisfy({ m.baseColor[$0].isFinite }),
                  (0..<3).allSatisfy({ m.emissionColor[$0].isFinite }),
                  [m.metallic, m.roughness, m.normalScale, m.occlusionStrength, m.emissionEnergy, m.alphaCutoff].allSatisfy({ $0.isFinite }) else {
                throw Invalid.material
            }
            materials.append(m)
        }
        return materials
    }

    private typealias Primitive = (MeshData, MaterialSpec)
    private func loadMeshes(_ source: GLBBinary, materials: [MaterialSpec]) throws -> [[Primitive]] {
        var parsedMeshes: [[Primitive]] = []
        var vertexBudget = 2_000_000
        var indexBudget = 6_000_000
        var pieceBudget = 16_384
        for rm in source.root["meshes"] as? [Object] ?? [] {
            var primList: [Primitive] = []
            for p in rm["primitives"] as? [Object] ?? [] {
                guard pieceBudget > 0, jsonInt(p["mode"], 4) == 4,
                      let attrs = p["attributes"] as? Object,
                      let posAcc = attrs["POSITION"] as? Int else { throw Invalid.attribute }
                pieceBudget -= 1
                let posF = try source.attribute(posAcc, components: 3, budget: vertexBudget, position: true)
                let vCount = posF.count / 3
                vertexBudget -= vCount
                func read(_ name: String, _ components: Int) throws -> [Float] {
                    guard let value = attrs[name] else { return [] }
                    guard let index = value as? Int else { throw Invalid.attribute }
                    let values = try source.attribute(index, components: components, budget: vCount)
                    guard values.count == vCount * components else { throw Invalid.attribute }
                    return values
                }
                let normF = try read("NORMAL", 3)
                let uv0F = try read("TEXCOORD_0", 2)
                let uv1F = try read("TEXCOORD_1", 2)
                let tanF = try read("TANGENT", 4)
                var colComps = 4
                if let i = attrs["COLOR_0"] as? Int, source.accessors.indices.contains(i), jsonStr(source.accessors[i]["type"]) == "VEC3" {
                    colComps = 3
                }
                let colF = try read("COLOR_0", colComps)

                let indices: [UInt32]
                if let i = p["indices"] as? Int {
                    indices = try source.indices(i, vertices: vCount, budget: indexBudget)
                } else {
                    guard p["indices"] == nil, vCount % 3 == 0, vCount <= indexBudget else { throw Invalid.index }
                    indices = Array(0..<UInt32(vCount))
                }
                indexBudget -= indices.count
                var mat = MaterialSpec()
                if let i = p["material"] as? Int {
                    guard materials.indices.contains(i) else { throw Invalid.material }
                    mat = materials[i]
                }
                var verts: [VertexGPU] = []
                verts.reserveCapacity(vCount)
                for i in 0..<vCount {
                    let pos = Vec3(posF[i * 3], posF[i * 3 + 1], posF[i * 3 + 2])
                    let normal = normF.isEmpty ? .zero : Vec3(normF[i * 3], normF[i * 3 + 1], normF[i * 3 + 2])
                    let uv0 = uv0F.isEmpty ? .zero : Vec2(uv0F[i * 2], uv0F[i * 2 + 1])
                    let uv1 = uv1F.isEmpty ? .zero : Vec2(uv1F[i * 2], uv1F[i * 2 + 1])
                    var col = Vec4(1, 1, 1, 1)
                    if !colF.isEmpty {
                        let off = i * colComps
                        col = Vec4(colF[off], colF[off + 1], colF[off + 2], colComps == 4 ? colF[off + 3] : 1)
                    }
                    let tan = tanF.isEmpty ? .zero : Vec4(tanF[i * 4], tanF[i * 4 + 1], tanF[i * 4 + 2], tanF[i * 4 + 3])
                    verts.append(VertexGPU(position: pos, normal: normal, uv: uv0, uv2: uv1, color: col, tangent: tan))
                }
                if normF.isEmpty {
                    for t in stride(from: 0, to: indices.count, by: 3) {
                        let i = Int(indices[t]), j = Int(indices[t+1]), k = Int(indices[t+2])
                        let n = simd_cross(verts[j].position - verts[i].position, verts[k].position - verts[i].position)
                        verts[i].normal += n
                        verts[j].normal += n
                        verts[k].normal += n
                    }
                }
                for i in verts.indices {
                    let n = verts[i].normal
                    verts[i].normal = simd_length_squared(n) > 1e-14 ? simd_normalize(n) : Vec3(0,1,0)
                }
                if tanF.isEmpty {
                    MeshData.computeTangents(vertices: &verts, indices: indices, secondUV: (mat.secondUVMask & 2) != 0)
                }
                var mesh = MeshData(vertices: verts, indices: indices)
                mesh.resource = MeshResource()
                primList.append((mesh, mat))
            }
            parsedMeshes.append(primList)
        }
        return parsedMeshes
    }

    private func nodeMatrix(_ node: Object) throws -> Mat4 {
        if let m = node["matrix"] as? [Any] {
            guard m.count == 16 else { throw Invalid.node }
            let f = m.map { jsonFloat($0) }
            guard f[3] == 0, f[7] == 0, f[11] == 0, f[15] == 1 else { throw Invalid.node }
            return Mat4(Vec4(f[0], f[1], f[2], f[3]), Vec4(f[4], f[5], f[6], f[7]),
                        Vec4(f[8], f[9], f[10], f[11]), Vec4(f[12], f[13], f[14], f[15]))
        }
        let t = jsonVec3(node["translation"], .zero)
        let s = jsonVec3(node["scale"], Vec3(1, 1, 1))
        var q = Quat(ix: 0, iy: 0, iz: 0, r: 1)
        if let r = node["rotation"] as? [Any] {
            guard r.count == 4 else { throw Invalid.node }
            q = Quat(ix: jsonFloat(r[0]), iy: jsonFloat(r[1]), iz: jsonFloat(r[2]), r: jsonFloat(r[3]))
            guard simd_length(q) > 1e-8 else { throw Invalid.node }
            q = simd_normalize(q)
        }
        return Mat4.trs(position: t, rotation: q, scale: s)
    }

    private func buildScene(_ source: GLBBinary, meshes: [[Primitive]], tight: Bool) throws -> GLBScene {
        guard let nodes = source.root["nodes"] as? [Object], nodes.count <= 16_384 else { throw Invalid.node }
        var pieces: [GLBMeshPiece] = []
        var namedNodes: [String: Mat4] = [:]
        var bounds = AABB.empty
        var visited = Set<Int>()
        var expandedIndexBudget = 24_000_000

        func visit(_ index: Int, _ parent: Mat4, _ depth: Int) throws {
            guard nodes.indices.contains(index), depth <= 128, visited.insert(index).inserted else { throw Invalid.node }
            let node = nodes[index]
            let name = jsonStr(node["name"])
            let world = parent * (try nodeMatrix(node))
            guard (0..<4).allSatisfy({ col in (0..<4).allSatisfy { abs(world[col][$0]) <= 1e8 } }),
                  abs(simd_determinant(world)) > 1e-18 else { throw Invalid.node }
            if !name.isEmpty { namedNodes[name] = world }
            let extras = node["extras"] as? Object ?? [:]
            if let m = node["mesh"] as? Int {
                guard meshes.indices.contains(m) else { throw Invalid.node }
                for (mesh, mat) in meshes[m] {
                    expandedIndexBudget -= mesh.indices.count
                    guard pieces.count < 32_768, expandedIndexBudget >= 0 else { throw Invalid.budget }
                    pieces.append(GLBMeshPiece(nodeName: name, mesh: mesh, material: mat, localTransform: world, extras: extras))
                    bounds.merge(tight ? mesh.transformedBounds(world) : mesh.localBounds.transformed(world))
                }
            }
            if let children = node["children"] {
                guard let childIDs = children as? [Int] else { throw Invalid.node }
                for child in childIDs { try visit(child, world, depth + 1) }
            }
        }
        let scenes = source.root["scenes"] as? [Object] ?? []
        if !scenes.isEmpty {
            let active = jsonInt(source.root["scene"])
            guard scenes.indices.contains(active), let roots = scenes[active]["nodes"] as? [Int] else { throw Invalid.node }
            for root in roots { try visit(root, .identity, 0) }
        } else {
            let children = Set(nodes.flatMap { $0["children"] as? [Int] ?? [] })
            for index in nodes.indices where !children.contains(index) { try visit(index, .identity, 0) }
            guard visited.count == nodes.count else { throw Invalid.node }
        }
        guard !pieces.isEmpty, bounds.isValid else { throw Invalid.node }
        return GLBScene(pieces: pieces, namedNodes: namedNodes, localBounds: bounds)
    }

    /// Extract a named subtree keeping the part node's own local transform (matching Godot remove_child + add_child).
    func loadSubtree(path: String, partName: String) -> (pieces: [GLBMeshPiece], sockets: [String: Mat4], partTransform: Mat4)? {
        guard let fullScene = load(path: path),
              let data = try? Data(contentsOf: URL(fileURLWithPath: path)), data.count >= 20,
              readU32(data, 0) == 0x46546C67 else { return nil }

        let chunkLen = Int(readU32(data, 12))
        guard 20 + chunkLen <= data.count,
              let root = try? JSONSerialization.jsonObject(with: data.subdata(in: 20..<(20 + chunkLen))) as? [String: Any],
              let rawNodes = root["nodes"] as? [[String: Any]] else { return nil }

        guard let partIdx = rawNodes.firstIndex(where: { jsonStr($0["name"]) == partName }) else { return nil }

        // Find parent of partIdx so we preserve part's own local transform (hub offset, etc.)
        var parentWorld = Mat4.identity
        for n in rawNodes {
            let children = (n["children"] as? [Any] ?? []).compactMap { $0 as? Int }
            if children.contains(partIdx) {
                let pName = jsonStr(n["name"])
                if !pName.isEmpty, let pm = fullScene.namedNodes[pName] {
                    parentWorld = pm
                }
                break
            }
        }
        let invParent = simd_inverse(parentWorld)
        let partLocal = invParent * (fullScene.namedNodes[partName] ?? .identity)

        var subNames = Set<String>()
        var visited = Set<Int>()
        func collect(_ idx: Int, _ depth: Int = 0) {
            guard depth <= 128, rawNodes.indices.contains(idx), visited.insert(idx).inserted else { return }
            let n = jsonStr(rawNodes[idx]["name"])
            if !n.isEmpty { subNames.insert(n) }
            for c in (rawNodes[idx]["children"] as? [Any] ?? []) {
                if let ci = c as? Int { collect(ci, depth + 1) }
            }
        }
        collect(partIdx)

        var outPieces: [GLBMeshPiece] = []
        for p in fullScene.pieces where subNames.contains(p.nodeName) {
            var copy = p
            copy.localTransform = invParent * p.localTransform
            outPieces.append(copy)
        }
        var sockets: [String: Mat4] = [:]
        for (name, mat) in fullScene.namedNodes where subNames.contains(name) {
            sockets[name] = invParent * mat
        }
        return (outPieces, sockets, partLocal)
    }

    private func readU32(_ data: Data, _ offset: Int) -> UInt32 {
        var val: UInt32 = 0
        _ = withUnsafeMutableBytes(of: &val) { dst in
            data.copyBytes(to: dst, from: offset..<(offset + 4))
        }
        return UInt32(littleEndian: val)
    }
}

// ============================================================================
// ArtLibrary Material Helper
// ============================================================================

func loadLibrarySurface(_ binding: [String: Any]) -> MaterialSpec {
    var m = MaterialSpec()
    let cat = jsonStr(binding["category"])
    let file = jsonStr(binding["file"])
    if cat == "texture" {
        m.albedoKey = file
        m.doubleSided = true
        return m
    }
    guard let full = ResourcePaths.libraryPath(file), let doc = readJSONDict(full) else { return m }
    let scalar = doc["scalars"] as? [String: Any] ?? [:]
    m.roughness = clampf(jsonFloat(scalar["roughness"], 0.8), 0, 1)
    m.metallic = clampf(jsonFloat(scalar["metallic"], 0.0), 0, 1)
    if let col = scalar["base_color"] as? [Any], col.count >= 3 {
        let a = col.count >= 4 ? jsonFloat(col[3], 1) : 1
        m.baseColor = Vec4(srgbToLinear(jsonFloat(col[0], 1)), srgbToLinear(jsonFloat(col[1], 1)), srgbToLinear(jsonFloat(col[2], 1)), a)
    }
    if let k = doc["albedo"] as? String { m.albedoKey = k }
    if let k = doc["normal"] as? String { m.normalKey = k }
    if let k = doc["roughness"] as? String { m.roughnessKey = k; m.roughness = 1.0 }
    if let k = doc["metallic"] as? String { m.metallicKey = k; m.metallic = 1.0 }
    if let k = doc["ao"] as? String { m.aoKey = k }
    if let k = doc["emission"] as? String { m.emissionKey = k; m.emissionEnergy = 1.0; m.emissionColor = Vec3(1, 1, 1) }
    m.doubleSided = jsonBool(doc["double_sided"], false)
    m.alphaMode = jsonStr(doc["alpha_mode"], "OPAQUE")
    m.alphaCutoff = clampf(jsonFloat(doc["alpha_cutoff"], 0.5), 0, 1)
    return m
}

// ============================================================================
// Native VSKA Streaming Bank Cache (Venus PlayerClipData.bin + zlib)
// ============================================================================

struct AnimEventWindow {
    var name: String
    var startS: Float
    var endS: Float
}

final class VSKABankCache {
    static let shared = VSKABankCache()

    struct Entry {
        var sourceName: String
        var offset: UInt64
        var bytes: Int
        var frameCount: Int
        var loop: Bool
    }

    private var indexed = false
    private var dataPath: String = ""
    private var entriesByName: [String: Entry] = [:]
    private var aliasMap: [String: String] = [:]
    private var decodedCache: [String: NativeSkeletonAnimator.Clip] = [:]
    private let lock = NSLock()

    var totalBankClips: Int {
        ensureIndexed()
        return entriesByName.count
    }

    private func ensureIndexed() {
        lock.lock()
        defer { lock.unlock() }
        if indexed { return }
        indexed = true

        // Load alias map from venus_action_profile.json if available
        let doc = ResourcePaths.profileJSON("venus_action_profile.json")
        if let clips = doc["clips"] as? [String: Any] {
            for (alias, raw) in clips {
                if let d = raw as? [String: Any], let cname = d["clip"] as? String, !cname.isEmpty {
                    aliasMap[alias] = cname
                }
            }
        }

        guard let idxPath = ResourcePaths.libraryPath("Animation/PlayerClipIndex.json"),
              let binPath = ResourcePaths.libraryPath("Animation/PlayerClipData.bin"),
              let idxDoc = readJSONDict(idxPath),
              let rawClips = idxDoc["clips"] as? [[String: Any]] else {
            return
        }
        dataPath = binPath
        if let rawAliases = idxDoc["aliases"] as? [String: Any] {
            for (k, v) in rawAliases {
                if let s = v as? String, aliasMap[k] == nil {
                    aliasMap[k] = s
                }
            }
        }
        for c in rawClips {
            let sname = jsonStr(c["source_name"])
            guard !sname.isEmpty else { continue }
            let off = UInt64(max(0, jsonInt(c["offset"], 0)))
            let len = jsonInt(c["bytes"], 0)
            let fc = jsonInt(c["frame_count"], 1)
            let lp = jsonBool(c["loop"], false)
            entriesByName[sname] = Entry(sourceName: sname, offset: off, bytes: len, frameCount: fc, loop: lp)
        }
    }

    func resolveSourceName(_ nameOrAlias: String) -> String {
        ensureIndexed()
        return aliasMap[nameOrAlias] ?? nameOrAlias
    }

    func hasClip(_ nameOrAlias: String) -> Bool {
        ensureIndexed()
        let src = aliasMap[nameOrAlias] ?? nameOrAlias
        return entriesByName[src] != nil
    }

    func loadClip(
        nameOrAlias: String,
        boneIndexByName: [String: Int],
        stripRootXZ: Bool = true
    ) -> NativeSkeletonAnimator.Clip? {
        ensureIndexed()
        let srcName = aliasMap[nameOrAlias] ?? nameOrAlias
        let cacheKey = srcName + (stripRootXZ ? "|strip" : "|raw")
        lock.lock()
        if let cached = decodedCache[cacheKey] {
            lock.unlock()
            return cached
        }
        let entry = entriesByName[srcName]
        let binPath = dataPath
        lock.unlock()

        guard let e = entry, !binPath.isEmpty, e.bytes > 6, e.bytes <= (8 << 20) else { return nil }
        guard let fh = FileHandle(forReadingAtPath: binPath) else { return nil }
        defer { try? fh.close() }
        do {
            try fh.seek(toOffset: e.offset)
            guard (7...8388608).contains(e.bytes), let comp = try fh.read(upToCount: e.bytes), comp.count == e.bytes else { return nil }
            // Strip 2-byte RFC 1950 zlib header (0x78 0x9c) + 4-byte Adler-32 trailer -> raw DEFLATE
            let rawDeflate = comp.subdata(in: 2..<(comp.count - 4))
            let rawJSON = try (rawDeflate as NSData).decompressed(using: .zlib) as Data
            guard let rec = try JSONSerialization.jsonObject(with: rawJSON) as? [String: Any] else { return nil }
            let clip = decodeVSKARecord(rec: rec, entry: e, boneIndexByName: boneIndexByName, stripRootXZ: stripRootXZ)
            lock.lock()
            decodedCache[cacheKey] = clip
            lock.unlock()
            return clip
        } catch {
            return nil
        }
    }

    private func evalPolyCurve(_ curve: [Any], frame: Float) -> (Int, Float)? {
        guard curve.count >= 5 else { return nil }
        let comp = jsonInt(curve[0], -1)
        guard let timesRaw = curve[1] as? [Any], !timesRaw.isEmpty,
              let coeffsRaw = curve[4] as? [Any], coeffsRaw.count >= timesRaw.count * 4 else { return nil }
        let scale = jsonFloat(curve[2], 1.0)
        let bias = jsonFloat(curve[3], 0.0)
        let n = timesRaw.count
        let tFirst = jsonFloat(timesRaw[0])
        let tLast = jsonFloat(timesRaw[n - 1])
        let clamped = clampf(frame, tFirst, tLast)
        var lo = 0, hi = n - 1
        while lo < hi {
            let mid = (lo + hi + 1) / 2
            if jsonFloat(timesRaw[mid]) <= clamped { lo = mid } else { hi = mid - 1 }
        }
        let idx = lo
        let t: Float
        if idx >= n - 1 {
            t = 0.0
        } else {
            let t0 = jsonFloat(timesRaw[idx])
            let t1 = jsonFloat(timesRaw[idx + 1])
            t = t1 > t0 ? clampf((clamped - t0) / (t1 - t0), 0, 1) : 0.0
        }
        let base = idx * 4
        let a = jsonFloat(coeffsRaw[base])
        let b = jsonFloat(coeffsRaw[base + 1])
        let c = jsonFloat(coeffsRaw[base + 2])
        let d = jsonFloat(coeffsRaw[base + 3])
        return (comp, bias + scale * (a + t * (b + t * (c + t * d))))
    }

    private func eulerXYZToQuatVSKA(_ rx: Float, _ ry: Float, _ rz: Float) -> Quat {
        let hx = rx * 0.5, hy = ry * 0.5, hz = rz * 0.5
        let sx = sinf(hx), cx = cosf(hx)
        let sy = sinf(hy), cy = cosf(hy)
        let sz = sinf(hz), cz = cosf(hz)
        return simd_normalize(Quat(
            ix: sx * cy * cz - cx * sy * sz,
            iy: cx * sy * cz + sx * cy * sz,
            iz: cx * cy * sz - sx * sy * cz,
            r:  cx * cy * cz + sx * sy * sz
        ))
    }

    private func decodeVSKARecord(
        rec: [String: Any],
        entry: Entry,
        boneIndexByName: [String: Int],
        stripRootXZ: Bool
    ) -> NativeSkeletonAnimator.Clip {
        let fps: Float = 30.0
        let frameCount = max(0, entry.frameCount)
        let dur: Float = max(0.0333, Float(frameCount) / fps)
        // Sample at 30 Hz (or 60 Hz for short action clips <= 45 frames) for smooth real-time playback
        let stepF: Float = frameCount <= 45 ? 0.5 : 1.0
        var sampleFrames: [Float] = []
        if frameCount == 0 {
            sampleFrames = [0.0]
        } else {
            var f: Float = 0.0
            while f < Float(frameCount) - 1e-4 {
                sampleFrames.append(f)
                f += stepF
            }
            sampleFrames.append(Float(frameCount))
        }
        let timesS = sampleFrames.map { $0 / fps }
        let keyCount = sampleFrames.count

        var tracks: [NativeSkeletonAnimator.ClipTrack] = []
        var strideM: Float = 0.0

        if let rawTracks = rec["tracks"] as? [[String: Any]] {
            tracks.reserveCapacity(rawTracks.count)
            for td in rawTracks {
                let bName = jsonStr(td["bone"])
                guard let bIdx = boneIndexByName[bName] else { continue }
                let hasT = td["t"] != nil
                let hasR = td["r"] != nil
                let hasS = td["s"] != nil
                let curves = td["c"] as? [[Any]] ?? []
                let baseT = hasT ? jsonVec3(td["t"]) : .zero
                let baseR: Vec3 = {
                    if let arr = td["r"] as? [Any], arr.count >= 3 {
                        return Vec3(jsonFloat(arr[0]), jsonFloat(arr[1]), jsonFloat(arr[2]))
                    }
                    return .zero
                }()
                let baseS = hasS ? jsonVec3(td["s"], Vec3(1, 1, 1)) : Vec3(1, 1, 1)

                if curves.isEmpty {
                    let posArr = hasT ? [baseT] : []
                    let rotArr = hasR ? [eulerXYZToQuatVSKA(baseR.x, baseR.y, baseR.z)] : []
                    let sclArr = hasS ? [baseS] : []
                    tracks.append(NativeSkeletonAnimator.ClipTrack(
                        boneIndex: bIdx, times: [0.0], positions: posArr, rotations: rotArr, scales: sclArr
                    ))
                    continue
                }

                var posArr = hasT ? [Vec3](repeating: baseT, count: keyCount) : []
                var eulArr = hasR ? [Vec3](repeating: baseR, count: keyCount) : []
                var sclArr = hasS ? [Vec3](repeating: baseS, count: keyCount) : []

                for k in 0..<keyCount {
                    let fr = sampleFrames[k]
                    for curve in curves {
                        guard let (comp, val) = evalPolyCurve(curve, frame: fr) else { continue }
                        if comp >= 4 && comp <= 12 && hasS {
                            sclArr[k][(comp - 4) / 4] = val
                        } else if comp >= 16 && comp <= 24 && hasT {
                            posArr[k][(comp - 16) / 4] = val
                        } else if comp >= 32 && comp <= 40 && hasR {
                            eulArr[k][(comp - 32) / 4] = val
                        }
                    }
                }

                if bName == "Root" && posArr.count > 1 {
                    let drift = posArr.last! - posArr.first!
                    strideM = hypotf(drift.x, drift.z)
                    if stripRootXZ {
                        for k in 0..<posArr.count {
                            let frac = dur > 1e-4 ? (timesS[k] / dur) : 0
                            posArr[k].x -= drift.x * frac
                            posArr[k].z -= drift.z * frac
                        }
                    }
                }

                var rotArr: [Quat] = []
                if hasR {
                    rotArr.reserveCapacity(keyCount)
                    var prevQ: Quat? = nil
                    for e in eulArr {
                        var q = eulerXYZToQuatVSKA(e.x, e.y, e.z)
                        if let pq = prevQ, simd_dot(pq.vector, q.vector) < 0 {
                            q = Quat(vector: -q.vector)
                        }
                        rotArr.append(q)
                        prevQ = q
                    }
                }
                tracks.append(NativeSkeletonAnimator.ClipTrack(
                    boneIndex: bIdx, times: timesS, positions: posArr, rotations: rotArr, scales: sclArr
                ))
            }
        }

        // Parse BAEV clip events (FloorContact, WeaponBlur, etc.)
        var events: [AnimEventWindow] = []
        if let rawEvents = rec["events"] as? [[String: Any]] {
            for node in rawEvents {
                guard let evDict = node["Event"] as? [String: Any] else { continue }
                for (ename, grpAny) in evDict {
                    guard let grp = grpAny as? [String: Any] else { continue }
                    for (_, itemsAny) in grp {
                        guard let items = itemsAny as? [[String: Any]] else { continue }
                        for it in items {
                            let sf = jsonFloat(it["Start Frame"], 0)
                            let ef = jsonFloat(it["End Frame"], sf)
                            events.append(AnimEventWindow(name: ename, startS: sf / fps, endS: ef / fps))
                        }
                    }
                }
            }
        }

        return NativeSkeletonAnimator.Clip(
            name: entry.sourceName,
            duration: dur,
            strideM: strideM,
            loop: entry.loop,
            tracks: tracks,
            events: events
        )
    }
}

// ============================================================================
// Native Skeletal Animation & 94-Part Mannequin Pose Solver
// (Upgraded: VSKA Streaming + Crossfading + Layer Mask + Equipment)
// ============================================================================

final class NativeSkeletonAnimator {
    struct Bone {
        var name: String
        var parent: Int
        var restPos: Vec3
        var restRot: Quat
        var restScale: Vec3
        var pos: Vec3
        var rot: Quat
        var scale: Vec3
        var worldMat: Mat4 = .identity
    }

    struct ClipTrack {
        var boneIndex: Int
        var times: [Float]
        var positions: [Vec3]
        var rotations: [Quat]
        var scales: [Vec3]
    }

    struct Clip {
        var name: String
        var duration: Float
        var strideM: Float
        var loop: Bool = true
        var tracks: [ClipTrack]
        var events: [AnimEventWindow] = []
    }

    static let costumeScale: Float = 0.90
    var bones: [Bone] = []
    var boneIndexByName: [String: Int] = [:]
    var upperBodyBones: Set<Int> = []
    var clips: [String: Clip] = [:]
    var currentState: String = ""
    var currentSourceClip: String = ""
    var animTime: Float = 0
    var upperState: String = ""
    var upperAnimTime: Float = 0
    var changes: Int = 0
    var mannequinParts: Int = 0
    var loaded: Bool = false

    // Crossfade blending state
    private var prevPos: [Vec3] = []
    private var prevRot: [Quat] = []
    private var prevScale: [Vec3] = []
    private var blendElapsed: Float = 1.0
    private var blendDuration: Float = 0.12

    // Manual AI/JS one-shot clip override
    var manualClipName: String = ""
    var manualLoop: Bool = false
    var manualRate: Float = 1.0
    var manualActive: Bool = false

    // Procedural Trail Sword (Weapon_R) & Shield (Weapon_L / Under-Feet Surf) DrawItems
    private var swordItems: [DrawItem] = []
    private var shieldHandItems: [DrawItem] = []
    private var shieldSurfItems: [DrawItem] = []
    var weaponVisible: Bool = false
    var shieldVisible: Bool = false
    var shieldSurfingVisual: Bool = false

    func attach(entity: SceneEntity) -> Bool {
        guard let rigPath = ResourcePaths.libraryPath("Rigs/PlayerRig.json"),
              let motPath = ResourcePaths.libraryPath("Animation/PlayerMotion.json"),
              let rig = readJSONDict(rigPath),
              let motion = readJSONDict(motPath),
              let rawBones = rig["bones"] as? [[String: Any]],
              let rawClips = motion["clips"] as? [String: Any] else {
            return false
        }
        bones.removeAll()
        boneIndexByName.removeAll()
        for (i, b) in rawBones.enumerated() {
            let name = jsonStr(b["name"])
            let parent = jsonInt(b["parent"], -1)
            let p = jsonVec3(b["translation"], .zero)
            let s = jsonVec3(b["scale"], Vec3(1, 1, 1))
            var q = Quat(ix: 0, iy: 0, iz: 0, r: 1)
            if let qr = b["rotation"] as? [Any], qr.count == 4 {
                q = simd_normalize(Quat(ix: jsonFloat(qr[0]), iy: jsonFloat(qr[1]), iz: jsonFloat(qr[2]), r: jsonFloat(qr[3])))
            }
            boneIndexByName[name] = i
            bones.append(Bone(name: name, parent: parent, restPos: p, restRot: q, restScale: s, pos: p, rot: q, scale: s))
        }

        // Compute upper-body bone mask (subtree of Spine_1) for layer blending!
        upperBodyBones.removeAll()
        if let spineIdx = boneIndexByName["Spine_1"] {
            upperBodyBones.insert(spineIdx)
            for i in 0..<bones.count {
                var p = bones[i].parent
                while p >= 0 {
                    if p == spineIdx { upperBodyBones.insert(i); break }
                    p = bones[p].parent
                }
            }
        }
        prevPos = bones.map { $0.restPos }
        prevRot = bones.map { $0.restRot }
        prevScale = bones.map { $0.restScale }

        // Load core 8 station clips from PlayerMotion.json (instant zero-decompression baseline)
        clips.removeAll()
        for (role, rawObj) in rawClips {
            guard let data = rawObj as? [String: Any] else { continue }
            let fps = max(1.0, jsonFloat(data["fps"], jsonFloat(data["source_fps"], 30.0)))
            let dur = max(0.001, jsonFloat(data["duration_s"], 1.0))
            let isLoop = jsonBool(data["loop"], ["idle", "walk", "run", "push", "carry"].contains(role))
            var strideM: Float = 0.0
            var tracks: [ClipTrack] = []
            if let rawTracks = data["tracks"] as? [[String: Any]] {
                for td in rawTracks {
                    let bName = jsonStr(td["bone"])
                    guard let bIdx = boneIndexByName[bName] else { continue }
                    let rawP = td["translations"] as? [[Any]] ?? []
                    let rawR = td["rotations"] as? [[Any]] ?? []
                    let rawS = td["scales"] as? [[Any]] ?? []
                    let keyCount = max(rawP.count, max(rawR.count, rawS.count))
                    guard keyCount > 0 else { continue }
                    let rawT = td["times_s"] as? [Any] ?? []
                    let times: [Float] = rawT.count == keyCount
                        ? rawT.map { jsonFloat($0) }
                        : (0..<keyCount).map { Float($0) / fps }
                    var posArr = rawP.map { jsonVec3($0) }
                    if bName == "Root" && posArr.count > 1 {
                        let drift = posArr.last! - posArr.first!
                        strideM = hypotf(drift.x, drift.z)
                        for i in 0..<posArr.count {
                            let frac = times[i] / dur
                            posArr[i].x -= drift.x * frac
                            posArr[i].z -= drift.z * frac
                        }
                    }
                    let rotArr: [Quat] = rawR.map {
                        $0.count == 4 ? simd_normalize(Quat(ix: jsonFloat($0[0]), iy: jsonFloat($0[1]), iz: jsonFloat($0[2]), r: jsonFloat($0[3]))) : Quat(ix: 0, iy: 0, iz: 0, r: 1)
                    }
                    let sclArr = rawS.map { jsonVec3($0, Vec3(1, 1, 1)) }
                    tracks.append(ClipTrack(boneIndex: bIdx, times: times, positions: posArr, rotations: rotArr, scales: sclArr))
                }
            }
            clips[role] = Clip(name: role, duration: dur, strideM: strideM, loop: isLoop, tracks: tracks)
        }

        // Compute rest bone world matrices first so we can bind each mannequin piece relative to its bone rest pose
        evaluatePose()
        let rootXform = Mat4.rotationY(.pi) * Mat4.scale(Vec3(repeating: Self.costumeScale))

        // Attach TrailBot.glb if available
        if let manPath = ResourcePaths.libraryPath("Rigs/TrailBot.glb"),
           let scene = GLBLoader.shared.load(path: manPath) {
            var pieces: [DrawItem] = []
            for p in scene.pieces {
                let candidate = (p.extras["venus_bone"] as? String) ?? String(p.nodeName.components(separatedBy: "__").first ?? "")
                if let bIdx = boneIndexByName[candidate] {
                    let atRest = rootXform * p.localTransform
                    let boneLocal = simd_inverse(bones[bIdx].worldMat) * atRest
                    let di = DrawItem(entityId: entity.id, pickCode: entity.pickCode, nodeName: p.nodeName, mesh: p.mesh, material: p.material, localTransform: bones[bIdx].worldMat * boneLocal)
                    di.boneName = candidate
                    di.boneLocalOffset = boneLocal
                    pieces.append(di)
                }
            }
            if !pieces.isEmpty {
                entity.drawItems = pieces
                mannequinParts = pieces.count
            }
        }
        attachCombatEquipment(to: entity)
        loaded = true
        update(entity: entity, pushing: false, speedMps: 0, dt: 0)
        return true
    }

    /// Attach procedural cel-shaded Trail Sword (Weapon_R) & Crest Shield (Weapon_L + Surfboard mode).
    private func attachCombatEquipment(to entity: SceneEntity) {
        swordItems.removeAll()
        shieldHandItems.removeAll()
        shieldSurfItems.removeAll()
        entity.drawItems.removeAll { $0.nodeName == "TrailSword" || $0.nodeName == "TrailShield" || $0.nodeName == "TrailShieldSurf" }

        var bladeMat = MaterialSpec()
        bladeMat.baseColor = parseHexColorLinear("#DCE7F2")
        bladeMat.roughness = 0.25
        bladeMat.metallic = 0.82
        bladeMat.shadingClass = 1

        var guardMat = MaterialSpec()
        guardMat.baseColor = parseHexColorLinear("#2B59A8") // Deep cobalt
        guardMat.roughness = 0.38
        guardMat.metallic = 0.55
        guardMat.shadingClass = 1

        var goldMat = MaterialSpec()
        goldMat.baseColor = parseHexColorLinear("#E2B94A") // Triforce gold trim
        goldMat.roughness = 0.30
        goldMat.metallic = 0.78
        goldMat.shadingClass = 1

        var gripMat = MaterialSpec()
        gripMat.baseColor = parseHexColorLinear("#235D53")
        gripMat.roughness = 0.78
        gripMat.shadingClass = 1

        var shieldFaceMat = MaterialSpec()
        shieldFaceMat.baseColor = parseHexColorLinear("#214B94")
        shieldFaceMat.roughness = 0.38
        shieldFaceMat.metallic = 0.45
        shieldFaceMat.shadingClass = 1

        var crestRedMat = MaterialSpec()
        crestRedMat.baseColor = parseHexColorLinear("#C43B3B")
        crestRedMat.roughness = 0.52
        crestRedMat.shadingClass = 1

        // 1. Trail Knight Sword bound to Weapon_R (local +Y extends forward/along blade in the player's hand)
        if boneIndexByName["Weapon_R"] != nil {
            let swordParts: [(MeshData, MaterialSpec, Mat4)] = [
                (MeshBuilder.cylinder(bottomRadius: 0.022, topRadius: 0.022, height: 0.22, sides: 10), gripMat, Mat4.translation(Vec3(0, 0.0, 0))),
                (MeshBuilder.sphere(radius: 0.032, segments: 10, rings: 8), goldMat, Mat4.translation(Vec3(0, -0.12, 0))),
                (MeshBuilder.box(Vec3(0.24, 0.045, 0.048)), guardMat, Mat4.translation(Vec3(0, 0.12, 0))),
                (MeshBuilder.box(Vec3(0.08, 0.055, 0.055)), goldMat, Mat4.translation(Vec3(0, 0.12, 0))),
                (MeshBuilder.box(Vec3(0.068, 0.82, 0.020)), bladeMat, Mat4.translation(Vec3(0, 0.55, 0))),
                (MeshBuilder.box(Vec3(0.038, 0.18, 0.016)), bladeMat, Mat4.translation(Vec3(0, 1.02, 0))),
            ]
            for (mesh, mat, xf) in swordParts {
                let di = DrawItem(entityId: entity.id, pickCode: entity.pickCode, nodeName: "TrailSword", mesh: mesh, material: mat, localTransform: xf)
                di.boneName = "Weapon_R"
                di.boneLocalOffset = xf
                di.visible = false
                di.castShadow = true
                entity.drawItems.append(di)
                swordItems.append(di)
            }
        }

        // 2. Trail Crest Shield bound to Weapon_L (left forearm guard)
        if boneIndexByName["Weapon_L"] != nil {
            let shieldParts: [(MeshData, MaterialSpec, Mat4)] = [
                (MeshBuilder.box(Vec3(0.46, 0.58, 0.055)), shieldFaceMat, Mat4.translation(Vec3(0, 0.04, 0.08))),
                (MeshBuilder.box(Vec3(0.50, 0.62, 0.035)), bladeMat, Mat4.translation(Vec3(0, 0.04, 0.068))),
                (MeshBuilder.box(Vec3(0.18, 0.18, 0.068)), goldMat, Mat4.translation(Vec3(0, 0.14, 0.092))),
                (MeshBuilder.box(Vec3(0.26, 0.14, 0.068)), crestRedMat, Mat4.translation(Vec3(0, -0.06, 0.092))),
            ]
            for (mesh, mat, xf) in shieldParts {
                let di = DrawItem(entityId: entity.id, pickCode: entity.pickCode, nodeName: "TrailShield", mesh: mesh, material: mat, localTransform: xf)
                di.boneName = "Weapon_L"
                di.boneLocalOffset = xf
                di.visible = false
                di.castShadow = true
                entity.drawItems.append(di)
                shieldHandItems.append(di)
            }
        }

        // 3. Shield-Surf board mesh placed flat beneath player's feet (unparented from arm bone, follows entity root!)
        let surfParts: [(MeshData, MaterialSpec, Mat4)] = [
            (MeshBuilder.box(Vec3(0.50, 0.065, 0.72)), shieldFaceMat, Mat4.translation(Vec3(0, 0.05, 0.02))),
            (MeshBuilder.box(Vec3(0.54, 0.045, 0.76)), bladeMat, Mat4.translation(Vec3(0, 0.04, 0.02))),
            (MeshBuilder.box(Vec3(0.20, 0.075, 0.22)), goldMat, Mat4.translation(Vec3(0, 0.055, -0.14))),
        ]
        for (mesh, mat, xf) in surfParts {
            let di = DrawItem(entityId: entity.id, pickCode: entity.pickCode, nodeName: "TrailShieldSurf", mesh: mesh, material: mat, localTransform: xf)
            di.visible = false
            di.castShadow = true
            entity.drawItems.append(di)
            shieldSurfItems.append(di)
        }
    }

    func setEquipmentVisible(sword: Bool, shield: Bool, shieldSurf: Bool = false) {
        weaponVisible = sword
        shieldVisible = shield
        shieldSurfingVisual = shieldSurf
        for di in swordItems { di.visible = sword }
        for di in shieldHandItems { di.visible = shield && !shieldSurf }
        for di in shieldSurfItems { di.visible = shieldSurf }
    }

    /// Resolve a clip by alias OR raw Venus source name (loads on-demand from VSKA bank!).
    func resolveClip(_ nameOrAlias: String, stripRootXZ: Bool = true) -> Clip? {
        if let c = clips[nameOrAlias] { return c }
        let src = VSKABankCache.shared.resolveSourceName(nameOrAlias)
        if let c = clips[src] { return c }
        if let loadedClip = VSKABankCache.shared.loadClip(nameOrAlias: nameOrAlias, boneIndexByName: boneIndexByName, stripRootXZ: stripRootXZ) {
            clips[nameOrAlias] = loadedClip
            clips[loadedClip.name] = loadedClip
            return loadedClip
        }
        return nil
    }

    /// Play any of the Venus clips as a manual AI/JS override.
    func playManualClip(_ nameOrAlias: String, loop: Bool = false, rate: Float = 1.0, crossfadeS: Float = 0.10) -> Bool {
        guard loaded, resolveClip(nameOrAlias) != nil else { return false }
        snapshotCurrentPoseForBlend(duration: crossfadeS)
        manualClipName = nameOrAlias
        manualLoop = loop
        manualRate = max(0.1, rate)
        manualActive = true
        currentState = nameOrAlias
        currentSourceClip = VSKABankCache.shared.resolveSourceName(nameOrAlias)
        animTime = 0
        changes += 1
        return true
    }

    func stopManualClip() {
        manualActive = false
        manualClipName = ""
    }

    private func snapshotCurrentPoseForBlend(duration: Float) {
        if bones.isEmpty { return }
        prevPos = bones.map { $0.pos }
        prevRot = bones.map { $0.rot }
        prevScale = bones.map { $0.scale }
        blendElapsed = 0
        blendDuration = max(0.01, duration)
    }

    /// Backwards-compatible StationSim & legacy entry point (100% Station parity preserved!).
    func update(entity: SceneEntity, pushing: Bool, speedMps: Float, dt: Float, handleState: String = "") {
        guard loaded else { return }
        let target: String
        if handleState == "carry" {
            target = speedMps > 0.25 ? "walk" : "carry"
        } else if pushing {
            target = "push"
        } else if speedMps > 0.25 {
            target = "walk"
        } else {
            target = "idle"
        }
        _ = updateAction(entity: entity, clipAlias: target, upperClipAlias: "", speedMps: speedMps, rate: 1.0, loop: true, crossfadeS: 0.08, dt: dt)
    }

    /// Full Venus Action Animation Evaluator:
    /// - Resolves any of Venus VSKA clips
    /// - Smooth quaternion crossfading
    /// - Optional upper-body layer clip (e.g., shield guard while moving)
    /// - Returns BAEV animation events triggered this tick + normalized progress [0..1]
    @discardableResult
    func updateAction(
        entity: SceneEntity,
        clipAlias: String,
        upperClipAlias: String = "",
        speedMps: Float = 0,
        rate: Float = 1.0,
        loop: Bool = true,
        crossfadeS: Float = 0.12,
        dt: Float
    ) -> (events: [String], progress: Float, finished: Bool) {
        guard loaded else { return ([], 0, false) }

        let effAlias = manualActive ? manualClipName : clipAlias
        let effLoop = manualActive ? manualLoop : loop
        let effRate = manualActive ? manualRate : rate

        let clip = resolveClip(effAlias) ?? clips["idle"]
        let chosenKey = clip != nil ? effAlias : "idle"
        let srcName = clip?.name ?? "idle"

        if chosenKey != currentState {
            if !currentState.isEmpty && crossfadeS > 0.005 {
                snapshotCurrentPoseForBlend(duration: crossfadeS)
            } else {
                blendElapsed = 1.0
                blendDuration = 0.01
            }
            currentState = chosenKey
            currentSourceClip = srcName
            animTime = 0
            changes += 1
        }

        var triggeredEvents: [String] = []
        var progress: Float = 0
        var finished = false

        if let c = clip {
            let prevT = animTime
            var playRate = effRate
            if (chosenKey == "walk" || chosenKey == "run" || chosenKey == "dash") && c.strideM > 0.1 && speedMps > 0.15 {
                playRate = clampf(speedMps / c.strideM, 0.55, 1.85) * effRate
            }
            let nextT = animTime + dt * playRate
            if effLoop && c.duration > 1e-4 {
                animTime = fposmod(nextT, c.duration)
            } else {
                animTime = min(nextT, c.duration)
                if nextT >= c.duration - 1e-4 {
                    finished = true
                    if manualActive && !manualLoop {
                        manualActive = false
                    }
                }
            }
            progress = c.duration > 1e-4 ? clampf(animTime / c.duration, 0, 1) : 1.0

            // Detect newly entered BAEV clip event windows
            for ev in c.events {
                if prevT < ev.startS && animTime >= ev.startS {
                    if !triggeredEvents.contains(ev.name) { triggeredEvents.append(ev.name) }
                } else if ev.startS <= animTime && animTime <= ev.endS && ev.name == "WeaponBlur" {
                    if !triggeredEvents.contains("WeaponBlurActive") { triggeredEvents.append("WeaponBlurActive") }
                }
            }

            // Evaluate base full-body pose
            resetBonesToRest()
            sampleClipIntoBones(c, at: animTime, mask: nil)
        }

        // Optional upper-body layer overlay (e.g., Shield Guard while strafing!)
        if !upperClipAlias.isEmpty && !manualActive, let uc = resolveClip(upperClipAlias) {
            if upperClipAlias != upperState {
                upperState = upperClipAlias
                upperAnimTime = 0
            }
            upperAnimTime = uc.duration > 1e-4 ? fposmod(upperAnimTime + dt, uc.duration) : 0
            sampleClipIntoBones(uc, at: upperAnimTime, mask: upperBodyBones)
        } else {
            upperState = ""
        }

        // Apply smooth quaternion slerp crossfade from previous pose
        if blendElapsed < blendDuration && prevPos.count == bones.count {
            blendElapsed += dt
            let alpha = clampf(blendElapsed / max(blendDuration, 1e-4), 0, 1)
            let smooth = alpha * alpha * (3.0 - 2.0 * alpha)
            for i in 0..<bones.count {
                bones[i].pos = simd_mix(prevPos[i], bones[i].pos, Vec3(repeating: smooth))
                bones[i].rot = simd_slerp(prevRot[i], bones[i].rot, smooth)
                bones[i].scale = simd_mix(prevScale[i], bones[i].scale, Vec3(repeating: smooth))
            }
        }

        evaluatePose()
        applyToEntity(entity)
        return (triggeredEvents, progress, finished)
    }

    private func resetBonesToRest() {
        for i in 0..<bones.count {
            bones[i].pos = bones[i].restPos
            bones[i].rot = bones[i].restRot
            bones[i].scale = bones[i].restScale
        }
    }

    private func sampleClipIntoBones(_ clip: Clip, at time: Float, mask: Set<Int>?) {
        for tr in clip.tracks {
            if let m = mask, !m.contains(tr.boneIndex) { continue }
            guard !tr.times.isEmpty else { continue }
            let idx = findKey(tr.times, time)
            let nextIdx = min(idx + 1, tr.times.count - 1)
            let t0 = tr.times[idx], t1 = tr.times[nextIdx]
            let f: Float = t1 > t0 ? clampf((time - t0) / (t1 - t0), 0, 1) : 0
            if idx < tr.positions.count && nextIdx < tr.positions.count {
                bones[tr.boneIndex].pos = simd_mix(tr.positions[idx], tr.positions[nextIdx], Vec3(repeating: f))
            }
            if idx < tr.rotations.count && nextIdx < tr.rotations.count {
                bones[tr.boneIndex].rot = simd_slerp(tr.rotations[idx], tr.rotations[nextIdx], f)
            }
            if idx < tr.scales.count && nextIdx < tr.scales.count {
                bones[tr.boneIndex].scale = simd_mix(tr.scales[idx], tr.scales[nextIdx], Vec3(repeating: f))
            }
        }
    }

    private func findKey(_ times: [Float], _ t: Float) -> Int {
        var lo = 0, hi = times.count - 1
        while lo < hi {
            let mid = (lo + hi + 1) / 2
            if times[mid] <= t { lo = mid } else { hi = mid - 1 }
        }
        return lo
    }

    private func evaluatePose() {
        let rootXform = Mat4.rotationY(.pi) * Mat4.scale(Vec3(repeating: Self.costumeScale))
        for i in 0..<bones.count {
            let local = Mat4.trs(position: bones[i].pos, rotation: bones[i].rot, scale: bones[i].scale)
            let p = bones[i].parent
            bones[i].worldMat = (p >= 0 && p < i) ? (bones[p].worldMat * local) : (rootXform * local)
        }
    }

    private func applyToEntity(_ entity: SceneEntity) {
        for di in entity.drawItems {
            if let bn = di.boneName, let idx = boneIndexByName[bn] {
                di.localTransform = bones[idx].worldMat * di.boneLocalOffset
                di.worldTransform = entity.worldTransform * di.localTransform
            }
        }
    }
}
