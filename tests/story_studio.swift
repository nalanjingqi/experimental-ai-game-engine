import AppKit
import Foundation

// Run the real Studio delegate, F5 and F6 against a private copy of the game.
// This executable replaces only the main entry point.
@main struct VenusMain {
    static let version="Venus Studio 2.5 story probe"
    static func verify(_ ok:Bool,_ detail:String="",line:Int=#line) {
        if !ok {fputs("Studio story test failed at line \(line) \(detail)\n",stderr);exit(1)}
    }
    static func main() throws {
        let args=CommandLine.arguments
        if args[4]=="editor" {editor(args);return}
        let sim=NativeGameSim()
        var root=readJSONDict(args[1])!
        if args[4]=="transition" {
            // Put rain on a surface choice to reach F5 while the front is still
            // moving. Walking from the gallery to the exit normally takes >4s.
            var graph=root["adventure"] as! [String:Any]
            var spec=graph["story"] as! [String:Any]
            var steps=spec["steps"] as! [[String:Any]]
            steps[0]["weather"]="rain"
            spec["steps"]=steps;graph["story"]=spec
            graph["story_key"]="test-rain-front";root["adventure"]=graph
        }
        sim.load(doc:root)
        let actions=readFlatJSON(args[2])!["actions"] as! [[String:Any]]
        let split=actions.firstIndex{jsonStr($0["entity"])=="heart"}!+1
        let file=sim.saveURL.resolvingSymlinksInPath()
        verify(file.path.hasPrefix(URL(fileURLWithPath:args[3]).resolvingSymlinksInPath().path+"/"))
        func traverse(_ a:[String:Any]) {
            guard jsonStr(a["type"])=="traverse" else {return}
            let r=sim.traverse(a,tick:{sim.stepPhysicsTick()})
            verify(jsonBool(r["ok"],false),stringifyJSON(r))
        }
        func goals()->Set<String> {Set(IslandMap24(sim)!.markers.filter{$0.value.goal}.map{$0.key})}
        verify(goals()==["seal1"])
        if args[4]=="transition" {
            for a in actions {
                traverse(a)
                if jsonStr(a["entity"])=="seal1" {break}
            }
            for _ in 0..<99 {sim.stepPhysicsTick()}
            let mid=sim.world.rain.stateAt(sim.world.wind.timeS)
            verify(mid.x>0 && mid.x<0.78)
            sim.checkpointCommand(load:false)
            for _ in 0..<88 {sim.stepPhysicsTick()}
            verify(sim.world.rain.rate>mid.x)
            sim.checkpointCommand(load:true)
            verify(sim.world.rain.stateAt(sim.world.wind.timeS)==mid)
            print(stringifyJSON(["restored":true,"partial_rate":Double(mid.x),"wood":Double(mid.y),"mud":Double(mid.z)]))
            return
        }
        if args[4]=="write" {
            for a in actions.prefix(split) {
                traverse(a)
                if jsonStr(a["entity"])=="gate" {verify(goals()==["rune","heart"])}
            }
            verify(sim.floor24 == -1 && goals()==["exit"] && sim.world.rain.rate==0)
            sim.checkpointCommand(load:false)
            verify(readFlatJSON(file.path) != nil)
            print(stringifyJSON(["saved":sim.totalTicks,"file":file.lastPathComponent]))
            return
        }
        let saved=readFlatJSON(file.path)!
        var badCount=0
        func reject(_ d:[String:Any]) {
            let p=sim.player!.position
            verify(!sim.restore(d) && sim.floor24==0 && sim.player!.position==p && goals()==["seal1"])
            badCount+=1
        }
        var bad=saved
        bad["world"]="another-world"
        reject(bad)
        bad=saved;bad["story_trace"]=Array((saved["story_trace"] as! [[String:Any]]).reversed());reject(bad)
        var variables=saved["vars"] as! [String:Any]
        variables["q_dawn"]=1
        bad=saved;bad["vars"]=variables;reject(bad)
        bad=saved;bad["fired"]=[String:Int]();reject(bad)
        bad=saved;bad["status"]="won";reject(bad)
        sim.checkpointCommand(load:true)
        let start=sim.totalTicks
        verify(start==jsonInt(saved["ticks"]) && sim.floor24 == -1 && goals()==["exit"])
        verify(sim.world.entities["light.heart"]!.visible && sim.world.rain.rate==0)
        let graph=sim.world.doc["adventure"] as! [String:Any]
        let xz=(graph["nodes"] as! [String:[String:Any]])["rune"]!["xz"]!
        // Deliberately try to take both mutually exclusive choices.
        traverse(["type":"traverse","mode":"interact","entity":"rune","xz":xz])
        verify(jsonInt(sim.gameplay!.variables["q_dawn"])==0 && goals()==["exit"])
        for step in actions.suffix(from:split) {
            traverse(step)
            if jsonStr(step["entity"])=="exit" {
                verify(goals()==["seal3"])
                for _ in 0..<99 {sim.stepPhysicsTick()}
                let before=sim.world.rain.stateAt(sim.world.wind.timeS)
                verify(before.x>0.77)
                sim.checkpointCommand(load:false)
                for _ in 0..<88 {sim.stepPhysicsTick()}
                sim.checkpointCommand(load:true)
                verify(sim.world.rain.stateAt(sim.world.wind.timeS)==before)
            }
        }
        verify(sim.gameplay!.gameStatus=="won" && goals().isEmpty && sim.world.rain.rate>0.77)
        verify(sim.gameplay!.storyTrace25.count==4 && sim.passageLog.count==2)
        print(stringifyJSON(["read":start,"file":file.lastPathComponent,"won":true,"conflicts_rejected":badCount,
              "rain_restore_exact":true,"rain":sim.world.rain.describe(),"exclusive":true,
              "steps":sim.gameplay!.storyTrace25,"passages":sim.passageLog]))
    }

