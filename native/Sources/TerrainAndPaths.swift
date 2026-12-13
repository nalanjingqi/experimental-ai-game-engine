import Foundation
import simd

// ============================================================================
// Parametric Terrain Heightfield (Exact 1:1 mirror of engine/terrain.py)
// ============================================================================

enum TerrainMath {
    @inline(__always) static func fractD(_ v: Double) -> Double { v - floor(v) }

    @inline(__always) static func hash2(_ ix: Double, _ iz: Double, _ seed: Double) -> Double {
        fractD(sin(ix * 127.1 + iz * 311.7 + seed * 19.19) * 43758.5453123)
    }

    static func valueNoise(_ x: Double, _ z: Double, _ seed: Double) -> Double {
        let ix = floor(x), iz = floor(z)
        let fx = x - ix, fz = z - iz
        let ux = fx * fx * (3.0 - 2.0 * fx)
        let uz = fz * fz * (3.0 - 2.0 * fz)
        let a = hash2(ix, iz, seed)
        let b = hash2(ix + 1.0, iz, seed)
        let c = hash2(ix, iz + 1.0, seed)
        let d = hash2(ix + 1.0, iz + 1.0, seed)
        return (a + (b - a) * ux) * (1.0 - uz) + (c + (d - c) * ux) * uz
    }

    static func fbm(_ x: Float, _ z: Float, _ freq: Float, _ seed: Float, _ octaves: Int) -> Float {
        var total: Double = 0, amp: Double = 1, norm: Double = 0, f = Double(freq)
        let dx = Double(x), dz = Double(z), ds = Double(seed)
        let count = max(1, min(octaves, 4))
        for i in 0..<count {
            total += (valueNoise(dx * f, dz * f, ds + Double(i) * 37.0) * 2.0 - 1.0) * amp
            norm += amp
            amp *= 0.5
            f *= 2.03
        }
        return norm > 0 ? Float(total / norm) : 0
    }

    static func falloffWeight(_ dist: Float, _ radius: Float, _ falloff: String) -> Float {
        if radius <= 1e-6 || dist >= radius { return 0 }
        let u = 1.0 - dist / radius
        if falloff == "linear" { return u }
        if falloff == "steep" { return u * u * u * (u * (u * 6.0 - 15.0) + 10.0) }
        return u * u * (3.0 - 2.0 * u)
    }

    static func closestOnPolyline(_ x: Float, _ z: Float, _ points: [[Float]]) -> (Float, Vec2) {
        var bestD2: Float = .greatestFiniteMagnitude
        var bestPt = Vec2(points[0][0], points[0][1])
        for i in 0..<(points.count - 1) {
            let ax = points[i][0], az = points[i][1]
            let bx = points[i + 1][0], bz = points[i + 1][1]
            let vx = bx - ax, vz = bz - az
            let l2 = vx * vx + vz * vz
            let t: Float = l2 <= 1e-12 ? 0 : clampf(((x - ax) * vx + (z - az) * vz) / l2, 0, 1)
            let px = ax + vx * t, pz = az + vz * t
            let d2 = (x - px) * (x - px) + (z - pz) * (z - pz)
            if d2 < bestD2 { bestD2 = d2; bestPt = Vec2(px, pz) }
        }
        return (sqrtf(bestD2), bestPt)
    }

    static func applyStamps(_ stamps: [[String: Any]], _ x: Float, _ z: Float, _ baseY: Float, upto: Int = -1) -> Float {
        var y = baseY
        let count = upto < 0 ? stamps.count : min(upto, stamps.count)
        for idx in 0..<count {
            let s = stamps[idx]
            let stype = jsonStr(s["type"])
            switch stype {
            case "noise":
                let origin = jsonVec2(s["origin_xz"], Vec2.zero)
                y += jsonFloat(s["amplitude_m"], 1.0) * fbm(x + origin.x, z + origin.y, jsonFloat(s["frequency"], 0.05), jsonFloat(s["seed"], 7241), jsonInt(s["octaves"], 3))
            case "hill", "basin":
                let c = jsonVec2(s["center_xz"])
                let dist = hypotf(x - c.x, z - c.y)
                let w = falloffWeight(dist, jsonFloat(s["radius_m"], 8.0), jsonStr(s["falloff"], "smooth"))
                let amp = stype == "hill" ? jsonFloat(s["height_m"], 3.0) : -jsonFloat(s["depth_m"], jsonFloat(s["height_m"], 2.0))
                y += amp * w
            case "plateau":
                let c = jsonVec2(s["center_xz"])
                let r = jsonFloat(s["radius_m"], 8.0)
                let flatR = r * clampf(jsonFloat(s["flat_top_ratio"], 0.5), 0, 0.95)
                let dist = hypotf(x - c.x, z - c.y)
                var w: Float = 0
                if dist <= flatR { w = 1 }
                else if dist < r { w = falloffWeight(dist - flatR, r - flatR, jsonStr(s["falloff"], "smooth")) }
                y += jsonFloat(s["height_m"], 2.5) * w
            case "ridge", "valley":
                let pts = (s["points_xz"] as? [Any] ?? []).compactMap { p -> [Float]? in
                    guard let a = p as? [Any], a.count >= 2 else { return nil }
                    return [jsonFloat(a[0]), jsonFloat(a[1])]
                }
                if pts.count >= 2 {
                    let (d, _) = closestOnPolyline(x, z, pts)
                    let w = falloffWeight(d, jsonFloat(s["width_m"], 8.0) * 0.5, jsonStr(s["falloff"], "smooth"))
                    let amp = stype == "ridge" ? jsonFloat(s["height_m"], 4.0) : -jsonFloat(s["depth_m"], jsonFloat(s["height_m"], 2.0))
                    y += amp * w
                }
            case "flatten":
                let c = jsonVec2(s["center_xz"])
                let r = jsonFloat(s["radius_m"], 6.0)
                let blend = max(0.01, jsonFloat(s["blend_m"], 3.0))
                let dist = hypotf(x - c.x, z - c.y)
                if dist < r + blend {
                    let w: Float = dist <= r ? 1.0 : falloffWeight(dist - r, blend, "smooth")
                    let ty: Float
                    if let tv = s["target_y_m"], !(tv is NSNull) { ty = jsonFloat(tv) }
                    else { ty = applyStamps(stamps, c.x, c.y, baseY, upto: idx) }
                    y = lerpf(y, ty, w)
                }
            case "flatten_path":
                let pts = (s["points_xz"] as? [Any] ?? []).compactMap { p -> [Float]? in
                    guard let a = p as? [Any], a.count >= 2 else { return nil }
                    return [jsonFloat(a[0]), jsonFloat(a[1])]
                }
                if pts.count >= 2 {
                    let (d, pt) = closestOnPolyline(x, z, pts)
                    let halfW = jsonFloat(s["width_m"], 3.0) * 0.5
                    let blend = max(0.01, jsonFloat(s["blend_m"], 2.5))
                    if d < halfW + blend {
                        let w: Float = d <= halfW ? 1.0 : falloffWeight(d - halfW, blend, "smooth")
                        let ty: Float
                        if let tv = s["target_y_m"], !(tv is NSNull) { ty = jsonFloat(tv) }
                        else { ty = applyStamps(stamps, pt.x, pt.y, baseY, upto: idx) }
                        y = lerpf(y, ty, w)
                    }
                }
            default:
                break
            }
        }
        return y
    }

