import Foundation
import CoreGraphics
import simd

// North-up atlas. Bucket small motion so the bitmap HUD stays cached between
// meaningful changes. Goal selection uses live objectives and entity positions.
struct IslandMap24 {
    struct Point {
        let pos:Vec2
        let label:String
        let done:Bool
        let goal:Bool
    }
    let heading:Float,player:Vec2,radius:Float
    let markers:[String:Point]
    let edges:[[String]]
    let caption:String,signature:String,region:String

    init?(_ sim:NativeGameSim) {
        guard let graph=sim.world.doc["adventure"] as? [String:Any],
              ["venus.adventure/1","venus.atlas/1"].contains(jsonStr(graph["format"])),
              let nodes=graph["nodes"] as? [String:[String:Any]],
              let gp=sim.gameplay,let pc=sim.player else {return nil}
        let level=sim.floor24
        let regions=(graph["atlas"] as? [String:Any])?["regions"] as? [[String:Any]]
        region=String(adventureLabel(jsonStr(regions?.first(where:{jsonInt($0["id"])==level})?["name"])).prefix(16))
        let p=Vec2(pc.position.x,pc.position.z)
        guard p.x.isFinite,p.y.isFinite,pc.heading.isFinite else {return nil}
        let scale:Float=level==0 ? 2 : 1
        player=(p/scale).rounded(.toNearestOrAwayFromZero)*scale;heading=roundf(pc.heading*6)/6
        let has:(String)->Bool={jsonFloat(gp.variables[$0])>=1}
        let next=level==0 ? (has("heart") ? "tower" : has("ready") ? "gate" : "seal") :
                            (has("heart") ? "exit" : has("rune") ? "heart" : "rune")
        let guide=StoryGuide25(graph,gp.variables)
        let targets=guide?.targets(level,nodes)
        var marks=[String:Point](),extent:Float=level==0 ? 44 : 22
        var best:Float=1e6,bestName="",local=false
        var key="\(level)|\(player)|\(heading)"
        for id in nodes.keys.sorted() {
            guard let node=nodes[id],jsonInt(node["layer"])==level else {continue}
            var at=jsonVec2(node["xz"])
            if let row=sim.world.entities[id] {at=Vec2(row.position.x,row.position.z)}
            let done=guide?.completed.contains(id) ?? has(id=="tower" ? "dawn" : id)
            let go=(targets?.contains(id) ?? ((id==next || (next=="seal" && id.hasPrefix("seal"))) && !done)) && gp.gameStatus=="playing"
            let label=adventureLabel(jsonStr(node["name"],id))
            let d=simd_length(p-at)
            let here=jsonStr(node["kind"]) != "gate"
            if go && ((here && !local) || (here==local && d<best)) {best=d;bestName=label;local=here}
            marks[id]=Point(pos:at,label:label,done:done,goal:go)
            extent=max(extent,simd_length(at))
            key+="|\(id):\(at):\(done):\(go)"
        }
        radius=extent*1.13;markers=marks
        edges=graph["edges"] as? [[String]] ?? []
        let empty=guide.map { $0.finish.isEmpty ? V("Show quest hints") : $0.finish } ?? V("Route reopened")
        caption=bestName.isEmpty ? empty : bestName+"  \(Int(roundf(best/scale)*scale)) m"
        signature=key+caption+region
    }

    func draw(_ ctx:CGContext,_ x:CGFloat,_ y:CGFloat,_ radiusPx:CGFloat) {
        ctx.saveGState();defer {ctx.restoreGState()}
        ctx.translateBy(x:x,y:y)
        func circle(_ x:CGFloat,_ y:CGFloat,_ r:CGFloat)->CGRect {CGRect(x:x-r,y:y-r,width:2*r,height:2*r)}
        func pos(_ p:Vec2)->CGPoint {
            let m=radiusPx/CGFloat(max(radius,simd_length(p)*1.1))
            return CGPoint(x:CGFloat(p.x)*m,y:CGFloat(p.y)*m)
        }
        ctx.setFillColor(red:0.025,green:0.13,blue:0.16,alpha:0.88)
        ctx.fillEllipse(in:circle(0,0,radiusPx))
        ctx.setStrokeColor(red:0.96,green:0.86,blue:0.61,alpha:0.9)
        ctx.setLineWidth(1.5);ctx.strokeEllipse(in:circle(0,0,radiusPx))
        ctx.setStrokeColor(red:0.58,green:0.84,blue:0.81,alpha:0.68)
        for edge in edges where edge.count==2 {
            guard let a=markers[edge[0]],let b=markers[edge[1]] else {continue}
            ctx.move(to:pos(a.pos));ctx.addLine(to:pos(b.pos));ctx.strokePath()
        }
        for m in markers.values where !m.label.isEmpty {
            let pt=pos(m.pos)
            if m.goal {
                ctx.setFillColor(red:1,green:0.72,blue:0.20,alpha:1)
                ctx.strokeEllipse(in:circle(pt.x,pt.y,7))
            } else if m.done {ctx.setFillColor(red:0.34,green:1,blue:0.79,alpha:1)}
            else {ctx.setFillColor(red:0.82,green:0.91,blue:0.88,alpha:1)}
            ctx.fillEllipse(in:circle(pt.x,pt.y,m.goal ? 4.5 : 3))
        }
        let at=pos(player)
        ctx.translateBy(x:at.x,y:at.y);ctx.rotate(by:CGFloat(-heading))
        ctx.move(to:CGPoint(x:0,y:-9));ctx.addLine(to:CGPoint(x:6,y:6))
        ctx.addLine(to:CGPoint(x:0,y:3));ctx.addLine(to:CGPoint(x:-6,y:6));ctx.closePath()
        ctx.setStrokeColor(red:0.02,green:0.08,blue:0.11,alpha:1);ctx.setLineWidth(2)
        ctx.setFillColor(red:1,green:1,blue:1,alpha:1)
        ctx.drawPath(using:.fillStroke)
    }
}
