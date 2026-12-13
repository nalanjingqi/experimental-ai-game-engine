import Foundation
import Darwin
import simd

// ============================================================================
// Shared Simulation Harness (Drives World + Player + Gameplay for Playtests)
// ============================================================================

final class NativeGameSim {
    var world = VenusWorld()
    var physics = VenusPhysicsWorld()
    var combat = ActionCombatSystem()
    var player: NativePlayerController? = nil
    var gameplay: NativeGameplayRuntime? = nil
    var input = VirtualInput()
    var initialPositions: [String: Vec3] = [:]
    var initialVisible: [String: Bool] = [:]
    var totalTicks: Int = 0
    var distanceM: Float = 0

    var regionBank30:RegionBank30?
    var journeySource:[String:Any]?
    var layerStates=[String:[String:Any]]()
    var passageLog=[[String:Any]]()
    var journeyTransitions=0
    func load(doc source: [String: Any], enableAudio: Bool = false, resuming: Bool = false) {
        journeySource=connected24(source) ? source : nil
        if !resuming {regionBank30=RegionBank30(source);layerStates=[:];passageLog=[];journeyTransitions=0}
        let doc=layerView24(source,jsonInt(source["surface_layer"]))
        world = VenusWorld()
        world.build(doc: doc)
        physics = VenusPhysicsWorld()
        physics.setup(world: world, doc: doc)
        combat = ActionCombatSystem()
        combat.setup(world: world, doc: doc)
        player = nil
        gameplay = nil
        input = VirtualInput()
        totalTicks = 0
        distanceM = 0

        // Attach player controller for sandbox player OR station traveler
        if !world.playerEntityId.isEmpty, let pe = world.entities[world.playerEntityId] {
            let pc = NativePlayerController()
            pc.combat = combat
            pc.setup(world: world, entity: pe, physicsWorld: physics)
            player = pc
        } else if let trav = world.entities["actor.traveler"] {
            let pc = NativePlayerController()
            pc.combat = combat
            pc.setup(world: world, entity: trav, physicsWorld: physics)
            pc.moveSpeed = 4.3
            pc.sprintSpeed = 5.5
            pc.jumpSpeed = 4.85
            player = pc
        }

        if NativeGameplayRuntime.hasGameplay(doc) {
            let gp = NativeGameplayRuntime()
            gp.physicsWorld = physics
            gp.combat = combat
            gp.playerController = player
            gp.playerPositionProvider = { [weak self] in self?.player?.position ?? .zero }
            gp.playerTeleportHandler = { [weak self] pos in
                self?.player?.position = pos
                self?.player?.velocity = .zero
            }
            gp.setup(world: world, doc: doc, enableAudio: enableAudio, resuming:resuming)
            physics.onWaterReaction = { [weak gp] ev in
                gp?.emitEvent("on_" + ev.kind, entityId: ev.entityId, detail: [
                    "water_entity": ev.waterEntityId,
                    "impact_speed_mps": Double(ev.impactSpeedMps),
                    "position_m": v3Array(ev.position),
                ])
            }
            player?.gameplay = gp
            gameplay = gp
        }

        // 10 settle ticks so character settles cleanly onto terrain (keep rigid bodies at t=0!)
        for _ in 0..<(resuming ? 0 : 10) {
            stepPhysicsTick(dt: 1.0 / 60.0, countStats: false, stepRigidBodies: false)
        }
        initialPositions.removeAll()
        initialVisible.removeAll()
        for ent in world.entities.values {
            initialPositions[ent.id] = ent.position
            initialVisible[ent.id] = ent.visible
        }
    }

    func stepPhysicsTick(dt: Float = 1.0 / 60.0, countStats: Bool = true, stepRigidBodies: Bool = true) {
        let prevPos = player?.position ?? .zero
        if regionBank30 != nil && totalTicks % 20 == 0 {hintRegion30(prevPos)}
        if player != nil { world.updateStreaming(at: prevPos) }
        // Respect Hitstop (0x) & Flurry Rush Bullet-Time (0.22x) for world physics/enemies while the player moves at 1.0x!
        let timeScale = player?.worldTimeScale ?? 1.0
        let worldDt = dt * timeScale
        world.sampleTime(world.wind.timeS + worldDt)
        if stepRigidBodies && worldDt > 1e-6 {
            physics.step(dt: worldDt)
        }
        let eventStart=gameplay?.eventLog.count ?? 0
        player?.step(input: input, dt: dt)
        if worldDt > 1e-6 {
            combat.step(world: world, player: player, gameplay: gameplay, dt: worldDt)
            gameplay?.step(input: input, dt: worldDt)
        } else {
            combat.vfx.step(world: world, dt: dt)
        }
        world.updateWorldTransforms()
        input.endTick()
        if countStats {
            totalTicks += 1
            if let p = player {
                distanceM += simd_distance(prevPos, p.position)
            }
        }
        if journeySource != nil {resolvePassage24(eventStart)}
    }

