import Foundation
import Metal
import ImageIO
import UniformTypeIdentifiers
import CoreGraphics
import simd

// ============================================================================
// GPU Mesh & Texture Caches
// ============================================================================

struct GPUMesh {
    var vertexBuffer: MTLBuffer
    var indexBuffer: MTLBuffer
    var indexCount: Int
}

struct PostUniformsGPU {
    var texelSize: Vec4 = .zero
    var params: Vec4 = .zero
}

final class MetalRenderer {
    let device: MTLDevice
    let queue: MTLCommandQueue
    let library: MTLLibrary

    let skyPipeline: MTLRenderPipelineState
    let shadowPipeline: MTLRenderPipelineState
    let maskedShadowPipeline: MTLRenderPipelineState
    let mainOpaquePipeline: MTLRenderPipelineState
    let mainBlendPipeline: MTLRenderPipelineState
    let waterPipeline: MTLRenderPipelineState
    let waterLinearPipeline: MTLRenderPipelineState
    let diagPipeline: MTLRenderPipelineState
    let ssaoPipeline: MTLRenderPipelineState
    let ssaoBlurPipeline: MTLRenderPipelineState
    let bloomExtractPipeline: MTLRenderPipelineState
    let bloomBlurPipeline: MTLRenderPipelineState
    let compositePipeline: MTLRenderPipelineState
    let hudPipeline: MTLRenderPipelineState

    let depthWriteState: MTLDepthStencilState
    let depthSkyState: MTLDepthStencilState
    let depthNoneState: MTLDepthStencilState
    let linearSampler: MTLSamplerState
    let clampSampler: MTLSamplerState

    let whiteTex: MTLTexture
    let flatNormalTex: MTLTexture
    let blackFloatTex: MTLTexture
    var shadowTex: MTLTexture
    var farShadowTex: MTLTexture
    private let planner = VenusDrawPlanner()
    private var draws = VenusDrawLists()
    private var chosenLights: [String] = []
    private var meshOwners: [ObjectIdentifier:AnyObject] = [:]
    private var meshLastUsed: [ObjectIdentifier:Int] = [:]
    private var generation = 0

    private var texCache: [String: MTLTexture] = [:]
    private var failedTextures = Set<String>()
    private var textureBytes = 0
    private var cachedLibrary = ResourcePaths.libraryRoot
    private var bedTex: MTLTexture? = nil
    private var meshCache: [ObjectIdentifier: GPUMesh] = [:]
    private struct InstanceUpload {
        weak var owner: DrawItem?
        var version: UInt64
        var buffer: MTLBuffer
    }
    private var instanceBufCache: [ObjectIdentifier: InstanceUpload] = [:]

    // Reusable offscreen targets
    private var offscreenW = 0, offscreenH = 0
    private var rgbTex: MTLTexture?
    private var idTex: MTLTexture?
    private var depthCodeTex: MTLTexture?
    private var linearAuxTex: MTLTexture?
    private var depthBufTex: MTLTexture?

    // Reusable HDR + PostFX targets (shared by both offscreen & live MTKView!)
    private var postW = 0, postH = 0
    private var hdrTex: MTLTexture?
    private var aoTex: MTLTexture?
    private var aoTmpTex: MTLTexture?
    private var bloomTex1: MTLTexture?
    private var bloomTmp1: MTLTexture?
    private var bloomTex2: MTLTexture?
    private var bloomTmp2: MTLTexture?
    private var bloomTex3: MTLTexture?
    private var bloomTmp3: MTLTexture?

    init?() {
        guard let dev = MTLCreateSystemDefaultDevice(),
              let q = dev.makeCommandQueue() else { return nil }
        self.device = dev
        self.queue = q

        // Locate default.metallib next to executable
        let exeDir = URL(fileURLWithPath: CommandLine.arguments[0]).resolvingSymlinksInPath().deletingLastPathComponent()
        let libCandidates = [
            exeDir.appendingPathComponent("default.metallib"),
            exeDir.deletingLastPathComponent().appendingPathComponent("Resources/default.metallib"),
            URL(fileURLWithPath: ResourcePaths.engineRoot + "/native/build/default.metallib"),
        ]
        var loadedLib: MTLLibrary? = nil
        for url in libCandidates where FileManager.default.fileExists(atPath: url.path) {
            if let l = try? dev.makeLibrary(URL: url) { loadedLib = l; break }
        }
        guard let lib = loadedLib else { return nil }
        self.library = lib

        // Vertex descriptor matching VertexGPU
        let vdesc = MTLVertexDescriptor()
        // position: offset 0, float3 (padded to 16 in Swift SIMD3<Float>!)
        vdesc.attributes[0].format = .float3; vdesc.attributes[0].offset = MemoryLayout<VertexGPU>.offset(of: \.position)!; vdesc.attributes[0].bufferIndex = 3
        vdesc.attributes[1].format = .float3; vdesc.attributes[1].offset = MemoryLayout<VertexGPU>.offset(of: \.normal)!;   vdesc.attributes[1].bufferIndex = 3
        vdesc.attributes[2].format = .float2; vdesc.attributes[2].offset = MemoryLayout<VertexGPU>.offset(of: \.uv)!;       vdesc.attributes[2].bufferIndex = 3
        vdesc.attributes[3].format = .float2; vdesc.attributes[3].offset = MemoryLayout<VertexGPU>.offset(of: \.uv2)!;      vdesc.attributes[3].bufferIndex = 3
        vdesc.attributes[4].format = .float4; vdesc.attributes[4].offset = MemoryLayout<VertexGPU>.offset(of: \.color)!;    vdesc.attributes[4].bufferIndex = 3
        vdesc.attributes[5].format = .float4; vdesc.attributes[5].offset = MemoryLayout<VertexGPU>.offset(of: \.tangent)!;  vdesc.attributes[5].bufferIndex = 3
        vdesc.layouts[3].stride = MemoryLayout<VertexGPU>.stride
        vdesc.layouts[3].stepFunction = .perVertex

        func makePipe(_ vName: String, _ fName: String?, colorFormats: [MTLPixelFormat], depthFormat: MTLPixelFormat, blend: Bool = false, useVerts: Bool = true) throws -> MTLRenderPipelineState {
            let d = MTLRenderPipelineDescriptor()
            d.vertexFunction = lib.makeFunction(name: vName)
            if let fn = fName { d.fragmentFunction = lib.makeFunction(name: fn) }
            if useVerts { d.vertexDescriptor = vdesc }
            for (i, fmt) in colorFormats.enumerated() {
                d.colorAttachments[i].pixelFormat = fmt
                if blend {
                    d.colorAttachments[i].isBlendingEnabled = true
                    d.colorAttachments[i].sourceRGBBlendFactor = .sourceAlpha
                    d.colorAttachments[i].destinationRGBBlendFactor = .oneMinusSourceAlpha
                    d.colorAttachments[i].sourceAlphaBlendFactor = .one
                    d.colorAttachments[i].destinationAlphaBlendFactor = .oneMinusSourceAlpha
                }
            }
            d.depthAttachmentPixelFormat = depthFormat
            return try dev.makeRenderPipelineState(descriptor: d)
        }

        do {
            skyPipeline          = try makePipe("sky_vertex", "sky_fragment", colorFormats: [.rgba16Float], depthFormat: .depth32Float, useVerts: false)
            shadowPipeline       = try makePipe("shadow_vertex", nil, colorFormats: [], depthFormat: .depth32Float)
            maskedShadowPipeline = try makePipe("shadow_vertex", "shadow_mask_fragment", colorFormats: [], depthFormat: .depth32Float)
            mainOpaquePipeline   = try makePipe("main_vertex", "main_fragment", colorFormats: [.rgba16Float], depthFormat: .depth32Float)
            mainBlendPipeline    = try makePipe("main_vertex", "main_fragment", colorFormats: [.rgba16Float], depthFormat: .depth32Float, blend: true)
            waterPipeline        = try makePipe("water_vertex", "water_fragment", colorFormats: [.rgba16Float], depthFormat: .depth32Float)
            waterLinearPipeline  = try makePipe("water_vertex", "water_fragment", colorFormats: [.rgba8Unorm], depthFormat: .depth32Float)
            diagPipeline         = try makePipe("diag_vertex", "diag_fragment", colorFormats: [.r32Uint, .r32Float], depthFormat: .depth32Float)
            ssaoPipeline         = try makePipe("post_vertex", "ssao_fragment", colorFormats: [.r8Unorm], depthFormat: .invalid, useVerts: false)
            ssaoBlurPipeline     = try makePipe("post_vertex", "ssao_blur_fragment", colorFormats: [.r8Unorm], depthFormat: .invalid, useVerts: false)
            bloomExtractPipeline = try makePipe("post_vertex", "bloom_extract_fragment", colorFormats: [.rgba16Float], depthFormat: .invalid, useVerts: false)
            bloomBlurPipeline    = try makePipe("post_vertex", "bloom_blur_fragment", colorFormats: [.rgba16Float], depthFormat: .invalid, useVerts: false)
            compositePipeline    = try makePipe("post_vertex", "composite_fragment", colorFormats: [.bgra8Unorm_srgb], depthFormat: .invalid, useVerts: false)
            hudPipeline          = try makePipe("hud_vertex", "hud_fragment", colorFormats: [.bgra8Unorm_srgb], depthFormat: .invalid, blend: true, useVerts: false)
        } catch {
            fputs("Venus MetalRenderer pipeline error: \(error)\n", stderr)
            return nil
        }

        let dsWrite = MTLDepthStencilDescriptor()
        dsWrite.depthCompareFunction = .lessEqual
        dsWrite.isDepthWriteEnabled = true
        depthWriteState = dev.makeDepthStencilState(descriptor: dsWrite)!

        let dsSky = MTLDepthStencilDescriptor()
        dsSky.depthCompareFunction = .lessEqual
        dsSky.isDepthWriteEnabled = false
        depthSkyState = dev.makeDepthStencilState(descriptor: dsSky)!

        let dsNone = MTLDepthStencilDescriptor()
        dsNone.depthCompareFunction = .always
        dsNone.isDepthWriteEnabled = false
        depthNoneState = dev.makeDepthStencilState(descriptor: dsNone)!

        let sampDesc = MTLSamplerDescriptor()
        sampDesc.minFilter = .linear; sampDesc.magFilter = .linear; sampDesc.mipFilter = .linear
        sampDesc.sAddressMode = .repeat; sampDesc.tAddressMode = .repeat
        sampDesc.maxAnisotropy = 8
        linearSampler = dev.makeSamplerState(descriptor: sampDesc)!

        let clDesc = MTLSamplerDescriptor()
        clDesc.minFilter = .linear; clDesc.magFilter = .linear; clDesc.mipFilter = .notMipmapped
        clDesc.sAddressMode = .clampToEdge; clDesc.tAddressMode = .clampToEdge
        clampSampler = dev.makeSamplerState(descriptor: clDesc)!

        whiteTex = Self.makeSolidTex(dev, rgba: [255, 255, 255, 255], srgb: true)
        flatNormalTex = Self.makeSolidTex(dev, rgba: [128, 128, 255, 255], srgb: false)
        blackFloatTex = Self.makeSingleFloatTex(dev, value: 0.0)

        let shDesc = MTLTextureDescriptor.texture2DDescriptor(pixelFormat: .depth32Float, width: 2048, height: 2048, mipmapped: false)
        shDesc.usage = [.renderTarget, .shaderRead]
        shDesc.storageMode = .private
        if planner.low { shDesc.width = 1024; shDesc.height = 1024 }
        shadowTex = dev.makeTexture(descriptor: shDesc)!
        shDesc.width = planner.low ? 512 : 1024
        shDesc.height = shDesc.width
        farShadowTex = dev.makeTexture(descriptor: shDesc)!
    }

