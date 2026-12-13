import Foundation
import CryptoKit
import simd

// Only the workspace entry scene resolves to HEAD. Test snapshots and exported
// games always use their own immutable document.
func partitionHead(_ path: String) -> URL? {
    let url = URL(fileURLWithPath:path).standardizedFileURL
    guard url.pathExtension == "json" else { return nil }
    let parent = url.deletingLastPathComponent()
    for base in [parent,parent.deletingLastPathComponent()] {
        let head = base.appendingPathComponent("World/HEAD.json")
        guard FileManager.default.fileExists(atPath: base.appendingPathComponent("World").path),
              let spec = readFlatJSON(base.appendingPathComponent("Venus.venus").path),
              jsonStr(spec["world"]) == "World/HEAD.json",
              base.appendingPathComponent(jsonStr(spec["scene"])).standardizedFileURL.path == url.path else { continue }
        return head
    }
    return nil
}
func sceneStamp(_ scenePath: String) -> Date? {
    let file = partitionHead(scenePath)?.path ?? scenePath
    return (try? FileManager.default.attributesOfItem(atPath:file))?[.modificationDate] as? Date
}
func digest23(_ b: Data) -> String {
    SHA256.hash(data:b).map { String(format:"%02x",$0) }.joined()
}
final class WorldPartitionReader {
    static let shared = WorldPartitionReader()
    private var cache:[String:(Date,Int,[String:Any])] = [:]
    private let lock = NSLock()
    func load(_ file:URL) -> [String:Any]? {
        lock.lock(); defer { lock.unlock() }
        guard let h=readFlatJSON(file.path), jsonStr(h["format"])=="venus.world/1",
              let cells=h["cells"] as? [String:[String:Any]] else { return nil }
        let folder=file.deletingLastPathComponent().appendingPathComponent("objects").resolvingSymlinksInPath()
        var used=Set<String>()
        func get(_ sha:String) -> [String:Any]? {
            guard sha.utf8.count==64, sha.allSatisfy({$0.isHexDigit}) else {return nil}
            let f=folder.appendingPathComponent(sha+".json").resolvingSymlinksInPath()
            guard f.deletingLastPathComponent().path==folder.path,
                  let info=try? f.resourceValues(forKeys:[.contentModificationDateKey,.fileSizeKey]),
                  let date=info.contentModificationDate, let size=info.fileSize else {return nil}
            used.insert(f.path)
            if let (d,n,doc)=cache[f.path], d==date, n==size { return doc }
            guard let data=try? Data(contentsOf:f),digest23(data)==sha,
                  let doc=try? JSONSerialization.jsonObject(with:data) as? [String:Any] else {return nil}
            cache[f.path]=(date,size,doc)
            return doc
        }
        guard var doc=get(jsonStr(h["globals"])) else { return nil }
        var all:[(Int,[String:Any])] = []
        for (key,index) in cells {
            guard let block=get(jsonStr(index["sha256"])), let rows=block["entities"] as? [[String:Any]],
                  let order=block["order"] as? [Int],order.count==rows.count else {return nil}
            for (i,var row) in rows.enumerated() {
                row["cell_id"]=key;row["cell_revision"]=index["revision"]
                all.append((order[i],row))
            }
        }
        var receipts=[[String:Any]]()
        for hash in h["history"] as? [String] ?? [] {
            guard let row=get(hash) else {return nil}
            let receipt=row["receipt"] as? [String:Any] ?? [:]
            receipts.append(["receipt":receipt.filter{$0.key=="restores_revision" || $0.key=="revision"}])
        }
        cache=cache.filter {used.contains($0.key)}
        doc["entities"]=all.sorted{$0.0<$1.0}.map{$0.1}
        doc["revision"]=h["revision"];doc["history"]=receipts
        doc["world_id"]=h["world_id"];doc["cell_size_m"]=h["cell_size_m"]
        return doc
    }
}

