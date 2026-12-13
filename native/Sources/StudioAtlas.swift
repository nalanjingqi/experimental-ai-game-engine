import AppKit
import UniformTypeIdentifiers
import simd

/// A north-up planning surface. Editing stays local until the proposed world
/// passes all native rehearsals and a revision-checked commit.
final class AtlasCanvas30:NSView {
    struct Node {
        var key:String,label:String,kind:String
        var layer:Int
        var point:Vec2
    }
    struct Road {
        var a:String,b:String,via:[Vec2]
    }
    enum Handle {case site(String),bend(Int,Int)}
    private(set) var sites=[String:Node](),roads=[Road]()
    private var initial=[String:Node](),curves=[[Vec2]]()
    private var dragging:Handle?
    private var destinations=[String:String]()
    var activeZone=0 {didSet {dragging=nil;zoom=1;refresh()}}
    var info:((String)->Void)?
    override var isFlipped:Bool {true}
    override var acceptsFirstResponder:Bool {true}
    private let gold=NSColor(srgbRed:1,green:0.78,blue:0.39,alpha:1)
    private let mint=NSColor(srgbRed:0.49,green:0.89,blue:0.81,alpha:1)
    private var zoom:CGFloat=1
    override func scrollWheel(with event:NSEvent) {
        zoom=min(2.5,max(0.6,zoom+event.scrollingDeltaY/100));needsDisplay=true
    }
    private var scale:CGFloat {
        let far=initial.values.filter{$0.layer==activeZone}.map{max(abs($0.point.x),abs($0.point.y))}.max() ?? 60
        let bends=curves.flatMap{$0}.map{max(abs($0.x),abs($0.y))}.max() ?? 0
        return zoom*(min(bounds.width,bounds.height)-46)/CGFloat(2*max(72,max(far,bends)+12))
    }
    func load(_ atlas:[String:Any],_ level:Int) {
        sites.removeAll();destinations.removeAll();roads.removeAll()
        for n in atlas["sites"] as? [[String:Any]] ?? [] {
            let key=jsonStr(n["id"])
            sites[key]=Node(key:key,label:jsonStr(n["name"]),kind:jsonStr(n["kind"]),layer:jsonInt(n["layer"]),point:jsonVec2(n["xz"]))
        }
        for r in atlas["roads"] as? [[String:Any]] ?? [] {
            roads.append(Road(a:jsonStr(r["a"]),b:jsonStr(r["b"]),via:(r["via"] as? [Any] ?? []).map{jsonVec2($0)}))
        }
        for r in atlas["links"] as? [[String:Any]] ?? [] {
            let a=jsonStr(r["a"]),b=jsonStr(r["b"])
            destinations[a]=sites[b]?.label;destinations[b]=sites[a]?.label
        }
        initial=sites;curves=roads.map{$0.via};activeZone=level
    }
    func screen(_ point:Vec2)->NSPoint {
        let s=scale
        return NSPoint(x:bounds.midX+CGFloat(point.x)*s,y:bounds.midY+CGFloat(point.y)*s)
    }
    private func world(_ e:NSEvent)->Vec2 {
        let p=convert(e.locationInWindow,from:nil),s=scale
        func clamp(_ x:CGFloat)->Float {Float(max(-105,min(105,(x/s).rounded())))}
        return Vec2(clamp(p.x-bounds.midX),clamp(p.y-bounds.midY))
    }
    @objc func reset() {
        sites=initial;dragging=nil
        for i in roads.indices {roads[i].via=curves[i]}
        refresh()
    }
    func refresh(_ caption:String="") {
        needsDisplay=true
        let count=sites.values.filter{$0.layer==activeZone}.count
        let n=roads.filter{sites[$0.a]?.layer==activeZone}.count
        info?(caption.isEmpty ? V("{0} sites    {1} roads", count, n) : caption)
    }
    var changes:[String:Any] {
        let moves=sites.keys.sorted().compactMap { k -> [String:Any]? in
            guard let p=sites[k]?.point,p != initial[k]?.point else {return nil}
            return ["id":k,"xz":[p.x,p.y]]
        }
        let edits=roads.indices.compactMap { i -> [String:Any]? in
            guard roads[i].via != curves[i] else {return nil}
            return ["index":i,"via":roads[i].via.map{[$0.x,$0.y]}]
        }
        var payload=[String:Any]()
        if !moves.isEmpty {payload["moves"]=moves}
        if !edits.isEmpty {payload["curves"]=edits}
        return payload
    }
    override func draw(_ dirtyRect:NSRect) {
        NSColor(srgbRed:0.046,green:0.117,blue:0.143,alpha:1).setFill()
        NSBezierPath(roundedRect:bounds,xRadius:10,yRadius:10).fill()
        func line(_ a:NSPoint,_ b:NSPoint,_ c:NSColor,_ width:CGFloat) {
            c.setStroke()
            let p=NSBezierPath();p.move(to:a);p.line(to:b);p.lineWidth=width;p.stroke()
        }
        func circle(_ pt:NSPoint,_ r:CGFloat,_ color:NSColor) {
            color.setFill();NSBezierPath(ovalIn:NSRect(x:pt.x-r,y:pt.y-r,width:r*2,height:r*2)).fill()
        }
        func text(_ s:String,_ at:NSPoint,_ color:NSColor,_ size:CGFloat) {
            let str=NSAttributedString(string:s,attributes:[.font:NSFont.systemFont(ofSize:size,weight:.medium),.foregroundColor:color])
            str.draw(at:NSPoint(x:max(5,min(bounds.width-str.size().width-5,at.x-str.size().width/2)),y:at.y))
        }
        for v in stride(from:-100,through:100,by:20) {
            let color=mint.withAlphaComponent(v==0 ? 0.23 : 0.085),f=Float(v)
            line(screen(Vec2(-105,f)),screen(Vec2(105,f)),color,1)
            line(screen(Vec2(f,-105)),screen(Vec2(f,105)),color,1)
        }
        for (i,r) in roads.enumerated() {
            guard let a=sites[r.a],a.layer==activeZone,let b=sites[r.b] else {continue}
            let pts=([a.point]+r.via+[b.point]).map(screen)
            let changed=r.via != curves[i] || a.point != initial[r.a]?.point || b.point != initial[r.b]?.point
            for (u,v) in zip(pts,pts.dropFirst()) {
                line(u,v,.black.withAlphaComponent(0.4),5)
                line(u,v,changed ? gold : mint.withAlphaComponent(0.63),2.3)
            }
            for bend in r.via {circle(screen(bend),4,.black);circle(screen(bend),3,mint)}
        }
        for n in sites.values where n.layer==activeZone {
            let p=screen(n.point),color: NSColor=n.kind=="gate" ? mint : gold
            circle(p,10,.black.withAlphaComponent(0.83));circle(p,7,color)
            if n.kind=="gate" {circle(p,4,.black)}
            if n.point != initial[n.key]?.point {circle(p,3,.white)}
            text(String(n.label.prefix(9)),NSPoint(x:p.x,y:p.y+10),.white,12)
        }
        text("N ↑",NSPoint(x:25,y:12),mint,12)
        text("20 m",NSPoint(x:15+10*scale,y:bounds.height-30),mint,10)
        line(NSPoint(x:15,y:bounds.height-14),NSPoint(x:15+20*scale,y:bounds.height-14),mint,2)
    }
    private func handle(_ p:Vec2)->Handle? {
        let radius=Float(11/scale)
        for n in sites.values where n.layer==activeZone && simd_distance(n.point,p)<radius {return .site(n.key)}
        for (i,r) in roads.enumerated() where sites[r.a]?.layer==activeZone {
            if let j=r.via.firstIndex(where:{simd_distance($0,p)<radius}) {return .bend(i,j)}
        }
        return nil
    }
    override func mouseDown(with e:NSEvent) {
        dragging=handle(world(e))
        if case let .site(k)=dragging,let n=sites[k] {
            let dest=destinations[k].map{"  →  "+$0} ?? ""
            refresh(n.label+dest+"    "+k)
        }
    }
    override func mouseDragged(with e:NSEvent) {
        let p=world(e),label:String
        switch dragging {
        case .site(let k):sites[k]?.point=p;label=sites[k]?.label ?? k
        case .bend(let i,let j):roads[i].via[j]=p;label=V("Road {0}", i+1)
        case nil:return
        }
        refresh(label+"    X \(Int(p.x))    Z \(Int(p.y))")
    }
    override func mouseUp(with e:NSEvent) {dragging=nil}
    override func rightMouseDown(with e:NSEvent) {
        let p=world(e)
        if let hit=handle(p) {
            if case let .bend(i,j)=hit {roads[i].via.remove(at:j);refresh(V("Point removed"))}
            return
        }
        var best=Float(10/scale),selection:(Int,Int)?
        for (i,r) in roads.enumerated() where sites[r.a]?.layer==activeZone {
            guard let a=sites[r.a],let b=sites[r.b] else {continue}
            let pts=[a.point]+r.via+[b.point]
            for j in 0..<(pts.count-1) {
                let u=pts[j],v=pts[j+1]-u
                let t=max(0,min(1,simd_dot(p-u,v)/max(0.01,simd_length_squared(v))))
                let d=simd_distance(u+t*v,p)
                if d<best {best=d;selection=(i,j)}
            }
        }
        guard let (i,j)=selection else {return}
        guard roads[i].via.count<4 else {refresh(V("Up to four points per road"));return}
        roads[i].via.insert(p,at:j);refresh(V("Drag to adjust the new point"))
    }
}

