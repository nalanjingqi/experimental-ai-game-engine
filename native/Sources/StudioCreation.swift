import AppKit

extension NativeStudioDelegate {
    @objc func showCreation() { creation.open() }
    @objc func upgradeWorld() {
        guard !isProcessing,viewport?.playMode == false else { return }
        let panel=NSSavePanel()
        panel.title=V("Copy as Partitioned World");panel.nameFieldStringValue=V("Partitioned World")
        guard panel.runModal() == .OK,let url=panel.url else {return}
        runBackground("world.migrate",["directory":url.path,"cell_size_m":128],activity:V("Checking copy and cross-cell references")) { studio,_ in
            if studio.openProject(at:url.path) {studio.showCreation()}
        }
    }
}

private final class RegionMap:NSView {
    var cells=[[String:Any]]() { didSet { needsDisplay=true } }
    var selected="" {didSet {needsDisplay=true}}
    var changed:((String)->Void)?
    private var hitAreas=[(NSRect,String)]()
    override func draw(_ dirtyRect:NSRect) {
        NSColor(white:0.1,alpha:1).setFill();bounds.fill()
        hitAreas.removeAll()
        let coords=cells.compactMap { c -> (Int,Int,String,Int)? in
            let id=jsonStr(c["id"]),parts=id.split(separator:",").compactMap{Int($0)}
            if parts.count<2 {return nil}
            return (parts[0],parts[1],id,jsonInt(c["count"]))
        }
        guard let x0=coords.map({$0.0}).min(),let z0=coords.map({$0.1}).min() else {return}
        let x1=coords.map({$0.0}).max() ?? x0,z1=coords.map({$0.1}).max() ?? z0
        let n=max(x1-x0+1,z1-z0+1)
        let size=(min(bounds.width,bounds.height)-8)/CGFloat(n)
        let peak=max(1,coords.map{$0.3}.max() ?? 1)
        for (x,z,key,count) in coords {
            let r=NSRect(x:4+CGFloat(x-x0)*size,y:4+CGFloat(z1-z)*size,width:size-2,height:size-2)
            let t=sqrt(CGFloat(count)/CGFloat(peak))
            let fill=NSColor(calibratedRed:0.10+0.13*t,green:0.21+0.37*t,blue:0.23+0.29*t,alpha:1)
            (key==selected ? NSColor.systemOrange : fill).setFill()
            NSBezierPath(roundedRect:r,xRadius:3,yRadius:3).fill()
            if size>26 {
                let value=(size>52 ? "\(key)\n\(count)" : "\(count)") as NSString
                let attrs:[NSAttributedString.Key:Any]=[.font:NSFont.monospacedSystemFont(ofSize:10,weight:.medium),.foregroundColor:NSColor.white]
                let sz=value.size(withAttributes:attrs)
                value.draw(at:NSPoint(x:r.midX-sz.width/2,y:r.midY-sz.height/2),withAttributes:attrs)
            }
            hitAreas.append((r,key))
        }
    }
    override func mouseDown(with event:NSEvent) {
        let p=convert(event.locationInWindow,from:nil)
        if let h=hitAreas.first(where:{$0.0.contains(p)}) {selected=h.1;changed?(h.1)}
    }
}

