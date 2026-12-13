import Foundation
import simd

// ============================================================================
// Venus Action Profile (Loaded from Station/venus_action_profile.json)
// ============================================================================

final class VenusActionProfile {
    static let shared = VenusActionProfile()

    // Locomotion
    var walkSpeedMps: Float = 4.6
    var sprintSpeedMps: Float = 7.2
    var crouchSpeedMps: Float = 2.45
    var crouchStealthFactor: Float = 0.40
    var jumpSpeedMps: Float = 5.6
    var coyoteTimeS: Float = 0.12
    var jumpBufferS: Float = 0.12
    var hardLandSpeedMps: Float = 13.5
    var standingHeightM: Float = 1.55
    var crouchHeightM: Float = 1.05
    var capsuleRadiusM: Float = 0.30

    // Stamina Wheel
    var maxStamina: Float = 100.0
    var staminaRegenPerS: Float = 38.0
    var staminaRegenDelayS: Float = 0.55
    var sprintDrainPerS: Float = 14.0
    var climbMoveDrainPerS: Float = 8.5
    var climbJumpCost: Float = 16.0
    var glideDrainPerS: Float = 4.5
    var swimDashCost: Float = 16.0
    var chargeAttackDrainPerS: Float = 26.0

    // Climbing & Clamber
    var climbSpeedMps: Float = 2.15
    var climbLateralSpeedMps: Float = 1.85
    var climbJumpHeightM: Float = 1.55
    var climbJumpDurationS: Float = 0.32
    var wallGrabDistM: Float = 0.68
    var minWallHeightM: Float = 1.35
    var maxWallSlopeY: Float = 0.42
    var clamberDurationS: Float = 0.38
    var wetSlipIntervalS: Float = 1.15
    var wetSlipDropM: Float = 0.72

    // Combat, Dodge, Parry & Flurry Rush
    var maxHp: Float = 100.0
    var baseSwordDamage: Float = 20.0
    var swordReachM: Float = 2.35
    var swordArcDeg: Float = 115.0
    var spinReachM: Float = 3.0
    var jumpSlamRadiusM: Float = 2.8
    var comboWindowS: Float = 0.42
    var chargeHoldS: Float = 0.45
    var hitstopS: Float = 0.045
    var guardArcDeg: Float = 135.0
    var parryWindowS: Float = 0.28
    var parryDurationS: Float = 0.55
    var parryReflectSpeedMult: Float = 1.85
    var dodgeDurationS: Float = 0.42
    var dodgeIFramesS: Float = 0.30
    var backflipSpeedMps: Float = 7.4
    var backflipUpMps: Float = 4.2
    var sidestepSpeedMps: Float = 8.0
    var sidestepUpMps: Float = 2.6
    var flurryRushDurationS: Float = 2.6
    var flurryRushTimeScale: Float = 0.22
    var flurryRushDetectDistM: Float = 4.2
    var flurryRushDamageMult: Float = 1.5
    var lockOnRangeM: Float = 14.0
    var impulseScaleNs: Float = 0.22

    // Shield Surf
    var surfEntryBoostMps: Float = 4.2
    var surfSlopeAccelMps2: Float = 14.5
    var surfMaxSpeedMps: Float = 14.5
    var surfFlatFriction: Float = 0.16
    var surfSlopeFriction: Float = 0.04
    var surfTurnRateRadS: Float = 2.8
    var surfJumpSpeedMps: Float = 5.8