    private static func makeSolidTex(_ dev: MTLDevice, rgba: [UInt8], srgb: Bool) -> MTLTexture {
        let d = MTLTextureDescriptor.texture2DDescriptor(pixelFormat: srgb ? .rgba8Unorm_srgb : .rgba8Unorm, width: 1, height: 1, mipmapped: false)
        d.usage = .shaderRead
        let t = dev.makeTexture(descriptor: d)!
        t.replace(region: MTLRegionMake2D(0, 0, 1, 1), mipmapLevel: 0, withBytes: rgba, bytesPerRow: 4)
        return t
    }

    private static func makeSingleFloatTex(_ dev: MTLDevice, value: Float) -> MTLTexture {
        let d = MTLTextureDescriptor.texture2DDescriptor(pixelFormat: .r32Float, width: 1, height: 1, mipmapped: false)
        d.usage = .shaderRead
        let t = dev.makeTexture(descriptor: d)!
        var v = value
        t.replace(region: MTLRegionMake2D(0, 0, 1, 1), mipmapLevel: 0, withBytes: &v, bytesPerRow: 4)
        return t
    }

    func ensureOffscreenTargets(width: Int, height: Int) {
        if offscreenW == width && offscreenH == height && rgbTex != nil { return }
        offscreenW = width; offscreenH = height
        func mk(_ fmt: MTLPixelFormat, _ usage: MTLTextureUsage) -> MTLTexture {
            let d = MTLTextureDescriptor.texture2DDescriptor(pixelFormat: fmt, width: width, height: height, mipmapped: false)
            d.usage = usage
            d.storageMode = .shared
            return device.makeTexture(descriptor: d)!
        }
        rgbTex = mk(.bgra8Unorm_srgb, [.renderTarget, .shaderRead])
        idTex = mk(.r32Uint, [.renderTarget, .shaderRead])
        depthCodeTex = mk(.r32Float, [.renderTarget, .shaderRead])
        linearAuxTex = mk(.rgba8Unorm, [.renderTarget, .shaderRead])
        let dd = MTLTextureDescriptor.texture2DDescriptor(pixelFormat: .depth32Float, width: width, height: height, mipmapped: false)
        dd.usage = [.renderTarget, .shaderRead]
        dd.storageMode = .private
        depthBufTex = device.makeTexture(descriptor: dd)!
    }

    private func ensurePostTargets(width: Int, height: Int) {
        let w = max(1, width), h = max(1, height)
        if postW == w && postH == h && hdrTex != nil { return }
        postW = w; postH = h
        func mkPriv(_ fmt: MTLPixelFormat, _ tw: Int, _ th: Int) -> MTLTexture {
            let d = MTLTextureDescriptor.texture2DDescriptor(pixelFormat: fmt, width: max(1, tw), height: max(1, th), mipmapped: false)
            d.usage = [.renderTarget, .shaderRead]
            d.storageMode = .private
            return device.makeTexture(descriptor: d)!
        }
        hdrTex    = mkPriv(.rgba16Float, w, h)
        let w2 = max(1, w / 2), h2 = max(1, h / 2)
        let w4 = max(1, w / 4), h4 = max(1, h / 4)
        let w8 = max(1, w / 8), h8 = max(1, h / 8)
        aoTex     = mkPriv(.r8Unorm, w2, h2)
        aoTmpTex  = mkPriv(.r8Unorm, w2, h2)
        bloomTex1 = mkPriv(.rgba16Float, w2, h2)
        bloomTmp1 = mkPriv(.rgba16Float, w2, h2)
        bloomTex2 = mkPriv(.rgba16Float, w4, h4)
        bloomTmp2 = mkPriv(.rgba16Float, w4, h4)
        bloomTex3 = mkPriv(.rgba16Float, w8, h8)
        bloomTmp3 = mkPriv(.rgba16Float, w8, h8)
    }

    private func getBedTexture(_ world: VenusWorld) -> MTLTexture {
        if let t = bedTex { return t }
        guard world.creek.bedHeights.count == 81 * 79 else { return blackFloatTex }
        let d = MTLTextureDescriptor.texture2DDescriptor(pixelFormat: .r32Float, width: 81, height: 79, mipmapped: false)
        d.usage = .shaderRead
        let t = device.makeTexture(descriptor: d)!
        world.creek.bedHeights.withUnsafeBytes { raw in
            t.replace(region: MTLRegionMake2D(0, 0, 81, 79), mipmapLevel: 0, withBytes: raw.baseAddress!, bytesPerRow: 81 * 4)
        }
        bedTex = t
        return t
    }

    private var realtimeTextures = false
    private var texLastUsed: [String:Int] = [:]
    private var imageJobID: UInt64 = 0
    private var imageJobs = Set<String>()
    private var decoded: [(String,DecodedImage)] = []
    private let decodeQueue = DispatchQueue(label:"venus.texture.decode", qos:.userInitiated)
    private var textureUpload = 0
    private var geometryUpload = 0
    private var textureEvictions = 0
    private struct DecodedImage {
        var pixels: [UInt8]
        var width: Int
        var height: Int
    }

    private func loadTexture(key: String?, srgb: Bool) -> MTLTexture? {
        guard let key, !key.isEmpty else { return nil }
        let cacheKey = (srgb ? "S:" : "L:") + key
        if let cached = texCache[cacheKey] { texLastUsed[cacheKey] = generation; return cached }
        guard !failedTextures.contains(cacheKey) else { return nil }
        if realtimeTextures && (imageJobs.count >= 8 || imageJobs.contains(cacheKey)) { return nil }
        let embedded = key.hasPrefix("glb://") ? EmbeddedTextureStore.shared.fetch(key:key) : nil
        let path = key.hasPrefix("glb://") ? nil : ResourcePaths.libraryPath(key)
        if realtimeTextures {
            let token = imageJobID, limit = planner.low ? 1024 : 2048
            imageJobs.insert(cacheKey)
            // Snapshot the data source on the main thread; never resolve a different
            // workspace or embed store after a hot reload. The worker only reads bytes.
            decodeQueue.async { [weak self] in
                let result = autoreleasepool { Self.decodeImage(path:path, embedded:embedded, limit:limit) }
                DispatchQueue.main.async { [weak self] in
                    guard let self, self.imageJobID == token else { return }
                    if let result { self.decoded.append((cacheKey,result)) }
                    else { self.failedTextures.insert(cacheKey); self.imageJobs.remove(cacheKey) }
                }
            }
            return nil
        }
        // A requested diagnostic image must contain all reference textures on its first frame.
        guard let image = Self.decodeImage(path:path, embedded:embedded, limit:8192),
              let result = uploadTexture(cacheKey, image) else { failedTextures.insert(cacheKey); return nil }
        return result
    }