    func activeCamera(cameraName: String = "follow", viewSpec: [String: Any] = [:]) -> CameraSpec? {
        if !viewSpec.isEmpty || (!cameraName.isEmpty && cameraName != "follow") {
            let (spec, _) = world.resolveCameraSpec(cameraId: viewSpec.isEmpty ? cameraName : "", viewSpec: viewSpec)
            return spec
        }
        if let p = player { return p.followCamera() }
        return world.cameras.first
    }

    func entitiesMovedDict() -> [String: Any] {
        var out: [String: Any] = [:]
        for ent in world.entityList {
            let p0 = initialPositions[ent.id] ?? ent.position
            let d = simd_distance(p0, ent.position)
            let v0 = initialVisible[ent.id] ?? ent.visible
            if d > 0.05 || ent.visible != v0 {
                out[ent.id] = [
                    "position_m": v3Array(ent.position),
                    "displacement_m": Double(d),
                    "visible": ent.visible,
                ]
            }
        }
        return out
    }

    func steerToward(targetXZ: Vec2, sprint: Bool, autoJump: Bool, stuckTicks: inout Int, lastPos: inout Vec3) {
        guard let p = player else { return }
        let curXZ = Vec2(p.position.x, p.position.z)
        let rem = targetXZ - curXZ
        let len = simd_length(rem)
        let worldDir = len > 1e-5 ? Vec3(rem.x / len, 0, rem.y / len) : Vec3(0, 0, -1)
        let localDir = Mat4.rotationY(-p.heading).transformDir(worldDir)
        let strength: Float = len > 1.2 ? 1.0 : clampf(len / 1.2, 0.35, 1.0)
        input.releaseAll()
        if abs(localDir.x) > 0.01 {
            input.press(localDir.x > 0 ? "east" : "west", strength: abs(localDir.x) * strength)
        }
        if abs(localDir.z) > 0.01 {
            input.press(localDir.z > 0 ? "south" : "north", strength: abs(localDir.z) * strength)
        }
        if sprint { input.press("sprint") }
        if autoJump && stuckTicks >= 24 && p.onFloor {
            input.press("jump")
            stuckTicks = 0
        }
    }

    func updateStuck(stuckTicks: inout Int, lastPos: inout Vec3) {
        guard let p = player else { return }
        let moved = hypotf(p.position.x - lastPos.x, p.position.z - lastPos.z)
        lastPos = p.position
        stuckTicks = moved < 0.015 ? (stuckTicks + 1) : 0
    }
}

// ============================================================================
// 1. Universal Automated Custom Playtester (--playtest-custom)
// ============================================================================