extension NativeStudioDelegate {
    var atlas30:[String:Any]? {(doc["adventure"] as? [String:Any])?["atlas"] as? [String:Any]}

    @objc func newAtlas30() {
        guard available25(false) else {return}
        let dialog=NSAlert(),seed=NSTextField(string:"300")
        dialog.messageText=V("New Multi-Region World")
        dialog.informativeText=V("Use the three-ending sample or compare ten Spark layouts by route length. All endings are tested before creation.")
        let panel=NSView(frame:NSRect(x:0,y:0,width:352,height:134))
        let style=NSPopUpButton(),count=NSPopUpButton(),distance=NSTextField(string:"850")
        style.addItems(withTitles:[V("River Atlas · 3 regions"),V("Spark · Hub"),V("Spark · Chain")])
        count.addItems(withTitles:["2","3","4","5","6"]);count.selectItem(at:2)
        for (i,item) in ([style,seed,count,distance] as [NSControl]).enumerated() {
            let label=NSTextField(labelWithString:[V("Layout"),V("World seed"),V("Regions"),V("Distance (m)")][i])
            label.frame=NSRect(x:0,y:106-i*33,width:110,height:20)
            item.frame=NSRect(x:110,y:102-i*33,width:240,height:26)
            panel.addSubview(label);panel.addSubview(item)
        }
        dialog.accessoryView=panel
        for label in [V("Generate…"),V("Import Blueprint…"),V("Cancel")] {dialog.addButton(withTitle:label)}
        let choice=dialog.runModal()
        guard choice == .alertFirstButtonReturn || choice == .alertSecondButtonReturn else {return}
        guard let value=Int(seed.stringValue),(0...2147483647).contains(value) else {showError(V("Seed must be an integer from 0 to 2147483647"));return}
        var args:[String:Any]=["seed":value]
        if choice == .alertSecondButtonReturn {
            let open=NSOpenPanel()
            open.allowedContentTypes=[.json]
            guard open.runModal() == .OK,let url=open.url else {return}
            guard let data=try? Data(contentsOf:url),let spec=try? JSONSerialization.jsonObject(with:data) as? [String:Any] else {showError(V("Cannot read JSON blueprint"));return}
            let inner=spec["result"] as? [String:Any] ?? spec
            let plan=inner["plan"] as? [String:Any] ?? inner
            args["atlas"]=plan["atlas"] ?? plan
            if let imported=plan["seed"] {args["seed"]=imported}
        } else if style.indexOfSelectedItem>0 {
            guard let goal=Int(distance.stringValue),(100...2400).contains(goal) else {showError(V("Enter a whole distance from 100 to 2400 m"));return}
            args["compose"]=["count":count.indexOfSelectedItem+2,"target_m":goal,
                             "structure":style.indexOfSelectedItem==1 ? "hub" : "chain"] as [String:Any]
        }
        let save=NSSavePanel()
        let name=args["compose"] != nil ? V("Spark Journey") : (args["atlas"] != nil ? V("Import World") : "River Atlas")
        save.title=V("New World Project");save.nameFieldStringValue=name+" "+String(jsonInt(args["seed"]))
        guard save.runModal() == .OK,let url=save.url else {return}
        args["directory"]=url.path
        runBackground("atlas.create",args,activity:V("Building regions and testing all endings")) { studio,result in
            if studio.openProject(at:url.path) {studio.storyEvidence25(result)}
        }
    }