    static func heightAt(_ spec: [String: Any], _ x: Float, _ z: Float) -> Float {
        if spec.isEmpty { return 0 }
        let stamps = spec["stamps"] as? [[String: Any]] ?? []
        return applyStamps(stamps, x, z, jsonFloat(spec["base_y_m"], 0))
    }

    static func buildMesh(_ spec: [String: Any]) -> MeshData {
        let sz = jsonVec2(spec["size_m"], Vec2(80, 80))
        let sx = sz.x, szLen = sz.y
        let res = max(8, min(jsonInt(spec["resolution"], 80), 160))
        let hx = sx * 0.5, hz = szLen * 0.5
        let dx = sx / Float(res), dz = szLen / Float(res)
        let cols = res + 1
        let program=TerrainProgram30(spec)
        var heights = [Float](repeating: 0, count: cols * cols)
        for iz in 0..<cols {
            let z = -hz + Float(iz) * dz
            for ix in 0..<cols {
                let x = -hx + Float(ix) * dx
                heights[iz * cols + ix] = program.sample(x,z)
            }
        }
        var verts = [VertexGPU]()
        verts.reserveCapacity(cols * cols)
        for iz in 0..<cols {
            let z = -hz + Float(iz) * dz
            for ix in 0..<cols {
                let x = -hx + Float(ix) * dx
                let h = heights[iz * cols + ix]
                let hl = heights[iz * cols + max(0, ix - 1)]
                let hr = heights[iz * cols + min(res, ix + 1)]
                let hu = heights[max(0, iz - 1) * cols + ix]
                let hd = heights[min(res, iz + 1) * cols + ix]
                let normal = simd_normalize(Vec3((hl - hr) / (2 * dx), 1.0, (hu - hd) / (2 * dz)))
                let slope = 1.0 - normal.y
                let tone = clampf(0.95 + 0.04 * sinf(x * 0.27 + z * 0.21) - 0.22 * slope + clampf(h * 0.015, -0.08, 0.12), 0.68, 1.15)
                let uv = Vec2(Float(ix) / Float(res) * (sx / 6.0), Float(iz) / Float(res) * (szLen / 6.0))
                verts.append(VertexGPU(position: Vec3(x, h, z), normal: normal, uv: uv, uv2: .zero, color: Vec4(tone, tone, tone, 1), tangent: Vec4(1, 0, 0, 1)))
            }
        }
        var indices = [UInt32]()
        indices.reserveCapacity(res * res * 6)
        for iz in 0..<res {
            for ix in 0..<res {
                let a = UInt32(iz * cols + ix)
                let b = a + 1
                let c = a + UInt32(cols)
                let d = c + 1
                indices.append(contentsOf: [a, c, b, b, c, d])
            }
        }
        MeshData.computeTangents(vertices: &verts, indices: indices)
        return MeshData(vertices: verts, indices: indices)
    }
}

// ============================================================================
// Station Analytical Valley Terrain & Creek Channel
// ============================================================================

func stationGround(_ x: Float, _ z: Float) -> Float {
    let channel = 0.72 * sinf(x * 0.145) + 0.25 * cosf(x * 0.31)
    let bank = abs(z - channel)
    let distance = max(bank - 4.0, 0.0)
    let grade: Float = z < channel ? 0.19 : 0.065
    var hill = min(distance * grade, 3.8) + 0.12 * sinf(x * 0.24 + z * 0.08)
    hill += 3.6 * smoothstep(16.0, 32.0, abs(x)) * smoothstep(3.6, 10.0, bank) * (0.74 + 0.26 * sinf(z * 0.31 + x * 0.05))
    return lerpf(-1.05, 0.31 + hill, smoothstep(2.15, 4.15, bank))
}