func runCustomPlaytest(snapPath: String, outDir: String, optionsJSON: String, headless: Bool) -> Int32 {
    guard let doc = readJSONDict(snapPath),
          let optData = optionsJSON.data(using: .utf8),
          let opts = try? JSONSerialization.jsonObject(with: optData) as? [String: Any] else {
        fputs("Invalid custom playtest arguments\n", stderr)
        return 2
    }
    let width = jsonInt(opts["width"], 960)
    let height = jsonInt(opts["height"], 600)
    let renderer: MetalRenderer? = headless ? nil : MetalRenderer()
    let hudRenderer = HUDRenderer()

    let sim = NativeGameSim()
    sim.load(doc: doc, enableAudio: false)
    let playerStart = sim.player?.position ?? .zero
    var trajectory: [[String: Any]] = []
    var photos: [String: String] = [:]
    var actionResults: [[String: Any]] = []

    func sampleTraj() {
        if sim.totalTicks % 3 != 0 { return }
        let p = sim.player?.position ?? .zero
        trajectory.append([
            "tick": sim.totalTicks,
            "time_s": Double(Float(sim.totalTicks) / 60.0),
            "position_m": v3Array(p),
            "surface_layer":sim.floor24,
            "velocity_mps": v3Array(sim.player?.velocity ?? .zero),
            "action_state": sim.player?.actionState.rawValue ?? "idle",
            "anim_clip": sim.world.animator.currentSourceClip,
            "stamina_pct": Double(sim.player?.staminaPct ?? 100.0),
            "hp": Double(sim.player?.hp ?? 100.0),
            "on_floor": sim.player?.onFloor ?? false,
            "gliding": sim.player?.gliding ?? false,
            "climbing": sim.player?.climbing ?? false,
            "crouching": sim.player?.crouching ?? false,
            "shield_surfing": sim.player?.shieldSurfing ?? false,
            "flurry_rush": (sim.player?.flurryRushTimer ?? 0) > 0,
            "in_water": sim.player?.inWater ?? false,
            "swimming": sim.player?.swimming ?? false,
            "floor_entity": sim.player?.floorEntity ?? "",
            "game_status": sim.gameplay?.gameStatus ?? "playing",
        ])
    }
    sampleTraj()

    func tickOnce() {
        sim.stepPhysicsTick(dt: 1.0 / 60.0)
        sampleTraj()
    }

    var lastSave:Data?
    var pastTransitions=0
    actionLoop: for act in (opts["actions"] as? [[String: Any]] ?? []) {
        let atype = jsonStr(act["type"])
        switch atype {
        case "checkpoint":
            let before=sim.totalTicks
            lastSave=try? JSONSerialization.data(withJSONObject:sim.checkpoint(),options:[.sortedKeys])
            actionResults.append(["type":atype,"ok":lastSave != nil,"tick":before])
        case "restore":
            let state=lastSave.flatMap{try? JSONSerialization.jsonObject(with:$0) as? [String:Any]}
            let previous=max(0,sim.world.stream.transitions-1)
            let restored=state.map{sim.restore($0)} ?? false
            if restored {pastTransitions+=previous}
            actionResults.append(["type":atype,"ok":restored,"tick":sim.totalTicks])
        case "traverse":
            let result=sim.traverse(act,tick:tickOnce)
            actionResults.append(result)
            if !jsonBool(result["ok"],false) {break actionLoop}
        case "move_to":
            guard let p = sim.player else {
                actionResults.append(["type": "move_to", "ok": false, "error": "no_player"])
                continue
            }
            var targetXZ = Vec2.zero
            var targetEnt: SceneEntity? = nil
            var targetId = ""
            if let eid = act["entity"] as? String {
                guard let e = sim.world.entities[eid] else {
                    actionResults.append(["type": "move_to", "ok": false, "error": "entity_missing", "entity": eid])
                    continue
                }
                targetEnt = e; targetId = eid
                targetXZ = Vec2(e.worldTransform.translationVec.x, e.worldTransform.translationVec.z)
            } else {
                targetXZ = jsonVec2(act["target_xz"])
            }
            let wasVisible = targetEnt?.visible ?? false
            let tol = max(0.15, jsonFloat(act["tolerance_m"], 0.65))
            let maxTicks = max(1, Int(roundf(jsonFloat(act["timeout_s"], 12.0) * 60.0)))
            if jsonStr(act["navigation"]) == "ground" {
                let move = GroundNavigation.move(sim: sim, player: p, targetXZ: targetXZ, entity: targetEnt,
                                                  tolerance: tol, ticks: maxTicks, options: act, tick: tickOnce)
                actionResults.append([
                    "type": "move_to", "ok": move.ok, "reason": move.reason, "entity": targetId,
                    "target_xz": [Double(move.target.x), Double(move.target.y)],
                    "final_position_m": v3Array(p.position), "navigation": move.report,
                    "final_distance_m": Double(simd_distance(Vec2(p.position.x, p.position.z), move.target)),
                ])
                continue
            }
            let sprint = jsonBool(act["sprint"], false)
            let autoJump = jsonBool(act["auto_jump"], true)
            var reached = false
            var reason = "timeout"
            var stuckTicks = 0
            var lastPos = p.position
            for _ in 0..<maxTicks {
                if let te = targetEnt {
                    if te.visible {
                        targetXZ = Vec2(te.worldTransform.translationVec.x, te.worldTransform.translationVec.z)
                    } else if wasVisible {
                        reached = true; reason = "target_collected"; break
                    }
                }
                let rem = simd_distance(Vec2(p.position.x, p.position.z), targetXZ)
                if rem <= tol { reached = true; reason = "reached"; break }
                sim.steerToward(targetXZ: targetXZ, sprint: sprint, autoJump: autoJump, stuckTicks: &stuckTicks, lastPos: &lastPos)
                tickOnce()
                sim.updateStuck(stuckTicks: &stuckTicks, lastPos: &lastPos)
            }
            sim.input.releaseAll()
            actionResults.append([
                "type": "move_to", "ok": reached, "reason": reason, "entity": targetId,
                "target_xz": [Double(targetXZ.x), Double(targetXZ.y)],
                "final_position_m": v3Array(p.position),
                "final_distance_m": Double(simd_distance(Vec2(p.position.x, p.position.z), targetXZ)),
            ])

        case "input":
            let acts = (act["actions"] as? [Any] ?? []).compactMap { $0 as? String }
            let ticks = max(1, Int(roundf(jsonFloat(act["duration_s"], 0.5) * 60.0)))
            sim.input.releaseAll(clearEdges: true)
            for t in 0..<ticks {
                if t == 0 { for a in acts { sim.input.press(a) } }
                else if t == 2 { sim.input.release("jump"); sim.input.release("interact") }
                tickOnce()
            }
            sim.input.releaseAll(clearEdges: true)
            actionResults.append(["type": "input", "ok": true, "actions": acts, "ticks": ticks])

        case "interact":
            sim.input.releaseAll()
            sim.input.press("interact")
            tickOnce()
            tickOnce()
            sim.input.release("interact")
            tickOnce()
            tickOnce()
            actionResults.append(["type": "interact", "ok": true])

        case "look_at":
            guard let p = sim.player else {
                actionResults.append(["type": "look_at", "ok": false, "error": "no_player"])
                continue
            }
            var targetXZ = Vec2.zero
            if let eid = act["entity"] as? String, let e = sim.world.entities[eid] {
                targetXZ = Vec2(e.worldTransform.translationVec.x, e.worldTransform.translationVec.z)
            } else {
                targetXZ = jsonVec2(act["target_xz"])
            }
            let dx = targetXZ.x - p.position.x, dz = targetXZ.y - p.position.z
            if dx * dx + dz * dz > 1e-6 { p.heading = atan2f(-dx, -dz) }
            actionResults.append(["type": "look_at", "ok": true, "heading_deg": Double(rad2deg(p.heading))])

        case "wait":
            let ticks = max(1, Int(roundf(jsonFloat(act["seconds"], 1.0) * 60.0)))
            for _ in 0..<ticks { tickOnce() }
            actionResults.append(["type": "wait", "ok": true, "ticks": ticks])

        case "capture":
            let label = jsonStr(act["label"], "shot_\(photos.count)")
            guard !label.isEmpty, label.utf8.count<=160, !label.contains("/"), !label.contains("\\"),
                  label.rangeOfCharacter(from:.controlCharacters)==nil else {
                actionResults.append(["type":"capture","ok":false,"error":"invalid_label"]);continue
            }
            if headless || renderer == nil {
                actionResults.append(["type": "capture", "ok": true, "label": label, "skipped": "headless"])
            } else if let ren = renderer,
                      let cam = sim.activeCamera(cameraName: jsonStr(act["camera"], "follow"), viewSpec: act["view"] as? [String: Any] ?? [:]) {
                let fname = label + ".png"
                let fullPath = URL(fileURLWithPath: outDir).appendingPathComponent(fname).path
                let hudTex = sim.gameplay.flatMap {
                    hudRenderer.textureFor(device: ren.device, width: width, height: height, objective: $0.objectiveText, counters: $0.formattedCounters(), banner: $0.bannerText, prompt: $0.promptText, controlsHint: "",atlas:IslandMap24(sim))
                }
                let ok = ren.renderOffscreenPNG(world: sim.world, camera: cam, width: width, height: height, outputPNG: fullPath, hudTexture: hudTex)
                if ok { photos[label] = fname }
                actionResults.append(["type": "capture", "ok": ok, "label": label, "file": fname])
            } else {
                actionResults.append(["type": "capture", "ok": false, "label": label, "error": "camera_missing"])
            }

        default:
            actionResults.append(["type": atype, "ok": false, "error": "unknown_action"])
        }
    }

    // Evaluate assertions
    let gpSnap = sim.gameplay?.snapshot(sinceEvent: 0) ?? [:]
    let vars = gpSnap["variables"] as? [String: Any] ?? [:]
    let events = gpSnap["new_events"] as? [[String: Any]] ?? []
    let fired = gpSnap["fired_rules"] as? [String: Int] ?? [:]
    var assertionResults: [[String: Any]] = []
    var allAssertionsOk = true

    for a in (opts["assertions"] as? [[String: Any]] ?? []) {
        let atype = jsonStr(a["type"])
        var passed = false
        var actual: Any = NSNull()
        var expected: Any = a["value"] ?? NSNull()
        switch atype {
        case "var":
            let vn = jsonStr(a["var"])
            if let v = vars[vn] {
                actual = v
                passed = compareValues(v, jsonStr(a["op"], "=="), expected)
            }
        case "game_status":
            let st = jsonStr(gpSnap["game_status"], "playing")
            actual = st
            passed = st == jsonStr(expected)
        case "event_fired":
            let ev = jsonStr(a["event"]), ee = jsonStr(a["entity"])
            let minC = jsonInt(a["min_count"], 1)
            let hits = events.filter { jsonStr($0["event"]) == ev && (ee.isEmpty || jsonStr($0["entity"]) == ee) }.count
            actual = hits; expected = minC; passed = hits >= minC
        case "rule_fired":
            let rid = jsonStr(a["rule_id"])
            let minR = jsonInt(a["min_count"], 1)
            let cnt = fired[rid] ?? 0
            actual = cnt; expected = minR; passed = cnt >= minR
        case "entity":
            let eid = jsonStr(a["entity"])
            if let ent = sim.world.entities[eid] {
                let p0 = sim.initialPositions[eid] ?? ent.position
                let moved = simd_distance(p0, ent.position)
                let rb = sim.physics.bodies[eid]
                let pos = rb?.body.position ?? ent.position
                let okVis = (a["visible"] == nil) || (ent.visible == jsonBool(a["visible"], true))
                let okMove = (a["moved_min_m"] == nil) || (moved >= jsonFloat(a["moved_min_m"]))
                let okYMin = (a["y_min_m"] == nil) || (pos.y >= jsonFloat(a["y_min_m"]))
                let okYMax = (a["y_max_m"] == nil) || (pos.y <= jsonFloat(a["y_max_m"]))
                let okSubMin = (a["submerged_min"] == nil) || ((rb?.submergedFraction ?? 0) >= jsonFloat(a["submerged_min"]))
                let okSubMax = (a["submerged_max"] == nil) || ((rb?.submergedFraction ?? 0) <= jsonFloat(a["submerged_max"]))
                let okWater = (a["in_water"] == nil) || ((rb?.inWater ?? false) == jsonBool(a["in_water"], false))
                let okFire = (a["on_fire"] == nil) || ((rb?.onFire ?? false) == jsonBool(a["on_fire"], false))
                passed = okVis && okMove && okYMin && okYMax && okSubMin && okSubMax && okWater && okFire
                var actDict: [String: Any] = ["visible": ent.visible, "moved_m": Double(moved), "position_m": v3Array(pos)]
                if let snap = sim.physics.bodySnapshot(eid) { actDict["physics"] = snap }
                actual = actDict
            } else {
                actual = "entity_missing"
            }
        case "player_near":
            if let p = sim.player {
                var txz: Vec2? = nil
                if let eid = a["entity"] as? String, let e = sim.world.entities[eid] {
                    txz = Vec2(e.worldTransform.translationVec.x, e.worldTransform.translationVec.z)
                } else if a["target_xz"] != nil {
                    txz = jsonVec2(a["target_xz"])
                }
                if let t = txz {
                    let d = simd_distance(Vec2(p.position.x, p.position.z), t)
                    let lim = jsonFloat(a["within_m"], 2.0)
                    actual = Double(d); expected = Double(lim); passed = d <= lim
                }
            }
        case "distance_min":
            let lim = jsonFloat(a["meters"], 1.0)
            actual = Double(sim.distanceM); expected = Double(lim); passed = sim.distanceM >= lim
        default: break
        }
        if !passed { allAssertionsOk = false }
        assertionResults.append(["assertion": a, "passed": passed, "actual": actual, "expected": expected])
    }

    let allActionsOk = actionResults.allSatisfy { jsonBool($0["ok"], false) || $0["skipped"] != nil }
    let navigationFailed = zip(opts["actions"] as? [[String:Any]] ?? [], actionResults).contains { action, result in
        jsonStr(action["navigation"]) == "ground" && !jsonBool(result["ok"], false)
    }
    let passed = allAssertionsOk && !navigationFailed && (allActionsOk || (!assertionResults.isEmpty && !actionResults.contains{["traverse","restore","checkpoint"].contains(jsonStr($0["type"])) && !jsonBool($0["ok"],false)}))
    let trajURL = URL(fileURLWithPath: outDir).appendingPathComponent("trajectory.json")
    try? stringifyJSON(["samples": trajectory]).write(to: trajURL, atomically: true, encoding: .utf8)

    let payload: [String: Any] = [
        "ok": passed,
        "reason": !allAssertionsOk ? "assertion_failed" : (passed ? "" : "action_failed"),
        "mode": headless ? "headless" : "gpu",
        "driver": headless ? "headless" : "metal",
        "gpu": renderer?.device.name ?? "headless",
        "simulation_hz": 60,
        "ticks": sim.totalTicks,
        "duration_s": Double(Float(sim.totalTicks) / 60.0),
        "distance_m": Double(sim.distanceM),
        "player_start_m": v3Array(playerStart),
        "player_end_m": v3Array(sim.player?.position ?? .zero),
        "region_transitions": pastTransitions+sim.journeyTransitions+sim.world.stream.transitions,
        "streaming":sim.world.stream.pages.stats,
        "region_stream":sim.regionBank30?.stats ?? [:],
        "story_trace":sim.gameplay?.storyTrace25 ?? [],"weather":sim.world.rain.describe(),
        "surface_layer":sim.floor24,"passages":sim.passageLog,
        "action_results": actionResults,
        "assertions": assertionResults,
        "entities_moved": sim.entitiesMovedDict(),
        "gameplay": gpSnap,
        "physics": sim.physics.snapshot(),
        "combatants": sim.combat.snapshot(world: sim.world),
        "player_state": sim.player?.stateSnapshot() ?? [:],
        "photos": photos,
    ]
    print("VENUS_CUSTOM_PLAYTEST " + stringifyJSON(payload))
    return 0
}

