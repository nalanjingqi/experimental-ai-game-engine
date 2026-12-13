// Build with all engine sources except main.swift. This tests the same native player,
// input transition queue and accumulator that drive the window, without wall-clock waits.
import Foundation
import simd

@main struct VenusMain {
    static let version = "clock-test"

    static func run(hz: Int, iteration: Int) -> [String:Any] {
        let doc:[String:Any] = ["id":"clock","layout":"blank","seed":230,"entities":[
            ["kind":"blank_ground","id":"ground","at":[0,0],"pick_code":1,
             "terrain":["size_m":[128,128],"base_y_m":0,"resolution":10]] as [String:Any],
            ["kind":"player","id":"hero","at":[0,0],"pick_code":2,
             "player":["use_mannequin":false]] as [String:Any]
        ]]
        let sim = NativeGameSim()
        sim.load(doc:doc)
        guard let player = sim.player else { fatalError("missing player") }
        var scheduler = VenusRenderClock(), keys = VenusTimedKeys()
        var presses = 0, arrivals = 0, frameDelays = [Double](), maxTravel:Float=0
        var inputEvents = [(Double, UInt16, Bool)]()
        for t in stride(from:2,to:600,by:10) {
            let start = Double(t) + 0.002
            // 4 ms taps must not disappear at 30Hz.
            inputEvents.append((start,49,true))
            inputEvents.append((start+0.004,49,false))
            let code: UInt16 = (t/10)%2 == 0 ? 13 : 1
            inputEvents.append((start+0.1,code,true))
            inputEvents.append((start+0.55,code,false))
        }
        var cursor = 0
        for frame in 0...(600*hz) {
            let t = Double(frame)/Double(hz)
            if t>100 && t<100.080 { continue } // missed display callback
            let paused = (t>206 && t<211) || (t>406 && t<411)
            while cursor<inputEvents.count && inputEvents[cursor].0 <= t {
                let event = inputEvents[cursor]
                keys.push(event.1,down:event.2,at:event.0)
                cursor += 1
            }
            let step = scheduler.advance(now:t,paused:paused)
            if t == 206 || t == 406 { scheduler.suspend() }
            for j in 0..<step.count {
                let applied = keys.consume(through:step.firstTick+Double(j)*VenusRenderClock.tick)
                sim.input.releaseAll()
                if keys.held.contains(13) { sim.input.press("north") }
                if keys.held.contains(1) { sim.input.press("south") }
                if keys.held.contains(49) { sim.input.press("jump") }
                if sim.input.isJustPressed("jump") { presses += 1 }
                let before = player.position
                sim.stepPhysicsTick()
                let delta = simd_distance(before,player.position)
                maxTravel = max(maxTravel,simd_length(player.position))
                if !applied.isEmpty && delta > 0.000001 {
                    arrivals += applied.count
                    for stamp in applied { frameDelays.append((t-stamp)*1000) }
                }
            }
        }
        frameDelays.sort()
        let count = frameDelays.count
        let p95 = count == 0 ? -1 : frameDelays[max(0,Int(ceil(Double(count)*0.95))-1)]
        return ["display_hz":hz,"repeat":iteration,"simulated_s":Double(sim.totalTicks)/60,
                "time_error_s":abs(Double(sim.totalTicks)/60-590),"dropped_ticks":scheduler.droppedTicks,
                "catchup_frames":scheduler.catches,"position":v3Array(player.position),
                "jump_presses":presses,"travelled_m":sim.distanceM,"furthest_m":maxTravel,
                "nonzero_motion_ticks_after_input":arrivals,"scheduled_draw_latency_p95_ms":p95]
    }
    static func main() {
        var samples = [[String:Any]]()
        for hz in [30,60,120] {
            for iteration in 1...3 { samples.append(run(hz:hz,iteration:iteration)) }
        }
        var overloaded = VenusRenderClock()
        _ = overloaded.advance(now:0)
        let delayed = overloaded.advance(now:1)
        let report:[String:Any] = ["runs":samples,"scheduled_s":600,"intentional_pause_s":10,
            "scope":"Synthetic monotonic clock and real NativeGameSim with timestamped input and no GPU or peripheral delay",
            "overload":["ticks":delayed.count,"discarded_ticks":delayed.dropped]]
        print(String(data:try! JSONSerialization.data(withJSONObject:report,options:[.prettyPrinted,.sortedKeys]),encoding:.utf8)!)
    }
}
