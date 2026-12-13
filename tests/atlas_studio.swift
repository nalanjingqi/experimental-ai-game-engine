import AppKit
import Foundation
import simd

// Same runtime and Studio delegate as the shipping executable. The Python
// harness provides a temporary project, settings and checkpoint directory.
@main struct VenusMain {
    static let version="VenusNative 3.0.0 test"
    static func verify(_ ok:Bool,_ detail:String="",line:Int=#line) {
        if !ok {fputs("atlas test failed at line \(line) \(detail)\n",stderr);exit(1)}
    }
    static func main() throws {
        let a=CommandLine.arguments
        if a[4]=="editor" {editor(a);return}
        let sim=NativeGameSim()
        guard let root=readJSONDict(a[1]) else {exit(2)}
        sim.load(doc:root)
        let actions=readFlatJSON(a[2])!["actions"] as! [[String:Any]]
        let file=sim.saveURL.resolvingSymlinksInPath()
        verify(file.path.hasPrefix(URL(fileURLWithPath:a[3]).resolvingSymlinksInPath().path+"/"))
        guard let bank=sim.regionBank30 else {exit(3)}
        let stations=actions.enumerated().filter{$0.element["entity"] != nil}
        let mission=stations.first{["frost","ember"].contains(jsonStr($0.element["entity"]))}!
        let split=mission.offset+1
        let gate=stations.first{["east","west"].contains(jsonStr($0.element["entity"]))}!
        let dst=jsonStr(gate.element["entity"])=="east" ? 2 : 1
        func play(_ action:[String:Any]) {
            guard jsonStr(action["type"])=="traverse" else {return}
            let r=sim.traverse(action,tick:{sim.stepPhysicsTick()})
            verify(jsonBool(r["ok"],false),stringifyJSON(r))
        }
        func goals()->Set<String> {Set(IslandMap24(sim)!.markers.filter{$0.value.goal}.map{$0.key})}
        verify(goals()==["chart"])
        verify(sim.known24(1) && sim.known24(2) && !sim.known24(4))
        verify(sim.world.entities["frost"]==nil && sim.world.entities["ember"]==nil)
        if a[4]=="write" {
            var invalid=sim.checkpoint()
            invalid["surface_layer"]=dst;invalid["delta"]=[String:Any]()
            verify(!sim.restore(invalid))
            let tufts=sim.world.entities["land.0"]!.drawItems.filter{$0.nodeName=="RegionalFlora"}.reduce(0){$0+$1.instances.count}
            verify(tufts>500)
            for action in actions.prefix(split) {
                play(action)
                if jsonStr(action["entity"])=="chart" {verify(goals()==["east","west"])}
            }
            verify(sim.floor24==dst && sim.world.entities["chart"]==nil)
            sim.checkpointCommand(load:false)
            verify(readFlatJSON(file.path) != nil)
            print(stringifyJSON(["saved":sim.totalTicks,"file":file.path,"tufts":tufts,"stats":bank.stats]))
            return
        }
        if a[4]=="broken" {
            for step in actions.prefix(gate.offset) {play(step)}
            let result=sim.traverse(gate.element,tick:{sim.stepPhysicsTick()})
            verify(sim.floor24==0 && sim.passageLog.isEmpty && sim.world.entities["chart"] != nil)
            verify(jsonInt(bank.stats["failed_reads"])>=1 && jsonInt(bank.stats["published"])==1)
            verify(jsonInt(sim.gameplay!.variables["q_map"])==1)
            verify(!sim.restore(readFlatJSON(file.path)!))
            verify(sim.floor24==0 && sim.world.entities["port.beam.0"] != nil)
            print(stringifyJSON(["preserved":true,"stats":bank.stats,"interaction":result]))
            return
        }
        let saved=readFlatJSON(file.path)!
        var bad=saved
        bad["world"]="old"
        verify(!sim.restore(bad))
        bad=saved;bad["delta"]=["bogus":["visible":false]]
        verify(!sim.restore(bad))
        bad=saved;bad["story_trace"]=[]
        verify(!sim.restore(bad))
        verify(sim.floor24==0 && goals()==["chart"])
        sim.checkpointCommand(load:true)
        let start=sim.totalTicks
        verify(start==jsonInt(saved["ticks"]) && sim.floor24==dst && sim.passageLog.count==1)
        verify(sim.world.entities["light."+jsonStr(mission.element["entity"])]?.visible==true)
        for action in actions.dropFirst(split) {play(action)}
        verify(sim.gameplay!.gameStatus=="won" && goals().isEmpty && sim.floor24==0 && sim.passageLog.count==4)
        print(stringifyJSON(["read":start,"file":file.path,"won":true,"passages":sim.passageLog,"stats":bank.stats]))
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
            for name in ["New Multi-Region World…","Edit Region Map…","Export Region Blueprint…","Inspect Quests and Endings…","Edit Story Endings…","Verify Adventure…"] {
                checks[name]=items.contains(name)
            }
            let res=controller.api("atlas.inspect",[:])["result"] as? [String:Any]
            checks["inspect"]=(res?["endings"] as? [[String:Any]])?.count==3
            let canvas=AtlasCanvas30(frame:NSRect(x:0,y:0,width:510,height:390))
            let window=NSWindow(contentRect:canvas.frame,styleMask:[.borderless],backing:.buffered,defer:false)
            window.contentView=canvas
            canvas.load(controller.atlas30!,0)
            func event(_ type:NSEvent.EventType,_ point:Vec2)->NSEvent {
                NSEvent.mouseEvent(with:type,location:canvas.convert(canvas.screen(point),to:nil),
                   modifierFlags:[],timestamp:Date.timeIntervalSinceReferenceDate,windowNumber:window.windowNumber,
                   context:nil,eventNumber:0,clickCount:1,pressure:1)!
            }
            let east=canvas.sites["east"]!.point
            let goal=east+Vec2(3,4)
            canvas.mouseDown(with:event(.leftMouseDown,east))
            canvas.mouseDragged(with:event(.leftMouseDragged,goal))
            canvas.mouseUp(with:event(.leftMouseUp,goal))
            checks["drag"]=canvas.sites["east"]!.point==goal && canvas.changes["moves"] != nil
            let hub=(canvas.sites["port"]!.point+canvas.sites["chart"]!.point)*0.5
            canvas.rightMouseDown(with:event(.rightMouseDown,hub))
            checks["insert"]=canvas.roads[0].via.count==1 && canvas.changes["curves"] != nil
            canvas.rightMouseDown(with:event(.rightMouseDown,hub))
            checks["delete"]=canvas.roads[0].via.isEmpty && canvas.changes["curves"]==nil
            canvas.activeZone=2
            checks["layers"]=canvas.changes["moves"] != nil
            canvas.reset()
            checks["reset"]=canvas.changes.isEmpty && canvas.sites["east"]!.point==east
            canvas.activeZone=0
            if let bitmap=canvas.bitmapImageRepForCachingDisplay(in:canvas.bounds) {
                canvas.cacheDisplay(in:canvas.bounds,to:bitmap)
                try! bitmap.representation(using:.png,properties:[:])!.write(to:URL(fileURLWithPath:args[2]+"/map.png"))
            }
            let regionDoc=view.sim.journeySource!
            var count=0
            var maxError:Float=0
            let grounds=(regionDoc["entities"] as! [[String:Any]]).filter{jsonStr($0["kind"])=="blank_ground"}
            for row in grounds {
                let spec=row["terrain"] as! [String:Any]
                let program=TerrainProgram30(spec)
                for x in -64...64 {for z in -64...64 {
                    let u=Float(x*2),v=Float(z*2)
                    maxError=max(maxError,abs(TerrainMath.heightAt(spec,u,v)-program.sample(u,v)));count+=1
                }}
            }
            checks["terrain"]=maxError==0 && count==3*129*129
            controller.switchFloor24(2)
            checks["snow"]=view.sim.floor24==2 && controller.entityIndex["frost"] != nil && controller.entityIndex["chart"]==nil
            checks["metal"]=view.renderer.renderOffscreenPNG(world:view.sim.world,camera:view.activeCamera(),width:960,height:540,outputPNG:args[2]+"/studio.png")
            let rev=controller.revision
            checks["apply"]=controller.apply([["op":"add_primitive","shape":"box","id":"probe","at_xyz":[3,0,3]]],message:"Temporary Edit")
            controller.onUndo()
            checks["undo"]=controller.revision==rev+2 && controller.entityIndex["probe"]==nil
            controller.onRedo()
            checks["redo"]=controller.revision==rev+3 && controller.entityIndex["probe"] != nil
            controller.switchFloor24(1)
            checks["isolation"]=controller.entityIndex["probe"]==nil && controller.entityIndex["ember"] != nil
            let result=stringifyJSON(["ok":checks.values.allSatisfy{$0},"checks":checks,"samples":count,"max_height_error":maxError] as [String:Any])
            try! result.write(toFile:args[2]+"/studio.json",atomically:true,encoding:.utf8)
            withExtendedLifetime(window) {app.terminate(nil)}
        }
        withExtendedLifetime((controller,timer)) {app.run()}
    }
}