    @objc func saveAtlas30() {
        guard available25(),let atlas=atlas30 else {showError(V("Open an editable multi-region project"));return}
        let save=NSSavePanel()
        save.allowedContentTypes=[.json];save.nameFieldStringValue=jsonStr(doc["name"])+" - Blueprint.json"
        guard save.runModal() == .OK,let url=save.url else {return}
        let value:[String:Any]=["atlas":atlas,"seed":jsonInt(doc["seed"])]
        do {try JSONSerialization.data(withJSONObject:value,options:[.prettyPrinted,.sortedKeys]).write(to:url,options:.atomic)
            notify(V("Exported sites, roads, regions and story"))}
        catch {showError(error.localizedDescription)}
    }

    @objc func editAtlas30() {
        guard available25(),let atlas=atlas30,let regions=atlas["regions"] as? [[String:Any]],!regions.isEmpty else {
            showError(V("Open a multi-region world first"));return
        }
        let base=revision,alert=NSAlert(),panel=NSView(frame:NSRect(x:0,y:0,width:510,height:457))
        let selector=NSPopUpButton(frame:NSRect(x:0,y:427,width:165,height:26),pullsDown:false)
        let status=NSTextField(labelWithString:"")
        status.frame=NSRect(x:174,y:430,width:330,height:20);status.alignment = .right
        let canvas=AtlasCanvas30(frame:NSRect(x:0,y:32,width:510,height:390))
        canvas.info={status.stringValue=$0}
        for r in regions {selector.addItem(withTitle:"\(jsonInt(r["id"]))   "+jsonStr(r["name"]));selector.lastItem?.tag=jsonInt(r["id"])}
        let level=viewport?.sim.floor24 ?? 0
        selector.selectItem(withTag:level);canvas.load(atlas,level)
        selector.target=canvas;selector.action=#selector(AtlasCanvas30.pick(_:))
        let reset=NSButton(title:V("Reset All"),target:canvas,action:#selector(AtlasCanvas30.reset))
        reset.frame=NSRect(x:415,y:0,width:96,height:27)
        let hint=NSTextField(labelWithString:V("Teal ring · Gate    Gold · Site    Dot · Road point"))
        hint.textColor = .secondaryLabelColor;hint.frame=NSRect(x:2,y:4,width:395,height:18)
        for view in [canvas,selector,status,reset,hint] as [NSView] {panel.addSubview(view)}
        alert.accessoryView=panel;alert.messageText=V("Region Map")
        alert.informativeText=V("Scroll to zoom. Drag sites and points. Right-click a road to add a point or a point to remove it. Validate regions together.")
        alert.addButton(withTitle:V("Validate"));alert.addButton(withTitle:V("Cancel"));alert.addButton(withTitle:V("Go to Region"))
        let answer=alert.runModal()
        if answer == .alertThirdButtonReturn && canvas.changes.isEmpty {switchFloor24(canvas.activeZone);return}
        guard answer == .alertFirstButtonReturn || answer == .alertThirdButtonReturn else {return}
        guard !canvas.changes.isEmpty else {notify(V("Map unchanged"));return}
        let args:[String:Any]=["atlas_changes":canvas.changes,"base_revision":base,"request_id":"atlas-"+UUID().uuidString,"dry_run":true]
        runBackground("atlas.revise",args,activity:V("Rebuilding terrain and testing all endings")) { studio,preview in
            guard studio.available25(),studio.revision==base,let sha=preview["content_sha256"] as? String else {return}
            let count=(preview["proofs"] as? [[String:Any]] ?? []).count
            let confirm=NSAlert()
            confirm.messageText=V("All {0} endings passed. Save map?", count)
            confirm.informativeText=V("Terrain, roads, landings and linked models will update. Saves use a new slot. Revert to restore the old map.")
            confirm.addButton(withTitle:V("Save and Go"));confirm.addButton(withTitle:V("Cancel"))
            guard confirm.runModal() == .alertFirstButtonReturn else {return}
            var commit=args;commit["dry_run"]=false;commit["expected_sha256"]=sha
            studio.runBackground("atlas.revise",commit,activity:V("Checking and saving region map")) { owner,receipt in
                owner.switchFloor24(canvas.activeZone)
                owner.notify(V("Map saved · rev {0}", jsonInt(receipt["revision"])))
            }
        }
    }
}

extension AtlasCanvas30 {
    @objc func pick(_ sender:NSPopUpButton) {activeZone=sender.selectedTag()}
}