    init() {
        let doc = ResourcePaths.profileJSON("venus_action_profile.json")
        if let loc = doc["locomotion"] as? [String: Any] {
            walkSpeedMps = jsonFloat(loc["walk_speed_mps"], walkSpeedMps)
            sprintSpeedMps = jsonFloat(loc["sprint_speed_mps"], sprintSpeedMps)
            crouchSpeedMps = jsonFloat(loc["crouch_speed_mps"], crouchSpeedMps)
            crouchStealthFactor = jsonFloat(loc["crouch_stealth_factor"], crouchStealthFactor)
            jumpSpeedMps = jsonFloat(loc["jump_speed_mps"], jumpSpeedMps)
            coyoteTimeS = jsonFloat(loc["coyote_time_s"], coyoteTimeS)
            jumpBufferS = jsonFloat(loc["jump_buffer_s"], jumpBufferS)
            hardLandSpeedMps = jsonFloat(loc["hard_land_speed_mps"], hardLandSpeedMps)
        }
        if let st = doc["stamina"] as? [String: Any] {
            maxStamina = jsonFloat(st["max_stamina"], maxStamina)
            staminaRegenPerS = jsonFloat(st["regen_per_s"], staminaRegenPerS)
            staminaRegenDelayS = jsonFloat(st["regen_delay_s"], staminaRegenDelayS)
            sprintDrainPerS = jsonFloat(st["sprint_drain_per_s"], sprintDrainPerS)
            climbMoveDrainPerS = jsonFloat(st["climb_move_drain_per_s"], climbMoveDrainPerS)
            climbJumpCost = jsonFloat(st["climb_jump_cost"], climbJumpCost)
            glideDrainPerS = jsonFloat(st["glide_drain_per_s"], glideDrainPerS)
            swimDashCost = jsonFloat(st["swim_dash_cost"], swimDashCost)
            chargeAttackDrainPerS = jsonFloat(st["charge_attack_drain_per_s"], chargeAttackDrainPerS)
        }
        if let cl = doc["climbing"] as? [String: Any] {
            climbSpeedMps = jsonFloat(cl["climb_speed_mps"], climbSpeedMps)
            climbLateralSpeedMps = jsonFloat(cl["climb_lateral_speed_mps"], climbLateralSpeedMps)
            climbJumpHeightM = jsonFloat(cl["climb_jump_height_m"], climbJumpHeightM)
            climbJumpDurationS = jsonFloat(cl["climb_jump_duration_s"], climbJumpDurationS)
            wallGrabDistM = jsonFloat(cl["wall_grab_dist_m"], wallGrabDistM)
            minWallHeightM = jsonFloat(cl["min_wall_height_m"], minWallHeightM)
            maxWallSlopeY = jsonFloat(cl["max_wall_slope_y"], maxWallSlopeY)
            clamberDurationS = jsonFloat(cl["clamber_duration_s"], clamberDurationS)
            wetSlipIntervalS = jsonFloat(cl["wet_slip_interval_s"], wetSlipIntervalS)
            wetSlipDropM = jsonFloat(cl["wet_slip_drop_m"], wetSlipDropM)
        }
        if let cb = doc["combat"] as? [String: Any] {
            maxHp = jsonFloat(cb["max_hp"], maxHp)
            baseSwordDamage = jsonFloat(cb["base_sword_damage"], baseSwordDamage)
            swordReachM = jsonFloat(cb["sword_reach_m"], swordReachM)
            swordArcDeg = jsonFloat(cb["sword_arc_deg"], swordArcDeg)
            spinReachM = jsonFloat(cb["spin_reach_m"], spinReachM)
            jumpSlamRadiusM = jsonFloat(cb["jump_slam_radius_m"], jumpSlamRadiusM)
            comboWindowS = jsonFloat(cb["combo_window_s"], comboWindowS)
            chargeHoldS = jsonFloat(cb["charge_hold_s"], chargeHoldS)
            hitstopS = jsonFloat(cb["hitstop_s"], hitstopS)
            guardArcDeg = jsonFloat(cb["guard_arc_deg"], guardArcDeg)
            parryWindowS = jsonFloat(cb["parry_window_s"], parryWindowS)
            parryDurationS = jsonFloat(cb["parry_duration_s"], parryDurationS)
            parryReflectSpeedMult = jsonFloat(cb["parry_reflect_speed_mult"], parryReflectSpeedMult)
            dodgeDurationS = jsonFloat(cb["dodge_duration_s"], dodgeDurationS)
            dodgeIFramesS = jsonFloat(cb["dodge_iframes_s"], dodgeIFramesS)
            backflipSpeedMps = jsonFloat(cb["backflip_speed_mps"], backflipSpeedMps)
            backflipUpMps = jsonFloat(cb["backflip_up_mps"], backflipUpMps)
            sidestepSpeedMps = jsonFloat(cb["sidestep_speed_mps"], sidestepSpeedMps)
            sidestepUpMps = jsonFloat(cb["sidestep_up_mps"], sidestepUpMps)
            flurryRushDurationS = jsonFloat(cb["flurry_rush_duration_s"], flurryRushDurationS)
            flurryRushTimeScale = jsonFloat(cb["flurry_rush_time_scale"], flurryRushTimeScale)
            flurryRushDetectDistM = jsonFloat(cb["flurry_rush_detect_dist_m"], flurryRushDetectDistM)
            flurryRushDamageMult = jsonFloat(cb["flurry_rush_damage_mult"], flurryRushDamageMult)
            lockOnRangeM = jsonFloat(cb["lock_on_range_m"], lockOnRangeM)
            impulseScaleNs = jsonFloat(cb["impulse_scale_ns"], impulseScaleNs)
        }
        if let sf = doc["shield_surf"] as? [String: Any] {
            surfEntryBoostMps = jsonFloat(sf["entry_boost_mps"], surfEntryBoostMps)
            surfSlopeAccelMps2 = jsonFloat(sf["slope_accel_mps2"], surfSlopeAccelMps2)
            surfMaxSpeedMps = jsonFloat(sf["max_speed_mps"], surfMaxSpeedMps)
            surfFlatFriction = jsonFloat(sf["flat_friction"], surfFlatFriction)
            surfSlopeFriction = jsonFloat(sf["slope_friction"], surfSlopeFriction)
            surfTurnRateRadS = jsonFloat(sf["turn_rate_rads"], surfTurnRateRadS)
            surfJumpSpeedMps = jsonFloat(sf["jump_speed_mps"], surfJumpSpeedMps)
        }
    }
}

