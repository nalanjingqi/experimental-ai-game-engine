import Foundation
import Metal
import CoreGraphics
import CoreText
import AVFoundation
import JavaScriptCore
import simd

// ============================================================================
// Unified Virtual Input State (Shared by Window, Custom Playtest & Live Session)
// ============================================================================

struct VirtualInput {
    var strengths: [String: Float] = [:]
    var prevPressed: Set<String> = []

    mutating func press(_ action: String, strength: Float = 1.0) {
        strengths[action] = clampf(strength, 0, 1)
    }

    mutating func release(_ action: String) {
        strengths.removeValue(forKey: action)
    }

    mutating func releaseAll(clearEdges: Bool = false) {
        strengths.removeAll()
        if clearEdges { prevPressed.removeAll() }
    }

    func isPressed(_ action: String) -> Bool {
        (strengths[action] ?? 0) > 0.05
    }

    func strength(_ action: String) -> Float {
        strengths[action] ?? 0
    }

    func isJustPressed(_ action: String) -> Bool {
        isPressed(action) && !prevPressed.contains(action)
    }

    func axis(_ neg: String, _ pos: String) -> Float {
        strength(pos) - strength(neg)
    }

    func vector(_ left: String, _ right: String, _ up: String, _ down: String) -> Vec2 {
        let v = Vec2(strength(right) - strength(left), strength(down) - strength(up))
        let l = simd_length(v)
        return l > 1.0 ? (v / l) : v
    }

    mutating func endTick() {
        prevPressed = Set(strengths.compactMap { $0.value > 0.05 ? $0.key : nil })
    }
}

// ============================================================================
// Native 3D Audio Engine (AVFoundation — WAV playback)
// ============================================================================

final class NativeAudioPlayer {
    private var players: [AVAudioPlayer] = []
    var enabled: Bool = false

    func play(libraryRel: String) {
        guard enabled, !libraryRel.isEmpty, let full = ResourcePaths.libraryPath(libraryRel) else { return }
        players.removeAll { !$0.isPlaying }
        if let p = try? AVAudioPlayer(contentsOf: URL(fileURLWithPath: full)) {
            p.prepareToPlay()
            p.play()
            players.append(p)
        }
    }
}

// ============================================================================
// Native CoreGraphics + CoreText HUD Overlay -> MTLTexture
// ============================================================================

final class HUDRenderer {
    private var texture: MTLTexture? = nil
    private var lastSignature: String = ""
    private var lastW = 0, lastH = 0

    func textureFor(
        device: MTLDevice,
        width: Int,
        height: Int,
        objective: String,
        counters: String,
        banner: String,
        prompt: String,
        controlsHint: String,
        atlas: IslandMap24? = nil
    ) -> MTLTexture? {
        let sig = "\(width)x\(height)|\(objective)|\(counters)|\(banner)|\(prompt)|\(controlsHint)|\(atlas?.signature ?? "")"
        if sig == lastSignature, let tex = texture { return tex }
        if objective.isEmpty && counters.isEmpty && banner.isEmpty && prompt.isEmpty && controlsHint.isEmpty {
            lastSignature = sig
            texture = nil
            return nil
        }
        var rgba = [UInt8](repeating: 0, count: width * height * 4)
        let cs = CGColorSpaceCreateDeviceRGB()
        guard let ctx = CGContext(
            data: &rgba, width: width, height: height, bitsPerComponent: 8, bytesPerRow: width * 4,
            space: cs, bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue
        ) else { return nil }

        // Flip to top-left origin for easy layout
        ctx.translateBy(x: 0, y: CGFloat(height))
        ctx.scaleBy(x: 1, y: -1)

        func drawText(_ text: String, x: CGFloat, y: CGFloat, size: CGFloat, color: (CGFloat, CGFloat, CGFloat), alignCenter: Bool = false) {
            guard !text.isEmpty else { return }
            let font = CTFontCreateWithName("PingFangSC-Semibold" as CFString, size, nil)
            let fontKey = kCTFontAttributeName as NSAttributedString.Key
            let colorKey = kCTForegroundColorAttributeName as NSAttributedString.Key
            let shadowAttrs: [NSAttributedString.Key: Any] = [
                fontKey: font,
                colorKey: CGColor(red: 0.05, green: 0.07, blue: 0.08, alpha: 0.92),
            ]
            let mainAttrs: [NSAttributedString.Key: Any] = [
                fontKey: font,
                colorKey: CGColor(red: color.0, green: color.1, blue: color.2, alpha: 1.0),
            ]
            let sLine = CTLineCreateWithAttributedString(NSAttributedString(string: text, attributes: shadowAttrs))
            let mLine = CTLineCreateWithAttributedString(NSAttributedString(string: text, attributes: mainAttrs))
            let bounds = CTLineGetBoundsWithOptions(mLine, [])
            let drawX = alignCenter ? (x - bounds.width * 0.5) : x

            ctx.saveGState()
            ctx.textMatrix = CGAffineTransform(scaleX: 1, y: -1)
            ctx.textPosition = CGPoint(x: drawX + 1.5, y: y + 2.0)
            CTLineDraw(sLine, ctx)
            ctx.textPosition = CGPoint(x: drawX, y: y)
            CTLineDraw(mLine, ctx)
            ctx.restoreGState()
        }

        if let map=atlas,width>=640,height>=360 {
            let radius=min(82,CGFloat(height)*0.125),x=CGFloat(width)-radius-24
            map.draw(ctx,x,radius+27,radius)
            drawText("N",x:x,y:19,size:12,color:(1,0.92,0.69),alignCenter:true)
            if !map.region.isEmpty {drawText(map.region,x:x,y:radius*2+71,size:13,color:(0.7,0.94,0.91),alignCenter:true)}
            drawText(String(map.caption.prefix(16)),x:x,y:radius*2+50,size:15,color:(1,0.93,0.72),alignCenter:true)
        }
        // Break long authored copy at CoreText cluster boundaries. Keep the
        // compass clear even in a small Studio viewport.
        func wrapped(_ text:String,_ size:CGFloat,_ span:CGFloat)->[String] {
            let font=CTFontCreateWithName("PingFangSC-Semibold" as CFString,size,nil)
            let plain=text.replacingOccurrences(of:"\\n",with:" ")
            let attr=NSAttributedString(string:plain,attributes:[kCTFontAttributeName as NSAttributedString.Key:font])
            let setter=CTTypesetterCreateWithAttributedString(attr)
            var lines=[String](),i=0
            while i<attr.length {
                let n=CTTypesetterSuggestClusterBreak(setter,i,Double(max(100,span)))
                if n<=0 {break}
                lines.append((plain as NSString).substring(with:NSRange(location:i,length:n)))
                i+=n
            }
            return lines
        }
        let compact=width<800
        let rightInset:CGFloat=atlas != nil && width>=640 && height>=360 ? min(200,CGFloat(height)*0.25+56) : 20
        var y:CGFloat=34
        if !objective.isEmpty {
            let size:CGFloat=compact ? 15 : 17
            for line in wrapped(V("Objective · ")+(atlas == nil ? objective : adventureLabel(objective)),size,CGFloat(width)-rightInset-24) {
                drawText(line,x:20,y:y,size:size,color:(1,0.97,0.89))
                y+=size+6
            }
        }
        if !counters.isEmpty {
            drawText(counters,x:20,y:max(60,y+3),size:15,color:(0.66,0.90,0.81))
            y=max(60,y+3)
        }
        if !banner.isEmpty {
            let span=CGFloat(width)-rightInset-20
            let size:CGFloat=compact ? 17 : 22
            var top=max(80,y+34)
            for line in wrapped(atlas == nil ? banner : adventureLabel(banner),size,span-12) {
                drawText(line,x:span*0.5+20,y:top,size:size,color:(1.0,0.88,0.51),alignCenter:true)
                top+=size+6
            }
        }
        if !prompt.isEmpty {
            drawText(atlas == nil ? prompt : adventureLabel(prompt), x: CGFloat(width) * 0.5, y: CGFloat(height) - 64, size: 17, color: (1.0, 1.0, 1.0), alignCenter: true)
        }
        if !controlsHint.isEmpty {
            drawText(controlsHint, x: 18, y: CGFloat(height) - 20, size: 14, color: (0.95, 0.97, 0.96))
        }

        if texture == nil || lastW != width || lastH != height {
            let desc = MTLTextureDescriptor.texture2DDescriptor(pixelFormat: .rgba8Unorm_srgb, width: width, height: height, mipmapped: false)
            desc.usage = .shaderRead
            texture = device.makeTexture(descriptor: desc)
            lastW = width; lastH = height
        }
        texture?.replace(region: MTLRegionMake2D(0, 0, width, height), mipmapLevel: 0, withBytes: rgba, bytesPerRow: width * 4)
        lastSignature = sig
        return texture
    }
}

// ============================================================================
// Universal Third-Person Player Controller (Blank / Sandbox / Custom Worlds)
// ============================================================================

final class NativePlayerController {
    weak var world: VenusWorld?
    weak var physicsWorld: VenusPhysicsWorld?
    weak var combat: ActionCombatSystem?
    weak var gameplay: NativeGameplayRuntime?
    var actorId: String = ""
    var position: Vec3 = .zero
    var velocity: Vec3 = .zero
    var spawnPos: Vec3 = .zero
    var heading: Float = 0.0
    var pitch: Float = -0.26
    var zoom: Float = 5.2
    var onFloor: Bool = false
    var floorEntity: String = ""
    var floorNormal: Vec3 = Vec3(0, 1, 0)
    var moveSpeed: Float = 4.6
    var sprintSpeed: Float = 7.2
    var jumpSpeed: Float = 5.4
    let gravity: Float = 17.0

    // Venus Paraglider & Deep-Water Swimming / Diving State
    var gliding: Bool = false
    var inWater: Bool = false
    var prevInWater: Bool = false
    var swimming: Bool = false
    var underwater: Bool = false
    var waterDepthM: Float = 0.0
    var maxPlungeDepthM: Float = 0.0
    var lastEntrySpeedMps: Float = 0.0
    var oxygenPct: Float = 100.0
    var airVelocityAtPlayer: Vec3 = .zero
    var airborneTicks: Int = 0
    var bankRollRad: Float = 0.0
    private var paragliderItems: [DrawItem] = []

    // === Venus Action System State (Stamina, HP, Climb, Crouch, Combat, Dodge, Parry, Flurry Rush, Shield Surf) ===
    var actionState: PlayerActionState = .idle
    var prevActionState: PlayerActionState = .idle
    var staminaPct: Float = 100.0
    var staminaExhausted: Bool = false
    var staminaRegenDelayTimer: Float = 0.0
    var hp: Float = 100.0
    var maxHp: Float = 100.0
    var equipWeaponsAlways: Bool = false
    var combatDrawTimer: Float = 0.0

    // Responsive jump / land polish
    var coyoteTimer: Float = 0.0
    var jumpBufferTimer: Float = 0.0
    var prevAirVy: Float = 0.0
    var landTimer: Float = 0.0
    var hardLandTimer: Float = 0.0
    var brakeTimer: Float = 0.0
    var prevHorizSpeed: Float = 0.0

    // Stealth Crouch
    var crouching: Bool = false
    var currentCapsuleHeight: Float = 1.55

    // Free Climbing & Ledge Clamber
    var climbing: Bool = false
    var clambering: Bool = false
    var climbWallEntity: String = ""
    var climbWallNormal: Vec3 = Vec3(0, 0, 1)
    var climbWallPushTimer: Float = 0.0
    var climbJumpTimer: Float = 0.0
    var climbSlipTimer: Float = 0.0
    var wetClimbAccum: Float = 0.0
    var climbCooldownTimer: Float = 0.0
    var climbMoveDir: Vec2 = .zero
    var clamberProgress: Float = 0.0
    var clamberStartPos: Vec3 = .zero
    var clamberEndPos: Vec3 = .zero

    // Shield Surfing
    var shieldSurfing: Bool = false
    var surfSpeedMps: Float = 0.0
    var swimDashTimer: Float = 0.0

    // Combat, Combo Chain, Charge Spin, Dodge, Parry, Lock-On & Flurry Rush (Bullet-Time!)
    var guarding: Bool = false
    var lockedTargetId: String = ""
    var attackTimer: Float = 0.0
    var attackDuration: Float = 0.0
    var comboStep: Int = 0
    var comboWindowTimer: Float = 0.0
    var comboQueued: Bool = false
    var attackHoldTimer: Float = 0.0
    var chargingSpin: Bool = false
    var activeAttackKind: PlayerActionState = .idle
    var swingCounter: Int = 0
    var swingHitSwept: Bool = false
    var jumpAttackActive: Bool = false

    var dodgeTimer: Float = 0.0
    var dodgeIFramesTimer: Float = 0.0
    var dodgeDir: Vec3 = .zero
    var dodgeState: PlayerActionState = .backflip

    var parryTimer: Float = 0.0
    var parryWindowTimer: Float = 0.0
    var hurtTimer: Float = 0.0
    var hitstopTimer: Float = 0.0
    var flurryRushTimer: Float = 0.0
    var flurryRushHits: Int = 0
    var flurryRushTargetId: String = ""

    // Action telemetry counters for AI observation & playtests
    var totalAttacks: Int = 0
    var totalParries: Int = 0
    var totalFlurryRushes: Int = 0
    var totalClambers: Int = 0
    var totalFootstepEvents: Int = 0
    var lastAnimEvents: [String] = []

    /// World time dilation: 0 during snappy Venus hitstop, 0.22x during Flurry Rush ("Focus Time")!
    var worldTimeScale: Float {
        if hitstopTimer > 0 { return 0.0 }
        if flurryRushTimer > 0 { return VenusActionProfile.shared.flurryRushTimeScale }
        return 1.0
    }

