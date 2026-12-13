import Foundation
import simd

/// Consolidate nearby *different* distant meshes after ordinary hardware
/// instancing. IDs and shadow frusta intentionally use the original packets.
final class DistantBuildings {
    private struct Key: Hashable {
        let material:MaterialSpec
        let x:Int
        let z:Int
    }
    private struct Piece {
        let resource:MeshResource
        let transform:Mat4
        let source:Int
        let code:UInt32
    }
    private struct Entry {
        var parts:[Piece]
        var item:DrawItem
        func reusable(_ next:[Piece])->Bool {
            parts.count == next.count && zip(parts,next).allSatisfy { a,b in
                a.resource === b.resource && a.transform == b.transform && a.code == b.code
            }
        }
    }
    private var previous=[Key:Entry]()
    private let enabled=ProcessInfo.processInfo.environment["VENUS_MERGE_DISTANT"] != "0"
    func reset() { previous.removeAll() }
    func color(_ items:[DrawItem], levels:[String:Int]) -> [DrawItem]? {
        guard enabled, levels.count>0 else {reset();return nil}
        var sets=[Key:[Piece]](),ordered=[Key]()
        for (i,d) in items.enumerated() {
            let m=d.material
            guard levels[d.entityId]==1,d.instances.isEmpty,d.boneName==nil,
                  m.motionType==0,m.alphaMode=="OPAQUE",!m.isWater,!m.isFieldShader,
                  !m.isBeaconGlass,!m.isLampGlass,m.shadingClass==0,
                  d.mesh.vertices.count<=8192, let r=d.mesh.resource, simd_determinant(d.worldTransform)>1e-8 else {continue}
            let p=d.worldTransform.translationVec
            guard p.x.isFinite,p.z.isFinite,abs(p.x)<1e7,abs(p.z)<1e7 else {continue}
            let key=Key(material:m,x:Int(floorf(p.x/64)),z:Int(floorf(p.z/64)))
            if sets[key] == nil {ordered.append(key)}
            sets[key,default:[]].append(Piece(resource:r,transform:d.worldTransform,source:i,code:d.pickCode))
        }
        var output=[Int:DrawItem](), skip=Set<Int>(), current=[Key:Entry]()
        var remaining=65536
        for k in ordered {
            guard let parts=sets[k], parts.count>1,parts.count<=64 else {continue}
            let n=parts.reduce(0){$0+items[$1.source].mesh.vertices.count}
            guard n<=min(remaining,16384) else {continue}
            remaining-=n
            let first=parts[0].source
            if let old=previous[k],old.reusable(parts) {
                current[k]=old
            } else {
                var vertices=[VertexGPU](),indices=[UInt32]()
                vertices.reserveCapacity(n)
                for part in parts {
                    let src=items[part.source].mesh
                    let base=UInt32(vertices.count), t=part.transform, normal=t.normalMatrix
                    for var v in src.vertices {
                        v.position=t.transformPoint(v.position)
                        v.normal=normal.transformDir(v.normal)
                        v.tangent=Vec4(t.transformDir(Vec3(v.tangent.x,v.tangent.y,v.tangent.z)),v.tangent.w)
                        vertices.append(v)
                    }
                    indices.append(contentsOf:src.indices.map{$0+base})
                }
                var merged=MeshData(vertices:vertices,indices:indices)
                merged.resource=MeshResource()
                let item=DrawItem(entityId:items[first].entityId,pickCode:items[first].pickCode,mesh:merged,material:k.material)
                current[k]=Entry(parts:parts,item:item)
            }
            output[first]=current[k]?.item
            for piece in parts.dropFirst() {skip.insert(piece.source)}
        }
        previous=current
        if skip.isEmpty {return nil}
        return items.enumerated().compactMap { idx,source in
            skip.contains(idx) ? nil : (output[idx] ?? source)
        }
    }
}
