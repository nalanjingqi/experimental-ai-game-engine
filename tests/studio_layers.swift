import AppKit
import Foundation

// Launch a disposable project in the actual editor delegate. Never run against
// a user's original. The companion Python harness supplies an isolated copy.
@main struct VenusMain {
    static let version="Venus Studio 2.4 floor check"
    static func main() {
        let app=NSApplication.shared
        let args=CommandLine.arguments
        let controller=NativeStudioDelegate(projectOrScene:args[1],smokeOut:nil)
        app.setActivationPolicy(.regular);app.delegate=controller
        let timer=Timer.scheduledTimer(withTimeInterval:1.5,repeats:true) { timer in
            guard let view=controller.viewport,!controller.isProcessing else {return}
            timer.invalidate()
            var result=[String:Bool]()
            func check(_ key:String,_ value:Bool) {result[key]=value}
            let items=NSApp.mainMenu?.items.flatMap{$0.submenu?.items.map{$0.title} ?? []} ?? []
            check("menus",["New Expedition…","Verify Adventure…","Change Floor…","Align Model Sockets…"].allSatisfy{items.contains($0)})
            check("surface",view.sim.floor24==0 && controller.entityIndex["tower"] != nil && controller.entityIndex["rune"]==nil)
            controller.switchFloor24(-1)
            check("cave",view.sim.floor24 == -1 && controller.entityIndex["tower"]==nil && controller.entityIndex["rune"] != nil)
            check("camera",view.sim.world.cameras.contains{$0.id=="view.vault"} && !view.sim.world.cameras.contains{$0.id=="view.port"})
            func picture(_ floor:String) {
                let path=args[2]+"/"+floor+".png"
                check(floor+"_metal",view.renderer.renderOffscreenPNG(world:view.sim.world,camera:view.activeCamera(),width:1120,height:630,outputPNG:path))
            }
            picture("below")
            let base=controller.revision
            let op:[String:Any]=["op":"add_primitive","shape":"box","id":"probe.edit","at_xyz":[4,-16,4],"size_m":[1,2,1]]
            check("patch",controller.apply([op],message:"Test",select:["probe.edit"]))
            check("layer_preserved",view.sim.floor24 == -1 && jsonInt(controller.entityIndex["probe.edit"]?["layer"]) == -1)
            controller.onUndo()
            check("undo",controller.revision==base+2 && view.sim.floor24 == -1 && controller.entityIndex["probe.edit"]==nil)
            controller.onRedo()
            check("redo",controller.revision==base+3 && view.sim.floor24 == -1 && controller.entityIndex["probe.edit"] != nil)
            controller.switchFloor24(0)
            check("isolation",view.sim.floor24==0 && controller.entityIndex["probe.edit"]==nil)
            picture("above")
            let json=stringifyJSON(["ok":result.values.allSatisfy{$0},"checks":result] as [String:Any])
            try! json.write(toFile:args[2]+"/report.json",atomically:true,encoding:.utf8)
            print(json)
            app.terminate(nil)
        }
        withExtendedLifetime((controller,timer)) {app.run()}
    }
}
