import AppKit

extension NativeStudioDelegate {
    @objc func newAdventure24() {
        guard !isProcessing,viewport?.playMode==false else {return}
        let alert=NSAlert()
        alert.messageText=V("Create Expedition")
        alert.informativeText=V("Generate islands and an underground bell court. Test the entire route and save system before opening.")
        let v=NSView(frame:NSRect(x:0,y:0,width:440,height:142))
        func row(_ title:String,_ control:NSControl,_ y:Int,_ width:Int=352) {
            let label=NSTextField(labelWithString:title)
            label.frame=NSRect(x:0,y:y+3,width:78,height:20);v.addSubview(label)
            control.frame=NSRect(x:80,y:y,width:width,height:26);v.addSubview(control)
        }
        let intent=NSTextField(string:V("Find the island seals and awaken the bell court."))
        let seed=NSTextField(string:String(Int.random(in:1...999999)))
        let style=NSPopUpButton(),size=NSPopUpButton()
        style.addItems(withTitles:[V("From brief"),V("Ocean · Day"),V("Maples · Dusk"),V("Stars · Night")])
        size.addItems(withTitles:[V("Standard · 2 of 3"),V("Short · 1 of 2"),V("Long · 3 of 4")])
        row(V("Brief"),intent,108);row(V("Landscape"),style,74);row(V("Scale"),size,40);row(V("Seed"),seed,6)
        alert.accessoryView=v
        alert.addButton(withTitle:V("Choose Folder…"));alert.addButton(withTitle:V("Cancel"))
        alert.window.initialFirstResponder=intent
        guard alert.runModal() == .alertFirstButtonReturn else {return}
        guard let value=Int(seed.stringValue),(0...2147483647).contains(value) else {showError(V("Enter a whole seed from 0 to 2147483647"));return}
        let panel=NSSavePanel()
        panel.title=V("New Expedition");panel.nameFieldStringValue="Tidal Isles "+String(value)
        guard panel.runModal() == .OK,let url=panel.url else {return}
        let i=size.indexOfSelectedItem
        var args:[String:Any]=["directory":url.path,"brief":intent.stringValue,"seed":value,
                               "radius_m":[64,42,88][i],"shrines":[3,2,4][i],"required":[2,1,3][i]]
        if style.indexOfSelectedItem>0 {args["style"]=["","tide","autumn","moon"][style.indexOfSelectedItem]}
        runBackground("adventure.create",args,activity:V("Building terrain and testing the journey")) { studio,result in
            let proof=result["proof"] as? [String:Any]
            if studio.openProject(at:url.path) {
                studio.notify(V("Passed · {0} cells · {1} m traveled", jsonInt(result["cells"]), Int(jsonFloat(proof?["distance_m"]))))
            }
        }
    }

    @objc func rehearse24() {
        guard !isProcessing,viewport?.playMode==false else {return}
        if story25 != nil { verifyAll25();return }
        let base=revision,project=projectPath
        runBackground("adventure.verify",[:],activity:V("Testing route and saves")) { studio,result in
            guard studio.revision==base,studio.projectPath==project else {studio.showError(V("Project changed during verification. Test again."));return}
            let alert=NSAlert()
            alert.messageText=V("Passed · {0} m", Int(jsonFloat(result["distance_m"])))
            let nodes=(studio.doc["adventure"] as? [String:Any])?["nodes"] as? [String:[String:Any]] ?? [:]
            let path=(result["order"] as? [String] ?? []).map{jsonStr(nodes[$0]?["name"],$0)}
            alert.informativeText=path.joined(separator:" → ")+V("\n{0} actions · {1} checks", jsonInt(result["actions"]), jsonInt(result["assertions"]))
            alert.addButton(withTitle:V("Done"));alert.addButton(withTitle:V("Show Evidence"))
            if alert.runModal() == .alertSecondButtonReturn,let path=result["report"] as? String {
                NSWorkspace.shared.activateFileViewerSelecting([URL(fileURLWithPath:path)])
            }
        }
    }

