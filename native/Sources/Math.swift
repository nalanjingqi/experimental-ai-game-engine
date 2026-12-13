import Foundation
import simd

typealias Vec2 = SIMD2<Float>
typealias Vec3 = SIMD3<Float>
typealias Vec4 = SIMD4<Float>
typealias Mat4 = simd_float4x4
typealias Quat = simd_quatf

let PI_F: Float = .pi
let TAU_F: Float = .pi * 2.0

@inline(__always) func deg2rad(_ d: Float) -> Float { d * (.pi / 180.0) }
@inline(__always) func rad2deg(_ r: Float) -> Float { r * (180.0 / .pi) }
@inline(__always) func clampf(_ x: Float, _ lo: Float, _ hi: Float) -> Float { min(max(x, lo), hi) }
@inline(__always) func lerpf(_ a: Float, _ b: Float, _ t: Float) -> Float { a + (b - a) * t }
@inline(__always) func smoothstep(_ edge0: Float, _ edge1: Float, _ x: Float) -> Float {
    let t = clampf((x - edge0) / max(edge1 - edge0, 1e-9), 0, 1)
    return t * t * (3 - 2 * t)
}
@inline(__always) func fposmod(_ x: Float, _ m: Float) -> Float {
    let r = x.truncatingRemainder(dividingBy: m)
    return r < 0 ? r + m : r
}
@inline(__always) func wrapf(_ x: Float, _ lo: Float, _ hi: Float) -> Float {
    let span = hi - lo
    return span <= 0 ? lo : lo + fposmod(x - lo, span)
}

func srgbToLinear(_ c: Float) -> Float {
    c <= 0.04045 ? (c / 12.92) : powf((c + 0.055) / 1.055, 2.4)
}

func linearToSrgb(_ c: Float) -> Float {
    let cl = clampf(c, 0, 1)
    return cl <= 0.0031308 ? (cl * 12.92) : (1.055 * powf(cl, 1.0 / 2.4) - 0.055)
}

func parseHexColorLinear(_ hex: String, shade: Float = 1.0) -> Vec4 {
    let clean = hex.trimmingCharacters(in: .whitespacesAndNewlines).replacingOccurrences(of: "#", with: "")
    guard clean.count >= 6, let val = UInt32(clean.prefix(6), radix: 16) else {
        return Vec4(1, 1, 1, 1)
    }
    let sr = min(Float((val >> 16) & 0xFF) / 255.0 * shade, 1.0)
    let sg = min(Float((val >> 8) & 0xFF) / 255.0 * shade, 1.0)
    let sb = min(Float(val & 0xFF) / 255.0 * shade, 1.0)
    return Vec4(srgbToLinear(sr), srgbToLinear(sg), srgbToLinear(sb), 1.0)
}

func parseHexColorSRGB(_ hex: String, shade: Float = 1.0) -> Vec4 {
    let clean = hex.trimmingCharacters(in: .whitespacesAndNewlines).replacingOccurrences(of: "#", with: "")
    guard clean.count >= 6, let val = UInt32(clean.prefix(6), radix: 16) else {
        return Vec4(1, 1, 1, 1)
    }
    return Vec4(
        min(Float((val >> 16) & 0xFF) / 255.0 * shade, 1.0),
        min(Float((val >> 8) & 0xFF) / 255.0 * shade, 1.0),
        min(Float(val & 0xFF) / 255.0 * shade, 1.0),
        1.0
    )
}

func lerpColorLinear(_ a: Vec4, _ b: Vec4, _ t: Float) -> Vec4 {
    a + (b - a) * t
}

func srgbColorToLinear(_ c: Vec4) -> Vec4 {
    Vec4(srgbToLinear(c.x), srgbToLinear(c.y), srgbToLinear(c.z), c.w)
}

// ============================================================================
// Matrix & Transform Helpers (Right-Handed Y-up, -Z forward, Metal Z in [0,1])
// ============================================================================

extension Mat4 {
    static let identity = matrix_identity_float4x4

    static func translation(_ t: Vec3) -> Mat4 {
        Mat4(
            Vec4(1, 0, 0, 0),
            Vec4(0, 1, 0, 0),
            Vec4(0, 0, 1, 0),
            Vec4(t.x, t.y, t.z, 1)
        )
    }