// ============================================================================
// Player Action State Enumeration
// ============================================================================

enum PlayerActionState: String {
    case idle
    case walk
    case run
    case sprint
    case brake
    case crouchIdle = "crouch_idle"
    case crouchWalk = "crouch_walk"
    case jump
    case fall
    case land
    case hardLand = "hard_land"
    case glide
    case climbIdle = "climb_idle"
    case climbMove = "climb_move"
    case climbJump = "climb_jump"
    case climbSlip = "climb_slip"
    case clamber
    case swimIdle = "swim_idle"
    case swimMove = "swim_move"
    case swimDash = "swim_dash"
    case waterDive = "water_dive"
    case attack1 = "attack_1"
    case attack2 = "attack_2"
    case attack3 = "attack_3"
    case attack4 = "attack_4"
    case attackDash = "attack_dash"
    case attackJump = "attack_jump"
    case attackJumpLand = "attack_jump_land"
    case attackChargeHold = "attack_charge_hold"
    case attackCharge = "attack_charge"
    case attackRush = "attack_rush"
    case `guard` = "guard"
    case parry
    case backflip
    case sidestepL = "sidestep_l"
    case sidestepR = "sidestep_r"
    case shieldSurf = "shield_surf"
    case hurt
}

// ============================================================================
// Dynamic Action VFX (Sword Slash Arcs, Spin Rings, Parry / Flurry Sparks)
// ============================================================================

final class ActionVFXManager {
    struct FXItem {
        var entity: SceneEntity
        var ageS: Float
        var lifeS: Float
        var baseScale: Vec3
        var endScale: Vec3
        var spinRateRadS: Float
        var riseMps: Float
    }

    private var activeFX: [FXItem] = []
    private var nextId: Int = 0

    func clear(world: VenusWorld) {
        for fx in activeFX {
            world.entities.removeValue(forKey: fx.entity.id)
            world.entityList.removeAll { $0.id == fx.entity.id }
        }
        activeFX.removeAll()
    }

    private func buildArcMesh(innerR: Float, outerR: Float, sweepRad: Float, segments: Int = 20) -> MeshData {
        var verts: [VertexGPU] = []
        var idxs: [UInt32] = []
        let half = sweepRad * 0.5
        for i in 0...segments {
            let t = Float(i) / Float(segments)
            let a = -half + t * sweepRad
            let s = sinf(a), c = cosf(a)
            let pIn = Vec3(s * innerR, 0, -c * innerR)
            let pOut = Vec3(s * outerR, 0, -c * outerR)
            verts.append(VertexGPU(position: pIn, normal: Vec3(0, 1, 0), uv: Vec2(t, 0), uv2: .zero, color: Vec4(1, 1, 1, 1), tangent: Vec4(1, 0, 0, 1)))
            verts.append(VertexGPU(position: pOut, normal: Vec3(0, 1, 0), uv: Vec2(t, 1), uv2: .zero, color: Vec4(1, 1, 1, 1), tangent: Vec4(1, 0, 0, 1)))
        }
        for i in 0..<segments {
            let i0 = UInt32(i * 2)
            idxs.append(contentsOf: [i0, i0 + 1, i0 + 2, i0 + 1, i0 + 3, i0 + 2])
        }
        return MeshData(vertices: verts, indices: idxs)
    }