// ============================================================================
// 2. Live Interactive Playtest Session Daemon (--playtest-session)
// ============================================================================

final class NativePlaytestSessionDaemon {
    let infoPath: String
    let token: String
    var snapPath: String
    let idleTimeoutS: Double
    let headless: Bool
    let defaultW: Int
    let defaultH: Int

    var sim = NativeGameSim()
    var renderer: MetalRenderer? = nil
    let hudRenderer = HUDRenderer()

    init(infoPath: String, token: String, snapPath: String, idleTimeoutS: Double, width: Int, height: Int, headless: Bool) {
        self.infoPath = infoPath
        self.token = token
        self.snapPath = snapPath
        self.idleTimeoutS = max(5.0, idleTimeoutS)
        self.defaultW = width
        self.defaultH = height
        self.headless = headless
    }

    private func buildObservation(sinceEvent: Int) -> [String: Any] {
        var playerInfo: [String: Any] = ["exists": sim.player != nil]
        if let p = sim.player {
            playerInfo = p.stateSnapshot()
            playerInfo["exists"] = true
        }
        return [
            "tick": sim.totalTicks,
            "time_s": Double(Float(sim.totalTicks) / 60.0),
            "mode": headless ? "headless" : "gpu",
            "driver": headless ? "headless" : "metal",
            "player": playerInfo,"surface_layer":sim.floor24,"passages":sim.passageLog,
            "gameplay": sim.gameplay?.snapshot(sinceEvent: sinceEvent) ?? [:],
            "physics": sim.physics.snapshot(),
            "combatants": sim.combat.snapshot(world: sim.world),
            "entities_moved": sim.entitiesMovedDict(),
        ]
    }