    static func scale(_ s: Vec3) -> Mat4 {
        Mat4(
            Vec4(s.x, 0, 0, 0),
            Vec4(0, s.y, 0, 0),
            Vec4(0, 0, s.z, 0),
            Vec4(0, 0, 0, 1)
        )
    }

    static func rotationX(_ rad: Float) -> Mat4 {
        let c = cosf(rad), s = sinf(rad)
        return Mat4(
            Vec4(1, 0, 0, 0),
            Vec4(0, c, s, 0),
            Vec4(0, -s, c, 0),
            Vec4(0, 0, 0, 1)
        )
    }

    static func rotationY(_ rad: Float) -> Mat4 {
        let c = cosf(rad), s = sinf(rad)
        return Mat4(
            Vec4(c, 0, -s, 0),
            Vec4(0, 1, 0, 0),
            Vec4(s, 0, c, 0),
            Vec4(0, 0, 0, 1)
        )
    }

    static func rotationZ(_ rad: Float) -> Mat4 {
        let c = cosf(rad), s = sinf(rad)
        return Mat4(
            Vec4(c, s, 0, 0),
            Vec4(-s, c, 0, 0),
            Vec4(0, 0, 1, 0),
            Vec4(0, 0, 0, 1)
        )
    }

    /// Godot's default Euler order is YXZ (yaw around Y, pitch around X, roll around Z).
    static func eulerYXZ(_ rad: Vec3) -> Mat4 {
        rotationY(rad.y) * rotationX(rad.x) * rotationZ(rad.z)
    }

    static func trs(position: Vec3, rotation: Quat, scale: Vec3) -> Mat4 {
        translation(position) * Mat4(rotation) * Self.scale(scale)
    }

    static func trs(position: Vec3, eulerRad: Vec3, scale: Vec3) -> Mat4 {
        translation(position) * eulerYXZ(eulerRad) * Self.scale(scale)
    }

    static func lookAt(eye: Vec3, target: Vec3, up: Vec3 = Vec3(0, 1, 0)) -> Mat4 {
        let diff = target - eye
        let f = simd_length_squared(diff) > 1e-10 ? simd_normalize(diff) : Vec3(0, 0, -1)
        var upVec = up
        if abs(simd_dot(f, upVec)) > 0.999 {
            upVec = Vec3(0, 0, -1)
        }
        let r = simd_normalize(simd_cross(f, upVec))
        let u = simd_cross(r, f)
        return Mat4(
            Vec4(r.x, u.x, -f.x, 0),
            Vec4(r.y, u.y, -f.y, 0),
            Vec4(r.z, u.z, -f.z, 0),
            Vec4(-simd_dot(r, eye), -simd_dot(u, eye), simd_dot(f, eye), 1)
        )
    }

    static func perspectiveRH_ZO(fovYDeg: Float, aspect: Float, near: Float, far: Float) -> Mat4 {
        let ys = 1.0 / tanf(deg2rad(fovYDeg) * 0.5)
        let xs = ys / max(aspect, 0.001)
        let zs = far / (near - far)
        return Mat4(
            Vec4(xs, 0, 0, 0),
            Vec4(0, ys, 0, 0),
            Vec4(0, 0, zs, -1),
            Vec4(0, 0, near * zs, 0)
        )
    }

    static func orthoRH_ZO(left: Float, right: Float, bottom: Float, top: Float, near: Float, far: Float) -> Mat4 {
        let rl = right - left
        let tb = top - bottom
        let fn = far - near
        return Mat4(
            Vec4(2.0 / rl, 0, 0, 0),
            Vec4(0, 2.0 / tb, 0, 0),
            Vec4(0, 0, -1.0 / fn, 0),
            Vec4(-(right + left) / rl, -(top + bottom) / tb, -near / fn, 1)
        )
    }

    var upperLeft3x3: simd_float3x3 {
        simd_float3x3(
            Vec3(columns.0.x, columns.0.y, columns.0.z),
            Vec3(columns.1.x, columns.1.y, columns.1.z),
            Vec3(columns.2.x, columns.2.y, columns.2.z)
        )
    }

