import Foundation
import simd

// Independent entrypoint linked to the production Swift source files.
// No UI, no access to a user's regular save slots.
@main
struct VenusMain {
    static let version = "Venus B5 checkpoint probe"
    static func main() throws {
        let folder=URL(fileURLWithPath:CommandLine.arguments[1]).resolvingSymlinksInPath()
        func newSim(_ name:String)->NativeGameSim {
            let sim=NativeGameSim()
            sim.load(doc:readFlatJSON(folder.appendingPathComponent(name+".json").path)!)
            return sim
        }
        let top=newSim("surface")
        let lower=newSim("cave")
        let topURL=top.saveURL.resolvingSymlinksInPath(), caveURL=lower.saveURL.resolvingSymlinksInPath()
        // Run actual F5/F6 commands only when Foundation acknowledges our disposable home.
        let isolated=[topURL,caveURL].allSatisfy{$0.path.hasPrefix(folder.path+"/")}
        func file(_ key:String)->URL {folder.appendingPathComponent(key+".save.json")}
        if CommandLine.arguments[2]=="write" {
            for (name,sim) in [("surface",top),("cave",lower)] {
                sim.player!.position.x+=2
                for _ in 0..<6 {sim.stepPhysicsTick()}
                let data=try JSONSerialization.data(withJSONObject:sim.checkpoint(),options:[.sortedKeys])
                try data.write(to:file(name),options:.atomic)
                if isolated {sim.checkpointCommand(load:false)}
            }
            print(stringifyJSON(["isolated_home":isolated,"surface_key":top.saveKey,"cave_key":lower.saveKey,
                                 "slots_distinct":topURL != caveURL] as [String:Any]))
            return
        }
        let a=readFlatJSON(file("surface").path)!, b=readFlatJSON(file("cave").path)!
        func check(_ target:String,_ payload:[String:Any])->[String:Any] {
            let receiver=newSim(target)
            let initial=receiver.player!.position
            let accepted=receiver.restore(payload)
            let final=receiver.player!.position
            return ["accepted":accepted,"before":v3Array(initial),"after":v3Array(final),
                    "unchanged":initial==final]
        }
        var legacy=a
        legacy.removeValue(forKey:"surface_layer")
        legacy.removeValue(forKey:"layer")
        var forged=b
        forged["world"]=a["world"]
        var report:[String:Any]=[
            "isolated_home":isolated,"slots_distinct":topURL != caveURL,
            "surface_key":top.saveKey,"cave_key":lower.saveKey,
            "surface_layer":a["surface_layer"] ?? NSNull(),"cave_layer":b["surface_layer"] ?? NSNull(),
            "same_surface":check("surface",a),"same_cave":check("cave",b),
            "legacy_surface":check("surface",legacy),"legacy_to_cave":check("cave",legacy),
            "surface_to_cave":check("cave",a),"cave_to_surface":check("surface",b),
            "retagged_cave_to_surface":check("surface",forged)]
        if isolated {
            top.checkpointCommand(load:true)
            lower.checkpointCommand(load:true)
            report["f6_surface"]=v3Array(top.player!.position)
            report["f6_cave"]=v3Array(lower.player!.position)
        }
        print(stringifyJSON(report))
    }
}