    func spawnSlashArc(
        world: VenusWorld,
        position: Vec3,
        yawRad: Float,
        tiltRad: Float,
        radius: Float = 1.85,
        sweepDeg: Float = 135.0,
        hexColor: String = "#7CE8FF",
        lifeS: Float = 0.24,
        spinRate: Float = 7.5
    ) {
        nextId += 1
        let eid = "_fx.slash.\(nextId)"
        let ent = SceneEntity(raw: ["id": eid, "kind": "vfx", "name": "SwordSlashArc"])
        ent.position = position
        ent.rotationRad = Vec3(0, yawRad, tiltRad)

        var mat = MaterialSpec()
        var col = parseHexColorLinear(hexColor)
        col.w = 0.86
        mat.baseColor = col
        mat.emissionColor = col.xyz_vec3
        mat.emissionEnergy = 1.65
        mat.roughness = 0.15
        mat.alphaMode = "BLEND"
        mat.doubleSided = true
        mat.shadingClass = 5

        let mesh = buildArcMesh(innerR: radius * 0.62, outerR: radius, sweepRad: deg2rad(sweepDeg), segments: sweepDeg > 260 ? 36 : 20)
        let di = DrawItem(entityId: eid, pickCode: 0, nodeName: "ActionSlashArc", mesh: mesh, material: mat, localTransform: .identity)
        di.castShadow = false
        ent.drawItems.append(di)

        world.entities[eid] = ent
        world.entityList.append(ent)
        activeFX.append(FXItem(
            entity: ent, ageS: 0, lifeS: lifeS,
            baseScale: Vec3(0.75, 1.0, 0.75), endScale: Vec3(1.22, 1.0, 1.22),
            spinRateRadS: spinRate, riseMps: 0.15
        ))
    }

    func spawnBurstRing(
        world: VenusWorld,
        position: Vec3,
        radius: Float = 1.4,
        hexColor: String = "#FFE27A",
        lifeS: Float = 0.34
    ) {
        nextId += 1
        let eid = "_fx.burst.\(nextId)"
        let ent = SceneEntity(raw: ["id": eid, "kind": "vfx", "name": "ActionBurstRing"])
        ent.position = position

        var mat = MaterialSpec()
        var col = parseHexColorLinear(hexColor)
        col.w = 0.90
        mat.baseColor = col
        mat.emissionColor = col.xyz_vec3
        mat.emissionEnergy = 2.1
        mat.roughness = 0.12
        mat.alphaMode = "BLEND"
        mat.doubleSided = true
        mat.shadingClass = 5

        let mesh = buildArcMesh(innerR: radius * 0.58, outerR: radius, sweepRad: TAU_F, segments: 28)
        let di = DrawItem(entityId: eid, pickCode: 0, nodeName: "ActionBurstRing", mesh: mesh, material: mat, localTransform: .identity)
        di.castShadow = false
        ent.drawItems.append(di)

        world.entities[eid] = ent
        world.entityList.append(ent)
        activeFX.append(FXItem(
            entity: ent, ageS: 0, lifeS: lifeS,
            baseScale: Vec3(0.35, 1.0, 0.35), endScale: Vec3(1.65, 1.0, 1.65),
            spinRateRadS: 4.5, riseMps: 0.25
        ))
    }

    func step(world: VenusWorld, dt: Float) {
        guard !activeFX.isEmpty else { return }
        var keep: [FXItem] = []
        keep.reserveCapacity(activeFX.count)
        for var fx in activeFX {
            fx.ageS += dt
            if fx.ageS >= fx.lifeS {
                world.entities.removeValue(forKey: fx.entity.id)
                world.entityList.removeAll { $0.id == fx.entity.id }
                continue
            }
            let t = clampf(fx.ageS / max(fx.lifeS, 1e-4), 0, 1)
            fx.entity.scale = simd_mix(fx.baseScale, fx.endScale, Vec3(repeating: t))
            fx.entity.rotationRad.y += fx.spinRateRadS * dt
            fx.entity.position.y += fx.riseMps * dt
            for di in fx.entity.drawItems {
                di.material.baseColor.w = (1.0 - t) * 0.88
            }
            keep.append(fx)
        }
        activeFX = keep
    }
}

// ============================================================================
// Combatant / Enemy AI & Damageable Gameplay Component
// ============================================================================