    func setup(world: VenusWorld, entity: SceneEntity, physicsWorld: VenusPhysicsWorld? = nil) {
        self.world = world
        self.physicsWorld = physicsWorld
        self.actorId = entity.id
        let cfg = entity.raw["player"] as? [String: Any] ?? [:]
        let ap = VenusActionProfile.shared
        moveSpeed = jsonFloat(cfg["move_speed_mps"], ap.walkSpeedMps)
        sprintSpeed = jsonFloat(cfg["sprint_speed_mps"], ap.sprintSpeedMps)
        jumpSpeed = jsonFloat(cfg["jump_speed_mps"], ap.jumpSpeedMps)
        maxHp = jsonFloat(cfg["max_hp"], ap.maxHp)
        hp = maxHp
        equipWeaponsAlways = jsonBool(cfg["equip_weapons"], false)
        spawnPos = entity.position
        position = spawnPos + Vec3(0, 0.08, 0)
        heading = entity.rotationRad.y

        actionState = .idle
        prevActionState = .idle
        staminaPct = ap.maxStamina
        staminaExhausted = false
        staminaRegenDelayTimer = 0
        combatDrawTimer = 0
        coyoteTimer = 0
        jumpBufferTimer = 0
        prevAirVy = 0
        landTimer = 0
        hardLandTimer = 0
        brakeTimer = 0
        prevHorizSpeed = 0
        crouching = false
        currentCapsuleHeight = ap.standingHeightM
        climbing = false
        clambering = false
        climbWallEntity = ""
        climbWallPushTimer = 0
        climbJumpTimer = 0
        climbSlipTimer = 0
        wetClimbAccum = 0
        climbCooldownTimer = 0
        shieldSurfing = false
        surfSpeedMps = 0
        swimDashTimer = 0
        guarding = false
        lockedTargetId = ""
        attackTimer = 0
        attackDuration = 0
        comboStep = 0
        comboWindowTimer = 0
        comboQueued = false
        attackHoldTimer = 0
        chargingSpin = false
        activeAttackKind = .idle
        swingCounter = 0
        swingHitSwept = false
        jumpAttackActive = false
        dodgeTimer = 0
        dodgeIFramesTimer = 0
        parryTimer = 0
        parryWindowTimer = 0
        hurtTimer = 0
        hitstopTimer = 0
        flurryRushTimer = 0
        flurryRushHits = 0
        flurryRushTargetId = ""
        totalAttacks = 0
        totalParries = 0
        totalFlurryRushes = 0
        totalClambers = 0
        totalFootstepEvents = 0
        lastAnimEvents = []

        gliding = false
        inWater = false
        prevInWater = false
        swimming = false
        underwater = false
        waterDepthM = 0
        maxPlungeDepthM = 0
        lastEntrySpeedMps = 0
        oxygenPct = 100.0
        airborneTicks = 0
        attachParagliderMesh(to: entity)
        world.animator.setEquipmentVisible(sword: equipWeaponsAlways, shield: equipWeaponsAlways, shieldSurf: false)
    }

    /// Build a clean procedural Trail Paraglider canopy above the player (hidden until gliding!).
    private func attachParagliderMesh(to entity: SceneEntity) {
        paragliderItems.removeAll()
        entity.drawItems.removeAll { $0.nodeName == "ParagliderCanopy" }

        var woodMat = MaterialSpec()
        woodMat.baseColor = parseHexColorLinear("#7B5334")
        woodMat.roughness = 0.78
        woodMat.shadingClass = 1

        var clothMat = MaterialSpec()
        clothMat.baseColor = parseHexColorLinear("#F2E6C8") // Warm cream Trail canvas
        clothMat.roughness = 0.85
        clothMat.doubleSided = true
        clothMat.shadingClass = 3 // Backlit translucent cloth!

        var accentMat = MaterialSpec()
        accentMat.baseColor = parseHexColorLinear("#2D8A78") // Iconic Venus teal-emerald trim
        accentMat.roughness = 0.78
        accentMat.doubleSided = true
        accentMat.shadingClass = 3

        let items: [(MeshData, MaterialSpec, Mat4)] = [
            // Crossbar grip + upright struts
            (MeshBuilder.box(Vec3(0.95, 0.055, 0.055)), woodMat, Mat4.translation(Vec3(0, 1.72, 0))),
            (MeshBuilder.box(Vec3(0.055, 0.42, 0.055)), woodMat, Mat4.translation(Vec3(-0.34, 1.92, 0)) * Mat4.rotationZ(-0.18)),
            (MeshBuilder.box(Vec3(0.055, 0.42, 0.055)), woodMat, Mat4.translation(Vec3( 0.34, 1.92, 0)) * Mat4.rotationZ( 0.18)),
            // Main gull-wing canopy (left & right swept panels)
            (MeshBuilder.box(Vec3(1.18, 0.045, 0.92)), clothMat, Mat4.translation(Vec3(-0.56, 2.15, 0.06)) * Mat4.rotationZ( 0.16)),
            (MeshBuilder.box(Vec3(1.18, 0.045, 0.92)), clothMat, Mat4.translation(Vec3( 0.56, 2.15, 0.06)) * Mat4.rotationZ(-0.16)),
            // Central teal emblem crest + leading edge spar
            (MeshBuilder.box(Vec3(0.62, 0.055, 0.96)), accentMat, Mat4.translation(Vec3(0, 2.24, 0.04))),
            (MeshBuilder.box(Vec3(2.26, 0.055, 0.065)), woodMat, Mat4.translation(Vec3(0, 2.16, -0.38))),
        ]
        for (mesh, mat, xf) in items {
            let di = DrawItem(entityId: entity.id, pickCode: entity.pickCode, nodeName: "ParagliderCanopy", mesh: mesh, material: mat, localTransform: xf)
            di.visible = false
            di.castShadow = true
            entity.drawItems.append(di)
            paragliderItems.append(di)
        }
    }

    private func setParagliderVisible(_ vis: Bool) {
        for di in paragliderItems { di.visible = vis }
    }

    private func drainStamina(_ amount: Float) {
        guard amount > 0 else { return }
        staminaPct = max(0.0, staminaPct - amount)
        staminaRegenDelayTimer = VenusActionProfile.shared.staminaRegenDelayS
        if staminaPct <= 0.05 {
            staminaPct = 0.0
            staminaExhausted = true
        }
    }

    private func updateStaminaRegen(draining: Bool, dt: Float) {
        let ap = VenusActionProfile.shared
        if draining {
            staminaRegenDelayTimer = ap.staminaRegenDelayS
            return
        }
        if staminaRegenDelayTimer > 0 {
            staminaRegenDelayTimer = max(0, staminaRegenDelayTimer - dt)
            return
        }
        let rate = staminaExhausted ? (ap.staminaRegenPerS * 0.72) : ap.staminaRegenPerS
        staminaPct = min(ap.maxStamina, staminaPct + rate * dt)
        if staminaExhausted && staminaPct >= ap.maxStamina - 0.1 {
            staminaExhausted = false
        }
    }

    private func actorForwardXZ(_ actor: SceneEntity) -> Vec3 {
        let yaw = actor.rotationRad.y
        return Vec3(-sinf(yaw), 0, -cosf(yaw))
    }

    private func canStandUp(world: VenusWorld) -> Bool {
        let ap = VenusActionProfile.shared
        if let h = PhysicsEngine.raycast(
            world: world,
            from: position + Vec3(0, ap.crouchHeightM * 0.75, 0),
            to: position + Vec3(0, ap.standingHeightM + 0.08, 0),
            exclude: [actorId]
        ) {
            return (h.position.y - position.y) >= ap.standingHeightM - 0.04
        }
        return true
    }

    /// Detect a steep climbable cliff/wall directly in front of the player.
    private func probeClimbableWall(world: VenusWorld, dir: Vec3, actor: SceneEntity) -> (entityId: String, hitPos: Vec3, normal: Vec3)? {
        let ap = VenusActionProfile.shared
        let probeDir = simd_length_squared(dir) > 0.01 ? simd_normalize(Vec3(dir.x, 0, dir.z)) : actorForwardXZ(actor)
        let origin = position + Vec3(0, 0.92, 0)
        guard let hit = PhysicsEngine.raycast(world: world, from: origin, to: origin + probeDir * ap.wallGrabDistM, exclude: [actorId]) else {
            return nil
        }
        if abs(hit.normal.y) > ap.maxWallSlopeY { return nil }
        guard let ent = world.entities[hit.entityId] else { return nil }
        if ent.tags.contains("no_climb") || ent.tags.contains("water") { return nil }
        if physicsWorld?.bodies[hit.entityId] != nil { return nil }
        if gameplay?.movers[hit.entityId] != nil { return nil }
        let box = world.entityWorldAABB(ent)
        if box.isValid && box.size.y < ap.minWallHeightM { return nil }
        let wallN = simd_normalize(Vec3(hit.normal.x, 0, hit.normal.z))
        return (hit.entityId, hit.position, wallN)
    }

    /// Handle incoming enemy melee strike (checks Perfect Parry, Dodge I-Frames, Shield Guard, or Damage!).
    func receiveEnemyStrike(
        from attackerPos: Vec3,
        attackerId: String,
        damage: Float,
        world: VenusWorld,
        gameplay: NativeGameplayRuntime?
    ) -> String {
        guard let actor = world.entities[actorId] else { return "miss" }
        // 1. Perfect Shield Parry!
        if parryWindowTimer > 0 {
            totalParries += 1
            hitstopTimer = VenusActionProfile.shared.hitstopS * 1.4
            combatDrawTimer = 4.5
            gameplay?.showBanner(V("Perfect parry!"), durationS: 1.8)
            gameplay?.emitEvent("on_parry", entityId: attackerId, detail: ["kind": "melee_parry"])
            return "parried"
        }
        // 2. Dodge invulnerability frames (i-frames) -> immune + trigger Flurry Rush if not already active!
        if dodgeIFramesTimer > 0 {
            if flurryRushTimer <= 0 {
                triggerFlurryRush(targetId: attackerId, world: world, gameplay: gameplay)
            }
            return "dodged"
        }
        // 3. Standard Shield Guard (blocks frontal cone!)
        if guarding {
            let toAtk = attackerPos - position
            let len = hypotf(toAtk.x, toAtk.z)
            let dirAtk = len > 1e-4 ? Vec3(toAtk.x / len, 0, toAtk.z / len) : actorForwardXZ(actor)
            let fwd = actorForwardXZ(actor)
            if simd_dot(dirAtk, fwd) >= cosf(deg2rad(VenusActionProfile.shared.guardArcDeg * 0.5)) {
                drainStamina(12.0)
                velocity -= dirAtk * 2.8
                combat?.vfx.spawnBurstRing(world: world, position: position + fwd * 0.55 + Vec3(0, 1.0, 0), radius: 0.9, hexColor: "#8FD4FF", lifeS: 0.22)
                return "blocked"
            }
        }
        // 4. Direct hit -> deduct HP & brief hit recoil!
        hp = max(0, hp - damage)
        hurtTimer = 0.34
        let away = position - attackerPos
        let aLen = hypotf(away.x, away.z)
        let push = aLen > 1e-4 ? Vec3(away.x / aLen, 0, away.z / aLen) : -actorForwardXZ(actor)
        velocity.x = push.x * 4.5
        velocity.z = push.z * 4.5
        if onFloor { velocity.y = 2.0 }
        gameplay?.emitEvent("on_player_damage", entityId: attackerId, detail: [
            "damage": Double(damage),
            "hp_remaining": Double(hp),
        ])
        if hp <= 0 {
            gameplay?.loseGame(V("Out of health!"))
        }
        return "hit"
    }

    private func triggerFlurryRush(targetId: String, world: VenusWorld, gameplay: NativeGameplayRuntime?) {
        let ap = VenusActionProfile.shared
        flurryRushTimer = ap.flurryRushDurationS
        flurryRushHits = 0
        flurryRushTargetId = targetId
        totalFlurryRushes += 1
        combatDrawTimer = 5.0
        combat?.vfx.spawnBurstRing(world: world, position: position + Vec3(0, 1.0, 0), radius: 2.1, hexColor: "#78F0FF", lifeS: 0.42)
        gameplay?.showBanner(V("Perfect dodge!"), durationS: 2.2)
        gameplay?.emitEvent("on_flurry_rush", entityId: targetId, detail: [
            "time_scale": Double(ap.flurryRushTimeScale),
            "duration_s": Double(ap.flurryRushDurationS),
        ])
    }

    private func startAttack(_ kind: PlayerActionState, actor: SceneEntity, world: VenusWorld) {
        let ap = VenusActionProfile.shared
        activeAttackKind = kind
        swingCounter += 1
        swingHitSwept = false
        totalAttacks += 1
        combatDrawTimer = 4.5
        crouching = false
        guarding = false
        shieldSurfing = false

        // Face locked target if any
        if !lockedTargetId.isEmpty, let tgt = world.entities[lockedTargetId], tgt.visible {
            let toT = tgt.worldTransform.translationVec - position
            if hypotf(toT.x, toT.z) > 0.1 {
                actor.rotationRad.y = atan2f(-toT.x, -toT.z)
            }
        }
        let fwd = actorForwardXZ(actor)

        switch kind {
        case .attack1:
            comboStep = 1; attackDuration = 0.36; velocity.x = fwd.x * 3.0; velocity.z = fwd.z * 3.0
        case .attack2:
            comboStep = 2; attackDuration = 0.34; velocity.x = fwd.x * 3.2; velocity.z = fwd.z * 3.2
        case .attack3:
            comboStep = 3; attackDuration = 0.36; velocity.x = fwd.x * 3.5; velocity.z = fwd.z * 3.5
        case .attack4:
            comboStep = 4; attackDuration = 0.56; velocity.x = fwd.x * 4.8; velocity.z = fwd.z * 4.8
        case .attackDash:
            comboStep = 1; attackDuration = 0.48; velocity.x = fwd.x * 6.8; velocity.z = fwd.z * 6.8
        case .attackJump:
            comboStep = 0; attackDuration = 0.85; jumpAttackActive = true
            velocity.x = fwd.x * 3.2; velocity.z = fwd.z * 3.2; velocity.y = min(velocity.y, -7.5)
        case .attackCharge:
            comboStep = 0; attackDuration = 0.62; velocity.x *= 0.25; velocity.z *= 0.25
        case .attackRush:
            flurryRushHits += 1
            attackDuration = 0.24
            // Dash right into the Flurry Rush target!
            if !flurryRushTargetId.isEmpty, let tgt = world.entities[flurryRushTargetId], tgt.visible {
                let toT = tgt.worldTransform.translationVec - position
                let d = hypotf(toT.x, toT.z)
                if d > 0.2 {
                    let nd = Vec3(toT.x / d, 0, toT.z / d)
                    actor.rotationRad.y = atan2f(-nd.x, -nd.z)
                    if d > 1.75 {
                        position.x += nd.x * min(d - 1.5, 2.2)
                        position.z += nd.z * min(d - 1.5, 2.2)
                    }
                }
            }
        default:
            attackDuration = 0.36
        }
        attackTimer = attackDuration
        comboWindowTimer = ap.comboWindowS
        comboQueued = false

        // Spawn iconic Venus Sword Slash Arc VFX!
        let slashPos = position + Vec3(0, 1.05, 0) + fwd * 0.35
        if kind == .attackCharge {
            combat?.vfx.spawnSlashArc(world: world, position: position + Vec3(0, 1.0, 0), yawRad: actor.rotationRad.y, tiltRad: 0, radius: ap.spinReachM * 0.92, sweepDeg: 350.0, hexColor: "#6CFFCE", lifeS: 0.34, spinRate: 14.0)
        } else if kind == .attackRush {
            let tilt: Float = (flurryRushHits % 2 == 0) ? 0.38 : -0.38
            combat?.vfx.spawnSlashArc(world: world, position: slashPos, yawRad: actor.rotationRad.y, tiltRad: tilt, radius: 2.05, sweepDeg: 155.0, hexColor: "#80F5FF", lifeS: 0.20, spinRate: 10.5)
        } else if kind == .attack4 {
            combat?.vfx.spawnSlashArc(world: world, position: slashPos, yawRad: actor.rotationRad.y, tiltRad: 0.10, radius: 2.25, sweepDeg: 185.0, hexColor: "#FFE278", lifeS: 0.28, spinRate: 9.5)
        } else if kind != .attackJump {
            let tilt: Float = (comboStep == 2) ? -0.32 : (comboStep == 3 ? 0.08 : 0.28)
            combat?.vfx.spawnSlashArc(world: world, position: slashPos, yawRad: actor.rotationRad.y, tiltRad: tilt, radius: 1.85, sweepDeg: 140.0, hexColor: "#7CE8FF", lifeS: 0.22, spinRate: 8.0)
        }

        gameplay?.emitEvent("on_player_attack", entityId: actorId, detail: [
            "kind": kind.rawValue,
            "combo_step": comboStep,
            "flurry_rush": kind == .attackRush,
        ])
    }