    private static func decodeImage(path: String?, embedded: Data?, limit: Int) -> DecodedImage? {
        let imageData = embedded ?? path.flatMap { try? Data(contentsOf:URL(fileURLWithPath:$0),options:.mappedIfSafe) }
        guard let data = imageData,
              let src = CGImageSourceCreateWithData(data as CFData,nil),
              let info = CGImageSourceCopyPropertiesAtIndex(src,0,nil) as? [CFString:Any],
              let width = info[kCGImagePropertyPixelWidth] as? Int,
              let height = info[kCGImagePropertyPixelHeight] as? Int,
              (1...8192).contains(width), (1...8192).contains(height) else { return nil }
        let source: CGImage?
        if max(width,height) > limit {
            let options: [CFString:Any] = [kCGImageSourceCreateThumbnailFromImageAlways:true,
                                          kCGImageSourceThumbnailMaxPixelSize:limit,
                                          kCGImageSourceShouldCacheImmediately:true]
            source = CGImageSourceCreateThumbnailAtIndex(src,0,options as CFDictionary)
        } else { source = CGImageSourceCreateImageAtIndex(src,0,nil) }
        guard let cg = source, cg.width <= limit, cg.height <= limit else { return nil }
        let w = cg.width, h = cg.height
        var rgba = [UInt8](repeating: 0, count: w * h * 4)
        let cs = CGColorSpaceCreateDeviceRGB()
        let drawn = rgba.withUnsafeMutableBytes { pixels -> Bool in
            guard let ctx = CGContext(data: pixels.baseAddress, width: w, height: h, bitsPerComponent: 8, bytesPerRow: w * 4,
                                      space: cs, bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue) else { return false }
            ctx.draw(cg, in: CGRect(x: 0, y: 0, width: w, height: h))
            return true
        }
        guard drawn else { return nil }
        // Unpremultiply so alpha-cutout & color tint stay crisp
        for i in stride(from: 0, to: rgba.count, by: 4) {
            let a = Int(rgba[i + 3])
            if a > 0 && a < 255 {
                rgba[i]     = UInt8(min(255, Int(rgba[i])     * 255 / a))
                rgba[i + 1] = UInt8(min(255, Int(rgba[i + 1]) * 255 / a))
                rgba[i + 2] = UInt8(min(255, Int(rgba[i + 2]) * 255 / a))
            }
        }
        return DecodedImage(pixels:rgba,width:w,height:h)
    }

    private func beginUploads(realtime: Bool) {
        realtimeTextures = realtime
        textureUpload = 0
        geometryUpload = 0
        textureEvictions = 0
        guard realtime else { return }
        let budget = (planner.low ? 4 : 16) << 20
        var issued = 0
        while let (key,image) = decoded.first, issued < 4, textureUpload + image.pixels.count <= budget {
            decoded.removeFirst()
            imageJobs.remove(key)
            if texCache[key] == nil, uploadTexture(key,image) == nil { failedTextures.insert(key) }
            issued += 1
        }
    }

    private func uploadTexture(_ cacheKey: String, _ image: DecodedImage) -> MTLTexture? {
        let rgba = image.pixels, w = image.width, h = image.height
        let srgb = cacheKey.hasPrefix("S:")
        let budget = (realtimeTextures ? (planner.low ? 256 : 768) : 1536) << 20
        let extra = w*h*6
        if textureBytes + extra > budget {
            let old = texLastUsed.keys.filter { texLastUsed[$0,default:0] < generation }
            for stale in old.sorted(by:{texLastUsed[$0,default:0] < texLastUsed[$1,default:0]}) {
                if let removed = texCache.removeValue(forKey:stale) {
                    textureBytes -= removed.allocatedSize
                    textureEvictions += 1
                }
                texLastUsed.removeValue(forKey:stale)
                if textureBytes + extra <= budget { break }
            }
            if textureBytes + extra > budget { return nil }
        }
        let needMips = max(w, h) > 16
        let desc = MTLTextureDescriptor.texture2DDescriptor(pixelFormat: srgb ? .rgba8Unorm_srgb : .rgba8Unorm, width: w, height: h, mipmapped: needMips)
        desc.usage = .shaderRead
        guard let tex = device.makeTexture(descriptor: desc) else { return nil }
        tex.replace(region: MTLRegionMake2D(0, 0, w, h), mipmapLevel: 0, withBytes: rgba, bytesPerRow: w * 4)
        if needMips, let cb = queue.makeCommandBuffer(), let blit = cb.makeBlitCommandEncoder() {
            blit.generateMipmaps(for: tex)
            blit.endEncoding()
            cb.commit()
        }
        texLastUsed[cacheKey] = generation
        textureUpload += rgba.count
        texCache[cacheKey] = tex
        failedTextures.remove(cacheKey)
        textureBytes += tex.allocatedSize
        return tex
    }

    private func gpuMesh(for di: DrawItem) -> GPUMesh? {
        let oid = di.mesh.resource.map { ObjectIdentifier($0) } ?? ObjectIdentifier(di)
        meshLastUsed[oid] = generation
        if let m = meshCache[oid] { return m }
        if let owner = di.mesh.resource { meshOwners[oid] = owner }
        else { meshOwners[oid] = di }
        if di.mesh.vertices.isEmpty || di.mesh.indices.isEmpty { return nil }
        guard let vb = device.makeBuffer(bytes: di.mesh.vertices, length: di.mesh.vertices.count * MemoryLayout<VertexGPU>.stride, options: .storageModeShared),
              let ib = device.makeBuffer(bytes: di.mesh.indices, length: di.mesh.indices.count * MemoryLayout<UInt32>.stride, options: .storageModeShared) else {
            return nil
        }
        let gm = GPUMesh(vertexBuffer: vb, indexBuffer: ib, indexCount: di.mesh.indices.count)
        geometryUpload += vb.length + ib.length
        meshCache[oid] = gm
        return gm
    }

    private func instanceBuffer(for di: DrawItem) -> MTLBuffer? {
        guard !di.instances.isEmpty else { return nil }
        let oid = ObjectIdentifier(di)
        if let entry = instanceBufCache[oid], entry.owner === di, entry.version == di.instanceVersion { return entry.buffer }
        guard let buf = device.makeBuffer(bytes: di.instances, length: di.instances.count * MemoryLayout<Mat4>.stride, options: .storageModeShared) else { return nil }
        geometryUpload += buf.length
        if di.instanceCodes.isEmpty { instanceBufCache[oid] = InstanceUpload(owner:di, version:di.instanceVersion, buffer:buf) }
        return buf
    }

    func resetWorldCaches() {
        imageJobID &+= 1
        imageJobs.removeAll()
        decoded.removeAll()
        texLastUsed.removeAll()
        draws = VenusDrawLists()
        planner.reset()
        meshCache.removeAll()
        meshOwners.removeAll()
        meshLastUsed.removeAll()
        instanceBufCache.removeAll()
        bedTex = nil
        failedTextures.removeAll()
        // Keep recently used compressed models in the GLB loader, but release
        // superseded GPU images between revisions. Large textures are not pinned.
        if textureBytes > 128 << 20 || cachedLibrary != ResourcePaths.libraryRoot {
            cachedLibrary = ResourcePaths.libraryRoot
            texCache.removeAll()
            textureBytes = 0
        } else {
            for key in texCache.keys.filter({ $0.dropFirst(2).hasPrefix("glb://") }) {
                if let tex = texCache.removeValue(forKey: key) { textureBytes -= tex.allocatedSize }
            }
        }
        for key in texCache.keys { texLastUsed[key] = generation }
    }