    var normalMatrix: Mat4 {
        let m3 = simd_float3x3(
            Vec3(columns.0.x, columns.0.y, columns.0.z),
            Vec3(columns.1.x, columns.1.y, columns.1.z),
            Vec3(columns.2.x, columns.2.y, columns.2.z)
        )
        let det = simd_determinant(m3)
        let invT = abs(det) > 1e-8 ? simd_transpose(simd_inverse(m3)) : matrix_identity_float3x3
        return Mat4(
            Vec4(invT.columns.0, 0),
            Vec4(invT.columns.1, 0),
            Vec4(invT.columns.2, 0),
            Vec4(0, 0, 0, 1)
        )
    }

    var translationVec: Vec3 { Vec3(columns.3.x, columns.3.y, columns.3.z) }

    func transformPoint(_ p: Vec3) -> Vec3 {
        let r = self * Vec4(p.x, p.y, p.z, 1.0)
        return Vec3(r.x, r.y, r.z)
    }

    func transformDir(_ d: Vec3) -> Vec3 {
        let r = self * Vec4(d.x, d.y, d.z, 0.0)
        return Vec3(r.x, r.y, r.z)
    }
}

func quatFromTo(_ from: Vec3, _ to: Vec3) -> Quat {
    let a = simd_normalize(from)
    let b = simd_normalize(to)
    let d = simd_dot(a, b)
    if d > 0.99999 { return Quat(ix: 0, iy: 0, iz: 0, r: 1) }
    if d < -0.99999 {
        var axis = simd_cross(Vec3(1, 0, 0), a)
        if simd_length_squared(axis) < 1e-6 { axis = simd_cross(Vec3(0, 0, 1), a) }
        return Quat(angle: .pi, axis: simd_normalize(axis))
    }
    return Quat(from: a, to: b)
}

func rotateToward(_ from: Float, _ to: Float, _ delta: Float) -> Float {
    var diff = fposmod(to - from + PI_F, TAU_F) - PI_F
    if diff < -PI_F { diff += TAU_F }
    if abs(diff) <= delta { return to }
    return from + (diff > 0 ? delta : -delta)
}

// ============================================================================
// Axis-Aligned Bounding Box
// ============================================================================

struct AABB {
    var min: Vec3
    var max: Vec3

    static let empty = AABB(min: Vec3(repeating: .greatestFiniteMagnitude), max: Vec3(repeating: -.greatestFiniteMagnitude))

    var isValid: Bool { min.x <= max.x && min.y <= max.y && min.z <= max.z }
    var size: Vec3 { isValid ? (max - min) : .zero }
    var center: Vec3 { isValid ? ((min + max) * 0.5) : .zero }
    var volume: Float {
        let s = size
        return s.x * s.y * s.z
    }

    mutating func expand(_ p: Vec3) {
        min = simd_min(min, p)
        max = simd_max(max, p)
    }

    mutating func merge(_ other: AABB) {
        guard other.isValid else { return }
        min = simd_min(min, other.min)
        max = simd_max(max, other.max)
    }

    func transformed(_ m: Mat4) -> AABB {
        guard isValid else { return .empty }
        var out = AABB.empty
        for ix in 0...1 {
            for iy in 0...1 {
                for iz in 0...1 {
                    let pt = Vec3(ix == 0 ? min.x : max.x, iy == 0 ? min.y : max.y, iz == 0 ? min.z : max.z)
                    out.expand(m.transformPoint(pt))
                }
            }
        }
        return out
    }

    func intersects(_ other: AABB) -> Bool {
        guard isValid && other.isValid else { return false }
        return min.x <= other.max.x && max.x >= other.min.x
            && min.y <= other.max.y && max.y >= other.min.y
            && min.z <= other.max.z && max.z >= other.min.z
    }

    func intersection(_ other: AABB) -> AABB {
        let lo = simd_max(min, other.min)
        let hi = simd_min(max, other.max)
        if lo.x > hi.x || lo.y > hi.y || lo.z > hi.z { return .empty }
        return AABB(min: lo, max: hi)
    }
}