final class CombatantActor {
    let entityId: String
    var faction: String        // "enemy", "striker", "dummy", "ally"
    var maxHp: Float
    var hp: Float
    var alive: Bool = true
    var attackDamage: Float
    var attackRangeM: Float
    var attackTelegraphS: Float
    var attackCooldownS: Float
    var detectRadiusM: Float
    var moveSpeedMps: Float
    var knockbackResist: Float

    var state: String = "idle" // idle, chase, telegraph, strike, stagger, cooldown, defeated
    var stateTimer: Float = 0
    var strikeConsumed: Bool = false
    var hitFlashTimer: Float = 0
    var velocity: Vec3 = .zero
    var lastHitSwingId: Int = -1
    var hitsTaken: Int = 0
    var timesParried: Int = 0
    var baseMaterialColors: [Vec4] = []
    var homePosition: Vec3 = .zero

    init(entityId: String, comp: [String: Any], entity: SceneEntity) {
        self.entityId = entityId
        self.faction = jsonStr(comp["faction"], "enemy")
        self.maxHp = max(1.0, jsonFloat(comp["max_hp"], 100.0))
        self.hp = self.maxHp
        self.attackDamage = jsonFloat(comp["attack_damage"], 15.0)
        self.attackRangeM = max(0.8, jsonFloat(comp["attack_range_m"], 2.6))
        self.attackTelegraphS = max(0.15, jsonFloat(comp["attack_telegraph_s"], 0.48))
        self.attackCooldownS = max(0.25, jsonFloat(comp["attack_cooldown_s"], 1.35))
        self.detectRadiusM = max(1.5, jsonFloat(comp["detect_radius_m"], 10.0))
        self.moveSpeedMps = max(0.0, jsonFloat(comp["move_speed_mps"], 2.6))
        self.knockbackResist = clampf(jsonFloat(comp["knockback_resist"], 0.15), 0, 1)
        self.homePosition = entity.position
        self.baseMaterialColors = entity.drawItems.map { $0.material.baseColor }
    }

    var isInPerfectDodgeWindow: Bool {
        alive && (state == "telegraph" || state == "strike")
    }

    func snapshot(entity: SceneEntity?) -> [String: Any] {
        [
            "id": entityId,
            "faction": faction,
            "hp": Double(hp),
            "max_hp": Double(maxHp),
            "alive": alive,
            "state": state,
            "in_telegraph": state == "telegraph",
            "hits_taken": hitsTaken,
            "times_parried": timesParried,
            "position_m": v3Array(entity?.position ?? homePosition),
        ]
    }
}

// ============================================================================
// Combat Sweep & Enemy Simulation Helper
// ============================================================================

struct PlayerAttackSpec {
    var swingId: Int
    var damage: Float
    var reachM: Float
    var arcDeg: Float
    var impulseNs: Float
    var guardBreak: Bool
    var is360: Bool
    var origin: Vec3
    var forwardXZ: Vec3
}

final class ActionCombatSystem {
    var combatants: [CombatantActor] = []
    var combatantById: [String: CombatantActor] = [:]
    var vfx = ActionVFXManager()

    func setup(world: VenusWorld, doc: [String: Any]) {
        combatants.removeAll()
        combatantById.removeAll()
        for raw in (doc["entities"] as? [[String: Any]] ?? []) {
            let eid = jsonStr(raw["id"])
            guard let ent = world.entities[eid] else { continue }
            for comp in (raw["components"] as? [[String: Any]] ?? []) {
                let ctype = jsonStr(comp["type"])
                if ctype == "combatant" || ctype == "damageable" {
                    let c = CombatantActor(entityId: eid, comp: comp, entity: ent)
                    if ctype == "damageable" && comp["faction"] == nil {
                        c.faction = "dummy"
                    }
                    combatants.append(c)
                    combatantById[eid] = c
                }
            }
        }
    }

    func nearestLockTarget(from pos: Vec3, world: VenusWorld, maxRange: Float) -> (id: String, pos: Vec3)? {
        var bestId = ""
        var bestPos = Vec3.zero
        var bestDist = maxRange
        for c in combatants where c.alive && c.faction != "ally" {
            guard let ent = world.entities[c.entityId], ent.visible else { continue }
            let d = simd_distance(pos, ent.worldTransform.translationVec)
            if d < bestDist {
                bestDist = d
                bestId = c.entityId
                bestPos = ent.worldTransform.translationVec
            }
        }
        return bestId.isEmpty ? nil : (bestId, bestPos)
    }