    func buildFrameUniforms(world: VenusWorld, camera: CameraSpec, width: Int, height: Int) -> FrameUniformsGPU {
        var f = FrameUniformsGPU()
        let aspect = Float(width) / Float(max(1, height))
        let view = Mat4.lookAt(eye: camera.position, target: camera.target)
        let proj = Mat4.perspectiveRH_ZO(fovYDeg: camera.fov, aspect: aspect, near: VenusProjection.near, far: VenusProjection.far)
        f.view = view
        f.viewProj = proj * view
        f.invViewProj = simd_inverse(f.viewProj)
        f.cameraPos = Vec4(camera.position.x, camera.position.y, camera.position.z, world.wind.timeS)

        // Snap both light-space projections to texels. Keep off-screen upstream casters.
        let focus = camera.target
        let sDir = world.lighting.sunDir
        let sunUp = abs(sDir.y) > 0.98 ? Vec3(0,0,-1) : Vec3(0,1,0)
        func cascade(_ radius: Float, resolution: Int) -> Mat4 {
            let light = Mat4.lookAt(eye:focus + sDir * 220, target:focus, up:sunUp)
            let ortho = Mat4.orthoRH_ZO(left:-radius,right:radius,bottom:-radius,top:radius,near:0.5,far:480)
            var vp = ortho * light
            let grid = Float(resolution) / 2
            vp.columns.3.x = roundf(vp.columns.3.x * grid) / grid
            vp.columns.3.y = roundf(vp.columns.3.y * grid) / grid
            return vp
        }
        f.shadowViewProj = cascade(38, resolution:shadowTex.width)
        f.farShadowViewProj = cascade(168, resolution:farShadowTex.width)

        let lt = world.lighting
        f.sunDirEnergy = Vec4(lt.sunDir.x, lt.sunDir.y, lt.sunDir.z, lt.sunEnergy)
        f.sunColorShadow = Vec4(lt.sunColor.x, lt.sunColor.y, lt.sunColor.z, lt.shadowOpacity)
        f.ambientColor = Vec4(lt.ambientColor.x, lt.ambientColor.y, lt.ambientColor.z, lt.ambientEnergy)
        f.fogColorDensity = Vec4(lt.fogColor.x, lt.fogColor.y, lt.fogColor.z, lt.fogDensity)
        f.fogRange = Vec4(lt.fogBegin, lt.fogEnd, 0.82, lt.overcast ? 1.0 : 0.0)
        f.skyZenith = lt.zenith
        f.skyHorizon = lt.horizon
        f.skyLower = lt.lowerSky
        f.cloudLight = lt.cloudLight
        f.cloudShade = lt.cloudShade
        f.hemiGroundColor = lt.hemiGroundColor
        f.shadowTint = lt.shadowTint
        f.yFogColor = lt.yFogColor
        f.yFogParams = Vec4(lt.yFogStart, lt.yFogEnd, lt.sunScatterStrength, lt.nightFactor)
        f.atmoParams = Vec4(lt.rayleighAmp, lt.mieAmp, lt.mieG, lt.sunShaftStrength)
        f.cloudBacklight = lt.cloudBacklight
        f.postParams = Vec4(lt.exposure, lt.saturation, lt.bloomThreshold, lt.bloomIntensity)
        f.postParams2 = Vec4(lt.ssaoStrength, lt.rimStrength, lt.renderStyle, lt.vignetteStrength)
        // Project sun into screen UV for volumetric sun shafts!
        let camFwd = simd_normalize(camera.target - camera.position)
        let sunWorldFar = camera.position + lt.sunDir * 120.0
        let sunClip = f.viewProj * Vec4(sunWorldFar.x, sunWorldFar.y, sunWorldFar.z, 1.0)
        var sunUV = Vec2(0.5, 0.5)
        var facing = clampf((simd_dot(camFwd, lt.sunDir) - 0.12) / 0.88, 0.0, 1.0)
        if sunClip.w > 0.001 {
            let ndc = Vec2(sunClip.x / sunClip.w, sunClip.y / sunClip.w)
            sunUV = Vec2(ndc.x * 0.5 + 0.5, 0.5 - ndc.y * 0.5)
        } else {
            facing = 0.0
        }
        f.sunScreen = Vec4(sunUV.x, sunUV.y, facing, lt.isBloodMoon ? 1.0 : 0.0)
        f.windParams = Vec4(world.wind.direction.x, world.wind.direction.y, world.wind.speed, world.wind.phase)
        f.creekParams = Vec4(
            world.creek.timeS,
            world.creek.settings["flow_speed_mps"] ?? 0,
            world.creek.settings["ripple_height_m"] ?? 0,
            world.creek.settings["ripple_wavelength_m"] ?? 1.25
        )
        f.rainParams = Vec4(world.rain.rate, world.rain.wood, world.rain.mud, 0.0)
        f.bedOrigin = Vec4(world.creek.bedOrigin.x, world.creek.bedOrigin.y, world.creek.bedOrigin.z, Float(world.creek.stones.count))

        // Pack stones
        withUnsafeMutablePointer(to: &f.stones) { ptr in
            ptr.withMemoryRebound(to: Vec4.self, capacity: 12) { arr in
                for i in 0..<min(12, world.creek.stones.count) { arr[i] = world.creek.stones[i] }
            }
        }
        // Pack dynamic point/spot lights
        var candidates: [(score:Float, id:String, light:PointLightGPU)] = []
        for ent in world.entityList where !ent.lights.isEmpty && world.isVisibleInTree(ent) {
            for (index,li) in ent.lights.enumerated() where li.visible && li.energy > 0.001 {
                let wp = ent.worldTransform.transformPoint(li.localPosition)
                var pl = PointLightGPU()
                pl.posRange = Vec4(wp.x, wp.y, wp.z, li.range)
                pl.colorEnergy = Vec4(li.color.x, li.color.y, li.color.z, li.energy)
                if li.isSpot {
                    let dir = simd_normalize(ent.worldTransform.transformDir(Vec3(0, 0, -1)))
                    pl.dirSpot = Vec4(dir.x, dir.y, dir.z, cosf(deg2rad(li.spotAngleDeg)))
                }
                let distance = min(simd_distance_squared(wp,camera.position), simd_distance_squared(wp,camera.target))
                let priority: Float = ent.tags.contains("landmark") ? 8 : 1
                let power = li.energy * max(0.01,li.color.max()) * priority
                let range = max(0.01,li.range * li.range)
                let merit = power / (1 + distance / range)
                candidates.append((merit,ent.id + "/" + String(index),pl))
            }
        }
        candidates.sort { $0.score == $1.score ? $0.id < $1.id : $0.score > $1.score }
        let selected = candidates.prefix(16)
        chosenLights = selected.map { $0.id }
        let lightList = selected.map { $0.light }
        f.dropGrid = Vec4(0, 0, 1, Float(lightList.count))
        withUnsafeMutablePointer(to: &f.lights) { ptr in
            ptr.withMemoryRebound(to: PointLightGPU.self, capacity: 16) { arr in
                for i in 0..<lightList.count { arr[i] = lightList[i] }
            }
        }
        return f
    }

    private func makeDrawUniforms(_ di: DrawItem, inspectLayers: Bool = false, inspectRain: Bool = false) -> (DrawUniformsGPU, MTLTexture, MTLTexture, MTLTexture, MTLTexture, MTLTexture, MTLTexture) {
        let m = di.material
        var u = DrawUniformsGPU()
        u.model = di.worldTransform
        u.normalMatrix = di.worldTransform.normalMatrix
        u.baseColor = m.baseColor
        u.emission = Vec4(m.emissionColor.x, m.emissionColor.y, m.emissionColor.z, m.emissionEnergy)
        u.customParams = Vec4(Float(m.surfaceKind), Float(m.motionType), Float(m.wettable), m.wetness)
        u.uvTransform = Vec4(m.uvScale.x, m.uvScale.y, m.uvOffset.x, m.uvOffset.y)
        u.pickInfo = SIMD4<UInt32>(di.pickCode, di.instances.isEmpty ? 0 : 1, m.shadingClass, m.secondUVMask)
        u.textureParams = Vec4(m.normalScale, m.occlusionStrength, 0, 0)

        let tAlb = loadTexture(key: m.albedoKey, srgb: true)
        let tNrm = loadTexture(key: m.normalKey, srgb: false)
        let tRgh = loadTexture(key: m.roughnessKey, srgb: false)
        let tMet = loadTexture(key: m.metallicKey, srgb: false)
        let tAO  = loadTexture(key: m.aoKey, srgb: false)
        let tEm  = loadTexture(key: m.emissionKey, srgb: true)

        var flags: UInt32 = 0
        if tAlb != nil { flags |= 1 }
        if tNrm != nil { flags |= 2 }
        if tRgh != nil { flags |= 4 }
        if tMet != nil { flags |= 8 }
        if tAO  != nil { flags |= 16 }
        if tEm  != nil { flags |= 32 }
        if m.alphaMode == "MASK" { flags |= 64 }
        if m.libraryGrain { flags |= 128 }
        if m.isFieldShader { flags |= 256 }
        if inspectLayers { flags |= 512 }
        if inspectRain { flags |= 1024 }
        if m.alphaMode == "BLEND" { flags |= 2048 }
        u.materialParams = Vec4(m.roughness, m.metallic, m.alphaCutoff, Float(flags))
        return (u, tAlb ?? whiteTex, tNrm ?? flatNormalTex, tRgh ?? whiteTex, tMet ?? whiteTex, tAO ?? whiteTex, tEm ?? whiteTex)
    }

    // Count submitted calls (one per instanced batch), not source draw items.
    // The diagnostic frame ends before optional per-target mask captures.
    private struct FrameDraws {
        var shadow = 0, color = 0, water = 0, fullscreen = 0, diagnostic = 0
        var perPass: [String:Int] {
            ["shadow": shadow, "color": color, "water": water, "fullscreen": fullscreen, "diagnostic": diagnostic]
        }
    }
    private var frameDraws = FrameDraws()
    var frameCounters: [String:Any] {
        ["draws_by_pass":frameDraws.perPass,"draw_plan":draws.stats,"quality":planner.low ? "low" : "high",
         "gpu_texture_bytes":textureBytes,"gpu_meshes":meshCache.count,"gpu_name":device.name,
         "texture_pending":imageJobs.count,"texture_failed":failedTextures.count,
         "texture_upload_bytes":textureUpload,"geometry_upload_bytes":geometryUpload,
         "texture_evictions":textureEvictions,"upload_bytes":textureUpload + geometryUpload]
    }

