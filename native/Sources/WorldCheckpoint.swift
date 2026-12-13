import Foundation
import simd

// A save slot belongs to a world, never to a path in its source tree.
extension NativeGameSim {
    private var checkpointWorld:String {
        if let key=world.doc["world_id"] as? String,!key.isEmpty {
            if let adventure=world.doc["adventure"] as? [String:Any],
               let fingerprint=adventure["story_key"] as? String {return key+"#story="+fingerprint}
            return key
        }
        return jsonStr(world.doc["id"])+"-"+jsonStr(world.doc["name"])+"-\(world.seedValue)"
    }
    private var checkpointLayer:Int { jsonInt(world.doc["surface_layer"]) }
    // Historical saves did not carry a layer. Their identity and slot are
    // retained on the surface only. Every other layer owns a separate slot.
    private func matchesCheckpointLayer(_ saved:[String:Any]) -> Bool {
        guard let raw=saved["surface_layer"] else {return journeySource==nil && checkpointLayer==0}
        guard let number=raw as? NSNumber,CFGetTypeID(number) != CFBooleanGetTypeID(),
              let level=Int(exactly:number.doubleValue),(-32...32).contains(level) else {return false}
        if journeySource != nil {
            return saved["layer_states"] is [String:[String:Any]] && known24(level)
        }
        return level==checkpointLayer
    }
    var saveKey:String {
        let key=checkpointWorld
        if journeySource != nil {return key+"#journey"}
        return checkpointLayer==0 ? key : key+"#layer="+String(checkpointLayer)
    }
    var saveURL:URL {
        let root=FileManager.default.urls(for:.applicationSupportDirectory,in:.userDomainMask)[0]
        return root.appendingPathComponent("Venus/Checkpoints/"+digest23(Data(saveKey.utf8))+".json")
    }
    func checkpoint() -> [String:Any] {
        var d:[String:Any]=["format":"venus.save/1","world":checkpointWorld,
                            "surface_layer":checkpointLayer,"time":world.wind.timeS,
                            "ticks":totalTicks,"distance":distanceM,"revision":jsonInt(world.doc["revision"])]
        if let p=player {
            d["player"]=["position":v3Array(p.position),"velocity":v3Array(p.velocity),"heading":p.heading,
                         "hp":p.hp,"stamina":p.staminaPct,"gliding":p.gliding,"spawn":v3Array(p.spawnPos)] as [String:Any]
        }
        var delta=[String:[String:Any]]()
        for (id,e) in world.entities where e.id != player?.actorId && !world.stream.pages.liveIDs.contains(id) {
            let rb=physics.bodies[id]
            guard rb != nil || e.raw["components"] != nil || e.visible != jsonBool(e.raw["visible"],true) ||
                  initialPositions[id] != e.position || e.tags.contains("persistent") else {continue}
            var row:[String:Any]=["visible":e.visible,"position":v3Array(e.position),"rotation":v3Array(e.rotationRad)]
            if let b=rb?.body {
                let q=b.orientation.vector
                row["rigid"]=["p":v3Array(b.position),"v":v3Array(b.linearVel),"w":v3Array(b.angularVel),"q":[q.x,q.y,q.z,q.w]] as [String:Any]
            }
            delta[jsonStr(e.raw["guid"],id)]=row
        }
        d["delta"]=delta
        if journeySource != nil {d["layer_states"]=layerStates;d["passage_log"]=passageLog}
        if let g=gameplay {
            if g.storySpec25 != nil {d["story_trace"]=g.storyTrace25}
            d["vars"]=g.variables; d["fired"]=g.firedRules;d["elapsed"]=g.elapsedS;d["gameTicks"]=g.tickCount
            d["objective"]=g.objectiveText;d["status"]=g.gameStatus;d["message"]=g.statusMessage
            d["collected"]=g.collectibles.filter{$0.collected}.map{$0.entity}
            d["triggers"]=g.triggerZones.filter{$0.triggered}.map{$0.entity}
            d["inside"]=g.triggerZones.filter{$0.inside}.map{$0.entity}
            d["used"]=g.interactables.filter{$0.used}.map{$0.entity}
            d["movers"]=g.movers.mapValues{["state":$0.state,"index":$0.wpIndex,"dir":$0.wpDir,"paused":$0.paused] as [String:Any]}
            d["timers"]=g.timers.map{["id":$0.ruleId,"next":$0.nextS,"done":$0.done] as [String:Any]}
        }
        return d
    }
    @discardableResult func restore(_ d:[String:Any]) -> Bool {
        guard jsonStr(d["format"])=="venus.save/1",jsonStr(d["world"])==checkpointWorld,
              gameplay?.validateTrace25(d) != false,matchesCheckpointLayer(d),jsonInt(d["revision"])<=jsonInt(world.doc["revision"]),
              let changes=d["delta"] as? [String:[String:Any]],let actor=d["player"] as? [String:Any],
              let pos=actor["position"] as? [Double],pos.count==3,pos.allSatisfy({$0.isFinite && abs($0)<100000}) else {return false}
        var ids=[String:String]()
        var doc=world.doc
        if var full=journeySource {
            let layer=jsonInt(d["surface_layer"])
            guard let floors=d["layer_states"] as? [String:[String:Any]],checkFloor24(layer,d) else {return false}
            for (key,local) in floors {
                guard let other=Int(key),String(other)==key,other != layer,
                      local.keys.allSatisfy({Self.local24.contains($0)}),checkFloor24(other,local) else {return false}
            }
            if let bank=regionBank30,layer != floor24 {
                guard let player=(full["entities"] as? [[String:Any]])?.first(where:{jsonStr($0["kind"])=="player"}),
                      let incoming=bank.enter(layer) else {return false}
                full["entities"]=[player]+incoming
            }
            full["surface_layer"]=layer
            for e in layerView24(full,layer)["entities"] as? [[String:Any]] ?? [] {
                let id=jsonStr(e["id"]);ids[jsonStr(e["guid"],id)]=id
            }
            doc=full
            layerStates=floors
            passageLog=Array((d["passage_log"] as? [[String:Any]] ?? []).suffix(256))
        } else {
            for e in world.entities.values { ids[jsonStr(e.raw["guid"],e.id)]=e.id }
            guard changes.keys.allSatisfy({ids[$0] != nil}) else {return false}
        }
        // Initialize components without re-emitting startup, then apply the delta.
        load(doc:doc,enableAudio:gameplay?.audio.enabled ?? false,resuming:true)
        if let p=player {
            p.position=jsonVec3(pos);p.velocity=jsonVec3(actor["velocity"])
            p.hp=jsonFloat(actor["hp"],p.maxHp);p.heading=jsonFloat(actor["heading"])
            p.spawnPos=jsonVec3(actor["spawn"],p.spawnPos);p.staminaPct=jsonFloat(actor["stamina"],100)
            p.gliding=jsonBool(actor["gliding"],false)
            world.entities[p.actorId]?.position=p.position
            world.updateStreaming(at:p.position)
        }
        for (key,row) in changes {
            guard let id=ids[key],let e=world.entities[id] else {continue}
            e.position=jsonVec3(row["position"],e.position);e.rotationRad=jsonVec3(row["rotation"])
            e.visible=jsonBool(row["visible"],true)
            if let rb=physics.bodies[id],let r=row["rigid"] as? [String:Any],let q=r["q"] as? [NSNumber],q.count==4 {
                rb.body.position=jsonVec3(r["p"]);rb.body.linearVel=jsonVec3(r["v"]);rb.body.angularVel=jsonVec3(r["w"])
                rb.body.orientation=Quat(ix:q[0].floatValue,iy:q[1].floatValue,iz:q[2].floatValue,r:q[3].floatValue)
                e.orientationQuat=rb.body.orientation
            }
        }
        if let g=gameplay {
            g.variables.merge(d["vars"] as? [String:Any] ?? [:]){_,new in new}
            g.firedRules=d["fired"] as? [String:Int] ?? [:]
            g.elapsedS=jsonFloat(d["elapsed"]);g.tickCount=jsonInt(d["gameTicks"])
            g.objectiveText=jsonStr(d["objective"]);g.gameStatus=jsonStr(d["status"],"playing");g.statusMessage=jsonStr(d["message"])
            g.restoreTrace25(d)
            func contains(_ key:String,_ id:String)->Bool { (d[key] as? [String] ?? []).contains(id) }
            for i in g.collectibles.indices { g.collectibles[i].collected=contains("collected",g.collectibles[i].entity) }
            for i in g.triggerZones.indices {
                g.triggerZones[i].triggered=contains("triggers",g.triggerZones[i].entity)
                g.triggerZones[i].inside=contains("inside",g.triggerZones[i].entity)
            }
            for i in g.interactables.indices { g.interactables[i].used=contains("used",g.interactables[i].entity) }
            for (id,m) in d["movers"] as? [String:[String:Any]] ?? [:] {
                guard var mover=g.movers[id] else {continue}
                mover.state=jsonStr(m["state"]);mover.paused=jsonBool(m["paused"],false)
                mover.wpIndex=max(0,min(mover.waypoints.count-1,jsonInt(m["index"])))
                mover.wpDir=jsonInt(m["dir"],1);g.movers[id]=mover
            }
            for t in d["timers"] as? [[String:Any]] ?? [] {
                if let i=g.timers.firstIndex(where:{$0.ruleId==jsonStr(t["id"])}) {
                    g.timers[i].done=jsonBool(t["done"],false);g.timers[i].nextS=jsonFloat(t["next"])
                }
            }
        }
        totalTicks=jsonInt(d["ticks"]);distanceM=jsonFloat(d["distance"])
        world.sampleTime(jsonFloat(d["time"]));world.updateWorldTransforms()
        return true
    }
    func checkpointCommand(load read:Bool) {
        do {
            let file=saveURL
            if read {
                guard let saved=readFlatJSON(file.path) else {
                    gameplay?.showBanner(V("No save on this floor. Progress preserved."));return
                }
                guard matchesCheckpointLayer(saved) else {
                    gameplay?.showBanner(V("Switch to the floor where you saved"));return
                }
                guard restore(saved) else {
                    gameplay?.showBanner(V("Incompatible world. Progress preserved."));return
                }
                gameplay?.showBanner(V("Journey restored"))
            } else {
                guard player != nil else {return}
                let bytes=try JSONSerialization.data(withJSONObject:checkpoint(),options:[.sortedKeys])
                try FileManager.default.createDirectory(at:file.deletingLastPathComponent(),withIntermediateDirectories:true)
                if let old=try? Data(contentsOf:file) {try old.write(to:file.appendingPathExtension("previous"),options:.atomic)}
                try bytes.write(to:file,options:.atomic);gameplay?.showBanner(V("Journey saved · F6 to load"))
            }
        } catch {gameplay?.showBanner(V("Could not save. Check available space."))}
    }
}