func creekChannelZ(_ x: Float) -> Float {
    let bend = smoothstep(10.0, 27.0, abs(x))
    let s: Float = x > 0 ? 1 : (x < 0 ? -1 : 0)
    return 0.44 * sinf(x * 0.155) - s * bend * (7.5 + 1.8 * sinf(x * 0.24))
}

// ============================================================================
// Procedural Mesh Builders (Primitives, Paths, Station Architecture/Nature)
// ============================================================================

enum MeshBuilder {
    static func box(_ size: Vec3) -> MeshData {
        let hx = size.x * 0.5, hy = size.y * 0.5, hz = size.z * 0.5
        let faces: [(Vec3, [Vec3])] = [
            (Vec3(0, 0, 1),  [Vec3(-hx, -hy, hz), Vec3(hx, -hy, hz), Vec3(hx, hy, hz), Vec3(-hx, hy, hz)]),
            (Vec3(0, 0, -1), [Vec3(hx, -hy, -hz), Vec3(-hx, -hy, -hz), Vec3(-hx, hy, -hz), Vec3(hx, hy, -hz)]),
            (Vec3(1, 0, 0),  [Vec3(hx, -hy, hz), Vec3(hx, -hy, -hz), Vec3(hx, hy, -hz), Vec3(hx, hy, hz)]),
            (Vec3(-1, 0, 0), [Vec3(-hx, -hy, -hz), Vec3(-hx, -hy, hz), Vec3(-hx, hy, hz), Vec3(-hx, hy, -hz)]),
            (Vec3(0, 1, 0),  [Vec3(-hx, hy, hz), Vec3(hx, hy, hz), Vec3(hx, hy, -hz), Vec3(-hx, hy, -hz)]),
            (Vec3(0, -1, 0), [Vec3(-hx, -hy, -hz), Vec3(hx, -hy, -hz), Vec3(hx, -hy, hz), Vec3(-hx, -hy, hz)]),
        ]
        let uvs = [Vec2(0, 1), Vec2(1, 1), Vec2(1, 0), Vec2(0, 0)]
        var verts: [VertexGPU] = []
        var indices: [UInt32] = []
        for (n, corners) in faces {
            let base = UInt32(verts.count)
            for i in 0..<4 {
                verts.append(VertexGPU(position: corners[i], normal: n, uv: uvs[i], uv2: .zero, color: Vec4(1, 1, 1, 1), tangent: Vec4(1, 0, 0, 1)))
            }
            indices.append(contentsOf: [base, base + 1, base + 2, base, base + 2, base + 3])
        }
        MeshData.computeTangents(vertices: &verts, indices: indices)
        return MeshData(vertices: verts, indices: indices)
    }

    static func timberBox(_ size: Vec3, origin: Vec3) -> MeshData {
        var mesh = box(size)
        let grain: Vec3
        if size.x >= size.y && size.x >= size.z { grain = Vec3(1, 0, 0) }
        else if size.y >= size.z { grain = Vec3(0, 1, 0) }
        else { grain = Vec3(0, 0, 1) }
        let rawStrip = Int(roundf((origin.x * 2.9 + origin.y * 5.1 + origin.z) * 5.0))
        let strip = Float(((rawStrip % 4) + 4) % 4)
        for i in 0..<mesh.vertices.count {
            let n = mesh.vertices[i].normal
            var u = grain
            if abs(simd_dot(n, u)) > 0.9 {
                u = abs(n.y) < 0.9 ? Vec3(0, 1, 0) : Vec3(1, 0, 0)
            }
            let p = mesh.vertices[i].position
            mesh.vertices[i].uv = Vec2(
                simd_dot(p, u) / 2.25 + strip * 0.27,
                0.12 + strip * 0.23 + simd_dot(p, simd_cross(n, u)) / 3.5
            )
        }
        MeshData.computeTangents(vertices: &mesh.vertices, indices: mesh.indices)
        return mesh
    }

    static func plane(width: Float, depth: Float) -> MeshData {
        let hx = width * 0.5, hz = depth * 0.5
        let n = Vec3(0, 1, 0)
        var verts = [
            VertexGPU(position: Vec3(-hx, 0, hz),  normal: n, uv: Vec2(0, 1), uv2: .zero, color: Vec4(1, 1, 1, 1), tangent: Vec4(1, 0, 0, 1)),
            VertexGPU(position: Vec3(hx, 0, hz),   normal: n, uv: Vec2(1, 1), uv2: .zero, color: Vec4(1, 1, 1, 1), tangent: Vec4(1, 0, 0, 1)),
            VertexGPU(position: Vec3(hx, 0, -hz),  normal: n, uv: Vec2(1, 0), uv2: .zero, color: Vec4(1, 1, 1, 1), tangent: Vec4(1, 0, 0, 1)),
            VertexGPU(position: Vec3(-hx, 0, -hz), normal: n, uv: Vec2(0, 0), uv2: .zero, color: Vec4(1, 1, 1, 1), tangent: Vec4(1, 0, 0, 1)),
        ]
        let indices: [UInt32] = [0, 1, 2, 0, 2, 3]
        MeshData.computeTangents(vertices: &verts, indices: indices)
        return MeshData(vertices: verts, indices: indices)
    }