    private func executeActiveAttackSweep(actor: SceneEntity, world: VenusWorld, isSlamLand: Bool = false) {
        let ap = VenusActionProfile.shared
        let fwd = actorForwardXZ(actor)
        var dmgMult: Float = 1.0
        var reach = ap.swordReachM
        var arc = ap.swordArcDeg
        var guardBreak = false
        var is360 = false
        var impScale: Float = 1.0

        switch activeAttackKind {
        case .attack1, .attack2: dmgMult = 1.0; impScale = 1.0
        case .attack3: dmgMult = 1.15; impScale = 1.15
        case .attack4: dmgMult = 1.60; impScale = 1.85; guardBreak = true; arc = 155.0
        case .attackDash: dmgMult = 1.25; impScale = 1.45; reach = ap.swordReachM + 0.35
        case .attackCharge: dmgMult = 2.20; impScale = 2.40; reach = ap.spinReachM; is360 = true; guardBreak = true
        case .attackRush: dmgMult = ap.flurryRushDamageMult; impScale = 1.35; reach = ap.swordReachM + 0.45
        case .attackJump, .attackJumpLand:
            dmgMult = isSlamLand ? 1.80 : 1.10
            impScale = isSlamLand ? 2.20 : 1.10
            reach = isSlamLand ? ap.jumpSlamRadiusM : ap.swordReachM
            is360 = isSlamLand
            guardBreak = isSlamLand
        default: break
        }

        let spec = PlayerAttackSpec(
            swingId: swingCounter,
            damage: ap.baseSwordDamage * dmgMult,
            reachM: reach,
            arcDeg: arc,
            impulseNs: 1000.0 * ap.impulseScaleNs * impScale,
            guardBreak: guardBreak,
            is360: is360,
            origin: position + Vec3(0, 0.95, 0),
            forwardXZ: fwd
        )
        if let res = combat?.sweepPlayerAttack(spec: spec, world: world, physics: physicsWorld, gameplay: gameplay), res.hitCount > 0 {
            hitstopTimer = ap.hitstopS
        }
    }