    func encodeSceneColor(
        commandBuffer: MTLCommandBuffer,
        colorTarget: MTLTexture,
        depthTarget: MTLTexture,
        world: VenusWorld,
        camera: CameraSpec,
        width: Int,
        height: Int,
        hudTexture: MTLTexture? = nil,
        realtime: Bool = false
    ) {
        var frameU = buildFrameUniforms(world: world, camera: camera, width: width, height: height)

        frameDraws = FrameDraws()
        generation += 1
        beginUploads(realtime:realtime)
        defer { realtimeTextures = false }
        if generation.isMultiple(of: 60) {
            instanceBufCache = instanceBufCache.filter { $0.value.owner != nil }
            for id in meshLastUsed.keys.filter({ generation - meshLastUsed[$0,default:0] > 180 }) {
                meshLastUsed.removeValue(forKey:id)
                meshOwners.removeValue(forKey:id)
                meshCache.removeValue(forKey:id)
            }
        }
        draws = planner.make(world, uniforms:frameU, height:height)
        let opaqueItems = draws.colorProxy ?? draws.opaque, waterItems = draws.water
        var blendItems = draws.alpha

        func renderShadow(_ shadowTex: MTLTexture, _ matrix: Mat4, _ casters: [DrawItem]) {
            var shadowU = frameU
            shadowU.shadowViewProj = matrix
            let shPass = MTLRenderPassDescriptor()
            shPass.depthAttachment.texture = shadowTex
            shPass.depthAttachment.loadAction = .clear
            shPass.depthAttachment.storeAction = .store
            shPass.depthAttachment.clearDepth = 1.0
            if let enc = commandBuffer.makeRenderCommandEncoder(descriptor: shPass) {
                enc.setRenderPipelineState(shadowPipeline)
                enc.setDepthStencilState(depthWriteState)
                enc.setCullMode(.none)
                enc.setVertexBytes(&shadowU, length: MemoryLayout<FrameUniformsGPU>.stride, index: 0)
                var masked = false
                enc.setFragmentSamplerState(linearSampler, index: 0)
                for di in casters {
                    guard let gm = gpuMesh(for: di) else { continue }
                    var du = DrawUniformsGPU()
                    du.model = di.worldTransform
                    du.customParams = Vec4(0, Float(di.material.motionType), 0, 0)
                    du.pickInfo = SIMD4<UInt32>(di.pickCode, di.instances.isEmpty ? 0 : 1, 0, 0)
                    let cutout = di.material.alphaMode == "MASK"
                    if masked != cutout {
                        masked = cutout
                        enc.setRenderPipelineState(masked ? maskedShadowPipeline : shadowPipeline)
                    }
                    if masked {
                        let m = di.material
                        du.baseColor = m.baseColor
                        du.materialParams.z = m.alphaCutoff
                        du.pickInfo.w = m.secondUVMask
                        du.uvTransform = Vec4(m.uvScale.x, m.uvScale.y, m.uvOffset.x, m.uvOffset.y)
                        enc.setFragmentBytes(&du, length: MemoryLayout<DrawUniformsGPU>.stride, index: 1)
                        enc.setFragmentTexture(loadTexture(key: m.albedoKey, srgb: true) ?? whiteTex, index: 0)
                    }
                    enc.setVertexBytes(&du, length: MemoryLayout<DrawUniformsGPU>.stride, index: 1)
                    enc.setVertexBuffer(gm.vertexBuffer, offset: 0, index: 3)
                    if let ibuf = instanceBuffer(for: di) {
                        enc.setVertexBuffer(ibuf, offset: 0, index: 2)
                        frameDraws.shadow += 1
                        enc.drawIndexedPrimitives(type: .triangle, indexCount: gm.indexCount, indexType: .uint32, indexBuffer: gm.indexBuffer, indexBufferOffset: 0, instanceCount: di.instances.count)
                    } else {
                        enc.setVertexBuffer(gm.vertexBuffer, offset: 0, index: 2)
                        frameDraws.shadow += 1
                        enc.drawIndexedPrimitives(type: .triangle, indexCount: gm.indexCount, indexType: .uint32, indexBuffer: gm.indexBuffer, indexBufferOffset: 0)
                    }
                }
                enc.endEncoding()
            }

        }
        renderShadow(shadowTex, frameU.shadowViewProj, draws.casters)
        renderShadow(farShadowTex, frameU.farShadowViewProj, draws.farCasters)

        ensurePostTargets(width: width, height: height)
        guard let hdrT = hdrTex, let aoT = aoTex, let aoTmp = aoTmpTex,
              let b1 = bloomTex1, let b1Tmp = bloomTmp1,
              let b2 = bloomTex2, let b2Tmp = bloomTmp2,
              let b3 = bloomTex3, let b3Tmp = bloomTmp3 else { return }

        // 2. HDR Scene Pass (Sky + Opaque + Water + Blend -> rgba16Float hdrTex + depthTarget)
        let rp = MTLRenderPassDescriptor()
        rp.colorAttachments[0].texture = hdrT
        rp.colorAttachments[0].loadAction = .clear
        rp.colorAttachments[0].storeAction = .store
        rp.colorAttachments[0].clearColor = MTLClearColor(red: 0, green: 0, blue: 0, alpha: 1)
        rp.depthAttachment.texture = depthTarget
        rp.depthAttachment.loadAction = .clear
        rp.depthAttachment.storeAction = .store
        rp.depthAttachment.clearDepth = 1.0

        guard let enc = commandBuffer.makeRenderCommandEncoder(descriptor: rp) else { return }
        enc.setFrontFacing(.counterClockwise)

        // Sky
        enc.setRenderPipelineState(skyPipeline)
        enc.setDepthStencilState(depthSkyState)
        enc.setCullMode(.none)
        enc.setFragmentBytes(&frameU, length: MemoryLayout<FrameUniformsGPU>.stride, index: 0)
        frameDraws.fullscreen += 1
        enc.drawPrimitives(type: .triangle, vertexStart: 0, vertexCount: 3)

        // Opaque + Blend helper
        func drawMainList(_ list: [DrawItem], pipe: MTLRenderPipelineState) {
            enc.setRenderPipelineState(pipe)
            enc.setDepthStencilState(pipe === mainBlendPipeline ? depthSkyState : depthWriteState)
            enc.setVertexBytes(&frameU, length: MemoryLayout<FrameUniformsGPU>.stride, index: 0)
            enc.setFragmentBytes(&frameU, length: MemoryLayout<FrameUniformsGPU>.stride, index: 0)
            enc.setFragmentTexture(shadowTex, index: 6)
            enc.setFragmentTexture(farShadowTex, index: 7)
            enc.setFragmentSamplerState(linearSampler, index: 0)
            for di in list {
                guard let gm = gpuMesh(for: di) else { continue }
                var (du, tAlb, tNrm, tRgh, tMet, tAO, tEm) = makeDrawUniforms(di)
                enc.setFrontFacing(simd_determinant(di.worldTransform) < 0 ? .clockwise : .counterClockwise)
                enc.setCullMode((di.material.doubleSided || di.material.isFieldShader) ? .none : .back)
                enc.setVertexBytes(&du, length: MemoryLayout<DrawUniformsGPU>.stride, index: 1)
                enc.setFragmentBytes(&du, length: MemoryLayout<DrawUniformsGPU>.stride, index: 1)
                enc.setVertexBuffer(gm.vertexBuffer, offset: 0, index: 3)
                enc.setFragmentTexture(tAlb, index: 0)
                enc.setFragmentTexture(tNrm, index: 1)
                enc.setFragmentTexture(tRgh, index: 2)
                enc.setFragmentTexture(tMet, index: 3)
                enc.setFragmentTexture(tAO,  index: 4)
                enc.setFragmentTexture(tEm,  index: 5)
                if let ibuf = instanceBuffer(for: di) {
                    enc.setVertexBuffer(ibuf, offset: 0, index: 2)
                    frameDraws.color += 1
                    enc.drawIndexedPrimitives(type: .triangle, indexCount: gm.indexCount, indexType: .uint32, indexBuffer: gm.indexBuffer, indexBufferOffset: 0, instanceCount: di.instances.count)
                } else {
                    enc.setVertexBuffer(gm.vertexBuffer, offset: 0, index: 2)
                    frameDraws.color += 1
                    enc.drawIndexedPrimitives(type: .triangle, indexCount: gm.indexCount, indexType: .uint32, indexBuffer: gm.indexBuffer, indexBufferOffset: 0)
                }
            }
        }
        drawMainList(opaqueItems, pipe: mainOpaquePipeline)

        // Creek water
        if !waterItems.isEmpty {
            let bedT = getBedTexture(world)
            enc.setRenderPipelineState(waterPipeline)
            enc.setDepthStencilState(depthWriteState)
            enc.setCullMode(.none)
            enc.setVertexBytes(&frameU, length: MemoryLayout<FrameUniformsGPU>.stride, index: 0)
            enc.setVertexTexture(blackFloatTex, index: 0)
            enc.setVertexSamplerState(clampSampler, index: 0)
            enc.setFragmentBytes(&frameU, length: MemoryLayout<FrameUniformsGPU>.stride, index: 0)
            enc.setFragmentTexture(bedT, index: 0)
            enc.setFragmentTexture(blackFloatTex, index: 1)
            enc.setFragmentTexture(blackFloatTex, index: 2)
            enc.setFragmentSamplerState(clampSampler, index: 0)
            for di in waterItems {
                guard let gm = gpuMesh(for: di) else { continue }
                var (du, _, _, _, _, _, _) = makeDrawUniforms(di)
                enc.setVertexBytes(&du, length: MemoryLayout<DrawUniformsGPU>.stride, index: 1)
                enc.setFragmentBytes(&du, length: MemoryLayout<DrawUniformsGPU>.stride, index: 1)
                enc.setVertexBuffer(gm.vertexBuffer, offset: 0, index: 3)
                frameDraws.water += 1
                enc.drawIndexedPrimitives(type: .triangle, indexCount: gm.indexCount, indexType: .uint32, indexBuffer: gm.indexBuffer, indexBufferOffset: 0)
            }
        }

        if !blendItems.isEmpty {
            // Back-to-front view depth, preserving author order for coplanar parts.
            let eye = camera.position
            let forward = camera.target - eye
            blendItems.sort {
                simd_dot($0.worldTransform.transformPoint($0.mesh.localBounds.center) - eye, forward) >
                simd_dot($1.worldTransform.transformPoint($1.mesh.localBounds.center) - eye, forward)
            }
            drawMainList(blendItems, pipe: mainBlendPipeline)
        }
        enc.endEncoding()

        // Helper to encode fullscreen post passes cleanly
        func postPass(target: MTLTexture, pipe: MTLRenderPipelineState, setup: (MTLRenderCommandEncoder) -> Void) {
            let p = MTLRenderPassDescriptor()
            p.colorAttachments[0].texture = target
            p.colorAttachments[0].loadAction = .dontCare
            p.colorAttachments[0].storeAction = .store
            guard let e = commandBuffer.makeRenderCommandEncoder(descriptor: p) else { return }
            e.setRenderPipelineState(pipe)
            e.setCullMode(.none)
            setup(e)
            frameDraws.fullscreen += 1
            e.drawPrimitives(type: .triangle, vertexStart: 0, vertexCount: 3)
            e.endEncoding()
        }

        // 3. Half-Res Screen-Space Ambient Occlusion + Bilateral Depth-Aware Blur
        if world.lighting.ssaoStrength > 0.001 {
            postPass(target: aoT, pipe: ssaoPipeline) { e in
                e.setFragmentBytes(&frameU, length: MemoryLayout<FrameUniformsGPU>.stride, index: 0)
                e.setFragmentTexture(depthTarget, index: 0)
                e.setFragmentSamplerState(clampSampler, index: 0)
            }
            var blurH = PostUniformsGPU(texelSize: Vec4(1.0 / Float(aoT.width), 1.0 / Float(aoT.height), 1.0, 0.0), params: .zero)
            postPass(target: aoTmp, pipe: ssaoBlurPipeline) { e in
                e.setFragmentBytes(&blurH, length: MemoryLayout<PostUniformsGPU>.stride, index: 0)
                e.setFragmentTexture(aoT, index: 0)
                e.setFragmentTexture(depthTarget, index: 1)
                e.setFragmentSamplerState(clampSampler, index: 0)
            }
            var blurV = PostUniformsGPU(texelSize: Vec4(1.0 / Float(aoT.width), 1.0 / Float(aoT.height), 0.0, 1.0), params: .zero)
            postPass(target: aoT, pipe: ssaoBlurPipeline) { e in
                e.setFragmentBytes(&blurV, length: MemoryLayout<PostUniformsGPU>.stride, index: 0)
                e.setFragmentTexture(aoTmp, index: 0)
                e.setFragmentTexture(depthTarget, index: 1)
                e.setFragmentSamplerState(clampSampler, index: 0)
            }
        }

        // 4. Authentic 3-Mip Venus Stylized Bloom Pyramid (extract -> 1/2, 1/4, 1/8 separable blurs)
        if world.lighting.bloomIntensity > 0.001 {
            var extU = PostUniformsGPU(
                texelSize: Vec4(1.0 / Float(hdrT.width), 1.0 / Float(hdrT.height), 0, 0),
                params: Vec4(world.lighting.bloomThreshold, 30.0, 1.0, 0)
            )
            postPass(target: b1, pipe: bloomExtractPipeline) { e in
                e.setFragmentBytes(&extU, length: MemoryLayout<PostUniformsGPU>.stride, index: 0)
                e.setFragmentTexture(hdrT, index: 0)
                e.setFragmentSamplerState(clampSampler, index: 0)
            }
            func blurMip(src: MTLTexture, tmp: MTLTexture, dst: MTLTexture, spread: Float) {
                var uH = PostUniformsGPU(texelSize: Vec4(1.0 / Float(src.width), 1.0 / Float(src.height), 1.0, 0.0), params: Vec4(0, 0, spread, 0))
                postPass(target: tmp, pipe: bloomBlurPipeline) { e in
                    e.setFragmentBytes(&uH, length: MemoryLayout<PostUniformsGPU>.stride, index: 0)
                    e.setFragmentTexture(src, index: 0)
                    e.setFragmentSamplerState(clampSampler, index: 0)
                }
                var uV = PostUniformsGPU(texelSize: Vec4(1.0 / Float(tmp.width), 1.0 / Float(tmp.height), 0.0, 1.0), params: Vec4(0, 0, spread, 0))
                postPass(target: dst, pipe: bloomBlurPipeline) { e in
                    e.setFragmentBytes(&uV, length: MemoryLayout<PostUniformsGPU>.stride, index: 0)
                    e.setFragmentTexture(tmp, index: 0)
                    e.setFragmentSamplerState(clampSampler, index: 0)
                }
            }
            blurMip(src: b1, tmp: b1Tmp, dst: b1, spread: 1.15)
            blurMip(src: b1, tmp: b2Tmp, dst: b2, spread: 1.65)
            blurMip(src: b2, tmp: b3Tmp, dst: b3, spread: 2.35)
        }

        // 5. Final Venus Composite (HDR + Sky-Tinted SSAO + 3-Mip Warm Bloom + Sun Shafts + Filmic ToneMap + Venus Color Grading + Crisp HUD!)
        let compPass = MTLRenderPassDescriptor()
        compPass.colorAttachments[0].texture = colorTarget
        compPass.colorAttachments[0].loadAction = .dontCare
        compPass.colorAttachments[0].storeAction = .store
        guard let cEnc = commandBuffer.makeRenderCommandEncoder(descriptor: compPass) else { return }
        cEnc.setRenderPipelineState(compositePipeline)
        cEnc.setCullMode(.none)
        cEnc.setFragmentBytes(&frameU, length: MemoryLayout<FrameUniformsGPU>.stride, index: 0)
        cEnc.setFragmentTexture(hdrT, index: 0)
        cEnc.setFragmentTexture(world.lighting.ssaoStrength > 0.001 ? aoT : whiteTex, index: 1)
        cEnc.setFragmentTexture(b1, index: 2)
        cEnc.setFragmentTexture(b2, index: 3)
        cEnc.setFragmentTexture(b3, index: 4)
        cEnc.setFragmentTexture(depthTarget, index: 5)
        cEnc.setFragmentSamplerState(clampSampler, index: 0)
        frameDraws.fullscreen += 1
        cEnc.drawPrimitives(type: .triangle, vertexStart: 0, vertexCount: 3)

        // Optional crisp 2D HUD overlay AFTER tone mapping!
        if let hud = hudTexture {
            cEnc.setRenderPipelineState(hudPipeline)
            cEnc.setCullMode(.none)
            cEnc.setFragmentTexture(hud, index: 0)
            cEnc.setFragmentSamplerState(clampSampler, index: 0)
            frameDraws.fullscreen += 1
            cEnc.drawPrimitives(type: .triangle, vertexStart: 0, vertexCount: 6)
        }
        cEnc.endEncoding()
    }