    /// Check if any hostile combatant is currently winding up or striking within perfect-dodge range!
    func findIncomingThreat(near playerPos: Vec3, world: VenusWorld, maxDist: Float) -> CombatantActor? {
        var best: CombatantActor? = nil
        var bestD = maxDist
        for c in combatants where c.isInPerfectDodgeWindow && c.faction != "ally" {
            guard let ent = world.entities[c.entityId], ent.visible else { continue }
            let d = simd_distance(playerPos, ent.worldTransform.translationVec)
            if d <= bestD {
                bestD = d
                best = c
            }
        }
        return best
    }

    /// Apply damage directly (from sword sweep or JS API).
    @discardableResult
    func damageCombatant(
        _ c: CombatantActor,
        amount: Float,
        knockbackVel: Vec3,
        stagger: Bool,
        world: VenusWorld,
        gameplay: NativeGameplayRuntime?,
        attackerId: String = "player"
    ) -> Bool {
        guard c.alive, let ent = world.entities[c.entityId] else { return false }
        c.hp = max(0, c.hp - max(0, amount))
        c.hitsTaken += 1
        c.hitFlashTimer = 0.22
        let kb = knockbackVel * (1.0 - c.knockbackResist)
        c.velocity += kb
        if stagger && c.hp > 0 {
            c.state = "stagger"
            c.stateTimer = 0.75
        }
        vfx.spawnBurstRing(world: world, position: ent.position + Vec3(0, 0.9, 0), radius: 0.95, hexColor: "#FFDC72", lifeS: 0.22)
        gameplay?.emitEvent("on_hit", entityId: c.entityId, detail: [
            "attacker": attackerId,
            "damage": Double(amount),
            "hp_remaining": Double(c.hp),
            "guard_break": stagger,
        ])
        if c.hp <= 0 {
            c.alive = false
            c.state = "defeated"
            ent.visible = false
            ent.colliders.removeAll()
            gameplay?.emitEvent("on_defeat", entityId: c.entityId, detail: ["attacker": attackerId])
        }
        return true
    }

    /// Sweep player's melee weapon arc against both Combatants AND VenusRigidBody physics props!
    func sweepPlayerAttack(
        spec: PlayerAttackSpec,
        world: VenusWorld,
        physics: VenusPhysicsWorld?,
        gameplay: NativeGameplayRuntime?
    ) -> (hitCount: Int, hitEntities: [String]) {
        let cosHalfArc = spec.is360 ? Float(-1.1) : cosf(deg2rad(spec.arcDeg * 0.5))
        var hits: [String] = []

        // 1. Hit Combatant / Damageable gameplay actors
        for c in combatants where c.alive && c.lastHitSwingId != spec.swingId && c.faction != "ally" {
            guard let ent = world.entities[c.entityId], ent.visible else { continue }
            let targetPos = ent.worldTransform.translationVec
            let rel = targetPos - spec.origin
            let distXZ = hypotf(rel.x, rel.z)
            if distXZ > spec.reachM + 0.45 || abs(rel.y) > 2.2 { continue }
            let dirXZ = distXZ > 1e-4 ? Vec3(rel.x / distXZ, 0, rel.z / distXZ) : spec.forwardXZ
            if !spec.is360 && simd_dot(dirXZ, spec.forwardXZ) < cosHalfArc && distXZ > 0.7 { continue }
            c.lastHitSwingId = spec.swingId
            let kbSpeed: Float = spec.guardBreak ? 7.5 : 3.8
            _ = damageCombatant(
                c, amount: spec.damage,
                knockbackVel: dirXZ * kbSpeed + Vec3(0, spec.guardBreak ? 2.4 : 0.8, 0),
                stagger: spec.guardBreak,
                world: world, gameplay: gameplay
            )
            hits.append(c.entityId)
        }

        // 2. Physical Sword-to-RigidBody Coupling (launch wooden crates, bat rolling boulders!)
        if let pw = physics {
            for rb in pw.bodyList {
                guard let ent = world.entities[rb.entityId], ent.visible else { continue }
                if combatantById[rb.entityId] != nil { continue }
                let rel = rb.body.position - spec.origin
                let distXZ = hypotf(rel.x, rel.z)
                if distXZ > spec.reachM + rb.boundingRadius || abs(rel.y) > 2.4 { continue }
                let dirXZ = distXZ > 1e-4 ? Vec3(rel.x / distXZ, 0, rel.z / distXZ) : spec.forwardXZ
                if !spec.is360 && simd_dot(dirXZ, spec.forwardXZ) < cosHalfArc && distXZ > 0.8 { continue }
                let key = "_sw_\(spec.swingId)"
                if rb.entityId.isEmpty { continue }
                // Track per-swing hit on rigid bodies using lastRigidHits
                if lastRigidHits[rb.entityId] == key { continue }
                lastRigidHits[rb.entityId] = key
                let impVec = dirXZ * spec.impulseNs + Vec3(0, spec.impulseNs * 0.36, 0)
                rb.applyWorldImpulse(impVec, atWorldPoint: rb.body.position + Vec3(0, 0.15, 0))
                hits.append(rb.entityId)
            }
        }
        return (hits.count, hits)
    }