    static func sphere(radius: Float, segments: Int = 24, rings: Int = 14) -> MeshData {
        var verts: [VertexGPU] = []
        var indices: [UInt32] = []
        for r in 0...rings {
            let v = Float(r) / Float(rings)
            let phi = v * PI_F
            let y = cosf(phi), sinP = sinf(phi)
            for s in 0...segments {
                let u = Float(s) / Float(segments)
                let theta = u * TAU_F
                let n = Vec3(sinP * cosf(theta), y, sinP * sinf(theta))
                verts.append(VertexGPU(position: n * radius, normal: n, uv: Vec2(u, v), uv2: .zero, color: Vec4(1, 1, 1, 1), tangent: Vec4(1, 0, 0, 1)))
            }
        }
        let stride = segments + 1
        for r in 0..<rings {
            for s in 0..<segments {
                let a = UInt32(r * stride + s)
                let b = a + 1
                let c = a + UInt32(stride)
                let d = c + 1
                indices.append(contentsOf: [a, b, c, b, d, c])
            }
        }
        MeshData.computeTangents(vertices: &verts, indices: indices)
        return MeshData(vertices: verts, indices: indices)
    }

    static func cylinder(bottomRadius: Float, topRadius: Float, height: Float, sides: Int = 20) -> MeshData {
        var verts: [VertexGPU] = []
        var indices: [UInt32] = []
        let hy = height * 0.5
        let slopeY = (bottomRadius - topRadius) / max(height, 1e-4)
        for i in 0...sides {
            let u = Float(i) / Float(sides)
            let a = u * TAU_F
            let cx = cosf(a), sz = sinf(a)
            let n = simd_normalize(Vec3(cx, slopeY, sz))
            verts.append(VertexGPU(position: Vec3(cx * topRadius, hy, sz * topRadius), normal: n, uv: Vec2(u, 0), uv2: .zero, color: Vec4(1, 1, 1, 1), tangent: Vec4(1, 0, 0, 1)))
            verts.append(VertexGPU(position: Vec3(cx * bottomRadius, -hy, sz * bottomRadius), normal: n, uv: Vec2(u, 1), uv2: .zero, color: Vec4(1, 1, 1, 1), tangent: Vec4(1, 0, 0, 1)))
        }
        for i in 0..<sides {
            let b = UInt32(i * 2)
            indices.append(contentsOf: [b, b + 2, b + 1, b + 2, b + 3, b + 1])
        }
        // Top cap
        if topRadius > 1e-4 {
            let center = UInt32(verts.count)
            verts.append(VertexGPU(position: Vec3(0, hy, 0), normal: Vec3(0, 1, 0), uv: Vec2(0.5, 0.5), uv2: .zero, color: Vec4(1, 1, 1, 1), tangent: Vec4(1, 0, 0, 1)))
            for i in 0...sides {
                let a = Float(i) / Float(sides) * TAU_F
                verts.append(VertexGPU(position: Vec3(cosf(a) * topRadius, hy, sinf(a) * topRadius), normal: Vec3(0, 1, 0), uv: Vec2(0.5 + 0.5 * cosf(a), 0.5 + 0.5 * sinf(a)), uv2: .zero, color: Vec4(1, 1, 1, 1), tangent: Vec4(1, 0, 0, 1)))
            }
            for i in 0..<sides {
                indices.append(contentsOf: [center, center + UInt32(i + 2), center + UInt32(i + 1)])
            }
        }
        // Bottom cap
        if bottomRadius > 1e-4 {
            let center = UInt32(verts.count)
            verts.append(VertexGPU(position: Vec3(0, -hy, 0), normal: Vec3(0, -1, 0), uv: Vec2(0.5, 0.5), uv2: .zero, color: Vec4(1, 1, 1, 1), tangent: Vec4(1, 0, 0, 1)))
            for i in 0...sides {
                let a = Float(i) / Float(sides) * TAU_F
                verts.append(VertexGPU(position: Vec3(cosf(a) * bottomRadius, -hy, sinf(a) * bottomRadius), normal: Vec3(0, -1, 0), uv: Vec2(0.5 + 0.5 * cosf(a), 0.5 + 0.5 * sinf(a)), uv2: .zero, color: Vec4(1, 1, 1, 1), tangent: Vec4(1, 0, 0, 1)))
            }
            for i in 0..<sides {
                indices.append(contentsOf: [center, center + UInt32(i + 1), center + UInt32(i + 2)])
            }
        }
        MeshData.computeTangents(vertices: &verts, indices: indices)
        return MeshData(vertices: verts, indices: indices)
    }

    static func capsule(radius: Float, height: Float, segments: Int = 20, hemiRings: Int = 6) -> MeshData {
        let cylH = max(0.0, height - 2.0 * radius)
        let halfCyl = cylH * 0.5
        var ringY: [(Float, Float, Float)] = [] // (y, r, ny)
        for i in 0...hemiRings {
            let a = Float(i) / Float(hemiRings) * (PI_F * 0.5)
            ringY.append((halfCyl + cosf(a) * radius, sinf(a) * radius, cosf(a)))
        }
        for i in 0...hemiRings {
            let a = Float(i) / Float(hemiRings) * (PI_F * 0.5)
            ringY.append((-halfCyl - sinf(a) * radius, cosf(a) * radius, -sinf(a)))
        }
        var verts: [VertexGPU] = []
        var indices: [UInt32] = []
        let totalRings = ringY.count
        for (ri, info) in ringY.enumerated() {
            let v = Float(ri) / Float(max(1, totalRings - 1))
            let horiz = sqrtf(max(0, 1.0 - info.2 * info.2))
            for s in 0...segments {
                let u = Float(s) / Float(segments)
                let th = u * TAU_F
                let n = Vec3(cosf(th) * horiz, info.2, sinf(th) * horiz)
                let p = Vec3(cosf(th) * info.1, info.0, sinf(th) * info.1)
                verts.append(VertexGPU(position: p, normal: n, uv: Vec2(u, v), uv2: .zero, color: Vec4(1, 1, 1, 1), tangent: Vec4(1, 0, 0, 1)))
            }
        }
        let stride = segments + 1
        for r in 0..<(totalRings - 1) {
            for s in 0..<segments {
                let a = UInt32(r * stride + s)
                let b = a + 1
                let c = a + UInt32(stride)
                let d = c + 1
                indices.append(contentsOf: [a, b, c, b, d, c])
            }
        }
        MeshData.computeTangents(vertices: &verts, indices: indices)
        return MeshData(vertices: verts, indices: indices)
    }