    private func encodeDiagnosticMRT(
        commandBuffer: MTLCommandBuffer,
        world: VenusWorld,
        frameUniforms: inout FrameUniformsGPU,
        onlyPickCode: UInt32 = 0
    ) {
        let rp = MTLRenderPassDescriptor()
        rp.colorAttachments[0].texture = idTex!
        rp.colorAttachments[0].loadAction = .clear
        rp.colorAttachments[0].storeAction = .store
        rp.colorAttachments[0].clearColor = MTLClearColor(red: 0, green: 0, blue: 0, alpha: 1)
        rp.colorAttachments[1].texture = depthCodeTex!
        rp.colorAttachments[1].loadAction = .clear
        rp.colorAttachments[1].storeAction = .store
        rp.colorAttachments[1].clearColor = MTLClearColor(red: 0, green: 0, blue: 0, alpha: 1)
        rp.depthAttachment.texture = depthBufTex!
        rp.depthAttachment.loadAction = .clear
        rp.depthAttachment.storeAction = .dontCare
        rp.depthAttachment.clearDepth = 1.0

        guard let enc = commandBuffer.makeRenderCommandEncoder(descriptor: rp) else { return }
        enc.setRenderPipelineState(diagPipeline)
        enc.setDepthStencilState(depthWriteState)
        enc.setCullMode(.none)
        enc.setVertexBytes(&frameUniforms, length: MemoryLayout<FrameUniformsGPU>.stride, index: 0)
        enc.setVertexTexture(blackFloatTex, index: 0)
        enc.setVertexSamplerState(clampSampler, index: 0)
        enc.setFragmentSamplerState(linearSampler, index: 0)

        let lists = onlyPickCode == 0 ? draws : planner.make(world, uniforms:frameUniforms, height:offscreenH, only:onlyPickCode)
        for pass in [lists.opaque, lists.water, lists.alpha] {
            for di in pass {
                guard let gm = gpuMesh(for: di) else { continue }
                var (du, tAlb, _, _, _, _, _) = makeDrawUniforms(di)
                if !di.instanceCodes.isEmpty {
                    guard di.instanceCodes.count == di.instances.count,
                          let ids = device.makeBuffer(bytes:di.instanceCodes, length:di.instanceCodes.count * 4, options:.storageModeShared) else { continue }
                    enc.setVertexBuffer(ids, offset:0, index:4)
                    du.pickInfo.y = 2
                } else {
                    enc.setVertexBuffer(gm.indexBuffer, offset:0, index:4)
                }
                enc.setFrontFacing(simd_determinant(di.worldTransform) < 0 ? .clockwise : .counterClockwise)
                enc.setCullMode((di.material.doubleSided || di.material.isFieldShader || di.material.isWater) ? .none : .back)
                enc.setVertexBytes(&du, length: MemoryLayout<DrawUniformsGPU>.stride, index: 1)
                enc.setFragmentBytes(&du, length: MemoryLayout<DrawUniformsGPU>.stride, index: 1)
                enc.setVertexBuffer(gm.vertexBuffer, offset: 0, index: 3)
                enc.setFragmentTexture(tAlb, index: 0)
                if let ibuf = instanceBuffer(for: di) {
                    enc.setVertexBuffer(ibuf, offset: 0, index: 2)
                    frameDraws.diagnostic += 1
                    enc.drawIndexedPrimitives(type: .triangle, indexCount: gm.indexCount, indexType: .uint32, indexBuffer: gm.indexBuffer, indexBufferOffset: 0, instanceCount: di.instances.count)
                } else {
                    enc.setVertexBuffer(gm.vertexBuffer, offset: 0, index: 2)
                    frameDraws.diagnostic += 1
                    enc.drawIndexedPrimitives(type: .triangle, indexCount: gm.indexCount, indexType: .uint32, indexBuffer: gm.indexBuffer, indexBufferOffset: 0)
                }
            }
        }
        enc.endEncoding()
    }