    private var lastRigidHits: [String: String] = [:]

    /// Deflect fast-moving incoming rigid-body projectiles during Perfect Shield Parry!
    func checkParryProjectiles(
        playerPos: Vec3,
        playerFwd: Vec3,
        world: VenusWorld,
        physics: VenusPhysicsWorld?,
        gameplay: NativeGameplayRuntime?
    ) -> String? {
        guard let pw = physics else { return nil }
        let prof = VenusActionProfile.shared
        for rb in pw.bodyList {
            let toPlayer = (playerPos + Vec3(0, 0.9, 0)) - rb.body.position
            let dist = simd_length(toPlayer)
            if dist > 2.8 + rb.boundingRadius { continue }
            let spd = simd_length(rb.body.linearVel)
            if spd < 2.8 { continue }
            let approach = simd_dot(rb.body.linearVel / spd, toPlayer / max(dist, 1e-4))
            if approach < 0.25 { continue }
            // Reflect projectile cleanly along player's facing direction!
            let reflDir = simd_normalize(Vec3(playerFwd.x, 0.22, playerFwd.z))
            rb.body.linearVel = reflDir * max(10.0, spd * prof.parryReflectSpeedMult)
            rb.wake()
            vfx.spawnBurstRing(world: world, position: playerPos + playerFwd * 0.7 + Vec3(0, 1.0, 0), radius: 1.5, hexColor: "#FFE875", lifeS: 0.32)
            gameplay?.emitEvent("on_parry", entityId: rb.entityId, detail: [
                "kind": "projectile_deflect",
                "reflected_speed_mps": Double(simd_length(rb.body.linearVel)),
            ])
            return rb.entityId
        }
        return nil
    }