    static func ramp(_ size: Vec3) -> MeshData {
        let hx = size.x * 0.5, h = size.y, hz = size.z * 0.5
        let fl = Vec3(-hx, 0, hz), fr = Vec3(hx, 0, hz)
        let bl = Vec3(-hx, 0, -hz), br = Vec3(hx, 0, -hz)
        let tl = Vec3(-hx, h, -hz), tr = Vec3(hx, h, -hz)
        var verts: [VertexGPU] = []
        var indices: [UInt32] = []
        func emit(_ pts: [Vec3], _ n: Vec3) {
            for p in pts {
                let uv = Vec2(p.x / max(size.x, 0.01) + 0.5, p.z / max(size.z, 0.01) + 0.5)
                indices.append(UInt32(verts.count))
                verts.append(VertexGPU(position: p, normal: n, uv: uv, uv2: .zero, color: Vec4(1, 1, 1, 1), tangent: Vec4(1, 0, 0, 1)))
            }
        }
        var slopeN = simd_normalize(simd_cross(tr - fl, tl - fl))
        if slopeN.y < 0 { slopeN = -slopeN }
        emit([fl, fr, tr, fl, tr, tl], slopeN)
        emit([bl, tl, tr, bl, tr, br], Vec3(0, 0, -1))
        emit([bl, br, fr, bl, fr, fl], Vec3(0, -1, 0))
        emit([bl, fl, tl], Vec3(-1, 0, 0))
        emit([fr, br, tr], Vec3(1, 0, 0))
        MeshData.computeTangents(vertices: &verts, indices: indices)
        return MeshData(vertices: verts, indices: indices)
    }

    static func pathRibbon(_ spec: [String: Any], surfaceHeight: (Float, Float) -> Float) -> MeshData {
        let rawPts = (spec["points_xz"] as? [Any] ?? []).compactMap { p -> Vec2? in
            guard let a = p as? [Any], a.count >= 2 else { return nil }
            return Vec2(jsonFloat(a[0]), jsonFloat(a[1]))
        }
        if rawPts.count < 2 { return MeshData(vertices: [], indices: []) }
        let width = max(0.3, jsonFloat(spec["width_m"], 2.4))
        let halfW = width * 0.5
        let lift = jsonFloat(spec["elevation_offset_m"], 0.045)
        let stepM = clampf(jsonFloat(spec["subdivide_m"], 0.6), 0.2, 4.0)
        var centers: [Vec2] = []
        for i in 0..<(rawPts.count - 1) {
            let a = rawPts[i], b = rawPts[i + 1]
            let segLen = simd_distance(a, b)
            if segLen < 0.001 { continue }
            let steps = max(1, Int(ceilf(segLen / stepM)))
            for j in 0..<steps {
                centers.append(simd_mix(a, b, Vec2(repeating: Float(j) / Float(steps))))
            }
        }
        centers.append(rawPts.last!)
        if centers.count < 2 { return MeshData(vertices: [], indices: []) }

        var verts: [VertexGPU] = []
        var indices: [UInt32] = []
        var lastL = Vec3.zero, lastR = Vec3.zero
        var dist: Float = 0
        for i in 0..<centers.count {
            let prevC = centers[max(0, i - 1)]
            let nextC = centers[min(centers.count - 1, i + 1)]
            let diff = nextC - prevC
            let dir = simd_length_squared(diff) > 1e-6 ? simd_normalize(diff) : Vec2(0, -1)
            let perp = Vec2(-dir.y, dir.x) * halfW
            let l2 = centers[i] + perp
            let r2 = centers[i] - perp
            let left = Vec3(l2.x, surfaceHeight(l2.x, l2.y) + lift, l2.y)
            let right = Vec3(r2.x, surfaceHeight(r2.x, r2.y) + lift, r2.y)
            if i > 0 {
                let nextDist = dist + simd_distance(centers[i - 1], centers[i]) / max(width, 1.0)
                var n = simd_normalize(simd_cross(right - lastL, left - lastL))
                if n.y < 0 { n = -n }
                let pts = [lastL, lastR, left, lastR, right, left]
                let uvs = [Vec2(0, dist), Vec2(1, dist), Vec2(0, nextDist), Vec2(1, dist), Vec2(1, nextDist), Vec2(0, nextDist)]
                for k in 0..<6 {
                    indices.append(UInt32(verts.count))
                    verts.append(VertexGPU(position: pts[k], normal: n, uv: uvs[k], uv2: .zero, color: Vec4(1, 1, 1, 1), tangent: Vec4(1, 0, 0, 1)))
                }
                dist = nextDist
            }
            lastL = left
            lastR = right
        }
        MeshData.computeTangents(vertices: &verts, indices: indices)
        return MeshData(vertices: verts, indices: indices)
    }

