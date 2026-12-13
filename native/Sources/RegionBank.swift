import Foundation
import simd

// A shipping atlas retains one active region plus at most one neighbor's
// uninstantiated JSON. Only the simulation thread builds meshes and bodies.
final class RegionBank30: @unchecked Sendable {
    typealias Rows = [[String:Any]]
    struct Region {
        let layer:Int
        let size:Int
        let sha:String
        let ids:Set<String>
        let file:URL

        func read() -> Rows? {
            let path=file.resolvingSymlinksInPath()
            guard path.path==file.path,
                  let info=try? path.resourceValues(forKeys:[.fileSizeKey,.isRegularFileKey]),
                  info.isRegularFile==true,info.fileSize==size,
                  let data=try? Data(contentsOf:path),data.count==size,digest23(data)==sha,
                  let rows=try? JSONSerialization.jsonObject(with:data) as? Rows,rows.count==ids.count else {return nil}
            var left=ids,ground=false
            for row in rows {
                let id=jsonStr(row["id"]),kind=jsonStr(row["kind"])
                guard !id.isEmpty,kind != "player",jsonInt(row["layer"])==layer,
                      left.remove(jsonStr(row["guid"],id)) != nil else {return nil}
                if kind=="blank_ground" {ground=true}
            }
            return ground ? rows : nil
        }
    }
    let regions:[Int:Region]
    private let condition=NSCondition()
    private var inFlight:Int?,warm:(Int,Rows)?,failed:Int?
    private var prefetches=0,hits=0,errors=0,published=1,bytes=0
    private var active:Int

    init?(_ doc:[String:Any]) {
        guard let root=doc["_regionRoot30"] as? String,
              let index=doc["region_index"] as? Rows,(2...6).contains(index.count) else {return nil}
        let dir=URL(fileURLWithPath:root).resolvingSymlinksInPath()
        var list=[Int:Region](),seen=Set<String>()
        for row in index {
            let layer=jsonInt(row["layer"],-1),size=jsonInt(row["size"])
            guard (0...5).contains(layer),list[layer]==nil,(1...268435456).contains(size),
                  let sha=row["sha256"] as? String,sha.utf8.count==64,sha.allSatisfy({$0.isHexDigit}),
                  let ids=row["guids"] as? [String],!ids.isEmpty,ids.count==jsonInt(row["count"]),
                  ids.allSatisfy({!$0.isEmpty && seen.insert($0).inserted}) else {return nil}
            list[layer]=Region(layer:layer,size:size,sha:sha,ids:Set(ids),file:dir.appendingPathComponent(sha+".json"))
        }
        active=jsonInt(doc["surface_layer"])
        guard let first=list[active] else {return nil}
        regions=list;bytes=first.size
    }

    static func open(_ doc:inout [String:Any],at path:String) -> Bool {
        doc["_regionRoot30"]=URL(fileURLWithPath:path).deletingLastPathComponent().appendingPathComponent("Regions").path
        guard let shared=doc["entities"] as? Rows,shared.count==1,jsonStr(shared[0]["kind"])=="player",
              let bank=RegionBank30(doc),let rows=bank.regions[bank.active]?.read() else {return false}
        doc["entities"]=shared+rows
        return true
    }

    // No request queue: moving between gates cannot accumulate obsolete work.
    func prefetch(_ level:Int) {
        guard let region=regions[level] else {return}
        condition.lock();defer {condition.unlock()}
        guard level != active,level != warm?.0,inFlight==nil,failed != level else {return}
        warm=nil;inFlight=level;prefetches+=1
        DispatchQueue.global(qos:.utility).async { [self] in
            let rows=region.read()
            condition.lock();defer {condition.broadcast();condition.unlock()}
            if let rows=rows {warm=(level,rows);bytes+=region.size}
            else {errors+=1;failed=level}
            inFlight=nil
        }
    }

    // Consume a completed neighbor or wait for the single outstanding read.
    // A failed hash never swaps the active scene. Retry at the actual crossing.
    func enter(_ level:Int) -> Rows? {
        guard let region=regions[level] else {return nil}
        condition.lock();defer {condition.unlock()}
        while inFlight != nil {condition.wait()}
        let rows:Rows
        if let cached=warm,cached.0==level {
            rows=cached.1;hits+=1
        } else {
            warm=nil
            guard let loaded=region.read() else {errors+=1;return nil}
            rows=loaded;bytes+=region.size
        }
        failed=nil;warm=nil;active=level;published+=1
        return rows
    }

    var stats:[String:Any] {
        condition.lock();defer {condition.unlock()}
        return ["regions":regions.count,"active":active,"published":published,"warm":warm == nil ? 0 : 1,
                "bytes_read":bytes,"prefetches":prefetches,"hits":hits,"failed_reads":errors,
                "active_entities":regions[active]?.ids.count ?? 0]
    }
}

extension NativeGameSim {
    func hintRegion30(_ p:Vec3) {
        guard let bank=regionBank30,let gp=gameplay,let gates=journeySource?["passages"] as? [[String:Any]] else {return}
        var best:Float=18*18,next:Int?
        for gate in gates where jsonInt(gate["from_layer"])==floor24 {
            guard let entity=world.entities[jsonStr(gate["entity"])],
                  let keys=gate["requires"] as? [String],keys.allSatisfy({jsonFloat(gp.variables[$0])>=1}) else {continue}
            let d=simd_length_squared(entity.position-p)
            if d<best {best=d;next=jsonInt(gate["to_layer"])}
        }
        if let layer=next {bank.prefetch(layer)}
    }
}