func aabbGap(_ a: AABB, _ b: AABB) -> Float {
    let dx = max(Float(0), max(a.min.x - b.max.x, b.min.x - a.max.x))
    let dy = max(Float(0), max(a.min.y - b.max.y, b.min.y - a.max.y))
    let dz = max(Float(0), max(a.min.z - b.max.z, b.min.z - a.max.z))
    if dx == 0 && dy == 0 && dz == 0 {
        let ix = min(a.max.x, b.max.x) - max(a.min.x, b.min.x)
        let iy = min(a.max.y, b.max.y) - max(a.min.y, b.min.y)
        let iz = min(a.max.z, b.max.z) - max(a.min.z, b.min.z)
        return -min(ix, min(iy, iz))
    }
    return simd_length(Vec3(dx, dy, dz))
}

func pointAABBGap(_ p: Vec3, _ b: AABB) -> Float {
    let c = simd_clamp(p, b.min, b.max)
    return simd_distance(p, c)
}

// ============================================================================
// Deterministic Seeded PRNG (PCG32 — matches Godot's RandomNumberGenerator)
// ============================================================================

struct SeededRNG {
    private var state: UInt64
    private var inc: UInt64

    init(seed: Int64) {
        let s = UInt64(bitPattern: seed)
        self.state = 0
        self.inc = (1442695040888963407 << 1) | 1
        _ = nextUInt32()
        self.state = self.state &+ s
        _ = nextUInt32()
    }

    mutating func nextUInt32() -> UInt32 {
        let old = state
        state = old &* 6364136223846793005 &+ inc
        let xorshifted = UInt32(truncatingIfNeeded: ((old >> 18) ^ old) >> 27)
        let rot = UInt32(truncatingIfNeeded: old >> 59)
        return (xorshifted >> rot) | (xorshifted << ((0 &- rot) & 31))
    }

    mutating func nextFloat() -> Float {
        Float(nextUInt32()) / 4294967296.0
    }

    mutating func range(_ lo: Float, _ hi: Float) -> Float {
        lo + (hi - lo) * nextFloat()
    }
}

// ============================================================================
// JSON Helpers
// ============================================================================

func jsonFloat(_ v: Any?, _ fallback: Float = 0) -> Float {
    if let n = v as? NSNumber { return n.floatValue }
    if let s = v as? String, let f = Float(s) { return f }
    return fallback
}

func jsonInt(_ v: Any?, _ fallback: Int = 0) -> Int {
    if let n = v as? NSNumber { return n.intValue }
    if let s = v as? String, let i = Int(s) { return i }
    return fallback
}

func jsonBool(_ v: Any?, _ fallback: Bool = false) -> Bool {
    if let b = v as? Bool { return b }
    if let n = v as? NSNumber { return n.boolValue }
    return fallback
}

func jsonStr(_ v: Any?, _ fallback: String = "") -> String {
    if let s = v as? String { return s }
    return fallback
}

func jsonVec3(_ v: Any?, _ fallback: Vec3 = .zero) -> Vec3 {
    guard let arr = v as? [Any], arr.count >= 3 else { return fallback }
    return Vec3(jsonFloat(arr[0]), jsonFloat(arr[1]), jsonFloat(arr[2]))
}

func jsonVec2(_ v: Any?, _ fallback: Vec2 = .zero) -> Vec2 {
    guard let arr = v as? [Any], arr.count >= 2 else { return fallback }
    return Vec2(jsonFloat(arr[0]), jsonFloat(arr[1]))
}

func v3Array(_ v: Vec3) -> [Double] {
    [Double(v.x), Double(v.y), Double(v.z)]
}

func readJSONDict(_ path: String) -> [String: Any]? {
    if let head = partitionHead(path) { return WorldPartitionReader.shared.load(head) }
    guard var doc=readFlatJSON(path) else {return nil}
    if doc["region_index"] != nil && !RegionBank30.open(&doc,at:path) {return nil}
    if doc["stream_pages"] != nil {
        doc["_pageRoot24"]=URL(fileURLWithPath:path).deletingLastPathComponent().appendingPathComponent("Pages").path
    }
    return doc
}

func readFlatJSON(_ path: String) -> [String: Any]? {
    guard let data = try? Data(contentsOf: URL(fileURLWithPath: path)),
          let obj = try? JSONSerialization.jsonObject(with: data) as? [String: Any] else {
        return nil
    }
    return obj
}

func stringifyJSON(_ obj: Any) -> String {
    guard let data = try? JSONSerialization.data(withJSONObject: obj, options: []),
          let s = String(data: data, encoding: .utf8) else {
        return "{}"
    }
    return s
}