    static func editor(_ args:[String]) {
        let app=NSApplication.shared
        let controller=NativeStudioDelegate(projectOrScene:args[1],smokeOut:nil)
        app.setActivationPolicy(.regular);app.delegate=controller
        let timer=Timer.scheduledTimer(withTimeInterval:1.5,repeats:true) { timer in
            guard let view=controller.viewport,!controller.isProcessing else {return}
            timer.invalidate()
            var checks=[String:Bool]()
            let items=NSApp.mainMenu?.items.flatMap{$0.submenu?.items.map{$0.title} ?? []} ?? []
            for name in ["New Branching Story…","Inspect Quests and Endings…","Edit Story Endings…","Verify Adventure…","Change Floor…","Align Model Sockets…"] {
                checks[name]=items.contains(name)
            }
            checks["schema"]=(controller.story25?["steps"] as? [[String:Any]])?.count==6
            let res=controller.api("story.inspect",[:])["result"] as? [String:Any]
            checks["inspect"]=(res?["endings"] as? [[String:Any]])?.count==2
            checks["surface"]=view.sim.floor24==0 && controller.entityIndex["rune"]==nil
            controller.switchFloor24(-1)
            checks["gallery"]=view.sim.floor24 == -1 && controller.entityIndex["gate"]==nil && controller.story25 != nil
            checks["metal"]=view.renderer.renderOffscreenPNG(world:view.sim.world,camera:view.activeCamera(),width:960,height:540,outputPNG:args[2]+"/studio.png")
            let rev=controller.revision
            checks["apply"]=controller.apply([["op":"add_primitive","shape":"box","id":"probe","at_xyz":[3,-16,3]]],message:"Temporary Edit")
            controller.onUndo()
            checks["undo"]=controller.revision==rev+2 && controller.entityIndex["probe"]==nil
            controller.onRedo()
            checks["redo"]=controller.revision==rev+3 && controller.entityIndex["probe"] != nil
            controller.switchFloor24(0)
            checks["isolation"]=controller.entityIndex["probe"]==nil && controller.story25 != nil
            let result=stringifyJSON(["ok":checks.values.allSatisfy{$0},"checks":checks] as [String:Any])
            try! result.write(toFile:args[2]+"/studio.json",atomically:true,encoding:.utf8)
            app.terminate(nil)
        }
        withExtendedLifetime((controller,timer)) {app.run()}
    }
}