    // ========================================================================
    // Pixel Readback & PNG Saving (Zero-Window Pure Offscreen!)
    // ========================================================================

    func readRGB8(from tex: MTLTexture, isBGRA: Bool) -> [UInt8] {
        let w = tex.width, h = tex.height
        var raw = [UInt8](repeating: 0, count: w * h * 4)
        tex.getBytes(&raw, bytesPerRow: w * 4, from: MTLRegionMake2D(0, 0, w, h), mipmapLevel: 0)
        var rgb = [UInt8](repeating: 0, count: w * h * 3)
        if isBGRA {
            for i in 0..<(w * h) {
                rgb[i * 3]     = raw[i * 4 + 2]
                rgb[i * 3 + 1] = raw[i * 4 + 1]
                rgb[i * 3 + 2] = raw[i * 4]
            }
        } else {
            for i in 0..<(w * h) {
                rgb[i * 3]     = raw[i * 4]
                rgb[i * 3 + 1] = raw[i * 4 + 1]
                rgb[i * 3 + 2] = raw[i * 4 + 2]
            }
        }
        return rgb
    }

    func savePNG(rgb: [UInt8], width: Int, height: Int, path: String) -> Bool {
        var rgba = [UInt8](repeating: 255, count: width * height * 4)
        for i in 0..<(width * height) {
            rgba[i * 4]     = rgb[i * 3]
            rgba[i * 4 + 1] = rgb[i * 3 + 1]
            rgba[i * 4 + 2] = rgb[i * 3 + 2]
        }
        let cs = CGColorSpaceCreateDeviceRGB()
        guard let provider = CGDataProvider(data: Data(rgba) as CFData),
              let cg = CGImage(
                width: width, height: height, bitsPerComponent: 8, bitsPerPixel: 32,
                bytesPerRow: width * 4, space: cs,
                bitmapInfo: CGBitmapInfo(rawValue: CGImageAlphaInfo.noneSkipLast.rawValue),
                provider: provider, decode: nil, shouldInterpolate: false, intent: .defaultIntent
              ),
              let dest = CGImageDestinationCreateWithURL(URL(fileURLWithPath: path) as CFURL, UTType.png.identifier as CFString, 1, nil) else {
            return false
        }
        CGImageDestinationAddImage(dest, cg, nil)
        return CGImageDestinationFinalize(dest)
    }

    func renderOffscreenPNG(world: VenusWorld, camera: CameraSpec, width: Int, height: Int, outputPNG: String, hudTexture: MTLTexture? = nil) -> Bool {
        ensureOffscreenTargets(width: width, height: height)
        guard let cb = queue.makeCommandBuffer() else { return false }
        encodeSceneColor(commandBuffer: cb, colorTarget: rgbTex!, depthTarget: depthBufTex!, world: world, camera: camera, width: width, height: height, hudTexture: hudTexture)
        cb.commit()
        cb.waitUntilCompleted()
        let rgb = readRGB8(from: rgbTex!, isBGRA: true)
        return savePNG(rgb: rgb, width: width, height: height, path: outputPNG)
    }

    func pickEntityAtPixel(world: VenusWorld, camera: CameraSpec, width: Int, height: Int, x: Int, y: Int) -> String? {
        guard x >= 0 && x < width && y >= 0 && y < height else { return nil }
        ensureOffscreenTargets(width: width, height: height)
        var frameU = buildFrameUniforms(world: world, camera: camera, width: width, height: height)
        guard let cb = queue.makeCommandBuffer() else { return nil }
        draws = planner.make(world, uniforms:frameU, height:height)
        encodeDiagnosticMRT(commandBuffer: cb, world: world, frameUniforms: &frameU, onlyPickCode: 0)
        cb.commit()
        cb.waitUntilCompleted()
        var code: UInt32 = 0
        idTex!.getBytes(&code, bytesPerRow: 4, from: MTLRegionMake2D(x, y, 1, 1), mipmapLevel: 0)
        guard code != 0 else { return nil }
        return world.entityList.first(where: { $0.pickCode == code })?.id
    }

    private func readPlane(_ tex: MTLTexture) -> Data {
        var data = Data(count: tex.width * tex.height * 4)
        data.withUnsafeMutableBytes { bytes in
            tex.getBytes(bytes.baseAddress!, bytesPerRow: tex.width * 4, from: MTLRegionMake2D(0, 0, tex.width, tex.height), mipmapLevel: 0)
        }
        return data
    }

    // Some native utilities still read the v1 RGB-packed files. These previews
    // never feed the v2 pick or depth channels and cannot alias a higher ID.
    private func legacyPlane(_ data: Data, depth: Bool) -> Data {
        let count = data.count / 4
        var out = Data(count: count * 3)
        out.withUnsafeMutableBytes { dst in
            let rgb = dst.bindMemory(to: UInt8.self)
            data.withUnsafeBytes { src in
                let raw = src.bindMemory(to: UInt32.self)
                let step = depth ? 5 : 4
                let mask = (1 << step) - 1
                for i in 0..<count {
                    let c = Int(raw[i])
                    let n = depth ? Int(min(32767, max(0, Float(bitPattern:raw[i])*100)).rounded()) : (c <= 4095 ? c : 0)
                    for j in 0..<3 {
                        let v = (n >> ((2-j)*step)) & mask
                        rgb[i*3+j] = UInt8((v*255 + (1 << (step-1))) >> step)
                    }
                }
            }
        }
        return out
    }

