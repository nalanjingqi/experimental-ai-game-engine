import Foundation
import simd

// Background workers only see immutable page descriptors. Entity construction,
// GLB caches and publication stay on the simulation thread.
private struct PageFile25 {
    typealias Cell=SIMD2<Int>
    let cell:Cell, root:URL, hash:String, bytes:Int, count:Int, floor:Int

    init?(_ cell:Cell, _ row:[String:Any], _ root:URL) {
        guard let digest=row["sha256"] as? String,digest.utf8.count==64,
              digest.allSatisfy({$0.isHexDigit}) else {return nil}
        self.cell=cell;self.root=root;hash=digest
        bytes=jsonInt(row["size"]);count=jsonInt(row["count"]);floor=jsonInt(row["layer"])
        guard (1...64*1024*1024).contains(bytes),count>0 else {return nil}
    }

    func read() -> [[String:Any]]? {
        let file=root.appendingPathComponent(hash+".json").resolvingSymlinksInPath()
        guard file.deletingLastPathComponent().path==root.path,
              let info=try? file.resourceValues(forKeys:[.fileSizeKey,.isRegularFileKey]),
              info.isRegularFile==true,info.fileSize==bytes,
              let raw=try? Data(contentsOf:file),raw.count==bytes,digest23(raw)==hash,
              let rows=try? JSONSerialization.jsonObject(with:raw) as? [[String:Any]],
              rows.count==count else {return nil}
        var ids=Set<String>()
        for row in rows {
            let id=jsonStr(row["id"])
            guard !id.isEmpty,ids.insert(id).inserted,jsonInt(row["layer"])==floor,
                  ["primitive","library"].contains(jsonStr(row["kind"])),
                  jsonStr((row["collision"] as? [String:Any])?["mode"])=="none",
                  row["parent"]==nil,row["physics"]==nil,row["meadow"]==nil,
                  (row["components"] as? [Any] ?? []).isEmpty else {return nil}
        }
        return rows
    }
}

// Keep one ring warm. Bound queued work, including obsolete jobs in flight.
// A ticket prevents a late read from publishing into a newer neighborhood.
private final class PagePrefetch25: @unchecked Sendable {
    typealias Cell=SIMD2<Int>
    private static let queue:OperationQueue = {
        let q=OperationQueue()
        q.name="venus.scenery.prefetch"
        q.maxConcurrentOperationCount=2
        q.qualityOfService = .utility
        return q
    }()
    private let lock=NSLock()
    private var generation=0,waiting=[Cell:Int](),ready=[Cell:[[String:Any]]]()
    private var sent=0,hits=0,dropped=0,bad=0,peak=0
    private var inflight=[Int:Int](),reserved=[Cell:Int]()
    private let limit=16*1024*1024
    func schedule(_ files:[PageFile25]) {
        lock.lock();defer {lock.unlock()}
        let keep=Set(files.map{$0.cell})
        for c in Array(ready.keys) where !keep.contains(c) {
            ready[c]=nil;reserved[c]=nil;dropped+=1
        }
        for c in Array(waiting.keys) where !keep.contains(c) {waiting[c]=nil}
        var used=reserved.values.reduce(0,+)+inflight.values.reduce(0,+)
        for f in files where waiting[f.cell]==nil && ready[f.cell]==nil {
            guard ready.count+inflight.count<16 else {break}
            guard f.bytes<=2*1024*1024,used+f.bytes<=limit else {continue}
            generation+=1
            let ticket=generation
            waiting[f.cell]=ticket;inflight[ticket]=f.bytes;sent+=1
            used+=f.bytes;peak=max(peak,used)
            Self.queue.addOperation { [weak self] in
                guard let self else {return}
                self.lock.lock()
                let wanted=self.waiting[f.cell]==ticket
                self.lock.unlock()
                let rows=wanted ? f.read() : nil
                self.lock.lock();defer {self.lock.unlock()}
                self.inflight[ticket]=nil
                guard self.waiting[f.cell]==ticket else {self.dropped+=1;return}
                self.waiting[f.cell]=nil
                if let rows {
                    self.ready[f.cell]=rows
                    self.reserved[f.cell]=f.bytes
                } else {self.bad+=1}
            }
        }
    }
    func take(_ cell:Cell) -> [[String:Any]]? {
        lock.lock();defer {lock.unlock()}
        waiting[cell]=nil
        guard let rows=ready.removeValue(forKey:cell) else {return nil}
        reserved[cell]=nil;hits+=1
        return rows
    }
    var stats:[String:Any] {
        lock.lock();defer {lock.unlock()}
        return ["prefetch_requests":sent,"prefetch_hits":hits,"prefetch_discards":dropped,
                "prefetch_failures":bad,"prefetch_ready":ready.count,"prefetch_pending":inflight.count,
                "prefetch_peak_encoded_bytes":peak,"prefetch_budget_bytes":limit]
    }
}