// Preserve logical entity identity and shared meshes. Replace the active
// simulation/render list as a unit before a physics step. Never remove authored
// cross-cell gameplay, parents, terrain or landmarks from the resident set.
final class RegionStream {
    let pages=SceneryPages24()
    var indexed=false, loaded=Set<SIMD2<Int>>(), transitions=0
    var cells=[SIMD2<Int>:[Int]](), always=[Int](), all=[SceneEntity]()
    var width:Float=128
    var live:[SceneEntity]=[]
    var last=SIMD2<Int>(repeating:Int.min)
    var forward=SIMD2<Int>.zero
    var previous=Vec2.zero
    // A detached camera needs its own neighborhood without unloading player collision.
    var observer: Vec3?
    var lastObserver: SIMD2<Int>?
    func index(_ w:VenusWorld) {
        indexed=true
        guard w.doc["world_id"] != nil || w.doc["cell_size_m"] != nil else { return }
        width=max(16,jsonFloat(w.doc["cell_size_m"],128))
        pages.index(w.doc)
        all=w.entityList
        let parents=Set(all.compactMap{$0.parentId})
        let gp=w.doc["gameplay"] as? [String:Any]
        let actions=(gp?["rules"] as? [[String:Any]] ?? []).flatMap{$0["do"] as? [[String:Any]] ?? []}
        let affected=Set(actions.compactMap{$0["entity"] as? String})
        let scripted=(gp?["scripts"] as? [Any] ?? []).count>0
        for (i,e) in all.enumerated() {
            let pos=e.worldTransform.translationVec
            let dynamic=scripted || affected.contains(e.id) || e.isRigid || jsonStr((e.raw["physics"] as? [String:Any])?["body"],"static") != "static"
            if e.parentId != nil || parents.contains(e.id) || dynamic || e.raw["components"] != nil ||
                (e.tags.contains("landmark") && e.raw["decorations"] == nil) || e.tags.contains("persistent") ||
                ["blank_ground","player","traveler","path","water_volume","water","terrain","light"].contains(e.kind) ||
                (e.colliders.count>0 && w.entityWorldAABB(e).size.max() > width*0.7) {
                always.append(i)
                if dynamic || e.parentId != nil || parents.contains(e.id) || e.raw["components"] != nil || e.kind=="player" || e.kind=="traveler" || e.tags.contains("persistent") {
                    live.append(e)
                }
            } else {
                cells[cell(Vec2(pos.x,pos.z)),default:[]].append(i)
            }
        }
    }
    func cell(_ p:Vec2)->SIMD2<Int> {
        SIMD2(Int(floorf(clampf(p.x/width,-1e6,1e6))),Int(floorf(clampf(p.y/width,-1e6,1e6))))
    }
}
extension VenusWorld {
    func updateStreaming(at pos: Vec3) {
        if !stream.indexed {stream.index(self)}
        guard !stream.cells.isEmpty || !stream.pages.indexed.isEmpty, pos.x.isFinite,pos.z.isFinite else {return}
        let p=Vec2(pos.x,pos.z), here=stream.cell(p)
        let dv=p-stream.previous
        if simd_length(dv)>0.01 && simd_length(dv)<2 {
            stream.forward=SIMD2(Int(roundf(dv.x/simd_length(dv))),Int(roundf(dv.y/simd_length(dv))))
        }
        stream.previous=p
        let secondary = stream.observer.flatMap { eye -> SIMD2<Int>? in
            guard eye.x.isFinite && eye.z.isFinite else { return nil }
            let other = stream.cell(Vec2(eye.x,eye.z))
            return other == here ? nil : other
        }
        guard stream.last != here || stream.lastObserver != secondary else {return}
        stream.lastObserver = secondary
        stream.last=here;stream.transitions+=1
        var want=Set<SIMD2<Int>>()
        for x in -1...1 { for z in -1...1 {
            let c=here &+ SIMD2(x,z)
            want.insert(c)
            if let secondary { want.insert(secondary &+ SIMD2(x,z)) }
            if stream.forward != .zero { want.insert(c &+ stream.forward) }
        }}
        var indices=stream.always
        stream.loaded=want.intersection(stream.cells.keys)
        for key in stream.loaded {indices.append(contentsOf:stream.cells[key] ?? [])}
        entityList=indices.sorted().map{stream.all[$0]}
        stream.pages.refresh(want,self)
        activeIndex=nil;cachedIndex=nil
        updateWorldTransforms()
    }
}