    func step(input: VirtualInput, dt: Float) {
        guard let world = world, let actor = world.entities[actorId] else { return }
        let prof = VenusPhysicsProfile.shared
        let ap = VenusActionProfile.shared

        // Tick down brief Venus hitstop freeze-frame
        if hitstopTimer > 0 {
            hitstopTimer = max(0, hitstopTimer - dt)
            return
        }
        if flurryRushTimer > 0 {
            flurryRushTimer = max(0, flurryRushTimer - dt)
            if flurryRushTimer <= 0 { flurryRushTargetId = "" }
        }
        if combatDrawTimer > 0 { combatDrawTimer = max(0, combatDrawTimer - dt) }
        if climbCooldownTimer > 0 { climbCooldownTimer = max(0, climbCooldownTimer - dt) }
        if landTimer > 0 { landTimer = max(0, landTimer - dt) }
        if hardLandTimer > 0 { hardLandTimer = max(0, hardLandTimer - dt) }
        if brakeTimer > 0 { brakeTimer = max(0, brakeTimer - dt) }
        if hurtTimer > 0 { hurtTimer = max(0, hurtTimer - dt) }
        if dodgeIFramesTimer > 0 { dodgeIFramesTimer = max(0, dodgeIFramesTimer - dt) }
        if parryWindowTimer > 0 { parryWindowTimer = max(0, parryWindowTimer - dt) }
        if swimDashTimer > 0 { swimDashTimer = max(0, swimDashTimer - dt) }
        if comboWindowTimer > 0 {
            comboWindowTimer = max(0, comboWindowTimer - dt)
            if comboWindowTimer <= 0 && attackTimer <= 0 { comboStep = 0 }
        }

        let stick = input.vector("west", "east", "north", "south")
        let rotY = Mat4.rotationY(heading)
        let dir = rotY.transformDir(Vec3(stick.x, 0, stick.y))
        let hasMoveInput = simd_length_squared(dir) > 0.002

        // Jump buffer & coyote time
        if input.isJustPressed("jump") { jumpBufferTimer = ap.jumpBufferS }
        else if jumpBufferTimer > 0 { jumpBufferTimer = max(0, jumpBufferTimer - dt) }
        if onFloor { coyoteTimer = ap.coyoteTimeS }
        else if coyoteTimer > 0 { coyoteTimer = max(0, coyoteTimer - dt) }

        // Sample Fluid & 3D Airfield at player position
        let fluid = physicsWorld?.sampleFluid(at: position + Vec3(0, 0.25, 0)) ?? FluidSample()
        let air = physicsWorld?.sampleAirVelocity(at: position + Vec3(0, 1.2, 0)) ?? AirSample(velocity: world.wind.velocityAt(Vec2(position.x, position.z)), thermalTemp: 0, inUpdraft: false, inFanJet: false)
        airVelocityAtPlayer = air.velocity

        prevInWater = inWater
        waterDepthM = fluid.inFluid ? max(0, fluid.surfaceY - position.y) : 0
        inWater = fluid.inFluid && waterDepthM > 0.08
        swimming = fluid.inFluid && waterDepthM >= 0.95
        underwater = fluid.inFluid && waterDepthM >= 1.55
        if inWater {
            maxPlungeDepthM = max(maxPlungeDepthM, waterDepthM)
            if swimming {
                climbing = false; clambering = false; shieldSurfing = false; crouching = false; guarding = false
                attackTimer = 0; jumpAttackActive = false
            }
        }
        // Plunge entry detection -> real splash ring, bubbles & WaterReaction event!
        if !prevInWater && inWater {
            let entrySpd = max(0, -velocity.y)
            lastEntrySpeedMps = entrySpd
            if entrySpd >= prof.entrySplashMinSpeed, let pw = physicsWorld {
                let surfPt = Vec3(position.x, fluid.surfaceY, position.z)
                pw.spawnWaterSplash(at: surfPt, impactSpeed: entrySpd, radiusHint: 0.72, fluidKind: fluid.fluidKind)
                pw.emitWaterReaction(WaterReactionEvent(
                    kind: "water_enter",
                    entityId: actorId,
                    waterEntityId: fluid.entityId,
                    position: surfPt,
                    impactSpeedMps: entrySpd,
                    splashRadiusM: 0.75 + 0.22 * entrySpd,
                    timeS: pw.simTimeS
                ))
                if velocity.y < -3.0 { velocity.y *= 0.68 }
            }
        }
        // Breath / Oxygen simulation while head is submerged underwater
        if underwater {
            oxygenPct = max(0.0, oxygenPct - (100.0 / max(prof.playerBreathDurationS, 5.0)) * dt)
        } else {
            oxygenPct = min(100.0, oxygenPct + 35.0 * dt)
        }

        if onFloor {
            airborneTicks = 0
            gliding = false
        } else {
            airborneTicks += 1
            prevAirVy = min(prevAirVy, velocity.y)
        }
        if inWater { gliding = false }

        // Lock-On target resolution while guarding or holding lock_on
        let wantGuard = (input.isPressed("guard") || input.isPressed("lock_on")) && !swimming && !climbing && !clambering && !gliding && !shieldSurfing && attackTimer <= 0 && dodgeTimer <= 0 && parryTimer <= 0
        if wantGuard || input.isPressed("lock_on") {
            if let tgt = combat?.nearestLockTarget(from: position, world: world, maxRange: ap.lockOnRangeM) {
                lockedTargetId = tgt.id
            } else {
                lockedTargetId = ""
            }
        } else if flurryRushTimer <= 0 {
            lockedTargetId = ""
        }

        var staminaDrainingThisTick = false
        var skipCapsuleMove = false
        let prev = position

        // =====================================================================
        // 1. LEDGE CLAMBER (Smooth Vault Up Onto Cliff Top!)
        // =====================================================================
        if clambering {
            clamberProgress += dt / max(ap.clamberDurationS, 0.1)
            let t = clampf(clamberProgress, 0, 1)
            let smooth = t * t * (3.0 - 2.0 * t)
            // Arc upward first, then forward onto ledge!
            let yArc = simd_mix(clamberStartPos.y, clamberEndPos.y, clampf(t * 1.35, 0, 1))
            let xzT = clampf((t - 0.18) / 0.82, 0, 1)
            position = Vec3(
                simd_mix(clamberStartPos.x, clamberEndPos.x, xzT * xzT * (3.0 - 2.0 * xzT)),
                yArc,
                simd_mix(clamberStartPos.z, clamberEndPos.z, xzT * xzT * (3.0 - 2.0 * xzT))
            )
            velocity = .zero
            skipCapsuleMove = true
            onFloor = false
            actionState = .clamber
            if smooth >= 0.999 {
                position = clamberEndPos
                clambering = false
                climbing = false
                onFloor = true
                climbCooldownTimer = 0.25
                actionState = .idle
            }
        }
        // =====================================================================
        // 2. FREE CLIMBING (4-Way Wall Traversal + Climb-Jump + Wet Slip + Clamber)
        // =====================================================================
        else if climbing {
            crouching = false; gliding = false; guarding = false; shieldSurfing = false
            skipCapsuleMove = true
            onFloor = false

            // Drop off if crouch pressed or stamina exhausted
            if input.isJustPressed("crouch") || staminaExhausted {
                climbing = false
                climbCooldownTimer = 0.45
                velocity = climbWallNormal * 2.2 + Vec3(0, -0.5, 0)
                actionState = .fall
            } else {
                // Re-probe wall to follow curves and detect top ledge!
                let intoWall = -climbWallNormal
                let chestOrigin = position + Vec3(0, 0.90, 0)
                let headOrigin = position + Vec3(0, 1.55, 0)
                let chestHit = PhysicsEngine.raycast(world: world, from: chestOrigin, to: chestOrigin + intoWall * 0.95, exclude: [actorId])
                let headHit = PhysicsEngine.raycast(world: world, from: headOrigin, to: headOrigin + intoWall * 0.95, exclude: [actorId])

                // Check Ledge Clamber at top of wall!
                if headHit == nil && (stick.y < -0.15 || climbJumpTimer > 0) {
                    let topProbe = position + Vec3(0, 2.05, 0) + intoWall * 0.62
                    if let ledge = PhysicsEngine.raycast(world: world, from: topProbe, to: topProbe - Vec3(0, 2.15, 0), exclude: [actorId]),
                       ledge.normal.y >= 0.62 {
                        clambering = true
                        clamberProgress = 0
                        clamberStartPos = position
                        clamberEndPos = ledge.position + Vec3(0, 0.04, 0)
                        totalClambers += 1
                        climbJumpTimer = 0
                        actionState = .clamber
                        gameplay?.emitEvent("on_player_action", entityId: actorId, detail: ["action": "clamber", "wall": climbWallEntity])
                    } else if chestHit == nil {
                        climbing = false
                        climbCooldownTimer = 0.35
                        actionState = .fall
                    }
                } else if let ch = chestHit, abs(ch.normal.y) <= ap.maxWallSlopeY + 0.12 {
                    climbWallNormal = simd_normalize(Vec3(ch.normal.x, 0, ch.normal.z))
                    climbWallEntity = ch.entityId
                    // Keep player snugly anchored 0.34m off wall face
                    let targetXZ = Vec2(ch.position.x + climbWallNormal.x * 0.34, ch.position.z + climbWallNormal.z * 0.34)
                    position.x = lerpf(position.x, targetXZ.x, clampf(dt * 16.0, 0, 1))
                    position.z = lerpf(position.z, targetXZ.y, clampf(dt * 16.0, 0, 1))
                    actor.rotationRad.y = rotateToward(actor.rotationRad.y, atan2f(climbWallNormal.x, climbWallNormal.z), dt * 14.0)

                    let wallRight = simd_normalize(simd_cross(Vec3(0, 1, 0), climbWallNormal))
                    let upInput = -stick.y // north = -1 on stick -> climb UP (+1)!
                    let sideInput = stick.x
                    climbMoveDir = Vec2(sideInput, upInput)

                    // Wet-wall slip mechanic (Adventure/Venus rain/wet rock slip!)
                    let wallWet = max(world.contact.moisture(climbWallEntity), (world.entities[climbWallEntity]?.tags.contains("wet") == true) ? Float(0.85) : Float(0.0))

                    if climbSlipTimer > 0 {
                        climbSlipTimer = max(0, climbSlipTimer - dt)
                        position.y -= (ap.wetSlipDropM / 0.32) * dt
                        actionState = .climbSlip
                    } else if climbJumpTimer > 0 {
                        climbJumpTimer = max(0, climbJumpTimer - dt)
                        let boostVy = ap.climbJumpHeightM / max(ap.climbJumpDurationS, 0.1)
                        position.y += boostVy * dt
                        position += wallRight * (sideInput * ap.climbLateralSpeedMps * 0.65 * dt)
                        actionState = .climbJump
                    } else if input.isJustPressed("jump") && staminaPct >= ap.climbJumpCost * 0.5 {
                        // Climb-Jump Burst!
                        drainStamina(ap.climbJumpCost)
                        staminaDrainingThisTick = true
                        climbJumpTimer = ap.climbJumpDurationS
                        jumpBufferTimer = 0
                        actionState = .climbJump
                        gameplay?.emitEvent("on_player_action", entityId: actorId, detail: ["action": "climb_jump", "wall": climbWallEntity])
                    } else if abs(upInput) > 0.08 || abs(sideInput) > 0.08 {
                        position.y += upInput * ap.climbSpeedMps * dt
                        position += wallRight * (sideInput * ap.climbLateralSpeedMps * dt)
                        drainStamina(ap.climbMoveDrainPerS * dt)
                        staminaDrainingThisTick = true
                        actionState = .climbMove
                        if wallWet > 0.45 && upInput > 0.2 {
                            wetClimbAccum += dt
                            if wetClimbAccum >= ap.wetSlipIntervalS {
                                wetClimbAccum = 0
                                climbSlipTimer = 0.32
                                actionState = .climbSlip
                            }
                        }
                    } else {
                        // Hanging still on wall costs ZERO stamina (authentic Adventure/Venus!)
                        actionState = .climbIdle
                    }

                    // Climbing down onto solid floor detaches cleanly
                    if upInput < -0.15 {
                        let g = PhysicsEngine.groundBelow(world: world, x: position.x, startY: position.y + 0.35, z: position.z, exclude: [actorId])
                        if g.hit && g.normal.y >= 0.65 && (position.y - g.y) <= 0.12 {
                            position.y = g.y
                            climbing = false
                            onFloor = true
                            climbCooldownTimer = 0.25
                            actionState = .idle
                        }
                    }
                } else {
                    climbing = false
                    climbCooldownTimer = 0.30
                    actionState = .fall
                }
                velocity = .zero
            }
        }
        // =====================================================================
        // 3. DEEP-WATER SWIMMING, SWIM-DASH & ACTIVE DIVING
        // =====================================================================
        else if swimming {
            let wantDive = input.isPressed("dive")
            let wantAscend = input.isPressed("jump") && waterDepthM >= 1.32
            let targetY = fluid.surfaceY - 1.15
            let buoyErr = targetY - position.y

            if wantDive {
                let diveTargetVy = -prof.playerDiveSpeed + fluid.flowVelocity.y * 0.55
                velocity.y = lerpf(velocity.y, diveTargetVy, clampf(dt * 5.5, 0, 1))
            } else if wantAscend {
                let riseTargetVy = prof.playerDiveSpeed * 1.15 + fluid.flowVelocity.y * 0.55
                velocity.y = lerpf(velocity.y, riseTargetVy, clampf(dt * 5.5, 0, 1))
            } else if position.y < targetY - 0.35 {
                let buoyAcc = prof.playerPlungeBuoyancy + fluid.flowVelocity.y * 1.2
                let quadDragY = -velocity.y * abs(velocity.y) * 0.65 - velocity.y * 1.65
                velocity.y += (buoyAcc + quadDragY) * dt
            } else {
                velocity.y += (buoyErr * 14.0 - velocity.y * 5.2 + fluid.flowVelocity.y * 1.2) * dt
            }

            // Swim-Dash burst on sprint press
            if input.isJustPressed("sprint") && hasMoveInput && !staminaExhausted && swimDashTimer <= 0 {
                drainStamina(ap.swimDashCost)
                staminaDrainingThisTick = true
                swimDashTimer = 0.45
            }
            let dashing = (input.isPressed("sprint") && !staminaExhausted) || swimDashTimer > 0
            if dashing && hasMoveInput {
                drainStamina(ap.sprintDrainPerS * 0.65 * dt)
                staminaDrainingThisTick = true
            }
            let baseSpd = dashing ? prof.playerSwimSprintSpeed : prof.playerSwimSpeed
            let spd = underwater ? (baseSpd * 0.88) : baseSpd
            let desiredXZ = Vec2(dir.x, dir.z) * spd + Vec2(fluid.flowVelocity.x, fluid.flowVelocity.z) * prof.playerCurrentCoupling
            let curXZ = Vec2(velocity.x, velocity.z)
            let diffXZ = desiredXZ - curXZ
            let maxStep = (underwater ? 7.0 : 9.0) * dt
            let nextXZ = simd_length(diffXZ) <= maxStep ? desiredXZ : (curXZ + simd_normalize(diffXZ) * maxStep)
            velocity.x = nextXZ.x
            velocity.z = nextXZ.y

            if hasMoveInput {
                actor.rotationRad.y = rotateToward(actor.rotationRad.y, atan2f(-dir.x, -dir.z), dt * 7.0)
            }
            if input.isJustPressed("jump") && waterDepthM < 1.32 && !wantDive {
                velocity.y = jumpSpeed * 0.85
                swimming = false
                jumpBufferTimer = 0
            }
            bankRollRad = lerpf(bankRollRad, 0, clampf(dt * 8, 0, 1))
            if wantDive || underwater { actionState = .waterDive }
            else if swimDashTimer > 0 { actionState = .swimDash }
            else if hasMoveInput { actionState = .swimMove }
            else { actionState = .swimIdle }
        }
        // =====================================================================
        // 4. ACTIVE COMBAT ACTIONS (Dodge, Parry, Attack / Combo / Charge / Jump-Slam)
        // =====================================================================
        else if dodgeTimer > 0 {
            dodgeTimer = max(0, dodgeTimer - dt)
            velocity.x = lerpf(velocity.x, dodgeDir.x * 2.5, clampf(dt * 2.5, 0, 1))
            velocity.z = lerpf(velocity.z, dodgeDir.z * 2.5, clampf(dt * 2.5, 0, 1))
            velocity.y = onFloor ? 0 : (velocity.y - gravity * dt)
            actionState = dodgeState
            // Allow immediate Flurry Rush attack cancel during dodge!
            if flurryRushTimer > 0 && input.isJustPressed("attack") {
                dodgeTimer = 0
                startAttack(.attackRush, actor: actor, world: world)
            }
        } else if parryTimer > 0 {
            parryTimer = max(0, parryTimer - dt)
            velocity.x *= max(0, 1.0 - 12.0 * dt)
            velocity.z *= max(0, 1.0 - 12.0 * dt)
            velocity.y = onFloor ? 0 : (velocity.y - gravity * dt)
            actionState = .parry
            // Check incoming rigid-body projectile deflection during parry window!
            if parryWindowTimer > 0 {
                if let deflected = combat?.checkParryProjectiles(playerPos: position, playerFwd: actorForwardXZ(actor), world: world, physics: physicsWorld, gameplay: gameplay) {
                    totalParries += 1
                    parryWindowTimer = 0
                    hitstopTimer = ap.hitstopS * 1.4
                    gameplay?.showBanner(V("Perfect parry! Reflected {0}", deflected), durationS: 1.8)
                }
            }
        } else if attackTimer > 0 {
            attackTimer = max(0, attackTimer - dt)
            let elapsed = attackDuration - attackTimer
            let progress = attackDuration > 1e-4 ? clampf(elapsed / attackDuration, 0, 1) : 1.0

            // Queue next combo hit if player taps attack again
            if input.isJustPressed("attack") && activeAttackKind != .attackCharge && activeAttackKind != .attackJump {
                comboQueued = true
            }

            // Active swing hit-detection window (progress 0.18..0.55)
            if !swingHitSwept && activeAttackKind != .attackJump && progress >= 0.18 {
                swingHitSwept = true
                executeActiveAttackSweep(actor: actor, world: world, isSlamLand: false)
            }

            if activeAttackKind == .attackJump {
                velocity.y -= gravity * 1.25 * dt
                actionState = .attackJump
                if onFloor {
                    // Ground Jump-Slam Impact Shockwave!!
                    executeActiveAttackSweep(actor: actor, world: world, isSlamLand: true)
                    combat?.vfx.spawnBurstRing(world: world, position: position + Vec3(0, 0.15, 0), radius: ap.jumpSlamRadiusM, hexColor: "#FFE278", lifeS: 0.34)
                    activeAttackKind = .attackJumpLand
                    attackDuration = 0.34
                    attackTimer = 0.34
                    jumpAttackActive = false
                    velocity.x *= 0.2; velocity.z *= 0.2
                    actionState = .attackJumpLand
                }
            } else {
                let decel: Float = (activeAttackKind == .attackDash) ? 5.5 : 10.0
                velocity.x *= max(0, 1.0 - decel * dt)
                velocity.z *= max(0, 1.0 - decel * dt)
                velocity.y = onFloor ? 0 : (velocity.y - gravity * dt)
                actionState = activeAttackKind

                // Chain into next combo hit or Flurry Rush strike cleanly at progress >= 0.68!
                if comboQueued && progress >= 0.68 {
                    if flurryRushTimer > 0 {
                        startAttack(.attackRush, actor: actor, world: world)
                    } else if comboStep == 1 {
                        startAttack(.attack2, actor: actor, world: world)
                    } else if comboStep == 2 {
                        startAttack(.attack3, actor: actor, world: world)
                    } else if comboStep == 3 {
                        startAttack(.attack4, actor: actor, world: world)
                    }
                }
            }
        }
        // =====================================================================
        // 5. SHIELD SURFING (High-Speed Slope Carving + Ramp Jump to Paraglider!)
        // =====================================================================
        else if shieldSurfing {
            combatDrawTimer = 3.0
            let surfActive = !input.isJustPressed("crouch") && !inWater
            if !surfActive {
                shieldSurfing = false
                actionState = .idle
            } else {
                // Carve heading with A/D (stick.x)
                actor.rotationRad.y -= stick.x * ap.surfTurnRateRadS * dt
                let fwd = actorForwardXZ(actor)
                if onFloor {
                    // Downhill slope acceleration along terrain gradient!
                    let gravProj = Vec3(0, -gravity, 0) - floorNormal * simd_dot(Vec3(0, -gravity, 0), floorNormal)
                    let slopeFwd = simd_dot(gravProj, fwd)
                    let slopeSteep = 1.0 - clampf(floorNormal.y, 0, 1)
                    let fric = slopeSteep > 0.04 ? ap.surfSlopeFriction : ap.surfFlatFriction
                    if slopeFwd > 0.1 {
                        surfSpeedMps = min(ap.surfMaxSpeedMps, surfSpeedMps + (slopeFwd + ap.surfSlopeAccelMps2 * slopeSteep * 0.45) * dt)
                    } else {
                        surfSpeedMps = max(0, surfSpeedMps - (gravity * fric + max(0, -slopeFwd)) * dt)
                    }
                    // Gentle push if holding north on gentle slope
                    if stick.y < -0.1 { surfSpeedMps = min(ap.surfMaxSpeedMps, surfSpeedMps + 2.5 * dt) }
                    velocity.x = fwd.x * surfSpeedMps
                    velocity.z = fwd.z * surfSpeedMps
                    velocity.y = 0
                    if jumpBufferTimer > 0 {
                        velocity.y = ap.surfJumpSpeedMps
                        onFloor = false
                        jumpBufferTimer = 0
                    } else if surfSpeedMps < 0.65 && slopeSteep < 0.03 {
                        shieldSurfing = false
                    }
                } else {
                    velocity.y -= gravity * dt
                    // Seamless Shield-Surf Jump -> Paraglider transition!
                    if input.isPressed("glide") || (input.isJustPressed("jump") && airborneTicks >= 4) {
                        shieldSurfing = false
                        gliding = true
                    }
                }
                bankRollRad = lerpf(bankRollRad, clampf(-stick.x * 0.28, -0.30, 0.30), clampf(dt * 8.0, 0, 1))
                actionState = .shieldSurf
            }
        }
        // =====================================================================
        // 6. PARAGLIDER FLIGHT (With Thermal Updraft + Stamina!)
        // =====================================================================
        else if gliding || (!onFloor && !inWater && (input.isPressed("glide") || (input.isJustPressed("jump") && airborneTicks >= 4)) && !staminaExhausted) {
            if !gliding {
                gliding = true
                crouching = false
                guarding = false
                jumpBufferTimer = 0
            }
            // Cancel paraglider if crouch pressed or stamina depleted (updrafts pause stamina drain!)
            if input.isJustPressed("crouch") || staminaExhausted {
                gliding = false
                actionState = .fall
            } else {
                if !air.inUpdraft {
                    drainStamina(ap.glideDrainPerS * dt)
                    staminaDrainingThisTick = true
                }
                var fwdDir: Vec3
                if hasMoveInput {
                    let targetYaw = atan2f(-dir.x, -dir.z)
                    let prevYaw = actor.rotationRad.y
                    actor.rotationRad.y = rotateToward(actor.rotationRad.y, targetYaw, dt * prof.paraTurnRate * 2.2)
                    let turnDelta = fposmod(targetYaw - prevYaw + PI_F, TAU_F) - PI_F
                    bankRollRad = lerpf(bankRollRad, clampf(-turnDelta * 0.45, -0.35, 0.35), clampf(dt * 6.0, 0, 1))
                    fwdDir = simd_normalize(dir)
                } else {
                    fwdDir = actorForwardXZ(actor)
                    bankRollRad = lerpf(bankRollRad, 0, clampf(dt * 6.0, 0, 1))
                }
                let glideSpeed = input.isPressed("sprint") ? (prof.paraForwardSpeed * 1.18) : prof.paraForwardSpeed
                let desiredXZ = Vec2(fwdDir.x, fwdDir.z) * glideSpeed + Vec2(air.velocity.x, air.velocity.z) * prof.paraWindCoupling
                let curXZ = Vec2(velocity.x, velocity.z)
                let diffXZ = desiredXZ - curXZ
                let maxStep = prof.paraAccel * dt
                let nextXZ = simd_length(diffXZ) <= maxStep ? desiredXZ : (curXZ + simd_normalize(diffXZ) * maxStep)
                velocity.x = nextXZ.x
                velocity.z = nextXZ.y

                let updraftLift = air.velocity.y > 0.3 ? (air.velocity.y * prof.paraUpdraftGain) : (air.velocity.y * 0.5)
                let targetVy = clampf(-prof.paraSinkSpeed + updraftLift, -prof.paraSinkSpeed * 1.35, prof.paraMaxClimb)
                let vyRate: Float = targetVy > velocity.y ? 6.5 : 4.8
                velocity.y = lerpf(velocity.y, targetVy, clampf(dt * vyRate, 0, 1))
                actionState = .glide

                // Allow midair Jump-Slam Attack cancel straight out of Paraglider!
                if input.isJustPressed("attack") {
                    gliding = false
                    startAttack(.attackJump, actor: actor, world: world)
                }
                // Or grab a steep cliff right from Paraglider!
                if hasMoveInput && climbCooldownTimer <= 0, let wall = probeClimbableWall(world: world, dir: dir, actor: actor) {
                    if simd_dot(simd_normalize(dir), -wall.normal) > 0.45 {
                        gliding = false
                        climbing = true
                        climbWallEntity = wall.entityId
                        climbWallNormal = wall.normal
                        actionState = .climbIdle
                    }
                }
            }
        }
        // =====================================================================
        // 7. GROUND, CROUCH, GUARD, AIR & ACTION TRIGGERS
        // =====================================================================
        else {
            guarding = wantGuard
            if guarding { combatDrawTimer = max(combatDrawTimer, 1.5) }

            // Crouch toggle / hold (shrinks capsule 1.55m -> 1.05m & enables 60% stealth!)
            if onFloor && !guarding && !chargingSpin {
                if input.isPressed("crouch") {
                    crouching = true
                } else if crouching && canStandUp(world: world) {
                    crouching = false
                }
            } else if !onFloor {
                crouching = false
            }

            // Trigger Shield Surf ("shield_surf" OR guard + jump + forward!)
            if (input.isJustPressed("shield_surf") || (guarding && input.isJustPressed("jump") && stick.y < -0.25)) && !inWater {
                shieldSurfing = true
                guarding = false
                crouching = false
                combatDrawTimer = 4.0
                surfSpeedMps = max(ap.surfEntryBoostMps, hypotf(velocity.x, velocity.z) + 1.8)
                let fwd = hasMoveInput ? simd_normalize(dir) : actorForwardXZ(actor)
                actor.rotationRad.y = atan2f(-fwd.x, -fwd.z)
                velocity.x = fwd.x * surfSpeedMps
                velocity.z = fwd.z * surfSpeedMps
                velocity.y = onFloor ? 2.4 : velocity.y
                onFloor = false
                jumpBufferTimer = 0
                actionState = .shieldSurf
                gameplay?.emitEvent("on_player_action", entityId: actorId, detail: ["action": "shield_surf"])
            }
            // Trigger Perfect Shield Parry ("parry" OR guard + attack!)
            else if (input.isJustPressed("parry") || (guarding && input.isJustPressed("attack"))) && onFloor {
                parryTimer = ap.parryDurationS
                parryWindowTimer = ap.parryWindowS
                guarding = false
                crouching = false
                combatDrawTimer = 4.5
                actionState = .parry
                gameplay?.emitEvent("on_player_action", entityId: actorId, detail: ["action": "parry"])
            }
            // Trigger Backflip / Side-Hop Dodge ("dodge" OR guard + jump!)
            else if (input.isJustPressed("dodge") || (guarding && input.isJustPressed("jump"))) && onFloor {
                guarding = false
                crouching = false
                combatDrawTimer = 4.0
                jumpBufferTimer = 0
                // Face locked target or nearest threat before computing back/side vectors!
                if let threat = combat?.findIncomingThreat(near: position, world: world, maxDist: ap.flurryRushDetectDistM) {
                    let toT = (world.entities[threat.entityId]?.worldTransform.translationVec ?? position) - position
                    if hypotf(toT.x, toT.z) > 0.1 { actor.rotationRad.y = atan2f(-toT.x, -toT.z) }
                    triggerFlurryRush(targetId: threat.entityId, world: world, gameplay: gameplay)
                } else if !lockedTargetId.isEmpty, let tgt = world.entities[lockedTargetId], tgt.visible {
                    let toT = tgt.worldTransform.translationVec - position
                    if hypotf(toT.x, toT.z) > 0.1 { actor.rotationRad.y = atan2f(-toT.x, -toT.z) }
                }
                let fwd = actorForwardXZ(actor)
                let right = Vec3(-fwd.z, 0, fwd.x)
                if stick.x < -0.25 {
                    dodgeState = .sidestepL; dodgeDir = -right
                    velocity = dodgeDir * ap.sidestepSpeedMps + Vec3(0, ap.sidestepUpMps, 0)
                } else if stick.x > 0.25 {
                    dodgeState = .sidestepR; dodgeDir = right
                    velocity = dodgeDir * ap.sidestepSpeedMps + Vec3(0, ap.sidestepUpMps, 0)
                } else {
                    dodgeState = .backflip; dodgeDir = -fwd
                    velocity = dodgeDir * ap.backflipSpeedMps + Vec3(0, ap.backflipUpMps, 0)
                }
                dodgeTimer = ap.dodgeDurationS
                dodgeIFramesTimer = ap.dodgeIFramesS
                onFloor = false
                actionState = dodgeState
                gameplay?.emitEvent("on_player_action", entityId: actorId, detail: ["action": dodgeState.rawValue, "flurry_rush": flurryRushTimer > 0])
            }
            // Trigger 360° Charged Spin Attack ("spin_attack" or hold "attack" >= 0.45s!)
            else if input.isJustPressed("spin_attack") && onFloor && !staminaExhausted {
                drainStamina(18.0)
                staminaDrainingThisTick = true
                startAttack(.attackCharge, actor: actor, world: world)
            }
            // Hold "attack" to charge Spin Attack, or tap "attack" for 4-Hit Combo / Dash / Jump / Flurry Rush!
            else if input.isPressed("attack") && onFloor && !chargingSpin && attackHoldTimer > 0 {
                attackHoldTimer += dt
                if attackHoldTimer >= ap.chargeHoldS && !staminaExhausted {
                    chargingSpin = true
                    combatDrawTimer = 4.5
                    actionState = .attackChargeHold
                }
            } else if chargingSpin {
                drainStamina(ap.chargeAttackDrainPerS * dt)
                staminaDrainingThisTick = true
                velocity.x *= max(0, 1.0 - 8.0 * dt)
                velocity.z *= max(0, 1.0 - 8.0 * dt)
                actionState = .attackChargeHold
                if !input.isPressed("attack") || staminaExhausted {
                    chargingSpin = false
                    attackHoldTimer = 0
                    startAttack(.attackCharge, actor: actor, world: world)
                }
            } else if input.isJustPressed("attack") {
                attackHoldTimer = dt
                if flurryRushTimer > 0 {
                    startAttack(.attackRush, actor: actor, world: world)
                } else if !onFloor {
                    startAttack(.attackJump, actor: actor, world: world)
                } else if input.isPressed("sprint") && hypotf(velocity.x, velocity.z) > moveSpeed * 1.15 {
                    startAttack(.attackDash, actor: actor, world: world)
                } else if comboWindowTimer > 0 && comboStep == 1 {
                    startAttack(.attack2, actor: actor, world: world)
                } else if comboWindowTimer > 0 && comboStep == 2 {
                    startAttack(.attack3, actor: actor, world: world)
                } else if comboWindowTimer > 0 && comboStep == 3 {
                    startAttack(.attack4, actor: actor, world: world)
                } else {
                    startAttack(.attack1, actor: actor, world: world)
                }
            } else {
                if !input.isPressed("attack") { attackHoldTimer = 0 }

                // Standard Ground / Crouch / Guard / Air Locomotion
                let wantSprint = input.isPressed("sprint") && hasMoveInput && !crouching && !guarding && !staminaExhausted && onFloor
                if wantSprint {
                    drainStamina(ap.sprintDrainPerS * dt)
                    staminaDrainingThisTick = true
                }
                var spd: Float
                if crouching { spd = ap.crouchSpeedMps }
                else if guarding { spd = moveSpeed * 0.58 }
                else if wantSprint { spd = sprintSpeed }
                else { spd = moveSpeed }

                if inWater {
                    let wadeT = clampf(waterDepthM / 0.95, 0, 1)
                    spd *= lerpf(1.0, prof.playerWadeDrag, wadeT)
                }
                var desired = Vec2(dir.x, dir.z) * spd
                if inWater {
                    desired += Vec2(fluid.flowVelocity.x, fluid.flowVelocity.z) * (0.45 * clampf(waterDepthM / 0.95, 0, 1))
                }

                if (guarding || !lockedTargetId.isEmpty), !lockedTargetId.isEmpty, let tgt = world.entities[lockedTargetId], tgt.visible {
                    let toT = tgt.worldTransform.translationVec - position
                    if hypotf(toT.x, toT.z) > 0.1 {
                        actor.rotationRad.y = rotateToward(actor.rotationRad.y, atan2f(-toT.x, -toT.z), dt * 12.0)
                    }
                } else if hasMoveInput {
                    actor.rotationRad.y = rotateToward(actor.rotationRad.y, atan2f(-dir.x, -dir.z), dt * 10.0)
                }

                let accel: Float = onFloor ? 22.0 : 7.5
                let curXZ = Vec2(velocity.x, velocity.z)
                let diffXZ = desired - curXZ
                let maxStep = accel * dt
                let nextXZ = simd_length(diffXZ) <= maxStep ? desired : (curXZ + simd_normalize(diffXZ) * maxStep)
                velocity.x = nextXZ.x
                velocity.z = nextXZ.y

                // Detect sharp sprint brake!
                let curSpd = hypotf(velocity.x, velocity.z)
                if onFloor && !hasMoveInput && prevHorizSpeed > sprintSpeed * 0.78 && curSpd < prevHorizSpeed - 0.1 {
                    brakeTimer = 0.24
                }
                prevHorizSpeed = curSpd

                velocity.y = onFloor ? 0 : (velocity.y - gravity * dt)
                if jumpBufferTimer > 0 && coyoteTimer > 0 && !crouching {
                    velocity.y = jumpSpeed
                    onFloor = false
                    coyoteTimer = 0
                    jumpBufferTimer = 0
                    actionState = .jump
                }
                bankRollRad = lerpf(bankRollRad, 0, clampf(dt * 10.0, 0, 1))

                // Check Free-Climb Wall Grab (explicit "climb" OR jump into wall OR steady push into cliff!)
                if !inWater && !guarding && !crouching && !staminaExhausted && staminaPct > 8.0 && climbCooldownTimer <= 0 {
                    if let wall = probeClimbableWall(world: world, dir: dir, actor: actor) {
                        let pushAlign = hasMoveInput ? simd_dot(simd_normalize(dir), -wall.normal) : 0.0
                        if input.isPressed("climb") || (!onFloor && pushAlign > 0.35) {
                            climbing = true
                            climbWallEntity = wall.entityId
                            climbWallNormal = wall.normal
                            climbWallPushTimer = 0
                            velocity = .zero
                            actionState = .climbIdle
                            gameplay?.emitEvent("on_player_action", entityId: actorId, detail: ["action": "climb_start", "wall": wall.entityId])
                        } else if onFloor && pushAlign > 0.72 {
                            climbWallPushTimer += dt
                            if climbWallPushTimer >= 0.14 {
                                climbing = true
                                climbWallEntity = wall.entityId
                                climbWallNormal = wall.normal
                                climbWallPushTimer = 0
                                velocity = .zero
                                actionState = .climbIdle
                                gameplay?.emitEvent("on_player_action", entityId: actorId, detail: ["action": "climb_start", "wall": wall.entityId])
                            }
                        } else {
                            climbWallPushTimer = 0
                        }
                    } else {
                        climbWallPushTimer = 0
                    }
                }

                // Compute ground/air semantic action state
                if !climbing {
                    if hurtTimer > 0 { actionState = .hurt }
                    else if guarding { actionState = .guard }
                    else if !onFloor { actionState = velocity.y > 0.6 ? .jump : .fall }
                    else if hardLandTimer > 0 { actionState = .hardLand }
                    else if landTimer > 0 && curSpd < 0.8 { actionState = .land }
                    else if brakeTimer > 0 && !hasMoveInput { actionState = .brake }
                    else if crouching { actionState = curSpd > 0.25 ? .crouchWalk : .crouchIdle }
                    else if curSpd > moveSpeed * 1.15 && wantSprint { actionState = .sprint }
                    else if curSpd > moveSpeed * 0.65 { actionState = .run }
                    else if curSpd > 0.25 { actionState = .walk }
                    else { actionState = .idle }
                }
            }
        }

        // Update Stamina regeneration when not actively draining
        updateStaminaRegen(draining: staminaDrainingThisTick, dt: dt)

        // Dynamic Capsule Height (1.05m crouching vs 1.55m standing) + Move & Slide
        let targetCapH = crouching ? ap.crouchHeightM : ap.standingHeightM
        currentCapsuleHeight = lerpf(currentCapsuleHeight, targetCapH, clampf(dt * 14.0, 0, 1))
        let wasOnFloor = onFloor

        if !skipCapsuleMove {
            let res = PhysicsEngine.moveCapsule(
                world: world, position: &position, velocity: &velocity,
                radius: ap.capsuleRadiusM, height: currentCapsuleHeight,
                dt: dt, exclude: [actorId], canStep: wasOnFloor && !swimming && !climbing
            )
            onFloor = res.onFloor && !swimming
            floorEntity = res.floorEntity
            if onFloor {
                gliding = false
                if let g = PhysicsEngine.raycast(world: world, from: position + Vec3(0, 0.35, 0), to: position - Vec3(0, 0.5, 0), exclude: [actorId]) {
                    floorNormal = g.normal
                } else {
                    floorNormal = Vec3(0, 1, 0)
                }
                if !wasOnFloor {
                    if prevAirVy < -ap.hardLandSpeedMps && !inWater {
                        hardLandTimer = 0.55
                        velocity.x *= 0.25; velocity.z *= 0.25
                        gameplay?.emitEvent("on_player_action", entityId: actorId, detail: ["action": "hard_land", "impact_vy": Double(-prevAirVy)])
                    } else if prevAirVy < -4.0 {
                        landTimer = 0.18
                    }
                    prevAirVy = 0
                }
            }

            // Physical push impulse against rigid bodies touched by player
            if let pw = physicsWorld {
                for hitId in res.hitEntities where hitId != floorEntity {
                    if let rb = pw.bodies[hitId] {
                        let pushDir = rb.body.position - (position + Vec3(0, 0.75, 0))
                        let pushXZ = Vec3(pushDir.x, 0, pushDir.z)
                        let pLen = simd_length(pushXZ)
                        if pLen > 1e-4 {
                            let horizSpd = hypotf(velocity.x, velocity.z)
                            if horizSpd > 0.4 {
                                let imp = (pushXZ / pLen) * min(rb.body.mass * 2.5, 55.0 * dt * horizSpd)
                                rb.applyWorldImpulse(imp, atWorldPoint: rb.body.position)
                            }
                        }
                    }
                }
            }
        }

        if position.y < -30.0 {
            position = spawnPos + Vec3(0, 0.25, 0)
            velocity = .zero
            gliding = false; climbing = false; clambering = false; shieldSurfing = false
        }

        actor.position = position
        actor.rotationRad.z = bankRollRad
        setParagliderVisible(gliding)

        // Toggle Trail Sword & Shield visibility automatically when fighting, guarding, or surfing!
        let showCombatGear = equipWeaponsAlways || combatDrawTimer > 0 || guarding || parryTimer > 0 || attackTimer > 0 || chargingSpin || flurryRushTimer > 0
        world.animator.setEquipmentVisible(
            sword: showCombatGear && !climbing && !clambering && !swimming && !gliding,
            shield: showCombatGear && !climbing && !clambering && !swimming && !gliding,
            shieldSurf: shieldSurfing
        )
        world.updateWorldTransforms()

        // Drive Skeletal Animator with exact Venus clip, crossfade & upper-body layer!
        let movedSpeed = hypotf(position.x - prev.x, position.z - prev.z) / max(dt, 1e-4)
        world.courier24?.pose(self,speed:movedSpeed,dt:dt)
        let (clipAlias, upperAlias, loopClip, playRate, xfade) = resolveAnimationForCurrentState(movedSpeed: movedSpeed)
        let animOut = world.animator.updateAction(
            entity: actor,
            clipAlias: clipAlias,
            upperClipAlias: upperAlias,
            speedMps: movedSpeed,
            rate: playRate,
            loop: loopClip,
            crossfadeS: xfade,
            dt: dt
        )
        lastAnimEvents = animOut.events
        if animOut.events.contains("FloorContact") { totalFootstepEvents += 1 }

        if actionState != prevActionState {
            prevActionState = actionState
        }
    }

