import Foundation
import simd

// Legacy projects may contain overlapping reference strata. Only an explicit
// passage network opts in to isolation and a shared journey save.
func connected24(_ source:[String:Any]) -> Bool {
    !(source["passages"] as? [[String:Any]] ?? []).isEmpty
}
func layerView24(_ source:[String:Any],_ level:Int) -> [String:Any] {
    guard connected24(source) else {return source}
    var doc=source
    doc["surface_layer"]=level
    for key in ["entities","soundscapes","sensors","weather_fronts","cameras"] {
        if let rows=source[key] as? [[String:Any]] {
            doc[key]=rows.filter {jsonInt($0["layer"])==level || (key=="entities" && jsonStr($0["kind"])=="player")}
        }
    }
    if let overrides=source["layer_environment"] as? [String:[String:Any]],let local=overrides[String(level)] {
        var env=source["environment"] as? [String:Any] ?? [:]
        env.merge(local){_,v in v};doc["environment"]=env
    }
    return doc
}

extension NativeGameSim {
    var floor24:Int {jsonInt(world.doc["surface_layer"])}
    func known24(_ layer:Int) -> Bool {
        guard let root=journeySource,(-32...32).contains(layer) else {return false}
        if let bank=regionBank30 {return bank.regions[layer] != nil}
        return (root["entities"] as? [[String:Any]] ?? []).contains {
            jsonStr($0["kind"])=="blank_ground" && jsonInt($0["layer"])==layer
        }
    }
    static let local24=["used","collected","inside","triggers","movers","delta"]
    func checkFloor24(_ layer:Int,_ saved:[String:Any]) -> Bool {
        guard let root=journeySource,known24(layer),
              let delta=saved["delta"] as? [String:[String:Any]] else {return false}
        let valid:Set<String>
        if let region=regionBank30?.regions[layer] {valid=region.ids}
        else {
            let rows=layerView24(root,layer)["entities"] as? [[String:Any]] ?? []
            valid=Set(rows.map {jsonStr($0["guid"],jsonStr($0["id"]))})
        }
        for (key,row) in delta {
            guard valid.contains(key) else {return false}
            for field in ["position","rotation"] where row[field] != nil {
                guard let v=row[field] as? [Double],v.count==3,v.allSatisfy({$0.isFinite && abs($0)<100000}) else {return false}
            }
        }
        return true
    }
    // Runs after the interaction rule resolves, outside physics and event loops.
    // The only position change is the authored landing point. It never counts as walking.
    func resolvePassage24(_ since:Int) {
        guard let root=journeySource,let gp=gameplay,gp.eventLog.count>since,
              let ev=gp.eventLog.dropFirst(since).last(where:{jsonStr($0["event"])=="on_interact"}),
              let gate=(root["passages"] as? [[String:Any]] ?? []).first(where:{
                  jsonStr($0["entity"])==jsonStr(ev["entity"]) && jsonInt($0["from_layer"])==floor24
              }) else {return}
        let target=jsonInt(gate["to_layer"],100),origin=floor24
        guard let requires=gate["requires"] as? [String],requires.allSatisfy({jsonFloat(gp.variables[$0])>=1}) else {
            gp.showBanner(jsonStr(gate["locked"],V("Passage locked")));return
        }
        guard target != origin,known24(target),
              let v=gate["landing"] as? [Double],v.count==3,v.allSatisfy({$0.isFinite && abs($0)<100000}) else {
            gp.showBanner(V("Invalid landing point"));return
        }
        var d=checkpoint(),states=layerStates
        states[String(origin)]=d.filter{Self.local24.contains($0.key)}
        let incoming=states.removeValue(forKey:String(target)) ?? ["delta":[String:Any]()]
        for k in Self.local24 {d[k]=incoming[k]}
        d["layer_states"]=states;d["surface_layer"]=target
        guard var actor=d["player"] as? [String:Any] else {return}
        actor["position"]=v;actor["spawn"]=v;actor["gliding"]=false;actor["velocity"]=[0,0,0]
        actor["heading"]=jsonFloat(gate["heading"]);d["player"]=actor
        let previous=world.stream.transitions
        let oldLog=passageLog
        guard let data=try? JSONSerialization.data(withJSONObject:d),
              let serial=try? JSONSerialization.jsonObject(with:data) as? [String:Any],restore(serial) else {
            gp.showBanner(V("Could not change levels. Position preserved."));return
        }
        journeyTransitions+=previous
        gameplay?.eventLog=gp.eventLog
        let label=jsonStr(gate["label"],V("Passage"))
        passageLog=Array(oldLog.suffix(255))
        passageLog.append(["entity":jsonStr(gate["entity"]),"from":origin,"to":target,"tick":totalTicks,"landing":v])
        gameplay?.showBanner(label)
    }
}