final class SceneryPages24 {
    typealias Cell=SIMD2<Int>
    var indexed=[Cell:[String:Any]]()
    private var files=[Cell:PageFile25]()
    private let cache=PagePrefetch25()
    var live=[Cell:[SceneEntity]](),liveIDs=Set<String>()
    var reads=0,evictions=0,failed=0,peak=0
    var stats:[String:Any] {
        var result=cache.stats
        result.merge(["pages":indexed.count,"resident_pages":live.count,"resident_entities":liveIDs.count,
                      "loads":reads,"evictions":evictions,"peak_entities":peak,"errors":failed,
                      "foreground_loads":reads-jsonInt(result["prefetch_hits"])]) {_,new in new}
        return result
    }
    func index(_ doc:[String:Any]) {
        guard let path=doc["_pageRoot24"] as? String,let list=doc["stream_pages"] as? [[String:Any]] else {return}
        let root=URL(fileURLWithPath:path).resolvingSymlinksInPath()
        for r in list where jsonInt(r["layer"])==jsonInt(doc["surface_layer"]) {
            let cell=Cell(jsonInt(r["x"]),jsonInt(r["z"]))
            indexed[cell]=r;files[cell]=PageFile25(cell,r,root)
        }
    }
    private func read(_ cell:Cell,_ w:VenusWorld) -> [SceneEntity]? {
        // On cold start, teleport or an unfinished read, keep the deterministic
        // synchronous path. Gameplay never observes a partially published page.
        guard let file=files[cell],let rows=cache.take(cell) ?? file.read(),
              rows.allSatisfy({w.entities[jsonStr($0["id"])]==nil}) else {return nil}
        return w.makePage24(rows)
    }
    func refresh(_ want:Set<Cell>,_ w:VenusWorld) {
        guard !indexed.isEmpty else {return}
        for cell in Array(live.keys) where !want.contains(cell) {
            for ent in live.removeValue(forKey:cell) ?? [] {
                w.entities.removeValue(forKey:ent.id);liveIDs.remove(ent.id)
            }
            evictions+=1
        }
        func ordered(_ a:Cell,_ b:Cell)->Bool {a.x==b.x ? a.y<b.y : a.x<b.x}
        for cell in want.intersection(indexed.keys).sorted(by:ordered) {
            if live[cell]==nil {
                guard let rows=read(cell,w) else {
                    failed+=1
                    fputs("Venus: invalid scenery page \(cell)\n",stderr)
                    continue
                }
                live[cell]=rows;reads+=1
                for ent in rows {w.entities[ent.id]=ent;liveIDs.insert(ent.id)}
            }
            w.entityList.append(contentsOf:live[cell] ?? [])
        }
        peak=max(peak,liveIDs.count)
        var ring=Set<Cell>()
        for cell in want {
            for dx in -1...1 {for dz in -1...1 {
                let c=cell &+ Cell(dx,dz)
                if !want.contains(c),files[c] != nil {ring.insert(c)}
            }}
        }
        let center=w.stream.last &+ w.stream.forward
        func distance(_ c:Cell)->Int {abs(c.x-center.x)+abs(c.y-center.y)}
        let order=ring.sorted { distance($0)==distance($1) ? ordered($0,$1) : distance($0)<distance($1) }
        cache.schedule(order.compactMap{files[$0]})
    }
}