    private func resolveAnimationForCurrentState(movedSpeed: Float) -> (clip: String, upper: String, loop: Bool, rate: Float, xfade: Float) {
        switch actionState {
        case .idle:             return ("idle", "", true, 1.0, 0.14)
        case .walk:             return ("walk", "", true, 1.0, 0.12)
        case .run:              return ("run", "", true, 1.0, 0.10)
        case .sprint:           return ("dash", "", true, 1.15, 0.10)
        case .brake:            return ("brake", "", false, 1.0, 0.08)
        case .crouchIdle:       return ("crouch_idle", "", true, 1.0, 0.14)
        case .crouchWalk:       return (movedSpeed > 2.0 ? "crouch_run" : "crouch_walk", "", true, 1.0, 0.12)
        case .jump:             return ("jump", "", false, 1.1, 0.06)
        case .fall:             return ("fall", "", true, 1.0, 0.12)
        case .land:             return ("land", "", false, 1.2, 0.06)
        case .hardLand:         return ("land_hard", "", false, 1.0, 0.06)
        case .glide:            return (movedSpeed > 2.0 ? "glide_fwd" : "glide", "", true, 1.0, 0.12)
        case .climbIdle:        return ("climb_idle", "", true, 1.0, 0.12)
        case .climbMove:
            if abs(climbMoveDir.y) >= abs(climbMoveDir.x) {
                return (climbMoveDir.y >= 0 ? "climb_up" : "climb_down", "", true, 1.15, 0.10)
            } else {
                return (climbMoveDir.x >= 0 ? "climb_right" : "climb_left", "", true, 1.15, 0.10)
            }
        case .climbJump:        return ("climb_jump", "", false, 1.35, 0.06)
        case .climbSlip:        return ("climb_slip", "", false, 1.0, 0.06)
        case .clamber:          return ("clamber", "", false, 1.45, 0.08)
        case .swimIdle:         return ("swim_idle", "", true, 1.0, 0.14)
        case .swimMove:         return ("swim_move", "", true, 1.0, 0.12)
        case .swimDash:         return ("swim_dash", "", false, 1.25, 0.08)
        case .waterDive:        return ("water_dive", "", false, 1.0, 0.10)
        case .attack1:          return ("attack_1", "", false, 1.45, 0.05)
        case .attack2:          return ("attack_2", "", false, 1.45, 0.05)
        case .attack3:          return ("attack_3", "", false, 1.45, 0.05)
        case .attack4:          return ("attack_4", "", false, 1.35, 0.06)
        case .attackDash:       return ("attack_dash", "", false, 1.35, 0.06)
        case .attackJump:       return ("attack_jump", "", false, 1.15, 0.06)
        case .attackJumpLand:   return ("attack_jump_land", "", false, 1.40, 0.05)
        case .attackChargeHold: return ("attack_charge_hold", "", true, 1.0, 0.10)
        case .attackCharge:     return ("attack_charge", "", false, 1.35, 0.05)
        case .attackRush:
            let idx = ((max(1, flurryRushHits) - 1) % 3) + 1
            return ("attack_rush_\(idx)", "", false, 1.85, 0.04)
        case .guard:
            return (movedSpeed > 0.3 ? "walk" : "sword_idle", "guard", true, 1.0, 0.09)
        case .parry:            return ("parry", "", false, 1.35, 0.05)
        case .backflip:         return ("backflip", "", false, 1.35, 0.05)
        case .sidestepL:        return ("sidestep_l", "", false, 1.45, 0.05)
        case .sidestepR:        return ("sidestep_r", "", false, 1.45, 0.05)
        case .shieldSurf:       return ("shield_surf", "", true, 1.0, 0.08)
        case .hurt:             return ("damage_s", "", false, 1.15, 0.05)
        }
    }