    /// Step all combatant AI, attack telegraphs, strikes, knockback & visual tinting.
    func step(
        world: VenusWorld,
        player: NativePlayerController?,
        gameplay: NativeGameplayRuntime?,
        dt: Float
    ) {
        vfx.step(world: world, dt: dt)
        guard let player = player else { return }
        let prof = VenusActionProfile.shared

        for c in combatants where c.alive {
            guard let ent = world.entities[c.entityId], ent.visible else { continue }

            // Knockback velocity integration & friction damping
            if simd_length_squared(c.velocity) > 1e-4 {
                ent.position += c.velocity * dt
                let groundY = world.surfaceHeight(ent.position.x, ent.position.z)
                if ent.position.y < groundY {
                    ent.position.y = groundY
                    if c.velocity.y < 0 { c.velocity.y = 0 }
                } else if ent.position.y > groundY + 0.02 {
                    c.velocity.y -= 15.0 * dt
                }
                let damp = expf(-6.5 * dt)
                c.velocity.x *= damp
                c.velocity.z *= damp
            }

            let toP = player.position - ent.position
            let distXZ = hypotf(toP.x, toP.z)
            let dirToP = distXZ > 1e-4 ? Vec3(toP.x / distXZ, 0, toP.z / distXZ) : Vec3(0, 0, -1)
            let effDetect = c.detectRadiusM * (player.crouching ? prof.crouchStealthFactor : 1.0)

            // AI State Machine (enemy = full chase + attack; striker = stationary periodic attacker; dummy = passive)
            if c.faction == "enemy" || c.faction == "striker" {
                switch c.state {
                case "stagger":
                    c.stateTimer -= dt
                    if c.stateTimer <= 0 {
                        c.state = "cooldown"
                        c.stateTimer = 0.65
                    }
                case "cooldown":
                    c.stateTimer -= dt
                    if c.stateTimer <= 0 {
                        c.state = (distXZ <= effDetect && c.faction == "enemy") ? "chase" : "idle"
                    }
                case "telegraph":
                    ent.rotationRad.y = rotateToward(ent.rotationRad.y, atan2f(-dirToP.x, -dirToP.z), dt * 8.0)
                    c.stateTimer -= dt
                    if c.stateTimer <= 0 {
                        c.state = "strike"
                        c.stateTimer = 0.20
                        c.strikeConsumed = false
                    }
                case "strike":
                    c.stateTimer -= dt
                    if !c.strikeConsumed && c.stateTimer <= 0.14 {
                        c.strikeConsumed = true
                        if distXZ <= c.attackRangeM + 0.65 {
                            let outcome = player.receiveEnemyStrike(
                                from: ent.position,
                                attackerId: c.entityId,
                                damage: c.attackDamage,
                                world: world,
                                gameplay: gameplay
                            )
                            if outcome == "parried" {
                                c.state = "stagger"
                                c.stateTimer = 1.6
                                c.timesParried += 1
                                c.velocity += -dirToP * 4.5
                                vfx.spawnBurstRing(world: world, position: player.position + Vec3(0, 1.0, 0), radius: 1.55, hexColor: "#FFE875", lifeS: 0.34)
                                continue
                            }
                        }
                    }
                    if c.stateTimer <= 0 {
                        c.state = "cooldown"
                        c.stateTimer = c.attackCooldownS
                    }
                case "chase":
                    ent.rotationRad.y = rotateToward(ent.rotationRad.y, atan2f(-dirToP.x, -dirToP.z), dt * 7.0)
                    if distXZ > effDetect * 1.35 {
                        c.state = "idle"
                    } else if distXZ <= c.attackRangeM * 0.92 {
                        c.state = "telegraph"
                        c.stateTimer = c.attackTelegraphS
                    } else if c.moveSpeedMps > 0.05 {
                        let stepXZ = dirToP * (c.moveSpeedMps * dt)
                        ent.position.x += stepXZ.x
                        ent.position.z += stepXZ.z
                        ent.position.y = max(ent.position.y, world.surfaceHeight(ent.position.x, ent.position.z))
                    }
                default: // idle
                    if c.faction == "striker" && distXZ <= c.attackRangeM + 1.8 {
                        c.state = "telegraph"
                        c.stateTimer = c.attackTelegraphS
                    } else if c.faction == "enemy" && distXZ <= effDetect {
                        c.state = "chase"
                    }
                }
            }

            // Visual combat feedback: white hit flash, crimson-gold telegraph warning glow, or stagger dim!
            if c.hitFlashTimer > 0 { c.hitFlashTimer = max(0, c.hitFlashTimer - dt) }
            for (idx, di) in ent.drawItems.enumerated() {
                let baseCol = idx < c.baseMaterialColors.count ? c.baseMaterialColors[idx] : di.material.baseColor
                if c.hitFlashTimer > 0 {
                    di.material.baseColor = simd_mix(baseCol, Vec4(1.0, 0.95, 0.72, baseCol.w), Vec4(repeating: 0.75))
                    di.material.emissionColor = Vec3(1.0, 0.75, 0.3)
                    di.material.emissionEnergy = 1.2
                } else if c.state == "telegraph" {
                    di.material.baseColor = simd_mix(baseCol, Vec4(1.0, 0.28, 0.14, baseCol.w), Vec4(repeating: 0.55))
                    di.material.emissionColor = Vec3(1.0, 0.24, 0.08)
                    di.material.emissionEnergy = 1.4
                } else if c.state == "stagger" {
                    di.material.baseColor = simd_mix(baseCol, Vec4(0.55, 0.78, 1.0, baseCol.w), Vec4(repeating: 0.45))
                    di.material.emissionColor = Vec3(0.25, 0.55, 0.95)
                    di.material.emissionEnergy = 0.7
                } else {
                    di.material.baseColor = baseCol
                    di.material.emissionColor = .zero
                    di.material.emissionEnergy = 0.0
                }
            }
        }
    }

    func snapshot(world: VenusWorld) -> [String: Any] {
        var out: [String: Any] = [:]
        for c in combatants {
            out[c.entityId] = c.snapshot(entity: world.entities[c.entityId])
        }
        return out
    }
}
