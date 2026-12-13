import Foundation
import simd

@main struct VenusMain {
    static let version = "Venus journey save probe"
    static func main() throws {
        let args=CommandLine.arguments
        let path=args[1],plan=args[2],dir=URL(fileURLWithPath:args[3])
        let root=readJSONDict(path)!
        let sim=NativeGameSim()
        sim.load(doc:root)
        let slot=sim.saveURL.resolvingSymlinksInPath()
        precondition(slot.path.hasPrefix(dir.resolvingSymlinksInPath().path+"/"))
        let steps=(readFlatJSON(plan)!["route"] as! [String:Any])["actions"] as! [[String:Any]]
        let split=steps.firstIndex{jsonStr($0["entity"])=="heart"}!
        let seals = Set(steps.prefix(split).map { jsonStr($0["entity"]) }.filter { $0.hasPrefix("seal") })
        precondition(!seals.isEmpty)
        func drive(_ step:[String:Any]) {
            if jsonStr(step["type"])=="traverse" {
                let r=sim.traverse(step,tick:{sim.stepPhysicsTick()})
                precondition(jsonBool(r["ok"],false),stringifyJSON(r))
            }
        }
        if args[4]=="write" {
            for action in steps.prefix(split) {drive(action)}
            precondition(sim.floor24 == -1 && sim.world.entities["gate"]==nil)
            precondition(sim.world.entities["light.rune"]!.visible)
            sim.checkpointCommand(load:false)
            sim.stepPhysicsTick()
            sim.checkpointCommand(load:false)
            precondition(readFlatJSON(slot.appendingPathExtension("previous").path) != nil)
            print(stringifyJSON(["file":slot.lastPathComponent,"floor":sim.floor24,"written":true,"ticks":sim.totalTicks]))
        } else {
            precondition(sim.floor24==0 && sim.world.entities["heart"]==nil)
            let first=sim.player!.position
            var wrong=readFlatJSON(slot.path)!
            wrong["surface_layer"]=31
            precondition(!sim.restore(wrong) && sim.floor24==0 && sim.player!.position==first)
            wrong=readFlatJSON(slot.path)!
            wrong["layer_states"]=["0":["delta":["nonexistent":["visible":false]]]]
            precondition(!sim.restore(wrong) && sim.floor24==0 && sim.player!.position==first)
            sim.checkpointCommand(load:true)
            precondition(sim.floor24 == -1 && sim.world.entities["light.rune"]!.visible)
            precondition(sim.world.entities["tower"]==nil && sim.player!.position.y < -15)
            precondition(jsonInt(sim.gameplay!.variables["tones"]) == seals.count)
            let saved=sim.totalTicks
            for action in steps.suffix(from:split) {drive(action)}
            precondition(sim.floor24==0 && sim.world.entities["heart"]==nil)
            for seal in seals {
                precondition(sim.world.entities["light."+seal]?.visible == true)
            }
            precondition(sim.gameplay!.gameStatus=="won")
            print(stringifyJSON(["file":slot.lastPathComponent,"restoredTicks":saved,"crossProcess":true,"won":true,
                                 "badSavesRejected":2,"passages":sim.passageLog,"floor":sim.floor24]))
        }
    }
}