    func stateSnapshot() -> [String: Any] {
        [
            "action_state": actionState.rawValue,
            "anim_clip": world?.animator.currentSourceClip ?? "",
            "anim_alias": world?.animator.currentState ?? "",
            "anim_bank_clips": VSKABankCache.shared.totalBankClips,
            "position_m": v3Array(position),
            "velocity_mps": v3Array(velocity),
            "on_floor": onFloor,
            "floor_entity": floorEntity,
            "heading_deg": Double(rad2deg(heading)),
            "hp": Double(hp),
            "max_hp": Double(maxHp),
            "stamina_pct": Double(staminaPct),
            "stamina_exhausted": staminaExhausted,
            "capsule_height_m": Double(currentCapsuleHeight),
            "crouching": crouching,
            "climbing": climbing,
            "clambering": clambering,
            "climb_wall_entity": climbWallEntity,
            "gliding": gliding,
            "in_water": inWater,
            "swimming": swimming,
            "underwater": underwater,
            "water_depth_m": Double(waterDepthM),
            "max_plunge_depth_m": Double(maxPlungeDepthM),
            "last_entry_speed_mps": Double(lastEntrySpeedMps),
            "oxygen_pct": Double(oxygenPct),
            "air_velocity_mps": v3Array(airVelocityAtPlayer),
            "guarding": guarding,
            "parrying": parryTimer > 0,
            "attacking": attackTimer > 0,
            "combo_step": comboStep,
            "charging_spin": chargingSpin,
            "dodging": dodgeTimer > 0,
            "flurry_rush": flurryRushTimer > 0,
            "flurry_rush_time_scale": Double(worldTimeScale),
            "shield_surfing": shieldSurfing,
            "locked_target": lockedTargetId,
            "total_attacks": totalAttacks,
            "total_parries": totalParries,
            "total_flurry_rushes": totalFlurryRushes,
            "total_clambers": totalClambers,
            "total_footstep_events": totalFootstepEvents,
        ]
    }

    func followCamera() -> CameraSpec {
        let focusY: Float = gliding ? 1.45 : (crouching ? 0.85 : 1.18)
        let focus = position + Vec3(0, focusY, 0)
        let effZoom: Float = gliding ? (zoom * 1.18) : (shieldSurfing ? (zoom * 1.10) : zoom)
        let offset = (Mat4.rotationY(heading) * Mat4.rotationX(pitch)).transformDir(Vec3(0, 0, effZoom))
        let lookFwd = Mat4.rotationY(heading).transformDir(Vec3(0, 0, -1.5))
        return CameraSpec(id: "camera.follow", name: V("Follow Camera"), position: focus + offset, target: focus + lookFwd, fov: 55.0)
    }
}

// ============================================================================
// JavaScriptCore Sandboxed Custom Gameplay Script Host
// ============================================================================

final class JSScriptInstance {
    let id: String
    let entityId: String
    let context: JSContext
    var stepFn: JSValue? = nil

    init?(id: String, entityId: String, code: String, runtime: NativeGameplayRuntime) {
        guard let ctx = JSContext() else { return nil }
        self.id = id
        self.entityId = entityId
        self.context = ctx
        ctx.exceptionHandler = { _, exc in
            fputs("VenusJS [\(id)] error: \(exc?.toString() ?? "unknown")\n", stderr)
        }

        // Expose sandboxed gameplay API
        let getVar: @convention(block) (String) -> Any = { [weak runtime] name in
            runtime?.variables[name] ?? NSNull()
        }
        let setVar: @convention(block) (String, Any) -> Void = { [weak runtime] name, val in
            runtime?.setVar(name, val)
        }
        let addVar: @convention(block) (String, Double) -> Void = { [weak runtime] name, delta in
            runtime?.addVar(name, Float(delta))
        }
        let showBanner: @convention(block) (String, Double) -> Void = { [weak runtime] txt, dur in
            runtime?.showBanner(txt, durationS: Float(dur > 0 ? dur : 3.0))
        }
        let setObjective: @convention(block) (String) -> Void = { [weak runtime] txt in
            runtime?.setObjective(txt)
        }
        let winGame: @convention(block) (String) -> Void = { [weak runtime] msg in
            runtime?.winGame(msg.isEmpty ? V("Quest complete!") : msg)
        }
        let loseGame: @convention(block) (String) -> Void = { [weak runtime] msg in
            runtime?.loseGame(msg.isEmpty ? V("Challenge failed") : msg)
        }
        let emitEvent: @convention(block) (String, String) -> Void = { [weak runtime] ev, eid in
            runtime?.emitEvent(ev, entityId: eid)
        }
        let setVisible: @convention(block) (String, Bool) -> Void = { [weak runtime] eid, vis in
            runtime?.world?.entities[eid]?.visible = vis
        }
        let setMover: @convention(block) (String, String) -> Void = { [weak runtime] eid, st in
            runtime?.setMoverState(eid, st)
        }
        let moveEntity: @convention(block) (String, Double, Double, Double) -> Void = { [weak runtime] eid, dx, dy, dz in
            if let e = runtime?.world?.entities[eid] {
                e.position += Vec3(Float(dx), Float(dy), Float(dz))
                runtime?.world?.updateWorldTransforms()
            }
        }
        let getPos: @convention(block) (String) -> [Double] = { [weak runtime] eid in
            guard let e = runtime?.world?.entities[eid] else { return [0, 0, 0] }
            return v3Array(e.worldTransform.translationVec)
        }
        let playerPos: @convention(block) () -> [Double] = { [weak runtime] in
            v3Array(runtime?.playerPosition() ?? .zero)
        }
        let surfH: @convention(block) (Double, Double) -> Double = { [weak runtime] x, z in
            Double(runtime?.world?.surfaceHeight(Float(x), Float(z)) ?? 0)
        }
        let applyImpulse: @convention(block) (String, Double, Double, Double) -> Bool = { [weak runtime] eid, ix, iy, iz in
            runtime?.physicsWorld?.applyImpulse(entityId: eid, impulse: Vec3(Float(ix), Float(iy), Float(iz))) ?? false
        }
        let applyForce: @convention(block) (String, Double, Double, Double) -> Bool = { [weak runtime] eid, fx, fy, fz in
            runtime?.physicsWorld?.applyForce(entityId: eid, force: Vec3(Float(fx), Float(fy), Float(fz))) ?? false
        }
        let setThruster: @convention(block) (String, Bool) -> Bool = { [weak runtime] eid, active in
            runtime?.physicsWorld?.setThrusterActive(entityId: eid, active: active) ?? false
        }
        let setRudder: @convention(block) (String, Double) -> Bool = { [weak runtime] eid, deg in
            runtime?.physicsWorld?.setRudderAngle(entityId: eid, angleDeg: Float(deg)) ?? false
        }
        let getBodyState: @convention(block) (String) -> Any = { [weak runtime] eid in
            if let snap = runtime?.physicsWorld?.bodySnapshot(eid) { return snap }
            return NSNull()
        }
        let sampleWind: @convention(block) (Double, Double, Double) -> [Double] = { [weak runtime] x, y, z in
            guard let air = runtime?.physicsWorld?.sampleAirVelocity(at: Vec3(Float(x), Float(y), Float(z))) else { return [0, 0, 0] }
            return v3Array(air.velocity)
        }
        let sampleWater: @convention(block) (Double, Double, Double) -> [String: Any] = { [weak runtime] x, y, z in
            guard let fl = runtime?.physicsWorld?.sampleFluid(at: Vec3(Float(x), Float(y), Float(z))) else { return ["in_water": false] }
            return [
                "in_water": fl.inFluid,
                "surface_y_m": Double(fl.surfaceY),
                "bed_y_m": Double(fl.bedY),
                "depth_m": Double(fl.depthBelowSurface),
                "pressure_pa": Double(fl.hydrostaticPressurePa),
                "wave_normal": v3Array(fl.surfaceNormal),
                "orbital_vel_mps": v3Array(fl.waveOrbitalVel),
                "flow_mps": v3Array(fl.flowVelocity),
                "fluid": fl.fluidKind,
            ]
        }
        let playerState: @convention(block) () -> [String: Any] = { [weak runtime] in
            runtime?.playerController?.stateSnapshot() ?? [:]
        }
        let playAnimation: @convention(block) (String, String, Bool, Double) -> Bool = { [weak runtime] eid, clip, loop, rate in
            guard let w = runtime?.world else { return false }
            let spd = rate > 0.01 ? Float(rate) : 1.0
            if eid.isEmpty || eid == runtime?.playerController?.actorId || eid == w.playerEntityId {
                return w.animator.playManualClip(clip, loop: loop, rate: spd, crossfadeS: 0.10)
            }
            return false
        }
        let damageEntity: @convention(block) (String, Double, Double, Double, Double) -> Bool = { [weak runtime] eid, dmg, kx, ky, kz in
            guard let rt = runtime, let w = rt.world, let cb = rt.combat?.combatantById[eid] else { return false }
            return rt.combat?.damageCombatant(cb, amount: Float(dmg), knockbackVel: Vec3(Float(kx), Float(ky), Float(kz)), stagger: dmg >= 30, world: w, gameplay: rt, attackerId: "script") ?? false
        }
        let getCombatantState: @convention(block) (String) -> Any = { [weak runtime] eid in
            guard let rt = runtime, let w = rt.world, let cb = rt.combat?.combatantById[eid] else { return NSNull() }
            return cb.snapshot(entity: w.entities[eid])
        }

        let gpObj = JSValue(newObjectIn: ctx)!
        gpObj.setObject(getVar, forKeyedSubscript: "getVar" as NSString)
        gpObj.setObject(getVar, forKeyedSubscript: "get_var" as NSString)
        gpObj.setObject(setVar, forKeyedSubscript: "setVar" as NSString)
        gpObj.setObject(setVar, forKeyedSubscript: "set_var" as NSString)
        gpObj.setObject(addVar, forKeyedSubscript: "addVar" as NSString)
        gpObj.setObject(addVar, forKeyedSubscript: "add_var" as NSString)
        gpObj.setObject(showBanner, forKeyedSubscript: "showBanner" as NSString)
        gpObj.setObject(showBanner, forKeyedSubscript: "show_banner" as NSString)
        gpObj.setObject(setObjective, forKeyedSubscript: "setObjective" as NSString)
        gpObj.setObject(setObjective, forKeyedSubscript: "set_objective" as NSString)
        gpObj.setObject(winGame, forKeyedSubscript: "winGame" as NSString)
        gpObj.setObject(winGame, forKeyedSubscript: "win_game" as NSString)
        gpObj.setObject(loseGame, forKeyedSubscript: "loseGame" as NSString)
        gpObj.setObject(loseGame, forKeyedSubscript: "lose_game" as NSString)
        gpObj.setObject(emitEvent, forKeyedSubscript: "emitEvent" as NSString)
        gpObj.setObject(emitEvent, forKeyedSubscript: "emit_event" as NSString)
        gpObj.setObject(setVisible, forKeyedSubscript: "setVisible" as NSString)
        gpObj.setObject(setMover, forKeyedSubscript: "setMover" as NSString)
        gpObj.setObject(moveEntity, forKeyedSubscript: "moveEntity" as NSString)

        let wObj = JSValue(newObjectIn: ctx)!
        wObj.setObject(getPos, forKeyedSubscript: "getEntityPosition" as NSString)
        wObj.setObject(playerPos, forKeyedSubscript: "playerPosition" as NSString)
        wObj.setObject(surfH, forKeyedSubscript: "surfaceHeight" as NSString)
        wObj.setObject(applyImpulse, forKeyedSubscript: "applyImpulse" as NSString)
        wObj.setObject(applyImpulse, forKeyedSubscript: "apply_impulse" as NSString)
        wObj.setObject(applyForce, forKeyedSubscript: "applyForce" as NSString)
        wObj.setObject(applyForce, forKeyedSubscript: "apply_force" as NSString)
        wObj.setObject(setThruster, forKeyedSubscript: "setThruster" as NSString)
        wObj.setObject(setThruster, forKeyedSubscript: "set_thruster" as NSString)
        wObj.setObject(setRudder, forKeyedSubscript: "setRudderAngle" as NSString)
        wObj.setObject(setRudder, forKeyedSubscript: "set_rudder_angle" as NSString)
        wObj.setObject(getBodyState, forKeyedSubscript: "getBodyState" as NSString)
        wObj.setObject(getBodyState, forKeyedSubscript: "get_body_state" as NSString)
        wObj.setObject(sampleWind, forKeyedSubscript: "sampleWind" as NSString)
        wObj.setObject(sampleWind, forKeyedSubscript: "sample_wind" as NSString)
        wObj.setObject(sampleWater, forKeyedSubscript: "sampleWater" as NSString)
        wObj.setObject(sampleWater, forKeyedSubscript: "sample_water" as NSString)
        wObj.setObject(playerState, forKeyedSubscript: "playerState" as NSString)
        wObj.setObject(playerState, forKeyedSubscript: "player_state" as NSString)
        wObj.setObject(playAnimation, forKeyedSubscript: "playAnimation" as NSString)
        wObj.setObject(playAnimation, forKeyedSubscript: "play_animation" as NSString)
        wObj.setObject(damageEntity, forKeyedSubscript: "damageEntity" as NSString)
        wObj.setObject(damageEntity, forKeyedSubscript: "damage_entity" as NSString)
        wObj.setObject(getCombatantState, forKeyedSubscript: "getCombatantState" as NSString)
        wObj.setObject(getCombatantState, forKeyedSubscript: "get_combatant_state" as NSString)

        ctx.setObject(gpObj, forKeyedSubscript: "gameplay" as NSString)
        ctx.setObject(wObj, forKeyedSubscript: "world" as NSString)
        ctx.setObject(entityId, forKeyedSubscript: "entity" as NSString)

        _ = ctx.evaluateScript(code)
        if let initFn = ctx.objectForKeyedSubscript("venusInit"), !initFn.isUndefined {
            _ = initFn.call(withArguments: [wObj, gpObj, entityId])
        } else if let initFn = ctx.objectForKeyedSubscript("venus_init"), !initFn.isUndefined {
            _ = initFn.call(withArguments: [wObj, gpObj, entityId])
        }
        if let sFn = ctx.objectForKeyedSubscript("venusStep"), !sFn.isUndefined {
            stepFn = sFn
        } else if let sFn = ctx.objectForKeyedSubscript("venus_step"), !sFn.isUndefined {
            stepFn = sFn
        }
    }