    static func stationTerrain() -> MeshData {
        var verts: [VertexGPU] = []
        var indices: [UInt32] = []
        verts.reserveCapacity(78 * 80 * 6)
        for row in -39..<39 {
            for col in -40..<40 {
                let x = Float(col), z = Float(row)
                let a = Vec3(x, stationGround(x, z), z)
                let b = Vec3(x + 1, stationGround(x + 1, z), z)
                let c = Vec3(x, stationGround(x, z + 1), z + 1)
                let d = Vec3(x + 1, stationGround(x + 1, z + 1), z + 1)
                let tone = 0.92 + 0.035 * sinf(x * 0.34 + z * 0.19) + 0.025 * cosf(z * 0.44 - x * 0.08)
                let col4 = Vec4(tone, tone, tone, 1)
                func emitTri(_ p0: Vec3, _ p1: Vec3, _ p2: Vec3) {
                    var n = simd_normalize(simd_cross(p2 - p0, p1 - p0))
                    if n.y < 0 { n = -n }
                    for p in [p0, p1, p2] {
                        indices.append(UInt32(verts.count))
                        verts.append(VertexGPU(position: p, normal: n, uv: Vec2(p.x * 0.1, p.z * 0.1), uv2: .zero, color: col4, tangent: Vec4(1, 0, 0, 1)))
                    }
                }
                emitTri(a, c, b)
                emitTri(b, c, d)
            }
        }
        return MeshData(vertices: verts, indices: indices)
    }

    static func stationTrail(_ paths: [[[Float]]]) -> MeshData {
        var verts: [VertexGPU] = []
        var indices: [UInt32] = []
        for path in paths {
            guard path.count >= 2 else { continue }
            var centers: [Vec2] = []
            for i in 0..<(path.count - 1) {
                let a = Vec2(path[i][0], path[i][1])
                let b = Vec2(path[i + 1][0], path[i + 1][1])
                let steps = max(1, Int(ceilf(simd_distance(a, b) / 0.5)))
                for j in 0..<steps {
                    centers.append(simd_mix(a, b, Vec2(repeating: Float(j) / Float(steps))))
                }
            }
            centers.append(Vec2(path.last![0], path.last![1]))
            var lastL = Vec3.zero, lastR = Vec3.zero
            var dist: Float = 0
            for i in 0..<centers.count {
                let d = centers[min(centers.count - 1, i + 1)] - centers[max(0, i - 1)]
                let dir = simd_length_squared(d) > 1e-8 ? simd_normalize(d) : Vec2(0, -1)
                let n2 = Vec2(-dir.y, dir.x) * (0.99 + 0.055 * sinf(Float(i) * 0.63))
                let l = centers[i] + n2, r = centers[i] - n2
                let left = Vec3(l.x, stationGround(l.x, l.y) + 0.047, l.y)
                let right = Vec3(r.x, stationGround(r.x, r.y) + 0.047, r.y)
                if i > 0 {
                    let nextDist = dist + simd_distance(centers[i - 1], centers[i]) / 3.6
                    let pts = [lastL, lastR, left, lastR, right, left]
                    let uvs = [Vec2(0, dist), Vec2(1, dist), Vec2(0, nextDist), Vec2(1, dist), Vec2(1, nextDist), Vec2(0, nextDist)]
                    for k in 0..<6 {
                        indices.append(UInt32(verts.count))
                        verts.append(VertexGPU(position: pts[k], normal: Vec3(0, 1, 0), uv: uvs[k], uv2: .zero, color: Vec4(1, 1, 1, 1), tangent: Vec4(1, 0, 0, 1)))
                    }
                    dist = nextDist
                }
                lastL = left; lastR = right
            }
        }
        MeshData.computeTangents(vertices: &verts, indices: indices)
        return MeshData(vertices: verts, indices: indices)
    }

    static func creekRibbon() -> MeshData {
        // 320 x 40 high-density water ribbon matching channel_z(x) with UV2 in river metres
        let segX = 320, segZ = 40
        let cols = segX + 1, rows = segZ + 1
        var verts: [VertexGPU] = []
        verts.reserveCapacity(cols * rows)
        for iz in 0..<rows {
            let vz = Float(iz) / Float(segZ)
            let localZ = (vz - 0.5) * 10.0
            for ix in 0..<cols {
                let vx = Float(ix) / Float(segX)
                let localX = (vx - 0.5) * 80.0
                let worldZ = localZ + creekChannelZ(localX)
                verts.append(VertexGPU(
                    position: Vec3(localX, 0, worldZ),
                    normal: Vec3(0, 1, 0),
                    uv: Vec2(vx, vz),
                    uv2: Vec2(localX, localZ),
                    color: Vec4(1, 1, 1, 1),
                    tangent: Vec4(1, 0, 0, 1)
                ))
            }
        }
        var indices: [UInt32] = []
        indices.reserveCapacity(segX * segZ * 6)
        for iz in 0..<segZ {
            for ix in 0..<segX {
                let a = UInt32(iz * cols + ix)
                let b = a + 1
                let c = a + UInt32(cols)
                let d = c + 1
                indices.append(contentsOf: [a, c, b, b, c, d])
            }
        }
        return MeshData(vertices: verts, indices: indices)
    }