final class StudioCreation:NSObject {
    unowned let editor:NativeStudioDelegate
    init(_ editor:NativeStudioDelegate){self.editor=editor}
    private var window:StudioPanel?
    private var project="", run=""
    private let map=RegionMap()
    private let mode=NSPopUpButton(),history=NSPopUpButton(),choice=NSPopUpButton(),lens=NSPopUpButton()
    private let before=NSImageView(),after=NSImageView(),brief=NSTextView(),notes=NSTextView()
    private let protect=NSButton(checkboxWithTitle:V("Protect selection"),target:nil,action:nil)
    private let status=NSTextField(labelWithString:""),region=NSTextField(labelWithString:"")
    private let groups=NSTextField()
    private var options=[[String:Any]](),sessions=[[String:Any]]()
    private var data=[String:Any]()
    private var submit:NSButton!
    private var timer:Timer?
    private func text(_ panel:StudioPanel,_ view:NSTextView,_ x:Int,_ y:Int,_ w:Int,_ h:Int,edit:Bool) {
        let scroll=panel.place(NSScrollView(),x,y,w,h)
        scroll.hasVerticalScroller=true
        view.isRichText=false;view.isEditable=edit;view.isVerticallyResizable=true
        view.font=NSFont.systemFont(ofSize:13);view.textContainerInset=NSSize(width:7,height:7)
        view.backgroundColor=NSColor(white:0.10,alpha:1)
        view.frame=NSRect(x:0,y:0,width:w,height:h)
        view.textContainer?.widthTracksTextView=true
        scroll.documentView=view
    }
    func verifyPanel(_ out:URL,checks:inout [String:Bool]) {
        open()
        checks["creation_map"] = !map.cells.isEmpty
        if let payload=editor.result(editor.api("creation.start",["brief":brief.string,"mode":"draft","variants":2])) {
            display(payload)
            checks["creation_variants"] = options.count==2
            checks["creation_preview"] = before.image != nil && after.image != nil
            if options.count==2 {
                choice.selectItem(at:1);selectCandidate()
                checks["creation_selection"] = choice.indexOfSelectedItem==1 && lens.numberOfItems>0
            }
            if let root=window?.contentView,let rep=root.bitmapImageRepForCachingDisplay(in:root.bounds){
                root.layoutSubtreeIfNeeded()
                root.cacheDisplay(in:root.bounds,to:rep)
                try? rep.representation(using:.png,properties:[:])?.write(to:out.appendingPathComponent("creation.png"))
            }
        } else {checks["creation_variants"]=false}
        window?.orderOut(nil)
    }
    private func setup() {
        let p=StudioPanel(V("Venus 3.0   /   Creation and Partitions"),width:980,height:600)
        window=p
        _=p.label(V("01    World cells  ·  Entity density"),18,563,236,bold:true)
        p.place(map,18,336,218,218)
        p.place(region,18,308,225)
        map.changed={ [weak self] id in self?.describeCell(id) }
        p.button(V("Lock Cell"),15,273,110,target:self,action:#selector(lockCell))
        p.button(V("Unlock"),128,273,110,target:self,action:#selector(unlockCell))
        _=p.label(V("Mode"),18,235,210,bold:true)
        mode.addItems(withTitles:[V("Plan Only"),V("Playable Draft"),V("Iterate · 2 rounds max"),V("External · Restricted")])
        mode.selectItem(at:1);p.place(mode,15,201,224,30)
        p.place(protect,20,170,215)
        p.button(V("Start"),14,127,112,target:self,action:#selector(start)).keyEquivalent="\r"
        p.button(V("Pause"),127,127,112,target:self,action:#selector(pause))
        p.button(V("Resume"),14,93,112,target:self,action:#selector(resume))
        p.button(V("Revalidate"),127,93,112,target:self,action:#selector(rebase))
        p.button(V("Preflight"),14,52,112,target:self,action:#selector(check))
        p.button(V("Refresh"),127,52,112,target:self,action:#selector(refresh))
        _=p.label(V("Local drafts need no API key"),18,20,224)
        _=p.label(V("02    Creative brief"),256,563,132,bold:true)
        p.place(history,393,560,463,28);history.target=self;history.action=#selector(selectSession)
        p.button(V("Sessions"),858,561,106,target:self,action:#selector(refresh))
        text(p,brief,257,474,704,77,edit:true)
        brief.string=V("Design a trail from spawn to a lookout. Keep existing buildings and the player. Add an interactive sign at the end.")
        _=p.label(V("03    Compare candidates"),256,441,120,bold:true)
        p.place(choice,369,437,300,28);choice.target=self;choice.action=#selector(selectCandidate)
        p.place(lens,674,437,290,28);lens.target=self;lens.action=#selector(images)
        for (i,v) in [before,after].enumerated() {
            v.imageScaling = .scaleProportionallyUpOrDown
            v.wantsLayer=true;v.layer?.backgroundColor=NSColor(white:0.085,alpha:1).cgColor
            p.place(v,257+356*i,235,348,194)
            _=p.label(i==0 ? V("Current") : V("Candidate"),257+356*i,211,320)
        }
        text(p,notes,257,73,704,133,edit:false)
        p.place(groups,257,36,416,24)
        groups.placeholderString=V("Optional comma-separated groups. Leave blank for all dependencies.")
        p.button(V("Check Evidence"),678,33,118,target:self,action:#selector(compare))
        submit=p.button(V("Send for Review"),799,33,165,target:self,action:#selector(send))
        submit.isEnabled=false
        p.place(status,257,6,704)
        status.textColor=NSColor.systemTeal;status.lineBreakMode = .byTruncatingTail
        if let parent=p.contentView,parent.isFlipped {
            for child in parent.subviews {child.setFrameOrigin(NSPoint(x:child.frame.minX,y:parent.bounds.height-child.frame.maxY))}
        }
    }
    private var available:Bool {
        if editor.projectPath != project || editor.viewport?.playMode != false {
            editor.showError(V("Project or mode changed. Reopen in edit mode."));return false
        }
        return !editor.isProcessing
    }
    func open() {
        guard editor.viewport?.playMode==false else {editor.showError(V("Stop playing first"));return}
        if window==nil {setup()}
        if project != editor.projectPath {
            project=editor.projectPath;run="";map.selected="";options=[];data=[:];groups.stringValue=""
            choice.removeAllItems();selectCandidate()
        }
        window?.makeKeyAndOrderFront(nil)
        refresh()
    }
    @objc func refresh() {
        guard available else {return}
        let level=editor.viewport?.sim.floor24 ?? 0
        if let result=editor.result(editor.api("world.summary",["layer":level])) {
            map.cells=result["cells"] as? [[String:Any]] ?? []
            describeCell(map.selected)
            status.stringValue=V("Floor {0} · rev {1} · {2} cells · {3} entities · {4} props", level, jsonInt(result["revision"]), map.cells.count, jsonInt(result["entity_count"]), jsonInt(result["decoration_count"]))
        }
        if let result=editor.result(editor.api("creation.list",[:])) {
            sessions=result["items"] as? [[String:Any]] ?? []
            history.removeAllItems();history.addItem(withTitle:V("Sessions · {0}", sessions.count))
            for (i,item) in sessions.enumerated() {
                history.addItem(withTitle:"\(i+1)   \(jsonStr(item["status"]))  ·  \(jsonStr(item["brief"]))")
            }
        }
        if !run.isEmpty {update("status")}
    }
    private func describeCell(_ id:String) {
        if let c=map.cells.first(where:{jsonStr($0["id"])==id}) {
            region.stringValue=V("({0})   {1} entities · r{2}", id, jsonInt(c["count"]), jsonInt(c["revision"]))
        } else {region.stringValue=V("Select a cell to view or lock")}
    }
    private func lock(_ action:String) {
        guard available,!map.selected.isEmpty else {return}
        call("world.lock",["action":action,"cells":[map.selected],"client_id":"local"]) { [weak self] _ in
            self?.status.stringValue=action=="acquire" ? V("Cell locked") : V("Cell unlocked")
        }
    }
    @objc func lockCell(){lock("acquire")}
    @objc func unlockCell(){lock("release")}
    private func call(_ tool:String,_ params:[String:Any],_ receive:@escaping ([String:Any])->Void) {
        guard available else {return}
        status.stringValue=V("Running   ")+tool
        editor.runBackground(tool,params,activity:tool) { [weak self] studio,payload in
            guard let self,studio.projectPath==self.project else {return}
            receive(payload)
        }
    }
    @objc func check(){
        call("release.audit",[:]) { [weak self] d in
            self?.notes.stringValue23(d["blockers"])
            self?.status.stringValue=V("{0} dependencies · External distribution needs signing and notarization",  (d["dependencies"] as? [Any] ?? []).count )
        }
    }
    @objc func start(){
        guard available,!brief.string.trimmingCharacters(in:.whitespacesAndNewlines).isEmpty else {return}
        let index=mode.indexOfSelectedItem
        let params:[String:Any]=["brief":brief.string,"backend":index==3 ? "external":"procedural",
            "mode":["plan","draft","iterate","draft"][index],"variants":2,"background":true,
            "protect_ids":protect.state == .on ? editor.selectedIds:[]]
        call("creation.start",params) { [weak self] d in self?.display(d) }
    }
    @objc func selectSession(){
        let i=history.indexOfSelectedItem-1
        guard available,sessions.indices.contains(i) else {return}
        run=jsonStr(sessions[i]["run_id"]);brief.string=jsonStr(sessions[i]["brief"])
        update("status")
    }
    @objc func pause(){update("pause")}
    @objc func resume(){update("run")}
    @objc func rebase(){update("rebase")}
    private func update(_ action:String) {
        guard !run.isEmpty else {return}
        call("creation.resume",["run_id":run,"action":action]) { [weak self] d in self?.display(d) }
    }
    @objc func compare(){
        guard !run.isEmpty else {return}
        call("review.compare",["run_id":run]) { [weak self] d in self?.display(d) }
    }
    private func label(_ value:String)->String {
        let labels=["ready":V("Ready"),"running":V("Running"),"done":V("Done"),"planned":V("Planned"),"waiting":V("Awaiting model"),"passed":V("Passed"),
                    "stale":V("Retest"),"failed":V("Failed"),"partial":V("Partial"),"paused":V("Paused"),"cancelled":V("Canceled"),"blocked":V("Blocked"),"pending":V("Pending")]
        return labels[value] ?? value
    }
    private func display(_ payload:[String:Any]) {
        timer?.invalidate()
        let fresh=run != jsonStr(payload["run_id"])
        data=payload;run=jsonStr(payload["run_id"])
        let usage=payload["usage"] as? [String:Any] ?? [:]
        let phase=jsonStr(payload["status"])
        let stale=jsonBool(payload["stale"],false)
        let ids=jsonStr(payload["backend"])=="external" ? run : V("Local generator")
        status.stringValue=V("{0} · {1} · {2} calls · {3} s", ids, stale ? V("Base changed. Retest.") : label(phase), jsonInt(usage["calls"]), jsonFloat(usage["elapsed_s"]))
        if phase=="waiting" { status.isSelectable=true;status.toolTip=run }
        let selected=fresh ? -1 : choice.indexOfSelectedItem
        options=payload["candidates"] as? [[String:Any]] ?? []
        choice.removeAllItems()
        for o in options {choice.addItem(withTitle:"\(jsonStr(o["variant"]))  ·  \(jsonStr(o["title"]))  ·  \(label(jsonStr(o["status"])))")}
        let best=options.firstIndex(where:{jsonStr($0["variant"])==jsonStr(payload["recommended"])}) ?? 0
        if !options.isEmpty {choice.selectItem(at:options.indices.contains(selected) ? selected:best)}
        selectCandidate()
        if phase=="running" {
            timer=Timer.scheduledTimer(withTimeInterval:1.5,repeats:false) { [weak self] _ in
                guard let self,self.window?.isVisible==true,self.available else {return}
                self.update("status")
            }
        }
    }
    @objc func selectCandidate(){
        groups.stringValue=""
        let i=choice.indexOfSelectedItem
        lens.removeAllItems();submit.isEnabled=false
        before.image=nil;after.image=nil
        guard options.indices.contains(i) else {notes.string=V("Choose a mode or resume a session.");return}
        let row=options[i]
        for (n,v) in (row["views"] as? [[String:Any]] ?? []).enumerated() {
            lens.addItem(withTitle:V("Camera {0}    ", n+1)+jsonStr(v["label"]))
        }
        images()
        let graph=(data["nodes"] as? [[String:Any]] ?? []).map{jsonStr($0["title"])+" · "+label(jsonStr($0["status"]))}.joined(separator:"  →  ")
        let ids=(row["groups"] as? [[String:Any]] ?? []).map{jsonStr($0["id"])}.joined(separator:"  /  ")
        let tests=row["playtests"] as? [Any] ?? [],repairs=row["repairs"] as? [Any] ?? []
        let problems=row["issues"] as? [Any] ?? []
        let metrics=row["metrics"] as? [String:Any] ?? [:]
        var lines=[graph,jsonStr(row["summary"]),V("Group   ")+ids,V("{0} tests    {1} fixes    {2} issues", tests.count, repairs.count, problems.count)]
        if !metrics.isEmpty {lines.append(V("{0} entities · {1} models · {2} lights · {3} dependencies", jsonInt(metrics["entities"]), jsonInt(metrics["model_instances"]), jsonInt(metrics["lights"]), jsonInt(metrics["dependency_count"])))}
        for issue in problems {
            let d=issue as? [String:Any] ?? [:]
            lines.append(V("Check · ")+jsonStr(d["message"],jsonStr(d["code"],String(describing:issue))))
        }
        for record in repairs {
            let d=record as? [String:Any] ?? [:]
            lines.append(V("Fix ·")+jsonStr(d["actions"],String(describing:record)))
        }
        for record in tests {
            let d=record as? [String:Any] ?? [:]
            if let report=d["report"] as? String {lines.append(V("Replay   ")+report)}
        }
        notes.string=lines.joined(separator:"\n")
        submit.isEnabled=jsonStr(row["status"])=="passed" && !jsonBool(data["stale"])
    }
    @objc func images(){
        let i=choice.indexOfSelectedItem,j=lens.indexOfSelectedItem
        guard options.indices.contains(i),let views=options[i]["views"] as? [[String:Any]],views.indices.contains(j) else {return}
        before.image=NSImage(contentsOfFile:jsonStr(views[j]["before"]))
        after.image=NSImage(contentsOfFile:jsonStr(views[j]["after"]))
    }
    @objc func send(){
        let i=choice.indexOfSelectedItem
        guard options.indices.contains(i),!run.isEmpty,submit.isEnabled else {return}
        var params:[String:Any]=["run_id":run,"variant":jsonStr(options[i]["variant"]),"base_revision":jsonInt(data["base_revision"])]
        let ids=groups.stringValue.split(separator:",").map{$0.trimmingCharacters(in:.whitespacesAndNewlines)}.filter{!$0.isEmpty}
        if !ids.isEmpty {params["groups"]=ids}
        call("review.submit",params){[weak self] d in
            self?.editor.review.open(id:jsonStr(d["proposal_id"]))
            self?.status.stringValue=V("Sent for review. Accept to update the project.")
        }
    }
}

private extension NSTextView {
    func stringValue23(_ object:Any?) {string=stringifyJSON(["items":object ?? []])}
}
