import Foundation
import simd

/// A single, self-contained glTF 2.0 buffer. Validate every range against its
/// own view *before* allocating or forming an unsafe pointer. In particular the
/// last accessor element need not consume an entire byteStride.
struct GLBBinary {
    typealias Object = [String: Any]
    enum Invalid: Error { case chunk, buffer, attribute, index, node, material, budget, image }

    let root: Object
    let bytes: Data
    let length: Int
    let views: [Object]
    let accessors: [Object]

    init(_ data: Data) throws {
        func word(_ offset: Int) -> UInt32 {
            data.withUnsafeBytes { UInt32(littleEndian: $0.loadUnaligned(fromByteOffset: offset, as: UInt32.self)) }
        }
        guard data.count >= 28, data.count <= 256 << 20, word(0) == 0x46546c67, word(4) == 2,
              word(8) == data.count, word(16) == 0x4e4f534a else { throw Invalid.chunk }
        let jsonLength = Int(word(12))
        let endJSON = 20 + jsonLength
        guard jsonLength <= 32 << 20, jsonLength % 4 == 0, endJSON + 8 <= data.count,
              word(endJSON + 4) == 0x004e4942 else { throw Invalid.chunk }
        let binLength = Int(word(endJSON))
        guard binLength % 4 == 0, endJSON + 8 + binLength == data.count,
              let obj = try JSONSerialization.jsonObject(with: data.subdata(in: 20..<endJSON)) as? Object,
              let asset = obj["asset"] as? Object, jsonStr(asset["version"]) == "2.0",
              let buffers = obj["buffers"] as? [Object], buffers.count == 1, buffers[0]["uri"] == nil,
              let n = buffers[0]["byteLength"] as? Int, n > 0, n <= binLength, binLength - n < 4,
              let views = obj["bufferViews"] as? [Object],
              let accessors = obj["accessors"] as? [Object] else { throw Invalid.buffer }
        if let required = obj["extensionsRequired"] as? [String],
           !required.allSatisfy({ $0 == "KHR_materials_emissive_strength" }) { throw Invalid.chunk }
        self.root = obj
        self.bytes = data.subdata(in: endJSON + 8..<data.endIndex)
        self.length = n
        self.views = views
        self.accessors = accessors
    }

    func view(_ index: Int) throws -> Range<Int> {
        guard views.indices.contains(index) else { throw Invalid.buffer }
        let v = views[index]
        let start = try offset(v, "byteOffset")
        guard v["buffer"] as? Int == 0, start <= length,
              let count = v["byteLength"] as? Int, count > 0, count <= length - start else { throw Invalid.buffer }
        return start..<(start + count)
    }

    private func offset(_ object: Object, _ key: String) throws -> Int {
        guard let value = object[key] else { return 0 }
        guard let n = value as? Int, n >= 0 else { throw Invalid.buffer }
        return n
    }

    private struct Layout {
        let start, stride, count, type, componentSize: Int
    }

    private func layout(_ index: Int, components: Int, budget: Int) throws -> Layout {
        guard accessors.indices.contains(index) else { throw Invalid.attribute }
        let a = accessors[index]
        guard a["sparse"] == nil,
              a["type"] as? String == (components == 1 ? "SCALAR" : "VEC\(components)"),
              let viewIdx = a["bufferView"] as? Int,
              let count = a["count"] as? Int, count > 0, count <= budget,
              let type = a["componentType"] as? Int else { throw Invalid.attribute }
        let range = try view(viewIdx)
        let byteOffset = try offset(a, "byteOffset")
        let size: Int
        switch type {
        case 5120, 5121: size = 1
        case 5122, 5123: size = 2
        case 5125, 5126: size = 4
        default: throw Invalid.attribute
        }
        let packed = components * size
        let specifiedStride = try offset(views[viewIdx], "byteStride")
        let stride = specifiedStride == 0 ? packed : specifiedStride
        guard stride >= packed, stride <= 252, stride % size == 0,
              byteOffset <= range.count - packed, (count - 1) <= (range.count - packed - byteOffset) / stride
        else { throw Invalid.attribute }
        return Layout(start: range.lowerBound + byteOffset, stride: stride, count: count, type: type, componentSize: size)
    }

    func attribute(_ index: Int, components: Int, budget: Int, position: Bool = false) throws -> [Float] {
        let l = try layout(index, components: components, budget: budget)
        guard l.type == 5126 || (!position && l.type != 5125 && jsonBool(accessors[index]["normalized"])) else {
            throw Invalid.attribute
        }
        var out = [Float]()
        out.reserveCapacity(l.count * components)
        try bytes.withUnsafeBytes { (raw: UnsafeRawBufferPointer) in
            for i in 0..<l.count {
                let row = l.start + i * l.stride
                for c in 0..<components {
                    let off = row + c * l.componentSize
                    let value: Float
                    switch l.type {
                    case 5120: value = max(-1, Float(Int8(bitPattern: raw[off])) / 127)
                    case 5121: value = Float(raw[off]) / 255
                    case 5122: value = max(-1, Float(Int16(littleEndian: raw.loadUnaligned(fromByteOffset: off, as: Int16.self))) / 32767)
                    case 5123: value = Float(UInt16(littleEndian: raw.loadUnaligned(fromByteOffset: off, as: UInt16.self))) / 65535
                    default: value = Float(bitPattern: UInt32(littleEndian: raw.loadUnaligned(fromByteOffset: off, as: UInt32.self)))
                    }
                    guard value.isFinite, abs(value) <= 1e8 else { throw Invalid.attribute }
                    out.append(value)
                }
            }
        }
        return out
    }

    func indices(_ index: Int, vertices: Int, budget: Int) throws -> [UInt32] {
        let l = try layout(index, components: 1, budget: budget)
        guard l.count % 3 == 0, [5121, 5123, 5125].contains(l.type),
              !jsonBool(accessors[index]["normalized"]) else { throw Invalid.index }
        var out = [UInt32]()
        out.reserveCapacity(l.count)
        try bytes.withUnsafeBytes { (raw: UnsafeRawBufferPointer) in
            for i in 0..<l.count {
                let off = l.start + i * l.stride
                let value: UInt32
                switch l.type {
                case 5121: value = UInt32(raw[off])
                case 5123: value = UInt32(UInt16(littleEndian: raw.loadUnaligned(fromByteOffset: off, as: UInt16.self)))
                default: value = UInt32(littleEndian: raw.loadUnaligned(fromByteOffset: off, as: UInt32.self))
                }
                guard value < vertices else { throw Invalid.index }
                out.append(value)
            }
        }
        return out
    }
}