    static func ridgeSurfacePoint(_ spec: [String: Any], _ x: Float, _ slope: Float) -> Vec3 {
        let heights = (spec["heights"] as? [Any] ?? []).map { jsonFloat($0) }
        guard heights.count >= 2 else { return Vec3(x, 0, 0) }
        let span = jsonFloat(spec["span"], 100.0)
        let s = clampf((x / span + 0.5) * Float(heights.count - 1), 0, Float(heights.count) - 1.0001)
        let i = Int(floorf(s))
        var crest = lerpf(heights[i], heights[i + 1], s - Float(i))
        let phase = Float(jsonInt(spec["appearance_seed"], jsonInt(spec["pick_code"])) % 19)
        crest += 1.10 * sinf(x * 0.46 + phase) + 0.58 * sinf(x * 1.19 + phase) + 0.22 * sinf(x * 2.17)
        let id = jsonStr(spec["id"])
        if id == "ridge.horizon" {
            crest += 13.4 * expf(-abs(x + 42.0) * 0.083) + 13.0 * expf(-abs(x - 38.0) * 0.11)
        } else if id == "ridge.far" {
            crest += 5.7 * expf(-abs(x + 29.0) * 0.12) + 4.9 * expf(-abs(x - 28.0) * 0.14)
        }
        let fold = 0.53 * sinf(x * 0.29 + phase) + 0.34 * sinf(x * 0.66) + 0.13 * sinf(x * 1.31)
        var z = (2.5 * sinf(x * 0.134 + phase) + 1.1 * sinf(x * 0.37)) * (1.0 - slope) + 16.0 * slope
        z += fold * 4.1 * sinf(PI_F * slope)
        let foot: Float = id == "ridge.near" ? 1.7 : -2.5
        let y = lerpf(crest, foot, slope) + sinf(PI_F * slope) * (1.8 + fold * 2.5)
        return Vec3(x, y, z)
    }

    static func ridgeMesh(_ spec: [String: Any]) -> MeshData {
        let heights = spec["heights"] as? [Any] ?? []
        let columns = max(1, (heights.count - 1) * 11)
        let rows: [Float] = [0.0, 0.12, 0.32, 0.61, 1.0]
        let span = jsonFloat(spec["span"], 100.0)
        var verts: [VertexGPU] = []
        var indices: [UInt32] = []
        for i in 0..<columns {
            let x = -span * 0.5 + span * Float(i) / Float(columns)
            let nx = x + span / Float(columns)
            for j in 0..<(rows.count - 1) {
                let a = ridgeSurfacePoint(spec, x, rows[j])
                let b = ridgeSurfacePoint(spec, nx, rows[j])
                let c = ridgeSurfacePoint(spec, x, rows[j + 1])
                let d = ridgeSurfacePoint(spec, nx, rows[j + 1])
                for tri in [[a, c, b], [b, c, d]] {
                    var n = simd_normalize(simd_cross(tri[2] - tri[0], tri[1] - tri[0]))
                    if n.y < 0 { n = -n }
                    for v in tri {
                        indices.append(UInt32(verts.count))
                        verts.append(VertexGPU(position: v, normal: n, uv: Vec2(v.x, v.y / 31.0), uv2: .zero, color: Vec4(1, 1, 1, 1), tangent: Vec4(1, 0, 0, 1)))
                    }
                }
            }
        }
        return MeshData(vertices: verts, indices: indices)
    }

    static func distantFir() -> MeshData {
        var verts: [VertexGPU] = []
        var indices: [UInt32] = []
        for level in 0..<3 {
            for j in 0..<6 {
                let a = TAU_F * Float(j) / 6.0 + 0.28 * Float(level)
                let b = a + TAU_F / 6.0
                let radius = 0.40 - 0.08 * Float(level)
                let tip = Vec3(0, 0.72 + Float(level) * 0.24, 0)
                let l = Vec3(cosf(a) * radius, Float(level) * 0.23, sinf(a) * radius)
                let r = Vec3(cosf(b) * radius, Float(level) * 0.23, sinf(b) * radius)
                let n = simd_normalize(Vec3(cosf((a + b) * 0.5), 0.52, sinf((a + b) * 0.5)))
                for v in [l, tip, r] {
                    indices.append(UInt32(verts.count))
                    verts.append(VertexGPU(position: v, normal: n, uv: .zero, uv2: .zero, color: Vec4(1, 1, 1, 1), tangent: Vec4(1, 0, 0, 1)))
                }
            }
        }
        return MeshData(vertices: verts, indices: indices)
    }

    static func crossedTree(aspect: Float) -> MeshData {
        var verts: [VertexGPU] = []
        var indices: [UInt32] = []
        let uvs = [Vec2(0, 1), Vec2(0, 0), Vec2(1, 1), Vec2(1, 1), Vec2(0, 0), Vec2(1, 0)]
        for axis in [Vec3(1, 0, 0), Vec3(0, 0, 1)] {
            for uv in uvs {
                let pos = 1.2 * (axis * (uv.x - 0.5) * aspect + Vec3(0, 1, 0) * (1.0 - uv.y))
                indices.append(UInt32(verts.count))
                verts.append(VertexGPU(position: pos, normal: Vec3(0, 1, 0), uv: uv, uv2: .zero, color: Vec4(1, 1, 1, 1), tangent: Vec4(1, 0, 0, 1)))
            }
        }
        return MeshData(vertices: verts, indices: indices)
    }