    func step(_ delta: Float) {
        _ = stepFn?.call(withArguments: [Double(delta)])
    }
}

// ============================================================================
// Native 60 Hz Gameplay Runtime (8 Components + ECA Rules + HUD + JS Scripts)
// ============================================================================

final class NativeGameplayRuntime {
    struct Interactable {
        var entity: String; var radiusM: Float; var prompt: String; var once: Bool
        var cooldownS: Float; var used: Bool = false; var readyAt: Float = 0
    }
    struct TriggerZone {
        var entity: String; var radiusM: Float; var once: Bool
        var triggered: Bool = false; var inside: Bool = false
    }
    struct Collectible {
        var entity: String; var tags: [String]; var radiusM: Float; var requireInteract: Bool
        var varName: String; var delta: Float; var sfxFile: String; var collected: Bool = false
    }
    struct Mover {
        var entity: String; var mode: String; var basePos: Vec3; var activePos: Vec3
        var waypoints: [Vec3]; var wpIndex: Int; var wpDir: Int = 1
        var speedMps: Float; var state: String; var paused: Bool = false
    }
    struct Rotator {
        var entity: String; var axis: Vec3; var speedRadS: Float
    }
    struct PatrolNPC {
        var entity: String; var waypoints: [Vec2]; var wpIndex: Int = 1
        var speedMps: Float; var chaseSpeedMps: Float; var behavior: String
        var detectRadiusM: Float; var catchRadiusM: Float
        var spotted: Bool = false; var catchReadyAt: Float = 0
    }
    struct TimerRule {
        var ruleId: String; var interval: Float; var nextS: Float; var `repeat`: Bool; var done: Bool = false
    }

    weak var world: VenusWorld?
    weak var physicsWorld: VenusPhysicsWorld?
    weak var combat: ActionCombatSystem?
    weak var playerController: NativePlayerController?
    var playerPositionProvider: (() -> Vec3)?
    var playerTeleportHandler: ((Vec3) -> Void)?
    var audio = NativeAudioPlayer()
    var ambience:RegionSound?
    var sensors=[[String:Any]]()

    var variables: [String: Any] = [:]
    var hudSpec: [String: Any] = [:]
    var rules: [[String: Any]] = []
    var firedRules: [String: Int] = [:]
    var storyTrace25 = [[String:Any]]()
    var eventLog: [[String: Any]] = []

    var tickCount: Int = 0
    var elapsedS: Float = 0
    var gameStatus: String = "playing"
    var statusMessage: String = ""
    var objectiveText: String = ""
    var bannerText: String = ""
    var bannerTimer: Float = 0
    var promptText: String = ""
    var activeInteractable: String = ""
    var emitDepth: Int = 0

    var interactables: [Interactable] = []
    var triggerZones: [TriggerZone] = []
    var collectibles: [Collectible] = []
    var movers: [String: Mover] = [:]
    var rotators: [Rotator] = []
    var npcs: [PatrolNPC] = []
    var timers: [TimerRule] = []
    var scripts: [JSScriptInstance] = []

    static func hasGameplay(_ doc: [String: Any]) -> Bool {
        if let gp = doc["gameplay"] as? [String: Any], !gp.isEmpty { return true }
        for e in (doc["entities"] as? [[String: Any]] ?? []) {
            if let c = e["components"] as? [Any], !c.isEmpty { return true }
        }
        return false
    }

    func setup(world: VenusWorld, doc: [String: Any], enableAudio: Bool = false, resuming:Bool = false) {
        self.world = world
        self.audio.enabled = enableAudio
        self.ambience=RegionSound(doc:doc,enabled:enableAudio)
        sensors=doc["sensors"] as? [[String:Any]] ?? []
        let gp = doc["gameplay"] as? [String: Any] ?? [:]
        variables = gp["variables"] as? [String: Any] ?? [:]
        hudSpec = gp["hud"] as? [String: Any] ?? [:]
        rules = gp["rules"] as? [[String: Any]] ?? []
        objectiveText = jsonStr(hudSpec["objective"])

        // Timer rules
        for r in rules {
            let when = r["when"] as? [String: Any] ?? [:]
            if jsonStr(when["event"]) == "on_timer" {
                let iv = max(0.05, jsonFloat(when["after_s"], 1.0))
                timers.append(TimerRule(ruleId: jsonStr(r["id"]), interval: iv, nextS: iv, repeat: jsonBool(when["repeat"], false)))
            }
        }

        // Entity components
        for raw in (doc["entities"] as? [[String: Any]] ?? []) {
            let eid = jsonStr(raw["id"])
            guard let ent = world.entities[eid] else { continue }
            for comp in (raw["components"] as? [[String: Any]] ?? []) {
                let ctype = jsonStr(comp["type"])
                switch ctype {
                case "interactable":
                    interactables.append(Interactable(
                        entity: eid,
                        radiusM: jsonFloat(comp["radius_m"], 2.4),
                        prompt: jsonStr(comp["prompt"], V("Press E to interact")),
                        once: jsonBool(comp["once"], false),
                        cooldownS: jsonFloat(comp["cooldown_s"], 0.35)
                    ))
                case "trigger_zone":
                    triggerZones.append(TriggerZone(
                        entity: eid,
                        radiusM: jsonFloat(comp["radius_m"], 2.5),
                        once: jsonBool(comp["once"], false)
                    ))
                case "collectible":
                    collectibles.append(Collectible(
                        entity: eid,
                        tags: ent.tags,
                        radiusM: jsonFloat(comp["radius_m"], 1.45),
                        requireInteract: jsonBool(comp["require_interact"], false),
                        varName: jsonStr(comp["var"]),
                        delta: jsonFloat(comp["delta"], 1.0),
                        sfxFile: jsonStr(comp["sfx_file"])
                    ))
                case "mover":
                    let basePos = ent.position
                    let mode = jsonStr(comp["mode"], "triggered")
                    let activeOff = jsonVec3(comp["active_offset_m"], Vec3(0, 3, 0))
                    let isWorld = jsonStr(comp["space"], "local") == "world"
                    let wps: [Vec3] = (comp["waypoints_m"] as? [Any] ?? []).map {
                        let v = jsonVec3($0)
                        return isWorld ? v : (basePos + v)
                    }
                    let startActive = jsonBool(comp["start_active"], mode != "triggered")
                    movers[eid] = Mover(
                        entity: eid, mode: mode, basePos: basePos, activePos: basePos + activeOff,
                        waypoints: wps, wpIndex: wps.count > 1 ? 1 : 0,
                        speedMps: max(0.05, jsonFloat(comp["speed_mps"], 2.0)),
                        state: startActive ? "active" : "rest"
                    )
                case "rotator":
                    var ax = jsonVec3(comp["axis"], Vec3(0, 1, 0))
                    if simd_length_squared(ax) < 1e-6 { ax = Vec3(0, 1, 0) }
                    rotators.append(Rotator(entity: eid, axis: simd_normalize(ax), speedRadS: deg2rad(jsonFloat(comp["speed_deg_s"], 90.0))))
                case "patrol_npc":
                    let pts = (comp["waypoints_xz"] as? [Any] ?? []).map { jsonVec2($0) }
                    if pts.count >= 2 {
                        let spd = max(0.1, jsonFloat(comp["speed_mps"], 2.2))
                        npcs.append(PatrolNPC(
                            entity: eid, waypoints: pts, speedMps: spd,
                            chaseSpeedMps: max(0.1, jsonFloat(comp["chase_speed_mps"], spd * 1.35)),
                            behavior: jsonStr(comp["behavior"], "patrol"),
                            detectRadiusM: jsonFloat(comp["detect_radius_m"], 6.0),
                            catchRadiusM: jsonFloat(comp["catch_radius_m"], 1.15)
                        ))
                    }
                case "audio_emitter":
                    if jsonBool(comp["autoplay"], false) {
                        audio.play(libraryRel: jsonStr(comp["asset_file"]))
                    }
                default: break
                }
            }
        }

        // Load sandboxed JavaScriptCore scripts
        for sc in (gp["scripts"] as? [[String: Any]] ?? []) {
            if !jsonBool(sc["enabled"], true) { continue }
            let code = jsonStr(sc["code"])
            if code.isEmpty { continue }
            if let inst = JSScriptInstance(id: jsonStr(sc["id"]), entityId: jsonStr(sc["entity"]), code: code, runtime: self) {
                scripts.append(inst)
            }
        }

        if !resuming { emitEvent("on_start", entityId: "") }
    }

    func playerPosition() -> Vec3 {
        if let fn = playerPositionProvider { return fn() }
        if let w = world {
            if !w.playerEntityId.isEmpty, let e = w.entities[w.playerEntityId] { return e.worldTransform.translationVec }
            if let e = w.entities["actor.traveler"] { return e.worldTransform.translationVec }
        }
        return .zero
    }

    private func playerDist(_ target: Vec3) -> Float {
        let p = playerPosition()
        let cy = clampf(target.y, p.y, p.y + 1.55)
        return simd_distance(Vec3(p.x, cy, p.z), target)
    }

    func setVar(_ name: String, _ value: Any) {
        let prev = variables[name]
        variables[name] = value
        if !valuesEqual(prev, value) {
            if name.hasPrefix("q_") && jsonFloat(value)==1 {recordStep25(String(name.dropFirst(2)))}
            emitEvent("on_var_changed", entityId: "", detail: ["var": name, "before": prev ?? NSNull(), "after": value])
        }
    }

    func addVar(_ name: String, _ delta: Float) {
        let cur = jsonFloat(variables[name], 0)
        let nxt = cur + delta
        if abs(nxt - roundf(nxt)) < 1e-5 && (variables[name] == nil || variables[name] is Int) {
            setVar(name, Int(roundf(nxt)))
        } else {
            setVar(name, Double(nxt))
        }
    }

    func showBanner(_ text: String, durationS: Float = 3.0) {
        bannerText = text
        bannerTimer = max(0.1, durationS)
    }

    func setObjective(_ text: String) {
        objectiveText = text
    }

    func winGame(_ msg: String = V("Quest complete!")) {
        if gameStatus == "playing" {
            gameStatus = "won"
            statusMessage = msg
            showBanner(msg, durationS: 999)
            eventLog.append(["tick": tickCount, "time_s": Double(elapsedS), "event": "game_won", "entity": "", "detail": ["message": msg]])
        }
    }

    func loseGame(_ msg: String = V("Challenge failed")) {
        if gameStatus == "playing" {
            gameStatus = "lost"
            statusMessage = msg
            showBanner(msg, durationS: 999)
            eventLog.append(["tick": tickCount, "time_s": Double(elapsedS), "event": "game_lost", "entity": "", "detail": ["message": msg]])
        }
    }

    func setMoverState(_ eid: String, _ st: String) {
        guard var m = movers[eid] else { return }
        if st == "toggle" { m.state = m.state == "active" ? "rest" : "active" }
        else if st == "pause" { m.paused = true }
        else if st == "resume" { m.paused = false }
        else { m.state = st; m.paused = false }
        movers[eid] = m
    }

