import Foundation
import simd

extension NativeGameSim {
    /// Drives only the controller. A position alone is insufficient evidence of
    /// flight, climbing, swimming or an interaction.
    func traverse(_ act:[String:Any],tick:()->Void) -> [String:Any] {
        guard let p=player else {return ["type":"traverse","ok":false,"reason":"no_player"]}
        let goal=jsonVec2(act["xz"]),mode=jsonStr(act["mode"],"walk")
        let tol=clampf(jsonFloat(act["tolerance_m"],0.85),0.2,2)
        let start=totalTicks
        let limit=min(18000,max(1,jsonInt(act["max_ticks"],3600)))
        let deadline=jsonInt(act["deadline"],Int.max)
        let stop=min(start+limit,deadline)
        let entity=jsonStr(act["entity"])
        var evidence=0,reason="budget_exhausted",stuck=0,prev=p.position
        var received="",lowest=p.staminaPct,peak=p.position.y
        func distance()->Float {simd_length(Vec2(p.position.x,p.position.z)-goal)}
        var report:[String:Any]=[:]
        input.releaseAll(clearEdges:true)
        defer {input.releaseAll(clearEdges:true)}
        if mode=="ground",stop>start {
            let move=GroundNavigation.move(sim:self,player:p,targetXZ:goal,entity:nil,tolerance:tol,
                                           ticks:stop-start,options:act,tick:tick)
            report=move.report;reason=move.ok ? "reached" : move.reason
        } else {
            while totalTicks<stop {
                let i=totalTicks-start
                if distance()<=tol && !p.climbing && !p.clambering {
                    if mode=="interact" {
                        input.releaseAll(clearEdges:true)
                        tick()
                        received=gameplay?.activeInteractable ?? ""
                        guard !received.isEmpty && (entity.isEmpty || entity==received),totalTicks<stop else {reason="interaction_unavailable";break}
                        let count=gameplay?.eventLog.count ?? 0
                        input.press("interact");tick()
                        if let events=gameplay?.eventLog,events.dropFirst(count).contains(where:{jsonStr($0["event"])=="on_interact" && jsonStr($0["entity"])==received}) {
                            evidence+=1
                        }
                    }
                    reason=(mode=="walk" || evidence>0) ? "reached" : "ability_not_observed";break
                }
                if stuck>120 && !p.climbing && !p.clambering {reason="blocked";break}
                if mode=="climb" || mode=="glide" {
                    let delta=goal-Vec2(p.position.x,p.position.z)
                    if !p.climbing && !p.clambering {p.heading=atan2f(-delta.x,-delta.y)}
                }
                steerToward(targetXZ:goal,sprint:mode=="glide",autoJump:false,stuckTicks:&stuck,lastPos:&prev)
                if mode=="glide" {
                    if p.onFloor && i<4 {input.press("jump")}
                    if i>=6 && !p.onFloor {input.press("glide")}
                    if p.onFloor && evidence>0 && distance()>tol {reason="landed_early";break}
                }
                if mode=="climb" {
                    input.press("climb")
                    if p.climbing {input.press("north")}
                }
                tick()
                if (mode=="climb" && p.climbing) || (mode=="glide" && p.gliding) || (mode=="swim" && p.swimming) {evidence+=1}
                lowest=min(lowest,p.staminaPct);peak=max(peak,p.position.y)
                updateStuck(stuckTicks:&stuck,lastPos:&prev)
            }
        }
        return ["type":"traverse","mode":mode,"reason":reason,"ok":reason=="reached","start_tick":start,
                "ticks":totalTicks-start,"observed_ticks":evidence,"interaction":received,"navigation":report,
                "min_stamina":lowest,"peak_y":peak,"surface_layer":floor24,"final_position_m":v3Array(player?.position ?? p.position),
                "distance_remaining_m":distance(),"target_xz":[goal.x,goal.y]]
    }
}