    private func maybeCapture(_ params: [String: Any], into obs: inout [String: Any]) {
        guard jsonBool(params["capture"], false) else { return }
        if headless || renderer == nil {
            obs["capture_note"] = ["skipped": "headless"]
            return
        }
        let outPNG = jsonStr(params["output_png"])
        guard !outPNG.isEmpty, let ren = renderer else { return }
        let w = jsonInt(params["width"], defaultW)
        let h = jsonInt(params["height"], defaultH)
        let camName = jsonStr(params["camera"], "follow")
        let vspec = params["view"] as? [String: Any] ?? [:]
        guard let cam = sim.activeCamera(cameraName: camName, viewSpec: vspec) else {
            obs["capture_note"] = ["error": "camera_missing"]
            return
        }
        let hudTex = sim.gameplay.flatMap {
            hudRenderer.textureFor(device: ren.device, width: w, height: h, objective: $0.objectiveText, counters: $0.formattedCounters(), banner: $0.bannerText, prompt: $0.promptText, controlsHint: "",atlas:IslandMap24(sim))
        }
        if ren.renderOffscreenPNG(world: sim.world, camera: cam, width: w, height: h, outputPNG: outPNG, hudTexture: hudTex) {
            obs["screenshot_png"] = outPNG
        } else {
            obs["capture_note"] = ["error": "save_failed"]
        }
    }

