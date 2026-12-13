import AppKit

extension NativeStudioDelegate {
    var story25:[String:Any]? {
        (doc["adventure"] as? [String:Any])?["story"] as? [String:Any]
    }
    func available25(_ needsStory:Bool=true)->Bool {
        guard !isProcessing,viewport?.playMode==false else {showError(V("Stop playing and wait for the task to finish"));return false}
        guard !inspectorDirty,!inspectorStale else {showError(V("Resolve inspector edits first"));return false}
        guard !needsStory || story25 != nil else {showError(V("Create or open a branching story in World"));return false}
        return true
    }
    @objc func newStory25() {
        guard available25(false) else {return}
        let alert=NSAlert()
        alert.messageText=V("New Branching Story")
        alert.informativeText=V("Design choices at a mountain station. Check dependencies, test each ending and verify saves.")
        let v=NSView(frame:NSRect(x:0,y:0,width:412,height:142))
        func field(_ text:String,_ control:NSControl,_ y:Int) {
            let label=NSTextField(labelWithString:text)
            label.frame=NSRect(x:0,y:y+3,width:72,height:20)
            control.frame=NSRect(x:74,y:y,width:334,height:26)
            v.addSubview(label);v.addSubview(control)
        }
        let brief=NSTextField(string:V("Choose who receives the last letter in an autumn valley."))
        let theme=NSPopUpButton(),arc=NSPopUpButton()
        theme.addItems(withTitles:[V("From brief"),V("Daylight"),V("Autumn"),V("Moonlight")])
        arc.addItems(withTitles:[V("Misty Ridge · 2 endings"),V("Mountain Letters · 3 endings")])
        let seed=NSTextField(string:String(Int.random(in:1...999999)))
        field(V("Brief"),brief,108);field(V("Story"),arc,74);field(V("Light"),theme,40);field(V("Seed"),seed,6)
        alert.accessoryView=v
        alert.addButton(withTitle:V("Choose Folder…"));alert.addButton(withTitle:V("Cancel"))
        alert.window.initialFirstResponder=brief
        guard alert.runModal() == .alertFirstButtonReturn else {return}
        guard let value=Int(seed.stringValue),(0...2147483647).contains(value) else {showError(V("Use an integer seed between 0 and 2147483647"));return}
        let panel=NSSavePanel(),short=arc.indexOfSelectedItem==0
        panel.title=V("New Story Project");panel.nameFieldStringValue=(short ? "Misty Ridge " : V("Mountain Letters "))+String(value)
        guard panel.runModal() == .OK,let url=panel.url else {return}
        var args:[String:Any]=["directory":url.path,"brief":brief.stringValue,"seed":value,"preset":short ? "letters" : "echoes"]
        let i=theme.indexOfSelectedItem
        if i>0 {args["style"]=["","tide","autumn","moon"][i]}
        runBackground("story.create",args,activity:V("Building valley and testing endings")) { studio,result in
            if studio.openProject(at:url.path) {studio.storyEvidence25(result)}
        }
    }
    func storyEvidence25(_ payload:[String:Any]) {
        guard let proofs=payload["proofs"] as? [[String:Any]],!proofs.isEmpty else {showError(V("Missing completion log"));return}
        let alert=NSAlert()
        alert.messageText=V("Tested {0} endings", proofs.count)
        alert.informativeText=proofs.map {
            jsonStr($0["title"])+"    "+String(format:V("%.1f m"),jsonFloat($0["distance_m"]))+"    "+String(jsonInt($0["actions"]))+V(" actions")
        }.joined(separator:"\n")
        alert.addButton(withTitle:V("Done"));alert.addButton(withTitle:V("Show Log"))
        if alert.runModal() == .alertSecondButtonReturn,let path=proofs.first?["report"] as? String {
            NSWorkspace.shared.open(URL(fileURLWithPath:path).deletingLastPathComponent().deletingLastPathComponent())
        }
    }
    func verifyAll25() {
        guard available25() else {return}
        let rev=revision
        runBackground("story.verify",[:],activity:V("Testing endings and saves")) { studio,payload in
            guard studio.revision==rev else {studio.showError(V("Project updated. Run verification again."));return}
            studio.storyEvidence25(payload)
        }
    }
    @objc func inspectStory25() {
        guard available25() else {return}
        runBackground("story.inspect",[:],activity:V("Checking dependencies and dead ends")) { studio,payload in
            let alert=NSAlert()
            let routes=payload["endings"] as? [[String:Any]] ?? []
            alert.messageText=V("{0} reachable endings · No dead ends", routes.count)
            let summary=V("{0} states / {1} transitions", jsonInt(payload["states"]), jsonInt(payload["transitions"]))
            alert.informativeText=summary+"\n\n"+routes.map { row in
                let route=(row["titles"] as? [String] ?? []).joined(separator:" → ")
                return jsonStr(row["title"])+V("   ·   Est. ")+String(format:V("%.1f m"),jsonFloat(row["estimated_walk_m"]))+"\n"+route
            }.joined(separator:"\n\n")
            alert.addButton(withTitle:V("Test All Endings"));alert.addButton(withTitle:V("Close"))
            if alert.runModal() == .alertFirstButtonReturn {studio.verifyAll25()}
        }
    }
    @objc func editStory25() {
        guard available25(),var spec=story25,var steps=spec["steps"] as? [[String:Any]] else {return}
        let indices=steps.indices.filter{steps[$0]["ending"] != nil}
        guard !indices.isEmpty else {return}
        let alert=NSAlert(),base=revision
        alert.messageText=V("Edit Ending Text")
        alert.informativeText=V("Test every ending before saving changes. You can undo the revision.")
        let v=NSView(frame:NSRect(x:0,y:0,width:465,height:indices.count*57))
        var fields=[NSTextField]()
        for (i,k) in indices.enumerated() {
            let label=NSTextField(labelWithString:jsonStr(steps[k]["title"]))
            let input=NSTextField(string:jsonStr(steps[k]["ending"]))
            let y=(indices.count-1-i)*57
            label.frame=NSRect(x:0,y:y+30,width:460,height:20)
            input.frame=NSRect(x:0,y:y+3,width:460,height:25)
            fields.append(input);v.addSubview(label);v.addSubview(input)
        }
        alert.accessoryView=v;alert.addButton(withTitle:V("Validate"));alert.addButton(withTitle:V("Cancel"))
        guard alert.runModal() == .alertFirstButtonReturn else {return}
        for (i,k) in indices.enumerated() {steps[k]["ending"]=fields[i].stringValue}
        spec["steps"]=steps
        let regional=atlas30 != nil
        var args:[String:Any]=["base_revision":base,"request_id":"story-"+UUID().uuidString,"dry_run":true]
        if regional {spec["gate"]=nil;args["atlas_changes"]=["story":spec]}
        else {args["story"]=spec}
        let method=regional ? "atlas.revise" : "story.revise"
        runBackground(method,args,activity:V("Test Endings")) { studio,preview in
            guard studio.available25(),studio.revision==base,let sha=preview["content_sha256"] as? String else {return}
            let confirm=NSAlert()
            confirm.messageText=V("All endings passed. Save text?")
            confirm.informativeText=fields.map{$0.stringValue}.joined(separator:"\n\n")
            confirm.addButton(withTitle:V("Save"));confirm.addButton(withTitle:V("Cancel"))
            guard confirm.runModal() == .alertFirstButtonReturn else {return}
            var commit=args;commit["dry_run"]=false;commit["expected_sha256"]=sha
            studio.runBackground(method,commit,activity:V("Checking and saving story")) { owner,receipt in
                if let view=owner.viewport,!view.playMode {
                    let camera=view.editorCam
                    view.loadScene(path:owner.scenePath,playMode:false)
                    view.setEditorCamera(camera)
                }
                owner.notify(V("Saved endings · rev {0}", jsonInt(receipt["revision"])))
            }
        }
    }
}