    /// Full diagnostic capture matching Venus frame.capture contract bit-for-bit!
    func captureDiagnostic(world: VenusWorld, outDir: String, camera: CameraSpec, width: Int, height: Int, targetCode: UInt32, timeS: Float) -> [String: Any] {
        guard (1...1920).contains(width), (1...1200).contains(height) else { return ["error": "invalid_resolution"] }
        ensureOffscreenTargets(width: width, height: height)
        world.sampleTime(timeS)
        var frameU = buildFrameUniforms(world: world, camera: camera, width: width, height: height)

        guard let cb = queue.makeCommandBuffer() else { return ["error": "command_buffer_failed"] }
        let encodeStart = DispatchTime.now().uptimeNanoseconds
        // Pass 1+2: Shadow + RGB Color
        encodeSceneColor(commandBuffer: cb, colorTarget: rgbTex!, depthTarget: depthBufTex!, world: world, camera: camera, width: width, height: height)
        // Pass 3: Single-Pass MRT IDs + Depth!
        encodeDiagnosticMRT(commandBuffer: cb, world: world, frameUniforms: &frameU, onlyPickCode: 0)
        let encodeMs = Double(DispatchTime.now().uptimeNanoseconds - encodeStart) / 1e6
        let framePasses = frameDraws.perPass
        cb.commit()
        cb.waitUntilCompleted()
        guard cb.status == .completed else { return ["error": "frame_gpu_failed"] }
        let gpuMs = max(0, cb.gpuEndTime - cb.gpuStartTime) * 1000.0

        let rgb = readRGB8(from: rgbTex!, isBGRA: true)
        let ids = readPlane(idTex!)
        let depths = readPlane(depthCodeTex!)

        let outURL = URL(fileURLWithPath: outDir)
        guard savePNG(rgb: rgb, width: width, height: height, path: outURL.appendingPathComponent("rgb.png").path),
              (try? Data(rgb).write(to: outURL.appendingPathComponent("rgb.raw"))) != nil,
              (try? ids.write(to: outURL.appendingPathComponent("ids.u32.raw"))) != nil,
              (try? depths.write(to: outURL.appendingPathComponent("depth.f32.raw"))) != nil,
              (try? legacyPlane(ids, depth: false).write(to: outURL.appendingPathComponent("ids.raw"))) != nil,
              (try? legacyPlane(depths, depth: true).write(to: outURL.appendingPathComponent("depth.raw"))) != nil else {
            return ["error": "readback_write_failed"]
        }

        if targetCode != 0 {
            guard let cb2 = queue.makeCommandBuffer() else { return ["error": "target_cb_failed"] }
            encodeDiagnosticMRT(commandBuffer: cb2, world: world, frameUniforms: &frameU, onlyPickCode: targetCode)
            cb2.commit()
            cb2.waitUntilCompleted()
            let tgt = readPlane(idTex!)
            guard (try? tgt.write(to: outURL.appendingPathComponent("target.u32.raw"))) != nil,
                  (try? legacyPlane(tgt, depth: false).write(to: outURL.appendingPathComponent("target.raw"))) != nil else {
                return ["error": "target_write_failed"]
            }
            // Water layers diagnostic if target is water.creek
            if let waterEnt = world.entities["water.creek"], waterEnt.pickCode == targetCode,
               let waterDI = waterEnt.drawItems.first, let gm = gpuMesh(for: waterDI) {
                let bedT = getBedTexture(world)
                func renderWaterDiag(_ filename: String, layers: Bool, rainMode: Bool) {
                    guard let wcb = queue.makeCommandBuffer() else { return }
                    let rp = MTLRenderPassDescriptor()
                    rp.colorAttachments[0].texture = linearAuxTex!
                    rp.colorAttachments[0].loadAction = .clear
                    rp.colorAttachments[0].storeAction = .store
                    rp.colorAttachments[0].clearColor = MTLClearColor(red: 0, green: 0, blue: 0, alpha: 1)
                    rp.depthAttachment.texture = depthBufTex!
                    rp.depthAttachment.loadAction = .clear
                    rp.depthAttachment.storeAction = .dontCare
                    rp.depthAttachment.clearDepth = 1.0
                    if let enc = wcb.makeRenderCommandEncoder(descriptor: rp) {
                        enc.setRenderPipelineState(waterLinearPipeline)
                        enc.setDepthStencilState(depthWriteState)
                        enc.setCullMode(.none)
                        enc.setVertexBytes(&frameU, length: MemoryLayout<FrameUniformsGPU>.stride, index: 0)
                        enc.setVertexTexture(blackFloatTex, index: 0)
                        enc.setVertexSamplerState(clampSampler, index: 0)
                        enc.setFragmentBytes(&frameU, length: MemoryLayout<FrameUniformsGPU>.stride, index: 0)
                        enc.setFragmentTexture(bedT, index: 0)
                        enc.setFragmentTexture(blackFloatTex, index: 1)
                        enc.setFragmentTexture(blackFloatTex, index: 2)
                        enc.setFragmentSamplerState(clampSampler, index: 0)
                        var (du, _, _, _, _, _, _) = makeDrawUniforms(waterDI, inspectLayers: layers, inspectRain: rainMode)
                        enc.setVertexBytes(&du, length: MemoryLayout<DrawUniformsGPU>.stride, index: 1)
                        enc.setFragmentBytes(&du, length: MemoryLayout<DrawUniformsGPU>.stride, index: 1)
                        enc.setVertexBuffer(gm.vertexBuffer, offset: 0, index: 3)
                        enc.drawIndexedPrimitives(type: .triangle, indexCount: gm.indexCount, indexType: .uint32, indexBuffer: gm.indexBuffer, indexBufferOffset: 0)
                        enc.endEncoding()
                    }
                    wcb.commit()
                    wcb.waitUntilCompleted()
                    let buf = readRGB8(from: linearAuxTex!, isBGRA: false)
                    _ = savePNG(rgb: buf, width: width, height: height, path: outURL.appendingPathComponent(filename).path)
                }
                renderWaterDiag("water_layers.png", layers: true, rainMode: false)
                if jsonStr((world.doc["environment"] as? [String: Any])?["weather"], "clear") == "rain" {
                    renderWaterDiag("rain_water.png", layers: false, rainMode: true)
                }
            }
        }

        var placements: [String: [Double]] = [:]
        var transforms: [String:[Float]] = [:]
        var levels = draws.lodByID
        var drawCount = 0
        for ent in world.entityList {
            let (x,y,z,w) = ent.worldTransform.columns
            transforms[ent.id] = [x.x,x.y,x.z,x.w, y.x,y.y,y.z,y.w, z.x,z.y,z.z,z.w, w.x,w.y,w.z,w.w]
            if levels[ent.id] == nil { levels[ent.id] = 0 }
            placements[ent.id] = v3Array(ent.worldTransform.translationVec)
            drawCount += ent.drawItems.count
        }
        return [
            "driver": "metal",
            "renderer": "venus_native_metal",
            "gpu": device.name,
            "version": VenusMain.version + " (HDR Metal)",
            "drawables": drawCount,
            "submitted_draws": framePasses.values.reduce(0, +),
            "draws_by_pass": framePasses,
            "gpu_frame_ms": gpuMs,
            "cpu_encode_ms": encodeMs,
            "gpu_meshes": meshCache.count,
            "gpu_mesh_bytes": meshCache.values.reduce(0) { $0 + $1.vertexBuffer.length + $1.indexBuffer.length },
            "gpu_texture_bytes": textureBytes,
            "texture_load_failures": failedTextures.count,
            "near_m": VenusProjection.near,
            "far_m": VenusProjection.far,
            "camera_resolved": camera.toDict(),
            "station_art": [:] as [String: Any],
            "world_positions_m": placements,
            "frame_transforms": transforms,
            "lod_by_id": levels,
            "draw_plan": draws.stats,
            "selected_lights": chosenLights,
            "quality": planner.low ? "low" : "high",
            "wind": world.wind.describe(),
            "water": world.creek.describe(),
            "rain": world.rain.describe(),
        ]
    }

    func captureViews(world: VenusWorld, outDir: String, viewSpecs: [[String: Any]], tileW: Int, tileH: Int, timeS: Float) -> [String: Any] {
        guard (1...1920).contains(tileW), (1...1200).contains(tileH) else { return ["error": "invalid_resolution"] }
        ensureOffscreenTargets(width: tileW, height: tileH)
        world.sampleTime(timeS)
        var resolved: [[String: Any]] = []
        let outURL = URL(fileURLWithPath: outDir)
        for (i, req) in viewSpecs.enumerated() {
            let camId = jsonStr(req["camera"])
            let vdict = req["view"] as? [String: Any] ?? [:]
            let (optSpec, err) = world.resolveCameraSpec(cameraId: camId, viewSpec: vdict)
            guard let spec = optSpec else {
                return ["error": "camera_resolution_failed", "index": i, "detail": err ?? [:]]
            }
            let fname = String(format: "view_%02d.png", i)
            guard renderOffscreenPNG(world: world, camera: spec, width: tileW, height: tileH, outputPNG: outURL.appendingPathComponent(fname).path) else {
                return ["error": "view_readback_failed", "index": i]
            }
            resolved.append([
                "index": i,
                "label": jsonStr(req["label"], spec.name),
                "file": fname,
                "camera": spec.toDict(),
            ])
        }
        return [
            "driver": "metal",
            "renderer": "venus_native_metal",
            "gpu": device.name,
            "version": VenusMain.version + " (HDR Metal)",
            "views": resolved,
        ]
    }
}