    private func handleStep(_ params: [String: Any]) -> [String: Any] {
        let sinceEvent = jsonInt(params["since_event"], 0)
        let prevVars = sim.gameplay?.variables ?? [:]
        var stepsLimit = jsonInt(params["steps"], 0)
        if stepsLimit <= 0 {
            let defS: Float = params["move_to"] != nil ? 3.0 : 0.5
            stepsLimit = max(1, Int(roundf(jsonFloat(params["duration_s"], defS) * 60.0)))
        }
        stepsLimit = max(1, min(stepsLimit, 1800))

        var distMoved: Float = 0
        var executed = 0
        var reachedTarget: Bool? = nil
        var moveReason = ""
        var navigation: [String:Any]?
        sim.input.releaseAll(clearEdges: true)

        if let rawMT = params["move_to"] {
            guard let p = sim.player else { return ["ok": false, "error": "no_player"] }
            var targetXZ = Vec2.zero
            var targetEnt: SceneEntity? = nil
            if let eid = rawMT as? String {
                guard let e = sim.world.entities[eid] else { return ["ok": false, "error": "entity_missing", "entity": eid] }
                targetEnt = e
                targetXZ = Vec2(e.worldTransform.translationVec.x, e.worldTransform.translationVec.z)
            } else {
                targetXZ = jsonVec2(rawMT)
            }
            let wasVisible = targetEnt?.visible ?? false
            let tol = max(0.15, jsonFloat(params["tolerance_m"], 0.65))
            if jsonStr(params["navigation"]) == "ground" {
                let move = GroundNavigation.move(sim: sim, player: p, targetXZ: targetXZ, entity: targetEnt,
                                                  tolerance: tol, ticks: stepsLimit, options: params) {
                    let prev = p.position
                    sim.stepPhysicsTick()
                    executed += 1
                    distMoved += simd_distance(prev, p.position)
                }
                reachedTarget = move.ok
                moveReason = move.reason
                navigation = move.report
            } else {
                let sprint = jsonBool(params["sprint"], false)
                let autoJump = jsonBool(params["auto_jump"], true)
                var stuckTicks = 0
                var lastPos = p.position
                reachedTarget = false
                moveReason = "step_limit"
                for _ in 0..<stepsLimit {
                    if let te = targetEnt {
                        if te.visible { targetXZ = Vec2(te.worldTransform.translationVec.x, te.worldTransform.translationVec.z) }
                        else if wasVisible { reachedTarget = true; moveReason = "target_collected"; break }
                    }
                    if simd_distance(Vec2(p.position.x, p.position.z), targetXZ) <= tol {
                        reachedTarget = true; moveReason = "reached"; break
                    }
                    sim.steerToward(targetXZ: targetXZ, sprint: sprint, autoJump: autoJump, stuckTicks: &stuckTicks, lastPos: &lastPos)
                    let prev = p.position
                    sim.stepPhysicsTick()
                    executed += 1
                    distMoved += simd_distance(prev, p.position)
                    sim.updateStuck(stuckTicks: &stuckTicks, lastPos: &lastPos)
                }
            }
        } else {
            let inputs = (params["inputs"] as? [Any] ?? []).compactMap { $0 as? String }
            if params["look_yaw_deg"] != nil, let p = sim.player {
                p.heading = deg2rad(jsonFloat(params["look_yaw_deg"]))
            }
            for t in 0..<stepsLimit {
                if t == 0 { for a in inputs { sim.input.press(a) } }
                else if t == 2 { sim.input.release("jump"); sim.input.release("interact") }
                let prev = sim.player?.position ?? .zero
                sim.stepPhysicsTick()
                executed += 1
                if let p = sim.player { distMoved += simd_distance(prev, p.position) }
            }
        }
        sim.input.releaseAll(clearEdges: true)

        var obs = buildObservation(sinceEvent: sinceEvent)
        obs["steps_executed"] = executed
        obs["distance_moved_m"] = Double(distMoved)
        if let navigation = navigation { obs["navigation"] = navigation }
        if let rt = reachedTarget { obs["reached_target"] = rt; obs["move_reason"] = moveReason }
        var changedVars: [String: Any] = [:]
        if let cur = sim.gameplay?.variables {
            for (k, v) in cur {
                if !valuesEqual(prevVars[k], v) {
                    changedVars[k] = ["before": prevVars[k] ?? NSNull(), "after": v]
                }
            }
        }
        obs["changed_vars"] = changedVars
        maybeCapture(params, into: &obs)
        return ["ok": true, "result": obs]
    }