    func step(input: VirtualInput, dt: Float) {
        guard let world = world else { return }
        tickCount += 1
        elapsedS += dt
        if bannerTimer > 0 && gameStatus == "playing" {
            bannerTimer -= dt
            if bannerTimer <= 0 { bannerText = "" }
        }

        // 1. Timers
        for i in 0..<timers.count {
            if timers[i].done { continue }
            if elapsedS >= timers[i].nextS {
                if timers[i].repeat { timers[i].nextS += timers[i].interval }
                else { timers[i].done = true }
                emitEvent("on_timer", entityId: "", detail: ["rule_id": timers[i].ruleId])
            }
        }

        // 2. Rotators
        var dirtyTransforms = false
        for rot in rotators {
            if let ent = world.entities[rot.entity], ent.visible {
                ent.rotationRad += rot.axis * (rot.speedRadS * dt)
                dirtyTransforms = true
            }
        }

        // 3. Movers
        for eid in Array(movers.keys) {
            guard var m = movers[eid], !m.paused, let ent = world.entities[eid] else { continue }
            let spd = m.speedMps * dt
            if m.mode == "triggered" {
                let target = m.state == "active" ? m.activePos : m.basePos
                let diff = target - ent.position
                let d = simd_length(diff)
                if d > 1e-4 {
                    ent.position = d <= spd ? target : (ent.position + diff / d * spd)
                    dirtyTransforms = true
                }
            } else if m.waypoints.count >= 2 && m.state == "active" {
                let target = m.waypoints[m.wpIndex]
                let diff = target - ent.position
                let d = simd_length(diff)
                ent.position = d <= spd ? target : (ent.position + diff / d * spd)
                dirtyTransforms = true
                if simd_distance(ent.position, target) < 0.02 {
                    if m.mode == "loop" {
                        m.wpIndex = (m.wpIndex + 1) % m.waypoints.count
                    } else {
                        var nxt = m.wpIndex + m.wpDir
                        if nxt >= m.waypoints.count || nxt < 0 {
                            m.wpDir = -m.wpDir
                            nxt = m.wpIndex + m.wpDir
                        }
                        m.wpIndex = max(0, min(m.waypoints.count - 1, nxt))
                    }
                    movers[eid] = m
                }
            }
        }

        let ppos = playerPosition()
        let pXZ = Vec2(ppos.x, ppos.z)

        // 4. Patrol / Chase NPCs (respects player stealth crouch radius!)
        let stealthMult: Float = (playerController?.crouching == true) ? VenusActionProfile.shared.crouchStealthFactor : 1.0
        for i in 0..<npcs.count {
            guard let ent = world.entities[npcs[i].entity], ent.visible else { continue }
            let curXZ = Vec2(ent.worldTransform.translationVec.x, ent.worldTransform.translationVec.z)
            let distP = simd_distance(curXZ, pXZ)
            let effDetect = npcs[i].detectRadiusM * stealthMult
            if !npcs[i].spotted && distP <= effDetect {
                npcs[i].spotted = true
                emitEvent("on_spot_player", entityId: npcs[i].entity, detail: ["distance_m": Double(distP)])
            } else if npcs[i].spotted && distP > npcs[i].detectRadiusM * 1.6 {
                npcs[i].spotted = false
            }
            if distP <= npcs[i].catchRadiusM && elapsedS >= npcs[i].catchReadyAt {
                npcs[i].catchReadyAt = elapsedS + 1.5
                emitEvent("on_catch_player", entityId: npcs[i].entity, detail: ["distance_m": Double(distP)])
            }
            var goalXZ: Vec2
            var spd = npcs[i].speedMps
            if npcs[i].spotted && npcs[i].behavior == "chase" {
                goalXZ = pXZ
                spd = npcs[i].chaseSpeedMps
            } else {
                goalXZ = npcs[i].waypoints[npcs[i].wpIndex]
                if simd_distance(curXZ, goalXZ) < 0.25 {
                    npcs[i].wpIndex = (npcs[i].wpIndex + 1) % npcs[i].waypoints.count
                    goalXZ = npcs[i].waypoints[npcs[i].wpIndex]
                }
            }
            let deltaXZ = goalXZ - curXZ
            let len = simd_length(deltaXZ)
            let nextXZ = len <= spd * dt ? goalXZ : (curXZ + deltaXZ / max(len, 1e-6) * (spd * dt))
            let moveDir = nextXZ - curXZ
            if simd_length_squared(moveDir) > 1e-6 {
                ent.rotationRad.y = rotateToward(ent.rotationRad.y, atan2f(-moveDir.x, -moveDir.y), dt * 8.0)
            }
            let ny = world.surfaceHeight(nextXZ.x, nextXZ.y)
            ent.position = Vec3(nextXZ.x, ny, nextXZ.y)
            dirtyTransforms = true
        }

        if dirtyTransforms { world.updateWorldTransforms() }

        // 5. Trigger zones
        for i in 0..<triggerZones.count {
            if triggerZones[i].once && triggerZones[i].triggered { continue }
            guard let ent = world.entities[triggerZones[i].entity] else { continue }
            let inside = playerDist(ent.worldTransform.translationVec) <= triggerZones[i].radiusM
            if inside && !triggerZones[i].inside {
                triggerZones[i].inside = true
                triggerZones[i].triggered = true
                emitEvent("on_enter", entityId: triggerZones[i].entity)
            } else if !inside && triggerZones[i].inside {
                triggerZones[i].inside = false
                emitEvent("on_exit", entityId: triggerZones[i].entity)
            }
        }

        // 6. Collectibles & Interactables
        let interactPressed = input.isJustPressed("interact")
        for i in 0..<collectibles.count {
            if collectibles[i].collected { continue }
            guard let ent = world.entities[collectibles[i].entity], ent.visible else { continue }
            let d = playerDist(ent.worldTransform.translationVec)
            if d <= collectibles[i].radiusM && (!collectibles[i].requireInteract || interactPressed) {
                collectibles[i].collected = true
                ent.visible = false
                for ci in 0..<ent.colliders.count { ent.colliders[ci].enabled = false }
                audio.play(libraryRel: collectibles[i].sfxFile)
                if !collectibles[i].varName.isEmpty {
                    addVar(collectibles[i].varName, collectibles[i].delta)
                }
                emitEvent("on_collect", entityId: collectibles[i].entity, detail: ["tags": collectibles[i].tags])
            }
        }

        activeInteractable = ""
        promptText = ""
        var bestD: Float = .greatestFiniteMagnitude
        var bestIdx = -1
        for i in 0..<interactables.count {
            if interactables[i].once && interactables[i].used { continue }
            guard let ent = world.entities[interactables[i].entity], ent.visible else { continue }
            let d = playerDist(ent.worldTransform.translationVec)
            if d <= interactables[i].radiusM && d < bestD {
                bestD = d
                bestIdx = i
            }
        }
        if bestIdx >= 0 {
            activeInteractable = interactables[bestIdx].entity
            promptText = interactables[bestIdx].prompt
            if let graph=world.doc["adventure"] as? [String:Any],
               let guide=StoryGuide25(graph,variables),
               (graph["nodes"] as? [String:Any])?[activeInteractable] != nil {
                promptText=guide.prompt(activeInteractable,promptText)
            }
            if interactPressed && elapsedS >= interactables[bestIdx].readyAt {
                interactables[bestIdx].readyAt = elapsedS + interactables[bestIdx].cooldownS
                interactables[bestIdx].used = true
                emitEvent("on_interact", entityId: activeInteractable)
            }
        }

        // 7. Custom JS Scripts
        for sc in scripts { sc.step(dt) }
        if !sensors.isEmpty {evaluateSensors()}
        ambience?.step(ppos,signal:jsonFloat(variables["signal"]),dt:dt)

    }

    func emitEvent(_ evName: String, entityId: String, detail: [String: Any] = [:]) {
        if emitDepth >= 8 { return }
        emitDepth += 1
        eventLog.append(["tick": tickCount, "time_s": Double(elapsedS), "event": evName, "entity": entityId, "detail": detail])
        for r in rules {
            let rid = jsonStr(r["id"])
            if jsonBool(r["once"], false) && firedRules[rid] != nil { continue }
            let when = r["when"] as? [String: Any] ?? [:]
            if jsonStr(when["event"]) != evName { continue }
            if evName == "on_timer" && jsonStr(detail["rule_id"]) != rid { continue }
            if let we = when["entity"] as? String, we != entityId { continue }
            if let wv = when["var"] as? String, wv != jsonStr(detail["var"]) { continue }
            if let wt = when["tag"] as? String {
                let tags = detail["tags"] as? [String] ?? []
                if !tags.contains(wt) { continue }
            }
            if !checkConditions(r["if"] as? [[String: Any]] ?? []) { continue }
            firedRules[rid] = (firedRules[rid] ?? 0) + 1
            eventLog.append(["tick": tickCount, "time_s": Double(elapsedS), "event": "rule_fired", "entity": entityId, "rule_id": rid, "detail": [:] as [String: Any]])
            for act in (r["do"] as? [[String: Any]] ?? []) {
                runAction(act)
            }
        }
        emitDepth -= 1
    }

    private func checkConditions(_ conds: [[String: Any]]) -> Bool {
        guard let world = world else { return false }
        for cond in conds {
            if let vname = cond["var"] as? String {
                let lhs = variables[vname] ?? 0
                let rhs = cond["value"] ?? 0
                if !compareValues(lhs, jsonStr(cond["op"], "=="), rhs) { return false }
            } else if let eid = cond["entity_visible"] as? String {
                let exp = jsonBool(cond["value"], true)
                if world.entities[eid]?.visible != exp { return false }
            } else if let eid = cond["mover_state"] as? String {
                let exp = jsonStr(cond["value"], "active")
                if movers[eid]?.state != exp { return false }
            } else if let eid = cond["distance_lt"] as? String {
                let lim = jsonFloat(cond["value"], 3.0)
                guard let ent = world.entities[eid] else { return false }
                if playerDist(ent.worldTransform.translationVec) >= lim { return false }
            }
        }
        return true
    }

    private func runAction(_ act: [String: Any]) {
        guard let world = world else { return }
        switch jsonStr(act["action"]) {
        case "set_var":
            if let v = act["var"] as? String, let val = act["value"] { setVar(v, val) }
        case "add_var":
            if let v = act["var"] as? String { addVar(v, jsonFloat(act["delta"], 1.0)) }
        case "toggle_var":
            if let v = act["var"] as? String { setVar(v, !jsonBool(variables[v], false)) }
        case "set_visible":
            if let e = world.entities[jsonStr(act["entity"])] { e.visible = jsonBool(act["value"], true) }
        case "set_collision":
            if let e = world.entities[jsonStr(act["entity"])] {
                let en = jsonBool(act["enabled"], true)
                for i in 0..<e.colliders.count { e.colliders[i].enabled = en }
            }
        case "move_entity":
            if let e = world.entities[jsonStr(act["entity"])] {
                e.position += jsonVec3(act["delta_m"])
                world.updateWorldTransforms()
            }
        case "teleport_player":
            playerTeleportHandler?(jsonVec3(act["position_m"], Vec3(0, 1, 0)))
        case "set_mover":
            setMoverState(jsonStr(act["entity"]), jsonStr(act["state"], "toggle"))
        case "apply_impulse":
            _ = physicsWorld?.applyImpulse(entityId: jsonStr(act["entity"]), impulse: jsonVec3(act["impulse_ns"]))
        case "set_thruster":
            _ = physicsWorld?.setThrusterActive(entityId: jsonStr(act["entity"]), active: jsonBool(act["active"], true))
        case "set_rudder":
            _ = physicsWorld?.setRudderAngle(entityId: jsonStr(act["entity"]), angleDeg: jsonFloat(act["angle_deg"], 0))
        case "play_animation":
            let clip = jsonStr(act["clip"])
            if !clip.isEmpty {
                _ = world.animator.playManualClip(clip, loop: jsonBool(act["loop"], false), rate: max(0.1, jsonFloat(act["speed"], 1.0)))
            }
        case "damage_entity":
            let eid = jsonStr(act["entity"])
            if let cb = combat?.combatantById[eid] {
                _ = combat?.damageCombatant(cb, amount: jsonFloat(act["amount"], 20.0), knockbackVel: jsonVec3(act["knockback_mps"]), stagger: jsonBool(act["stagger"], false), world: world, gameplay: self, attackerId: "rule")
            }
        case "heal_player":
            if let p = playerController {
                p.hp = min(p.maxHp, p.hp + jsonFloat(act["amount"], 25.0))
            }
        case "set_stamina":
            if let p = playerController {
                p.staminaPct = clampf(jsonFloat(act["value"], 100.0), 0, VenusActionProfile.shared.maxStamina)
                if p.staminaPct > 10 { p.staminaExhausted = false }
            }
        case "set_light":
            if let e = world.entities[jsonStr(act["entity"])], !e.lights.isEmpty {
                if act["energy"] != nil { e.lights[0].energy = jsonFloat(act["energy"]) }
                if let col = act["color"] as? String { e.lights[0].color = parseHexColorLinear(col).xyz_vec3 }
                if act["visible"] != nil { e.lights[0].visible = jsonBool(act["visible"], true) }
            }
        case "set_material":
            if let e = world.entities[jsonStr(act["entity"])] {
                for di in e.drawItems {
                    if let bc = act["base_color"] as? String { di.material.baseColor = parseHexColorLinear(bc) }
                    if let ec = act["emission_color"] as? String { di.material.emissionColor = parseHexColorLinear(ec).xyz_vec3 }
                    if act["emission_energy"] != nil { di.material.emissionEnergy = jsonFloat(act["emission_energy"]) }
                }
            }
        case "play_sfx":
            audio.play(libraryRel: jsonStr(act["file"]))
        case "show_banner":
            showBanner(jsonStr(act["text"]), durationS: jsonFloat(act["duration_s"], 3.0))
        case "set_objective":
            setObjective(jsonStr(act["text"]))
        case "emit_event":
            emitEvent(jsonStr(act["event"], "on_custom"), entityId: jsonStr(act["entity"]))
        case "win_game":
            winGame(jsonStr(act["message"], V("Quest complete!")))
        case "lose_game":
            loseGame(jsonStr(act["message"], V("Challenge failed")))
        default: break
        }
    }

    func formattedCounters() -> String {
        var parts: [String] = []
        for c in (hudSpec["counters"] as? [[String: Any]] ?? []) {
            let vname = jsonStr(c["var"])
            let rawLabel = jsonStr(c["label"], vname)
            let label = world?.doc["adventure"] == nil ? rawLabel : adventureLabel(rawLabel)
            let val = variables[vname] ?? 0
            if let mx = c["max"] {
                parts.append("\(label): \(val) / \(mx)")
            } else {
                parts.append("\(label): \(val)")
            }
        }
        return parts.joined(separator: "    ")
    }

    func snapshot(sinceEvent: Int = 0) -> [String: Any] {
        var nearby: [[String: Any]] = []
        if let world = world {
            for item in interactables where !(item.once && item.used) {
                if let ent = world.entities[item.entity], ent.visible {
                    let d = playerDist(ent.worldTransform.translationVec)
                    if d <= item.radiusM * 2.5 {
                        nearby.append(["entity": item.entity, "kind": "interactable", "distance_m": Double(d), "in_range": d <= item.radiusM, "prompt": item.prompt])
                    }
                }
            }
            for c in collectibles where !c.collected {
                if let ent = world.entities[c.entity] {
                    let d = playerDist(ent.worldTransform.translationVec)
                    nearby.append(["entity": c.entity, "kind": "collectible", "distance_m": Double(d)])
                }
            }
        }
        var moverStates: [String: Any] = [:]
        for (eid, m) in movers {
            let p = world?.entities[eid]?.position ?? m.basePos
            moverStates[eid] = ["state": m.state, "position_m": v3Array(p)]
        }
        let slice = sinceEvent < eventLog.count ? Array(eventLog[sinceEvent...]) : []
        return [
            "tick": tickCount,
            "time_s": Double(elapsedS),
            "game_status": gameStatus,
            "status_message": statusMessage,
            "variables": variables,
            "hud": ["objective": objectiveText, "banner": bannerText, "prompt": promptText],
            "active_interactable": activeInteractable,
            "movers": moverStates,
            "fired_rules": firedRules,
            "nearby": nearby,
            "events_total": eventLog.count,
            "new_events": slice,
        ]
    }
}

// ============================================================================
// Dynamic JSON Value Comparison Helpers
// ============================================================================

func isBoolValue(_ v: Any?) -> Bool {
    guard let num = v as? NSNumber else { return false }
    return CFGetTypeID(num) == CFBooleanGetTypeID()
}

func valuesEqual(_ a: Any?, _ b: Any?) -> Bool {
    if a == nil && b == nil { return true }
    guard let a = a, let b = b else { return false }
    if isBoolValue(a) || isBoolValue(b) {
        return isBoolValue(a) && isBoolValue(b) && jsonBool(a) == jsonBool(b)
    }
    if let sa = a as? String, let sb = b as? String { return sa == sb }
    if (a is NSNumber) && (b is NSNumber) { return abs(jsonFloat(a) - jsonFloat(b)) < 1e-4 }
    return false
}

func compareValues(_ lhs: Any, _ op: String, _ rhs: Any) -> Bool {
    let bothNum = !isBoolValue(lhs) && !isBoolValue(rhs) && (lhs is NSNumber) && (rhs is NSNumber)
    if bothNum {
        let a = jsonFloat(lhs), b = jsonFloat(rhs)
        switch op {
        case "==": return abs(a - b) < 1e-4
        case "!=": return abs(a - b) >= 1e-4
        case ">":  return a > b
        case ">=": return a > b || abs(a - b) < 1e-4
        case "<":  return a < b
        case "<=": return a < b || abs(a - b) < 1e-4
        default: return false
        }
    }
    switch op {
    case "==": return valuesEqual(lhs, rhs)
    case "!=": return !valuesEqual(lhs, rhs)
    default: return false
    }
}