    @objc func selectFloor24() {
        guard let mv=viewport,!isProcessing,!mv.playMode else {return}
        guard !inspectorDirty else {showError(V("Save or discard edits first"));return}
        guard let root=mv.sim.journeySource else {showError(V("No connected floors"));return}
        let levels=Set((root["entities"] as? [[String:Any]] ?? []).filter{jsonStr($0["kind"])=="blank_ground"}.map{jsonInt($0["layer"])}).sorted(by:>)
        let prompt=NSAlert(),list=NSPopUpButton(frame:NSRect(x:0,y:0,width:285,height:28),pullsDown:false)
        prompt.messageText=V("Edit Floor")
        prompt.informativeText=V("Changes the editor view only. Play starts at spawn.")
        for k in levels {
            if let regions=atlas30?["regions"] as? [[String:Any]],let region=regions.first(where:{jsonInt($0["id"])==k}) {
                list.addItem(withTitle:jsonStr(region["name"])+"  ·  "+String(k));continue
            }
            list.addItem(withTitle:k==0 ? V("Surface  ·  0") : (k<0 ? V("Below") : V("Above"))+"  ·  \(k)")
        }
        if let i=levels.firstIndex(of:mv.sim.floor24) {list.selectItem(at:i)}
        prompt.accessoryView=list
        prompt.addButton(withTitle:V("Switch"));prompt.addButton(withTitle:V("Cancel"))
        guard prompt.runModal() == .alertFirstButtonReturn,list.indexOfSelectedItem>=0 else {return}
        switchFloor24(levels[list.indexOfSelectedItem])
    }

    func switchFloor24(_ level:Int) {
        guard let mv=viewport,mv.sim.known24(level),!mv.playMode else {return}
        if landscape.active {showTab(0)}
        selectedIds=[];mv.editFloor24=level
        mv.loadScene(path:scenePath,playMode:false)
        notify(V("Floor {0} · {1} objects", level, allEntities.count))
    }

    @objc func snap24() {
        guard selectedIds.count==2,let a=entityIndex[selectedIds[0]],let b=entityIndex[selectedIds[1]],
              !isProcessing,viewport?.playMode==false else {showError(V("Select two models with sockets"));return}
        let ids=selectedIds
        let alert=NSAlert()
        alert.messageText=V("Align Model Sockets")
        alert.informativeText=V("Move the first model to the second. Preview the displacement before applying.")
        let view=NSView(frame:NSRect(x:0,y:0,width:380,height:76))
        var choices=[NSPopUpButton]()
        for (i,e) in [a,b].enumerated() {
            guard let sockets=(e["module"] as? [String:Any])?["sockets_m"] as? [[NSNumber]],!sockets.isEmpty else {
                showError(V("Missing sockets"));return
            }
            let box=NSPopUpButton(frame:NSRect(x:0,y:40-36*i,width:380,height:28),pullsDown:false)
            for k in sockets.indices {box.addItem(withTitle:"\(ids[i])  ·  \(k)    \(sockets[k])")}
            view.addSubview(box);choices.append(box)
        }
        alert.accessoryView=view;alert.addButton(withTitle:V("Calculate Offset"));alert.addButton(withTitle:V("Cancel"))
        guard alert.runModal() == .alertFirstButtonReturn,
              let payload=result(api("model.snap",["moving":ids[0],"target":ids[1],"moving_socket":choices[0].indexOfSelectedItem,
                                                    "target_socket":choices[1].indexOfSelectedItem])),
              let ops=payload["operations"] as? [[String:Any]] else {return}
        let confirm=NSAlert()
        confirm.messageText=V("Align {0}", ids[0])
        confirm.informativeText=V("World offset (m)   ")+((payload["delta_m"] as? [NSNumber]) ?? []).map{String(format:"%.3f",$0.doubleValue)}.joined(separator:"   /   ")
        confirm.addButton(withTitle:V("Apply"));confirm.addButton(withTitle:V("Cancel"))
        if confirm.runModal() == .alertFirstButtonReturn {
            _=apply(ops,message:V("Sockets aligned"),select:ids,base:jsonInt(payload["base_revision"]))
        }
    }
}