    func run() -> Int32 {
        signal(SIGPIPE, SIG_IGN)
        if !headless { renderer = MetalRenderer() }
        guard let doc = readJSONDict(snapPath) else { return 2 }
        sim.load(doc: doc, enableAudio: false)

        let sock = socket(AF_INET, SOCK_STREAM, 0)
        guard sock >= 0 else { return 3 }
        var yes: Int32 = 1
        setsockopt(sock, SOL_SOCKET, SO_REUSEADDR, &yes, socklen_t(MemoryLayout<Int32>.size))
        var addr = sockaddr_in()
        addr.sin_len = UInt8(MemoryLayout<sockaddr_in>.size)
        addr.sin_family = sa_family_t(AF_INET)
        addr.sin_port = 0
        addr.sin_addr.s_addr = inet_addr("127.0.0.1")
        let bindRes = withUnsafePointer(to: &addr) {
            $0.withMemoryRebound(to: sockaddr.self, capacity: 1) { bind(sock, $0, socklen_t(MemoryLayout<sockaddr_in>.size)) }
        }
        guard bindRes == 0, listen(sock, 16) == 0 else { close(sock); return 3 }
        var bound = sockaddr_in()
        var boundLen = socklen_t(MemoryLayout<sockaddr_in>.size)
        _ = withUnsafeMutablePointer(to: &bound) {
            $0.withMemoryRebound(to: sockaddr.self, capacity: 1) { getsockname(sock, $0, &boundLen) }
        }
        let info: [String: Any] = [
            "port": Int(UInt16(bigEndian: bound.sin_port)),
            "pid": Int(getpid()),
            "mode": headless ? "headless" : "gpu",
            "driver": headless ? "headless" : "metal",
            "gpu": renderer?.device.name ?? "headless",
        ]
        let tmpPath = infoPath + ".tmp"
        if let d = try? JSONSerialization.data(withJSONObject: info) {
            try? d.write(to: URL(fileURLWithPath: tmpPath))
            _ = rename(tmpPath, infoPath)
        }
        print("VENUS_SESSION_READY " + stringifyJSON(info))
        fflush(stdout)

        var lastActive = Date().timeIntervalSinceReferenceDate
        while true {
            var pfd = pollfd(fd: sock, events: Int16(POLLIN), revents: 0)
            if poll(&pfd, 1, 200) > 0 && (pfd.revents & Int16(POLLIN)) != 0 {
                let client = accept(sock, nil, nil)
                if client >= 0 {
                    var noDelay: Int32 = 1
                    setsockopt(client, IPPROTO_TCP, TCP_NODELAY, &noDelay, socklen_t(MemoryLayout<Int32>.size))
                    lastActive = Date().timeIntervalSinceReferenceDate
                    let line = readLineFromFD(client)
                    var resp: [String: Any] = ["ok": false, "error": "invalid_json"]
                    var shouldExit = false
                    if let d = line.data(using: .utf8),
                       let req = try? JSONSerialization.jsonObject(with: d) as? [String: Any] {
                        if jsonStr(req["token"]) != token {
                            resp = ["ok": false, "error": "unauthorized"]
                        } else {
                            let cmd = jsonStr(req["cmd"])
                            let params = req["params"] as? [String: Any] ?? [:]
                            switch cmd {
                            case "ping":
                                resp = ["ok": true, "result": ["pid": Int(getpid()), "tick": sim.totalTicks]]
                            case "shutdown":
                                resp = ["ok": true, "shutdown": true]; shouldExit = true
                            case "observe":
                                var obs = buildObservation(sinceEvent: jsonInt(params["since_event"], 0))
                                maybeCapture(params, into: &obs)
                                resp = ["ok": true, "result": obs]
                            case "step":
                                resp = handleStep(params)
                            case "reset":
                                let nextSnap = jsonStr(params["snapshot"], snapPath)
                                if let nextDoc = readJSONDict(nextSnap) {
                                    snapPath = nextSnap
                                    renderer?.resetWorldCaches()
                                    sim.load(doc: nextDoc, enableAudio: false)
                                    var obs = buildObservation(sinceEvent: 0)
                                    maybeCapture(params, into: &obs)
                                    resp = ["ok": true, "result": obs]
                                } else {
                                    resp = ["ok": false, "error": "snapshot_missing"]
                                }
                            default:
                                resp = ["ok": false, "error": "unknown_command", "cmd": cmd]
                            }
                        }
                    }
                    writeLineToFD(client, stringifyJSON(resp) + "\n")
                    close(client)
                    lastActive = Date().timeIntervalSinceReferenceDate
                    if shouldExit { break }
                }
            } else if Date().timeIntervalSinceReferenceDate - lastActive >= idleTimeoutS {
                break
            }
        }
        close(sock)
        return 0
    }
}
