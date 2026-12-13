import Foundation
import AVFoundation
import simd

/// Locally synthesized tones and filtered noise. No microphone, asset pack
/// or system volume changes. Crossfade between overlapping sound regions.
final class RegionSound {
    private var loops=[(Vec2,Float,AVAudioPlayer)]()
    private var chime:AVAudioPlayer?
    private var previous:Float=0
    init(doc:[String:Any],enabled:Bool) {
        guard enabled,let rows=doc["soundscapes"] as? [[String:Any]] else {return}
        for r in rows.prefix(12) {
            if let a=try? AVAudioPlayer(data:Self.clip(jsonFloat(r["hz"],128),bell:false)) {
                a.volume=0;a.numberOfLoops = -1;a.play()
                loops.append((jsonVec2(r["xz"]),max(1,jsonFloat(r["radius"],60)),a))
            }
        }
        chime=try? AVAudioPlayer(data:Self.clip(440,bell:true))
    }
    func step(_ p:Vec3,signal:Float,dt:Float) {
        for (xz,r,a) in loops {
            let u=simd_length(xz-Vec2(p.x,p.z))/r
            let goal=0.32*(1-smoothstep(0.2,1,u))
            a.volume += (goal-a.volume)*min(1,dt*2)
            a.pan=clampf((xz.x-p.x)/r,-0.8,0.8)
        }
        if signal>previous {chime?.currentTime=0;chime?.play()}
        previous=signal
    }
    private static func clip(_ frequency:Float,bell:Bool)->Data {
        let hz=22050,n=hz*4
        var d=Data()
        func put<T:FixedWidthInteger>(_ x:T) {var y=x.littleEndian;withUnsafeBytes(of:&y){d.append(contentsOf:$0)}}
        func tag(_ t:String){d.append(contentsOf:t.utf8)}
        tag("RIFF");put(UInt32(n*2+36));tag("WAVEfmt ");put(UInt32(16));put(UInt16(1));put(UInt16(1))
        put(UInt32(hz));put(UInt32(hz*2));put(UInt16(2));put(UInt16(16));tag("data");put(UInt32(n*2))
        var seed:UInt32=8643,noise:Float=0
        for i in 0..<n {
            seed = seed &* 1664525 &+ 1013904223
            noise=noise*0.968+(Float(seed>>16)/32768-1)*0.032
            let t=Float(i)/Float(hz),a=TAU_F*t*clampf(frequency,40,1500)
            let amp=bell ? expf(-1.6*t) : powf(sinf(.pi*t/4),2)
            let wave=bell ? sinf(a)+0.55*sinf(1.5*a)+0.32*sinf(3.013*a) : noise*3+0.16*sinf(a)+0.10*sinf(1.5*a)
            put(Int16(clampf(wave*amp,-2,2)*10500))
        }
        return d
    }
}

extension NativeGameplayRuntime {
    /// Water plates use actual rigid-body state. A displaced float can be
    /// recovered at its dock by the authored reset interactable.
    func evaluateSensors() {
        guard let w=world,let p=playerController else {return}
        for s in sensors {
            let id=jsonStr(s["id"]),variable=jsonStr(s["var"])
            if jsonFloat(variables[variable])>0.5 {continue}
            let xz=jsonVec2(s["xz"]),r=jsonFloat(s["radius_m"],2)
            let inside=simd_length(Vec2(p.position.x,p.position.z)-xz)<r
            var active=false
            switch jsonStr(s["mode"]) {
            case "float":
                if let rb=physicsWorld?.bodies[jsonStr(s["body"])] {
                    let center=rb.body.position
                    active=rb.inWater && rb.submergedFraction>0.01 && simd_length(xz-Vec2(center.x,center.z))<r
                    if let reset=s["reset"] as? String,activeInteractable==reset,
                       let last=eventLog.last(where:{jsonStr($0["event"])=="on_interact"}),
                       jsonInt(last["tick"])==tickCount,jsonStr(last["entity"])==reset {
                        rb.body.position=jsonVec3(s["spawn"]);rb.body.linearVel=jsonVec3(s["launch"])
                        rb.body.angularVel = .zero;rb.isSleeping=false;rb.sleepCounter=0
                    }
                }
            case "glide": active=inside && p.gliding && p.position.y>=jsonFloat(s["min_y"])
            case "climb": active=inside && (p.climbing || p.clambering)
            case "swim": active=inside && p.swimming
            default: break
            }
            if let req=s["requires"] as? String,jsonFloat(variables[req])<0.5 {active=false}
            if active && !variable.isEmpty {
                setVar(variable,1)
                emitEvent("on_custom",entityId:id)
                if let eid=s["mark"] as? String { w.entities[eid]?.visible=true }
            }
        }
    }
}