    static func meadowTuft(flowers: Bool) -> MeshData {
        var verts: [VertexGPU] = []
        var indices: [UInt32] = []
        func emit(_ pos: Vec3, _ n: Vec3, _ uv: Vec2, _ flower: Bool) {
            indices.append(UInt32(verts.count))
            let col = flower ? Vec4(1, 0.7, 0, 1) : Vec4(0.6, 0.8, 0.6, 1)
            verts.append(VertexGPU(position: pos, normal: n, uv: uv, uv2: .zero, color: col, tangent: Vec4(1, 0, 0, 1)))
        }
        for i in 0..<8 {
            let angle = Float(i) * 2.39996
            let along = Vec3(cosf(angle), 0, sinf(angle))
            let edge = Vec3(-along.z, 0, along.x)
            let root = along * (0.04 + 0.13 * fposmod(Float(i) * 0.41, 1.0))
            let h = 0.23 + 0.27 * fposmod(0.32 + Float(i) * 0.37, 1.0)
            let w = 0.024 + 0.025 * fposmod(Float(i) * 0.29, 1.0)
            let mid = root + along * h * 0.15 + Vec3(0, h * 0.53, 0)
            let tip = root + along * h * 0.53 + Vec3(0, h, 0)
            let positions = [root - edge * w, root + edge * w, mid - edge * w * 0.63, mid + edge * w * 0.63, tip]
            let uvs = [Vec2(0, 0), Vec2(1, 0), Vec2(0, 0.53), Vec2(1, 0.53), Vec2(0.5, 1)]
            let n = simd_normalize(Vec3(0, 0.84, 0) + along * 0.54)
            for idx in [0, 2, 1, 1, 2, 3, 2, 4, 3] {
                emit(positions[idx], n, uvs[idx], false)
            }
        }
        if flowers {
            for j in 0..<3 {
                let center = Vec3(0.11 * cosf(Float(j) * 2.4), 0.37 + 0.065 * Float(j), 0.13 * sinf(Float(j) * 2.4))
                for pt in [Vec3(-0.015, 0, 0), center, Vec3(0.014, 0, 0)] {
                    emit(pt, Vec3(0, 1, 0), Vec2(0.5, pt.y / center.y), false)
                }
                for k in 0..<5 {
                    let out = Vec3(cosf(TAU_F * Float(k) / 5.0), 0, sinf(TAU_F * Float(k) / 5.0))
                    let side = Vec3(-out.z, 0, out.x) * 0.029
                    for pt in [center, center + out * 0.067 + side + Vec3(0, 0.017, 0), center + out * 0.070 - side + Vec3(0, 0.028, 0)] {
                        emit(pt, Vec3(0, 1, 0), Vec2(0.5, 1), true)
                    }
                }
            }
        }
        return MeshData(vertices: verts, indices: indices)
    }

    static func pennantCloth() -> MeshData {
        var verts: [VertexGPU] = []
        var indices: [UInt32] = []
        let corners = [Vec2(0, 0), Vec2(0, 1), Vec2(1, 0), Vec2(1, 0), Vec2(0, 1), Vec2(1, 1)]
        for x in 0..<16 {
            for y in 0..<4 {
                for c in corners {
                    let uv = Vec2((Float(x) + c.x) / 16.0, (Float(y) + c.y) / 4.0)
                    let fork = 0.28 * (1.0 - abs(2.0 * uv.y - 1.0)) * smoothstep(0.72, 1.0, uv.x)
                    let h = lerpf(10.04 - 0.07 * uv.x, 9.38 + 0.09 * uv.x, uv.y)
                    indices.append(UInt32(verts.count))
                    verts.append(VertexGPU(position: Vec3(2.28 * uv.x - fork, h, 0), normal: Vec3(0, 0, -1), uv: uv, uv2: .zero, color: Vec4(1, 1, 1, 1), tangent: Vec4(1, 0, 0, 1)))
                }
            }
        }
        return MeshData(vertices: verts, indices: indices)
    }

    static func pineWhorl(h: Float, level: Int, phase: Float) -> MeshData {
        let center = Vec3(0.017 * Float(level), 0.32 + 0.185 * Float(level), 0.019 * Float(level)) * h
        let radius = h * (0.31 - 0.064 * Float(level))
        var outer: [Vec3] = []
        var inner: [Vec3] = []
        for i in 0..<18 {
            let a = TAU_F * Float(i) / 18.0 + phase + 0.38 * Float(level)
            let fringe: Float = (i % 2 == 0) ? 1.0 : 0.70
            let variation = 0.93 + 0.12 * sinf(Float(i) * 2.54 + phase)
            let dir = Vec3(cosf(a), 0, sinf(a))
            outer.append(center + dir * radius * fringe * variation + Vec3(0, (1.0 - fringe) * h * 0.19, 0))
            inner.append(center + dir * radius * 0.50 + Vec3(0, (0.13 + 0.028 * sinf(a * 3.0)) * h, 0))
        }
        let tip = center + Vec3(0.04, 0.33, 0.02) * h
        var verts: [VertexGPU] = []
        var indices: [UInt32] = []
        func emitTri(_ a: Vec3, _ b: Vec3, _ c: Vec3, _ forcedN: Vec3? = nil) {
            var n = forcedN ?? simd_normalize(simd_cross(c - a, b - a))
            if forcedN == nil && n.y < 0 { n = -n }
            for p in [a, b, c] {
                indices.append(UInt32(verts.count))
                verts.append(VertexGPU(position: p, normal: n, uv: .zero, uv2: .zero, color: Vec4(1, 1, 1, 1), tangent: Vec4(1, 0, 0, 1)))
            }
        }
        for i in 0..<outer.count {
            let j = (i + 1) % outer.count
            emitTri(outer[i], inner[i], outer[j])
            emitTri(outer[j], inner[i], inner[j])
            emitTri(inner[i], tip, inner[j])
            emitTri(center, outer[i], outer[j], Vec3(0, -1, 0))
        }
        return MeshData(vertices: verts, indices: indices)
    }
}
