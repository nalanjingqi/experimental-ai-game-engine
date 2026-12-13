import Foundation

// Mirror the compiler's monotone step predicates. This is presentation only.
// Interactions, rewards and endings are still decided by normal scene rules.
struct StoryGuide25 {
    let available:[String:String]
    let completed:Set<String>
    let gateOpen:Bool
    let finish:String
    let links:[[String:Any]]
    let locked:Set<String>

    init?(_ graph:[String:Any],_ variables:[String:Any]) {
        guard let story=graph["story"] as? [String:Any],let steps=story["steps"] as? [[String:Any]],
              let gate=story["gate"] as? [String] else {return nil}
        func on(_ id:String)->Bool {jsonFloat(variables["q_"+id])>=1}
        gateOpen=gate.allSatisfy(on)
        let gates = graph["atlas"]==nil ? [] : (graph["passages"] as? [[String:Any]] ?? [])
        links=gates
        locked=Set(gates.filter { row in
            !(row["requires"] as? [String] ?? []).allSatisfy { jsonFloat(variables[$0])>=1 }
        }.map { jsonStr($0["entity"]) })
        var active=[String:String](),done=Set<String>(),end=""
        for row in steps {
            let site=jsonStr(row["site"])
            if on(jsonStr(row["id"])) {
                done.insert(site)
                if row["ending"] != nil {end=jsonStr(row["title"])}
            } else if (row["requires"] as? [String] ?? []).allSatisfy(on) &&
                      !(row["excludes"] as? [String] ?? []).contains(where:on) {
                active[site]=jsonStr(row["title"])
            }
        }
        completed=done;available=active;finish=end
    }
    func targets(_ level:Int,_ nodes:[String:[String:Any]]) -> Set<String> {
        guard finish.isEmpty else {return []}
        var targets=Set<String>()
        for id in available.keys {
            let floor=jsonInt(nodes[id]?["layer"])
            if floor==level {targets.insert(id)}
            else if !links.isEmpty {
                // Only highlight open gates along shortest chains to other tasks.
                var hops=[floor:0]
                let open=links.filter{!locked.contains(jsonStr($0["entity"]))}
                for depth in 0..<6 where hops[level]==nil {
                    for gate in open {
                        let from=jsonInt(gate["from_layer"]),to=jsonInt(gate["to_layer"])
                        if hops[from]==nil && hops[to]==depth {hops[from]=depth+1}
                    }
                }
                if let distance=hops[level] {
                    for gate in open where jsonInt(gate["from_layer"])==level && hops[jsonInt(gate["to_layer"])]==distance-1 {
                        targets.insert(jsonStr(gate["entity"]))
                    }
                }
            }
            else if level == -1 {targets.insert("exit")}
            else if gateOpen {targets.insert("gate")}
        }
        return targets
    }
    func prompt(_ site:String,_ original:String)->String {
        if links.contains(where:{jsonStr($0["entity"])==site}) {
            return locked.contains(site) ? V("Locked ·")+" "+adventureLabel(original) : original
        }
        if site=="gate" {return gateOpen ? original : V("Gate closed · Follow the gold ring")}
        if site=="exit" {return original}
        if !finish.isEmpty {return V("Journey complete")}
        if let label=available[site] {return label}
        return completed.contains(site) ? V("Complete") : V("No quests here")
    }
}

extension NativeGameplayRuntime {
    var storySpec25:[String:Any]? {
        (world?.doc["adventure"] as? [String:Any])?["story"] as? [String:Any]
    }

    func recordStep25(_ id:String) {
        guard let w=world,let row=(storySpec25?["steps"] as? [[String:Any]])?.first(where:{jsonStr($0["id"])==id}) else {return}
        let at=w.wind.timeS
        storyTrace25.append(["id":id,"time_s":Double(at)])
        applyForecast25(row,at:at)
    }
    // Rebuild the surface rain timeline from the recorded choice times. Never
    // apply a surface front inside the gallery or reset wetness after F6.
    func applyForecast25(_ row:[String:Any],at time:Float) {
        guard let w=world,jsonInt(w.doc["surface_layer"])==0,
              let weather=row["weather"] as? String else {return}
        w.rain.sample(time)
        w.rain.configure(["weather":weather,"rain_intensity":0.78,"rain_transition_s":4])
    }
    func restoreTrace25(_ saved:[String:Any]) {
        guard let story=storySpec25,let rows=story["steps"] as? [[String:Any]] else {return}
        storyTrace25=saved["story_trace"] as? [[String:Any]] ?? []
        objectiveText=jsonStr(story["start"])
        for item in storyTrace25 {
            guard let step=rows.first(where:{jsonStr($0["id"])==jsonStr(item["id"])}) else {continue}
            applyForecast25(step,at:jsonFloat(item["time_s"]))
            objectiveText=jsonStr(step["hint"])
            if let text=step["ending"] as? String {statusMessage=text;showBanner(text,durationS:999)}
        }
    }
    func validateTrace25(_ saved:[String:Any])->Bool {
        guard let spec=storySpec25 else {return true}
        guard let rows=spec["steps"] as? [[String:Any]],let events=saved["story_trace"] as? [[String:Any]],
              events.count<=rows.count,let vars=saved["vars"] as? [String:Any],let fired=saved["fired"] as? [String:Int],
              let time=saved["time"] as? NSNumber,time.floatValue.isFinite,time.floatValue>=0 else {return false}
        var seen=Set<String>(),finished=false
        var previous:Float=0
        for item in events {
            let id=jsonStr(item["id"]),t=jsonFloat(item["time_s"],-1)
            guard t.isFinite,t>=previous,t<=time.floatValue,!finished,!seen.contains(id),
                  let step=rows.first(where:{jsonStr($0["id"])==id}),
                  (step["requires"] as? [String] ?? []).allSatisfy({seen.contains($0)}),
                  !(step["excludes"] as? [String] ?? []).contains(where:{seen.contains($0)}),
                  fired["story."+id]==1 else {return false}
            previous=t;seen.insert(id);finished=step["ending"] != nil
        }
        for row in rows {
            let id=jsonStr(row["id"])
            if jsonFloat(vars["q_"+id],-1) != (seen.contains(id) ? 1 : 0) {return false}
        }
        if jsonInt(saved["surface_layer"]) == -1 && !(spec["gate"] as? [String] ?? []).allSatisfy({seen.contains($0)}) {return false}
        if let graph=world?.doc["adventure"] as? [String:Any],graph["atlas"] != nil,
           let gates=graph["passages"] as? [[String:Any]] {
            var reachable:Set<Int>=[0]
            for _ in 0..<6 {
                for gate in gates where reachable.contains(jsonInt(gate["from_layer"])) {
                    if let needs=gate["requires"] as? [String],needs.allSatisfy({jsonFloat(vars[$0])==1}) {
                        reachable.insert(jsonInt(gate["to_layer"]))
                    }
                }
            }
            guard reachable.contains(jsonInt(saved["surface_layer"])),
                  let floors=saved["layer_states"] as? [String:Any],
                  floors.keys.allSatisfy({reachable.contains(Int($0) ?? -1)}) else {return false}
        }
        return fired.count==seen.count && jsonFloat(vars["letters"],-1)==Float(seen.count) &&
            jsonFloat(vars["finished"],-1)==(finished ? 1 : 0) && jsonStr(saved["status"])==(finished ? "won" : "playing")
    }
}
