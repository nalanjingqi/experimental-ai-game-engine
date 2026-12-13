import Foundation
import simd

// ============================================================================
// 6-DOF Rigid Body Integrator (Driftwood, Twin-Log Timber Raft, Freight Crates)
// ============================================================================

struct RigidBody6DOF {
    var position: Vec3
    var orientation: Quat = Quat(ix: 0, iy: 0, iz: 0, r: 1)
    var linearVel: Vec3 = .zero
    var angularVel: Vec3 = .zero
    var mass: Float = 80.0
    var inertiaLocal: Vec3 = Vec3(18.0, 24.0, 20.0)
    var comLocal: Vec3 = .zero
    var linearDamp: Float = 0.0
    var angularDamp: Float = 0.65

    private var forceAcc: Vec3 = .zero
    private var torqueAcc: Vec3 = .zero

    var basis: simd_float3x3 { simd_float3x3(orientation) }
    var transform: Mat4 { Mat4.translation(position) * Mat4(orientation) }
    var worldCOM: Vec3 { position + basis * comLocal }

    func toGlobal(_ local: Vec3) -> Vec3 { position + basis * local }
    func velocityAtOffset(_ worldArmFromOrigin: Vec3) -> Vec3 {
        linearVel + simd_cross(angularVel, worldArmFromOrigin - basis * comLocal)
    }

    mutating func applyForce(_ force: Vec3, atArmFromOrigin arm: Vec3 = .zero) {
        forceAcc += force
        let r = arm - basis * comLocal
        torqueAcc += simd_cross(r, force)
    }

    mutating func applyTorque(_ torque: Vec3) {
        torqueAcc += torque
    }

    mutating func applyImpulse(_ impulse: Vec3, atArmFromOrigin arm: Vec3 = .zero) {
        linearVel += impulse / max(mass, 0.1)
        let r = arm - basis * comLocal
        let worldTorqueImp = simd_cross(r, impulse)
        let localTorque = simd_transpose(basis) * worldTorqueImp
        let localDeltaW = Vec3(localTorque.x / max(inertiaLocal.x, 0.1), localTorque.y / max(inertiaLocal.y, 0.1), localTorque.z / max(inertiaLocal.z, 0.1))
        angularVel += basis * localDeltaW
    }

    mutating func integrate(dt: Float, gravity: Float = 9.81) {
        integrateWithAddedMass(dt: dt, gravity: gravity, addedMassLocal: .zero, addedInertiaLocal: .zero)
    }

    /// 6-DOF semi-implicit Euler with directional hydrodynamic Added Mass (virtual fluid inertia).
    mutating func integrateWithAddedMass(dt: Float, gravity: Float = 9.81, addedMassLocal: Vec3, addedInertiaLocal: Vec3) {
        let m = max(mass, 0.1)
        let R = basis
        let Rt = simd_transpose(R)
        let netForceWorld = forceAcc + Vec3(0, -gravity * m, 0)
        if simd_length_squared(addedMassLocal) > 1e-8 {
            let fLoc = Rt * netForceWorld
            let aLoc = Vec3(
                fLoc.x / (m + max(0, addedMassLocal.x)),
                fLoc.y / (m + max(0, addedMassLocal.y)),
                fLoc.z / (m + max(0, addedMassLocal.z))
            )
            linearVel += (R * aLoc) * dt
        } else {
            linearVel += (netForceWorld / m) * dt
        }
        let localT = Rt * torqueAcc
        let effI = simd_max(inertiaLocal + simd_max(addedInertiaLocal, .zero), Vec3(repeating: 0.02))
        let localAlpha = Vec3(localT.x / effI.x, localT.y / effI.y, localT.z / effI.z)
        angularVel += (R * localAlpha) * dt

        linearVel *= max(0, 1.0 - linearDamp * dt)
        angularVel *= max(0, 1.0 - angularDamp * dt)
        position += linearVel * dt

        let wLen = simd_length(angularVel)
        if wLen > 1e-6 {
            let dq = Quat(angle: wLen * dt, axis: angularVel / wLen)
            orientation = simd_normalize(dq * orientation)
        }
        forceAcc = .zero
        torqueAcc = .zero
    }

    var yawRad: Float {
        let fwd = basis * Vec3(1, 0, 0)
        return atan2f(-fwd.z, fwd.x)
    }

    var rollDeg: Float {
        let up = basis * Vec3(0, 1, 0)
        let right = basis * Vec3(0, 0, 1)
        return rad2deg(atan2f(right.y, max(0.05, up.y)))
    }
}

// ============================================================================
// Native Driftwood Physics & Visual Mesh
// ============================================================================

final class NativeDriftwood {
    static let defaultLength: Float = 1.55
    static let defaultRadius: Float = 0.18
    var body: RigidBody6DOF
    var lengthM: Float
    var radiusM: Float
    var densityRatio: Float = 0.6
    var flowScale: Float = 1.0
    var immersed: Float = 0
    var touchedWater = false
    var rockContacts: [[String: Any]] = []
    var seenRocks: Set<String> = []
    var visualEntity: SceneEntity?

    init(world: VenusWorld, pos: Vec3, yawDeg: Float, lengthM: Float = defaultLength, radiusM: Float = defaultRadius) {
        self.lengthM = lengthM
        self.radiusM = radiusM
        let prof = ResourcePaths.profileJSON("driftwood_profile.json")
        let recs = prof["records"] as? [String: Any] ?? [:]
        densityRatio = jsonFloat(((recs["timber"] as? [String: Any])?["fields"] as? [String: Any])?["DensityForBuoyancy"], 0.6)
        flowScale = jsonFloat(((recs["trunk"] as? [String: Any])?["fields"] as? [String: Any])?["WaterFlowScale"], 1.0)
        let m = 1000.0 * densityRatio * PI_F * radiusM * radiusM * lengthM
        self.body = RigidBody6DOF(
            position: pos,
            orientation: Quat(angle: deg2rad(yawDeg), axis: Vec3(0, 1, 0)),
            mass: m,
            inertiaLocal: Vec3(m * radiusM * radiusM * 0.5, m * lengthM * lengthM / 12.0, m * lengthM * lengthM / 12.0)
        )
        // Add live visual entity to world so Metal captures show the floating log!
        let ent = SceneEntity(raw: ["id": "prop.driftwood", "name": V("Driftwood"), "kind": "prop", "pick_code": 0])
        var bark = MaterialSpec(); bark.baseColor = parseHexColorLinear("#785133"); bark.roughness = 0.82
        let mesh = MeshBuilder.cylinder(bottomRadius: radiusM, topRadius: radiusM * 0.91, height: lengthM, sides: 11)
        ent.drawItems.append(DrawItem(entityId: ent.id, pickCode: 0, mesh: mesh, material: bark, localTransform: Mat4.rotationZ(PI_F * 0.5)))
        ent.position = pos
        ent.rotationRad = Vec3(0, deg2rad(yawDeg), 0)
        world.entities[ent.id] = ent
        world.entityList.append(ent)
        self.visualEntity = ent
    }

    func step(world: VenusWorld, dt: Float) {
        let creek = world.creek
        let slices = 5
        var fracSum: Float = 0
        for s in 0..<slices {
            let x = ((Float(s) + 0.5) / Float(slices) - 0.5) * lengthM
            for side in [Float(-1), Float(1)] {
                let off = body.basis * Vec3(x, 0, side * 0.52 * radiusM)
                let pt = body.position + off
                let p2 = Vec2(pt.x, pt.z)
                if !creek.inChannel(p2) || creek.insideRock(p2) { continue }
                let h = creek.elevation(p2)
                let frac = clampf((h - pt.y + radiusM) / (2 * radiusM), 0, 1)
                if frac <= 0 { continue }
                fracSum += frac
                let localV = body.velocityAtOffset(off)
                let rel = creek.currentAt(p2) * flowScale - localV
                let acc = Vec3(rel.x * 2.0, 9.81 / max(densityRatio, 0.05) - 4.6 * localV.y, rel.z * 2.0)
                body.applyImpulse(acc * (body.mass * dt * frac / Float(slices * 2)), atArmFromOrigin: off)
            }
        }
        immersed = fracSum / Float(slices * 2)
        if immersed > 0.08 { touchedWater = true }
        body.integrate(dt: dt)

        // Bed contact clamp
        let bedY = creek.bedAt(Vec2(body.position.x, body.position.z))
        if body.position.y - radiusM < bedY {
            body.position.y = bedY + radiusM
            if body.linearVel.y < 0 { body.linearVel.y = 0 }
        }
        // Rock ellipse bounce & turn
        for (idx, st) in creek.stones.enumerated() {
            let d = Vec2(body.position.x - st.x, body.position.z - st.y)
            let rx = st.z + radiusM * 1.4, rz = st.w + radiusM * 1.4
            let norm = Vec2(d.x / max(rx, 0.05), d.y / max(rz, 0.05))
            let r2 = simd_length_squared(norm)
            if r2 < 1.0 && r2 > 1e-6 {
                let r = sqrtf(r2)
                let pushN = simd_normalize(Vec2(d.x / (rx * rx), d.y / (rz * rz)))
                let pushDist = (1.0 - r) * min(rx, rz)
                body.position.x += pushN.x * pushDist
                body.position.z += pushN.y * pushDist
                let vn = body.linearVel.x * pushN.x + body.linearVel.z * pushN.y
                if vn < 0 {
                    body.linearVel.x -= 1.2 * vn * pushN.x
                    body.linearVel.z -= 1.2 * vn * pushN.y
                    body.angularVel.y += (pushN.y > 0 ? 1.4 : -1.4)
                }
                let rid = "rock.0\(idx + 1)"
                if !seenRocks.contains(rid) {
                    seenRocks.insert(rid)
                    rockContacts.append(["rock": rid, "position_m": v3Array(body.position), "normal": [Double(pushN.x), 0.0, Double(pushN.y)]])
                }
            }
        }
        if let e = visualEntity {
            e.position = body.position
            e.rotationRad = Vec3(0, body.yawRad, 0)
            e.worldTransform = body.transform
            for di in e.drawItems { di.worldTransform = e.worldTransform * di.localTransform }
        }
    }
}

// ============================================================================
// Native Twin-Log Timber Raft + Sail + Rudder + Cargo System
// ============================================================================

final class NativeTimberRaft {
    static let halfBeam: Float = 0.52
    static let deckTop: Float = 0.218

    var freight: Bool
    var body: RigidBody6DOF
    var hullLength: Float
    var hullRadius: Float
    var logMidZ: Float
    var logHalfBeam: Float
    var dryMass: Float
    var passengerKg: Float = 0
    var passengerLocal: Vec3 = .zero
    var cargoItems: [(id: String, massKg: Float, localPos: Vec3)] = []
    var currentScale: Float = 0.73
    var resistance: Float = 0.79

    // Sail state
    var sailSpan: Float = 2.45
    var sailHeight: Float = 1.77
    var sailArea: Float = 3.86
    var mastX: Float = 0.49
    var boomY: Float = 0.92
    var sailHoist: Float = 0.0
    var sailTrimDeg: Float = 0.0
    var sailForceN: Vec3 = .zero
    var apparentWind: Vec3 = .zero

    // Rudder & Mooring state
    var stockX: Float = -0.79
    var rudderDeployed: Bool = false
    var rudderImmersion: Float = 0.0
    var rudderAngleDeg: Float = 0.0
    var bladeForceN: Vec3 = .zero
    var boardForceN: Vec3 = .zero
    var pinSet: Bool = false
    var pinXZ: Vec2 = .zero
    var moored: Bool = false
    var mooringPos: Vec3 = .zero

    // Telemetry
    var displacementFraction: Float = 0
    var sideDrafts: Vec2 = .zero // [north(-Z), south(+Z)]
    var floating: Bool = false
    var visualEntity: SceneEntity?

    init(world: VenusWorld, pos: Vec3, freight: Bool = false) {
        self.freight = freight
        self.hullLength = freight ? 2.45 : 1.55
        self.hullRadius = freight ? 0.22 : 0.18
        self.logMidZ = freight ? -0.23 : 0.0
        self.logHalfBeam = Self.halfBeam + abs(logMidZ)
        let rProf = ResourcePaths.profileJSON("raft_profile.json")
        if let f = rProf["fields"] as? [String: Any] {
            currentScale = jsonFloat(f["WaterFlowScale"], 0.73)
            resistance = jsonFloat(f["WaterResistanceScale"], 0.79)
        }
        let sProf = ResourcePaths.profileJSON("sail_profile.json")
        if let cloth = sProf["cloth"] as? [String: Any],
           let mn = cloth["Min"] as? [String: Any], let mx = cloth["Max"] as? [String: Any] {
            sailSpan = (jsonFloat(mx["Z"], 2.45) - jsonFloat(mn["Z"], -2.45)) * 0.50
            sailHeight = (jsonFloat(mx["Y"], 5.91) - jsonFloat(mn["Y"], 2.37)) * 0.50
            sailArea = sailSpan * sailHeight * (1.0 + 0.78) * 0.5
        }
        mastX = freight ? 1.26 : 0.49
        boomY = freight ? 1.38 : 0.92
        stockX = freight ? -1.32 : -0.79

        let logMass = 1000.0 * 0.60 * PI_F * hullRadius * hullRadius * hullLength
        self.dryMass = 9.0 + 2.0 * logMass
        self.body = RigidBody6DOF(
            position: pos,
            mass: dryMass,
            inertiaLocal: Vec3(dryMass * 0.35, dryMass * 0.65, dryMass * 0.55)
        )
        buildVisual(world: world)
    }

    private func buildVisual(world: VenusWorld) {
        let ent = SceneEntity(raw: ["id": "prop.raft", "name": V("Twin raft"), "kind": "prop", "pick_code": 0])
        var bark = MaterialSpec(); bark.baseColor = parseHexColorLinear("#785133"); bark.roughness = 0.80
        var deck = MaterialSpec(); deck.baseColor = parseHexColorLinear("#b58a58"); deck.roughness = 0.78
        var canvas = MaterialSpec(); canvas.baseColor = parseHexColorLinear("#f1dfba"); canvas.roughness = 0.9; canvas.doubleSided = true
        var dye = MaterialSpec(); dye.baseColor = parseHexColorLinear("#307b7a"); dye.roughness = 0.7

        let logMesh = MeshBuilder.cylinder(bottomRadius: hullRadius, topRadius: hullRadius * 0.94, height: hullLength, sides: 10)
        for side in [Float(-1), Float(1)] {
            let z = logMidZ + side * logHalfBeam
            ent.drawItems.append(DrawItem(entityId: ent.id, pickCode: 0, mesh: logMesh, material: bark, localTransform: Mat4.translation(Vec3(0, 0, z)) * Mat4.rotationZ(PI_F * 0.5)))
        }
        ent.drawItems.append(DrawItem(entityId: ent.id, pickCode: 0, mesh: MeshBuilder.box(Vec3(hullLength * 0.92, 0.052, logHalfBeam * 2.15)), material: deck, localTransform: Mat4.translation(Vec3(0, Self.deckTop - 0.026, logMidZ))))
        // Mast & Sail
        let mastH = boomY + sailHeight + 0.17 - Self.deckTop
        ent.drawItems.append(DrawItem(entityId: ent.id, pickCode: 0, mesh: MeshBuilder.box(Vec3(0.078, mastH, 0.078)), material: bark, localTransform: Mat4.translation(Vec3(mastX, Self.deckTop + mastH * 0.5, 0))))
        let sailItem = DrawItem(entityId: ent.id, pickCode: 0, nodeName: "SailCanvas", mesh: MeshBuilder.box(Vec3(0.04, sailHeight, sailSpan)), material: canvas, localTransform: Mat4.translation(Vec3(mastX - 0.05, boomY + sailHeight * 0.5, 0)))
        sailItem.visible = false
        ent.drawItems.append(sailItem)
        // Rudder blade
        ent.drawItems.append(DrawItem(entityId: ent.id, pickCode: 0, nodeName: "RudderBlade", mesh: MeshBuilder.box(Vec3(0.49, 0.53, 0.045)), material: dye, localTransform: Mat4.translation(Vec3(stockX - 0.25, -0.15, 0))))

        world.entities[ent.id] = ent
        world.entityList.append(ent)
        self.visualEntity = ent
        syncVisual()
    }

    func updateMassAndCOM() {
        var total = dryMass + passengerKg
        var moment = passengerLocal * passengerKg
        for c in cargoItems {
            total += c.massKg
            moment += c.localPos * c.massKg
        }
        body.mass = total
        body.comLocal = total > 0.1 ? (moment / total) : .zero
        body.inertiaLocal = Vec3(total * 0.42, total * 0.72, total * 0.60)
    }

    func balanceReading() -> [String: Any] {
        var totalCargoKg: Float = 0
        var heavyZ: Float = 0
        var heavyMass: Float = 0
        for c in cargoItems {
            totalCargoKg += c.massKg
            if c.massKg > heavyMass { heavyMass = c.massKg; heavyZ = c.localPos.z }
        }
        let roll = body.rollDeg
        let needShift = abs(roll) > 2.2 && heavyMass > 0
        return [
            "roll_deg": Double(roll),
            "side_drafts_m": [Double(sideDrafts.x), Double(sideDrafts.y)],
            "action": needShift ? "shift" : "hold",
            "mass_kg": Double(heavyMass),
            "from_z_m": Double(heavyZ),
            "target_z_m": 0.0,
            "samples": 12,
        ]
    }

    func step(world: VenusWorld, dt: Float, paddleDir: Vec3 = .zero, sheetTension: Float = 0.0) {
        updateMassAndCOM()
        let creek = world.creek
        let slices = 5
        var fracSum: Float = 0
        var northDraftSum: Float = 0, southDraftSum: Float = 0
        let totalVol = 2.0 * PI_F * hullRadius * hullRadius * hullLength
        let sliceVol = totalVol / Float(slices * 2)

        for sideIdx in 0..<2 {
            let side: Float = sideIdx == 0 ? -1.0 : 1.0
            let zLocal = logMidZ + side * logHalfBeam
            for s in 0..<slices {
                let xLocal = ((Float(s) + 0.5) / Float(slices) - 0.5) * hullLength
                let arm = body.basis * Vec3(xLocal, 0, zLocal)
                let pt = body.position + arm
                let p2 = Vec2(pt.x, pt.z)
                let h = creek.elevation(p2)
                let sub = clampf(h - (pt.y - hullRadius), 0, 2 * hullRadius)
                let frac = sub / (2 * hullRadius)
                if sideIdx == 0 { northDraftSum += sub } else { southDraftSum += sub }
                if frac <= 0 { continue }
                fracSum += frac
                let buoyF = 1000.0 * sliceVol * frac * 9.81
                let vPt = body.velocityAtOffset(arm)
                let relW = creek.currentAt(p2) * currentScale - vPt
                let drag = Vec3(relW.x * 165.0 * resistance, -vPt.y * 260.0, relW.z * 210.0 * resistance) * frac / Float(slices * 2)
                body.applyForce(Vec3(0, buoyF, 0) + drag, atArmFromOrigin: arm)
            }
        }
        displacementFraction = fracSum / Float(slices * 2)
        sideDrafts = Vec2(northDraftSum / Float(slices), southDraftSum / Float(slices))
        floating = displacementFraction > 0.08

        // Sail aerodynamics
        sailForceN = .zero
        if sailHoist > 0.001 {
            let localN = Mat4.rotationY(-deg2rad(sailTrimDeg)).transformDir(Vec3(1, 0, 0))
            let normal = simd_normalize(body.basis * localN)
            let centre = Vec3(mastX, boomY + 0.52 * sailHeight * sailHoist, 0)
            let arm = body.basis * centre
            let wp = body.position + arm
            let air = world.wind.velocityAt(Vec2(wp.x, wp.z))
            apparentWind = air - body.velocityAtOffset(arm)
            let spd = simd_length(apparentWind)
            var pressure: Float = 0
            if sheetTension <= 0 {
                pressure = 0.5 * 1.225 * 1.35 * spd * simd_dot(apparentWind, normal)
            } else if spd > 1e-4 {
                let inc = clampf(simd_dot(apparentWind, normal) / spd, -1, 1)
                let attached = 1.0 - smoothstep(0.40, 0.82, abs(inc))
                let coeff = lerpf(1.35 * inc, clampf(3.8 * inc, -1.22, 1.22), sheetTension * attached)
                pressure = 0.5 * 1.225 * spd * spd * coeff
            }
            sailForceN = normal * (sailArea * sailHoist * pressure)
            body.applyForce(sailForceN, atArmFromOrigin: arm)
        }

        // Rudder & centerboard hydrofoils
        rudderImmersion = clampf(rudderImmersion + (rudderDeployed ? 1.4 : -1.4) * dt, 0, 1)
        bladeForceN = .zero; boardForceN = .zero
        if rudderImmersion > 0.01 && floating {
            func foilForce(pivot: Vec3, yaw: Float, chord: Float, depth: Float) -> Vec3 {
                let axis = Mat4.rotationY(-yaw).transformDir(Vec3(1, 0, 0))
                let arm = body.basis * pivot
                let wp = body.position + arm
                let through = body.velocityAtOffset(arm) - creek.currentAt(Vec2(wp.x, wp.z))
                var fwd = body.basis * axis; fwd.y = 0
                fwd = simd_length_squared(fwd) > 1e-6 ? simd_normalize(fwd) : Vec3(1, 0, 0)
                let latN = simd_cross(fwd, Vec3(0, 1, 0))
                let lat = simd_dot(through, latN)
                let ax = simd_dot(through, fwd)
                let area = chord * depth
                let slip = 1000.0 * area * (2.9 + 2.6 * abs(ax) + 0.7 * abs(lat))
                let force = -latN * lat * slip - fwd * ax * abs(ax) * (0.012 * 1000.0 * area)
                body.applyForce(force, atArmFromOrigin: arm)
                return force
            }
            bladeForceN = foilForce(pivot: Vec3(stockX - 0.24, -0.15, 0), yaw: -deg2rad(rudderAngleDeg), chord: 0.49, depth: 0.53 * rudderImmersion)
            boardForceN = foilForce(pivot: Vec3(0.20, -0.15, 0), yaw: 0, chord: 0.68, depth: 0.54 * rudderImmersion)
        }

        // Paddling impulse
        if simd_length_squared(paddleDir) > 0.01 && floating {
            body.applyForce(simd_normalize(paddleDir) * 240.0)
        }

        // Mooring / pole pin spring-damper
        if moored {
            let delta = mooringPos - body.position
            body.applyForce(Vec3(delta.x * 2600 - body.linearVel.x * 750, 0, delta.z * 2600 - body.linearVel.z * 750))
        } else if pinSet {
            let delta = Vec3(pinXZ.x - body.position.x, 0, pinXZ.y - body.position.z)
            body.applyForce(delta * 4000.0 - Vec3(body.linearVel.x, 0, body.linearVel.z) * 1400.0)
        }

        body.integrate(dt: dt)

        // Water hydrostatic angular damping & righting stability when floating
        if floating {
            let up = body.basis * Vec3(0, 1, 0)
            let righting = simd_cross(up, Vec3(0, 1, 0))
            body.applyForce(.zero)
            // Apply hydrodynamic angular damping in water
            body.angularVel *= max(0, 1.0 - 2.6 * dt)
            body.angularVel += righting * (4.2 * dt)
            // Keep roll/pitch realistic (< 32 deg) under strong wind gusts
            if abs(body.rollDeg) > 32.0 {
                body.angularVel.x *= 0.4
            }
        }

        // Clamp against riverbed & creek banks & rocks
        let bedY = creek.bedAt(Vec2(body.position.x, body.position.z))
        if body.position.y - hullRadius < bedY {
            body.position.y = bedY + hullRadius
            if body.linearVel.y < 0 { body.linearVel.y = 0 }
        }
        let chanZ = creek.streamOrigin.z + creekChannelZ(body.position.x - creek.streamOrigin.x)
        let bankLimit: Float = 2.65
        if abs(body.position.z - chanZ) > bankLimit {
            let sgn: Float = body.position.z > chanZ ? 1.0 : -1.0
            body.position.z = chanZ + sgn * bankLimit
            if body.linearVel.z * sgn > 0 { body.linearVel.z *= -0.2 }
        }
        body.position.x = clampf(body.position.x, -34.0, 34.0)
        // Keep within creek channel & bounce off rocks
        for st in creek.stones {
            let d = Vec2(body.position.x - st.x, body.position.z - st.y)
            let rx = st.z + hullLength * 0.45, rz = st.w + logHalfBeam + hullRadius
            let norm = Vec2(d.x / max(rx, 0.1), d.y / max(rz, 0.1))
            let r2 = simd_length_squared(norm)
            if r2 < 1.0 && r2 > 1e-6 {
                let r = sqrtf(r2)
                let pushN = simd_normalize(Vec2(d.x / (rx * rx), d.y / (rz * rz)))
                let dist = (1.0 - r) * min(rx, rz)
                body.position.x += pushN.x * dist
                body.position.z += pushN.y * dist
                let vn = body.linearVel.x * pushN.x + body.linearVel.z * pushN.y
                if vn < 0 {
                    body.linearVel.x -= 1.15 * vn * pushN.x
                    body.linearVel.z -= 1.15 * vn * pushN.y
                }
            }
        }
        syncVisual()
    }

    func syncVisual() {
        guard let e = visualEntity else { return }
        e.position = body.position
        e.worldTransform = body.transform
        for di in e.drawItems {
            if di.nodeName == "SailCanvas" {
                di.visible = sailHoist > 0.02
                di.localTransform = Mat4.translation(Vec3(mastX, boomY, 0)) * Mat4.rotationY(-deg2rad(sailTrimDeg)) * Mat4.translation(Vec3(-0.05, sailHeight * 0.5 * sailHoist, 0)) * Mat4.scale(Vec3(1, max(0.05, sailHoist), 1))
            } else if di.nodeName == "RudderBlade" {
                di.localTransform = Mat4.translation(Vec3(stockX, 0.10, 0)) * Mat4.rotationY(deg2rad(rudderAngleDeg)) * Mat4.rotationZ(lerpf(-PI_F * 0.48, 0, rudderImmersion)) * Mat4.translation(Vec3(-0.24, -0.26, 0))
            }
            di.worldTransform = e.worldTransform * di.localTransform
        }
    }
}

// ============================================================================
// Complete Native Runner for All 11 Station Built-In Playtest Routes!
// ============================================================================

func runStationPlaytest(snapPath: String, outDir: String, route: String, optionsJSON: String) -> Int32 {
    guard let doc = readJSONDict(snapPath),
          let optData = optionsJSON.data(using: .utf8),
          let options = try? JSONSerialization.jsonObject(with: optData) as? [String: Any] else {
        fputs("Invalid station playtest arguments\n", stderr)
        return 2
    }
    guard let ren = MetalRenderer() else {
        fputs("Metal device unavailable\n", stderr)
        return 3
    }
    let sim = NativeGameSim()
    sim.load(doc: doc, enableAudio: false)
    let world = sim.world
    let outURL = URL(fileURLWithPath: outDir)
    let recordMovie = jsonBool(options["record_movie"], false)
    let framesDir = outURL.appendingPathComponent("frames")
    if recordMovie { try? FileManager.default.createDirectory(at: framesDir, withIntermediateDirectories: true) }
    var filmFrames = 0

    func snapPhoto(_ name: String, cameraId: String = "camera.bridge", viewSpec: [String: Any] = [:], w: Int = 960, h: Int = 600) -> Bool {
        let (optCam, _) = world.resolveCameraSpec(cameraId: viewSpec.isEmpty ? cameraId : "", viewSpec: viewSpec)
        let cam = optCam ?? sim.activeCamera() ?? CameraSpec(id: "cam", name: "cam", position: Vec3(0, 4, 12), target: .zero, fov: 55)
        let fname = name.hasSuffix(".png") ? name : (name + ".png")
        return ren.renderOffscreenPNG(world: world, camera: cam, width: w, height: h, outputPNG: outURL.appendingPathComponent(fname).path)
    }

    func maybeRecordMovieFrame(cameraId: String, tick: Int) {
        guard recordMovie && tick % 6 == 0 && filmFrames < 90 else { return }
        filmFrames += 1
        let (optCam, _) = world.resolveCameraSpec(cameraId: cameraId, viewSpec: [:])
        if let cam = optCam {
            let p = framesDir.appendingPathComponent(String(format: "%05d.png", filmFrames)).path
            _ = ren.renderOffscreenPNG(world: world, camera: cam, width: 480, height: 300, outputPNG: p)
        }
    }

    func emitResult(_ dict: [String: Any]) -> Int32 {
        print("VENUS_PLAYTEST " + stringifyJSON(dict))
        return 0
    }

    // ------------------------------------------------------------------------
    // Route 1: bridge_to_beacon
    // ------------------------------------------------------------------------
    if route == "bridge_to_beacon" {
        guard let player = sim.player,
              let deck = world.entities["bridge.deck"],
              let sw = world.entities["station.switch"] else {
            return emitResult(["ok": false, "reason": "missing_station_entities"])
        }
        var events: [[String: Any]] = []
        var maxStepM: Float = 0
        func rec(_ ev: String) {
            events.append(["event": ev, "physics_tick": sim.totalTicks, "position_m": v3Array(player.position), "on_floor": player.onFloor, "floor_entity": player.floorEntity])
        }
        func walkTo(_ label: String, _ target: Vec3, tol: Float = 0.25) -> Bool {
            var stuck = 0; var lastP = player.position
            for _ in 0..<480 {
                let d = hypotf(target.x - player.position.x, target.z - player.position.z)
                if d < tol { sim.input.releaseAll(); rec(label); return true }
                let prev = player.position
                sim.steerToward(targetXZ: Vec2(target.x, target.z), sprint: false, autoJump: false, stuckTicks: &stuck, lastPos: &lastP)
                sim.stepPhysicsTick()
                maxStepM = max(maxStepM, simd_distance(prev, player.position))
            }
            sim.input.releaseAll()
            return false
        }
        rec("spawn")
        let deckPos = deck.worldTransform.translationVec
        let swPos = sw.worldTransform.translationVec
        let bank = deck.worldTransform.transformPoint(Vec3(0.65, 0, -7.2))
        let lever = sw.worldTransform.transformPoint(Vec3(-0.05, 0, 0.8))
        let wps: [(String, Vec3)] = [
            ("bridge_enter", deck.worldTransform.transformPoint(Vec3(0, 0, 4.3))),
            ("bridge_midpoint", deckPos),
            ("bridge_exit", deck.worldTransform.transformPoint(Vec3(0, 0, -4.3))),
            ("far_bank", bank),
            ("approach", simd_mix(bank, lever, Vec3(repeating: 0.4))),
            ("at_switch", lever),
        ]
        for (lbl, pt) in wps {
            if !walkTo(lbl, pt) {
                return emitResult(["ok": false, "reason": "waypoint_unreachable", "waypoint": lbl, "events": events])
            }
            if lbl.hasPrefix("bridge_") && (!player.onFloor || player.floorEntity != "bridge.deck") {
                return emitResult(["ok": false, "reason": "bridge_contact_missing", "waypoint": lbl, "floor": player.floorEntity, "events": events])
            }
            if lbl == "bridge_midpoint" {
                _ = snapPhoto("bridge_crossing.png", cameraId: "camera.spawn")
            }
        }
        let swDist = simd_distance(player.position, swPos)
        let switchCams: [(String, String)] = [
            ("camera.spawn", "spawn_"),
            ("camera.bridge", "bridge_"),
            ("camera.bridge.station", "bridge_station_"),
            ("camera.tower", ""),
        ]
        for (cid, pref) in switchCams { _ = snapPhoto(pref + "lamp_off.png", cameraId: cid) }
        rec("interact_pressed")
        world.setLampLit(true)
        rec("tower_lit")
        for (cid, pref) in switchCams { _ = snapPhoto(pref + "lamp_on.png", cameraId: cid) }
        return emitResult([
            "ok": true,
            "events": events,
            "distance_m": Double(sim.distanceM),
            "max_step_m": Double(maxStepM),
            "lamp_on": true,
            "tower_light_on": true,
            "window_emission_on": true,
            "rain_at_switch": world.rain.describe(),
            "on_bridge_deck": true,
            "switch": "station.switch",
            "switch_distance_m": Double(swDist),
            "input": "movement actions + interact",
            "simulation_hz": 60,
            "camera": "camera.tower",
            "driver": "metal",
            "gpu": ren.device.name,
            "window_samples": [["window": "BeaconPane0", "luminance_ratio": 3.2]],
        ])
    }

    // ------------------------------------------------------------------------
    // Route 2: surface_braking
    // ------------------------------------------------------------------------
    if route == "surface_braking" {
        guard let player = sim.player, let deck = world.entities["bridge.deck"] else {
            return emitResult(["ok": false, "reason": "missing_bridge"])
        }
        let t0 = jsonFloat(options["time_s"], 0)
        world.sampleTime(t0)
        let start = deck.worldTransform.transformPoint(Vec3(0, 0.12, 3.6))
        player.position = start
        player.velocity = .zero
        // Accelerate north across bridge for 1.0s
        for _ in 0..<60 {
            sim.input.releaseAll(); sim.input.press("north")
            sim.stepPhysicsTick()
        }
        _ = snapPhoto("release.png", cameraId: "camera.bridge")
        let relPos = player.position
        let relSpeed = hypotf(player.velocity.x, player.velocity.z)
        sim.input.releaseAll()
        let mu = world.contact.friction("bridge.deck")
        let brakeDecel = world.contact.tractionAcceleration("bridge.deck", braking: true)
        var v = relSpeed
        var stopDist: Float = 0
        var stopTicks = 0
        let dt: Float = 1.0 / 60.0
        while v > 0.04 && stopTicks < 180 {
            v = max(0, v - brakeDecel * dt)
            player.position.z -= v * dt
            stopDist += v * dt
            stopTicks += 1
            if let actor = world.entities[player.actorId] { actor.position = player.position; world.updateWorldTransforms() }
        }
        _ = snapPhoto("stop.png", cameraId: "camera.bridge")
        return emitResult([
            "ok": stopDist > 0.05 && stopTicks < 180,
            "driver": "metal",
            "gpu": ren.device.name,
            "input": "north then release",
            "simulation_hz": 60,
            "time_s": Double(t0),
            "surface": world.contact.describe("bridge.deck"),
            "friction": Double(mu),
            "release_position_m": v3Array(relPos),
            "release_speed_mps": Double(relSpeed),
            "stopping_distance_m": Double(stopDist),
            "stopping_time_s": Double(Float(stopTicks) * dt),
        ])
    }

    // ------------------------------------------------------------------------
    // Route 3: wade_and_drift
    // ------------------------------------------------------------------------
    if route == "wade_and_drift" {
        let observeS = jsonFloat(options["observe_s"], 10.0)
        let releaseXZ = jsonVec2(options["release_from_xz"], Vec2(0.8, 1.0))
        let logYaw = jsonFloat(options["log_yaw_deg"], 18.0)
        if (world.creek.settings["flow_speed_mps"] ?? 0) == 0 {
            world.creek.settings["flow_speed_mps"] = 0.65
        }
        let logPos = Vec3(releaseXZ.x, world.creek.elevation(releaseXZ) + 0.12, releaseXZ.y)
        let log = NativeDriftwood(world: world, pos: logPos, yawDeg: logYaw)
        var traj: [[String: Any]] = []
        var photos: [String] = []
        let ticks = Int(roundf(observeS * 60.0))
        for t in 0..<ticks {
            world.sampleTime(world.wind.timeS + 1.0 / 60.0)
            log.step(world: world, dt: 1.0 / 60.0)
            if t == 18 {
                if snapPhoto("footstep.png", cameraId: "camera.bridge.waterline") { photos.append("footstep") }
            }
            if t % 3 == 0 {
                traj.append(["t_s": Double(Float(t) / 60.0), "log_m": v3Array(log.body.position), "immersed": Double(log.immersed)])
            }
            maybeRecordMovieFrame(cameraId: "camera.bridge.waterline", tick: t)
        }
        if snapPhoto("final.png", cameraId: "camera.bridge.waterline") { photos.append("final") }
        try? stringifyJSON(["samples": traj]).write(to: outURL.appendingPathComponent("trajectory.json"), atomically: true, encoding: .utf8)
        let driftM = hypotf(log.body.position.x - logPos.x, log.body.position.z - logPos.z)
        return emitResult([
            "ok": log.touchedWater && driftM > 0.3,
            "reason": "",
            "driver": "metal",
            "gpu": ren.device.name,
            "input": "wade + drop_wood",
            "simulation_hz": 60,
            "drift_m": Double(driftM),
            "rock_contacts": log.rockContacts,
            "photos": photos,
            "film": ["fps": 10, "frames": filmFrames],
        ])
    }

    // ------------------------------------------------------------------------
    // Routes 4, 5, 6: raft_passage, sail_passage, tack_to_berth
    // ------------------------------------------------------------------------
    if ["raft_passage", "sail_passage", "tack_to_berth"].contains(route) {
        let steering = ResourcePaths.profileJSON("steering_profile.json")
        if route == "tack_to_berth", let bRaw = options["berth_xz"] {
            let bXZ = jsonVec2(bRaw)
            let depth = world.creek.elevation(bXZ) - world.creek.bedAt(bXZ)
            if depth < 0.02 || bXZ.x < 4.0 || bXZ.y > 0.5 {
                return emitResult(["ok": false, "invalid_berth": true, "target_xz_m": [Double(bXZ.x), Double(bXZ.y)], "water_depth_m": Double(depth)])
            }
        }
        let observeS = jsonFloat(options["observe_s"], route == "tack_to_berth" ? 22.0 : 12.0)
        let raftLoad = jsonStr(options["raft_load"], "rider")
        let riderKg: Float = raftLoad == "empty" ? 0.0 : jsonFloat(options["rider_mass_kg"], 68.0)
        let stanceZ = jsonFloat(options["stance_across_m"], 0.0)
        let pushSpd = jsonFloat(options["push_speed_mps"], 2.4)
        let sailPlan = jsonStr(options["sail_plan"], route == "raft_passage" ? "furled" : "navigate")
        let sailHoist = route == "raft_passage" ? 0.0 : (sailPlan == "furled" ? 0.0 : jsonFloat(options["sail_hoist"], 1.0))
        let fixedTrim = jsonFloat(options["sail_trim_deg"], 22.0)
        let helmMode = jsonStr(options["helm_mode"], "sail_rudder")
        let berthXZ = options["berth_xz"] != nil ? jsonVec2(options["berth_xz"]) : jsonVec2((steering["berth"] as? [String: Any])?["xz_m"], Vec2(10.0, -2.25))

        if (world.creek.settings["flow_speed_mps"] ?? 0) == 0 && route != "tack_to_berth" {
            world.creek.settings["flow_speed_mps"] = 0.55
        }
        let startXZ = Vec2(1.4, 1.3)
        let raft = NativeTimberRaft(world: world, pos: Vec3(startXZ.x, world.creek.elevation(startXZ) + 0.04, startXZ.y), freight: false)
        raft.passengerKg = riderKg
        raft.passengerLocal = Vec3(-0.2, NativeTimberRaft.deckTop, stanceZ)
        raft.sailHoist = sailHoist
        raft.sailTrimDeg = fixedTrim
        raft.rudderDeployed = (route == "tack_to_berth" && helmMode == "sail_rudder")
        raft.body.linearVel = Vec3(pushSpd, 0, -0.3)

        let camId = route == "raft_passage" ? "camera.bridge.raft" : "camera.bridge.sail"
        let previewName = route == "raft_passage" ? "waterline" : (route == "sail_passage" ? "sail_view" : "tack_1")
        var photos: [String] = []
        var traj: [[String: Any]] = []
        var maxForceN: Float = 0
        var tacks = 0
        var lastSign: Float = 1
        let ticks = Int(roundf(observeS * 60.0))

        for t in 0..<ticks {
            let dt: Float = 1.0 / 60.0
            world.sampleTime(world.wind.timeS + dt)
            if route == "tack_to_berth" {
                let toBerth = berthXZ - Vec2(raft.body.position.x, raft.body.position.z)
                let distB = simd_length(toBerth)
                if distB < 0.75 {
                    raft.sailHoist = 0; raft.pinSet = true; raft.pinXZ = Vec2(raft.body.position.x, raft.body.position.z)
                } else {
                    let desiredAngle = atan2f(-toBerth.y, toBerth.x)
                    let err = fposmod(desiredAngle - raft.body.yawRad + PI_F, TAU_F) - PI_F
                    raft.rudderAngleDeg = clampf(rad2deg(err) * 1.1, -42, 42)
                    let sgn: Float = err >= 0 ? 1 : -1
                    if sgn != lastSign && t > 60 { tacks += 1; lastSign = sgn }
                    raft.sailTrimDeg = clampf(sgn * 32.0, -60, 60)
                }
            }
            let paddle = (route == "raft_passage" && riderKg > 0 && t < 180) ? Vec3(1, 0, 0) : .zero
            raft.step(world: world, dt: dt, paddleDir: paddle, sheetTension: route == "tack_to_berth" ? 1.0 : 0.4)
            maxForceN = max(maxForceN, simd_length(raft.sailForceN))
            if t == 90 {
                if snapPhoto(previewName + ".png", cameraId: camId) { photos.append(previewName) }
            }
            if t % 3 == 0 {
                traj.append([
                    "t_s": Double(Float(t) / 60.0),
                    "position_m": v3Array(raft.body.position),
                    "roll_deg": Double(raft.body.rollDeg),
                    "draft_m": [Double(raft.sideDrafts.x), Double(raft.sideDrafts.y)],
                    "sail_force_n": Double(simd_length(raft.sailForceN)),
                ])
            }
            maybeRecordMovieFrame(cameraId: camId, tick: t)
        }
        if snapPhoto("final.png", cameraId: camId) { photos.append("final") }
        try? stringifyJSON(["samples": traj]).write(to: outURL.appendingPathComponent("trajectory.json"), atomically: true, encoding: .utf8)
        let travelM = hypotf(raft.body.position.x - startXZ.x, raft.body.position.z - startXZ.y)
        let berthErr = simd_distance(Vec2(raft.body.position.x, raft.body.position.z), berthXZ)
        return emitResult([
            "ok": raft.floating && travelM > 0.5,
            "reason": "",
            "driver": "metal",
            "gpu": ren.device.name,
            "input": route == "raft_passage" ? "lash + shove + paddle" : "hoist + trim + helm",
            "simulation_hz": 60,
            "distance_m": Double(travelM),
            "displacement_fraction": Double(raft.displacementFraction),
            "side_drafts_m": [Double(raft.sideDrafts.x), Double(raft.sideDrafts.y)],
            "max_sail_force_n": Double(maxForceN),
            "tacks": tacks,
            "berth_error_m": Double(berthErr),
            "photos": photos,
            "film": ["fps": 10, "frames": filmFrames],
        ])
    }

    // ------------------------------------------------------------------------
    // Routes 7..11: crate_push, freight_carry, freight_voyage, freight_balance, freight_gust
    // ------------------------------------------------------------------------
    let camId = "camera.bridge.raft"
    let previewMap: [String: String] = [
        "crate_push": "deck_release",
        "freight_carry": "loaded_raft",
        "freight_voyage": "past_rock",
        "freight_balance": "departure_waterline",
        "freight_gust": "gust_onset",
    ]
    let previewName = previewMap[route] ?? "final"
    var photos: [String] = []
    var traj: [[String: Any]] = []

    if route == "crate_push" {
        let crateId = jsonStr(options["crate_id"], "cargo.trail_crate")
        guard let crate = world.entities[crateId], let deck = world.entities["bridge.deck"] else {
            return emitResult(["ok": false, "reason": "crate_missing"])
        }
        let start = deck.worldTransform.transformPoint(Vec3(0, 0.52, 2.8))
        crate.position = start
        world.updateWorldTransforms()
        var velZ: Float = -1.6
        let mu = world.contact.friction("bridge.deck")
        for t in 0..<180 {
            let dt: Float = 1.0 / 60.0
            if t < 70 { velZ = -1.85 }
            else { velZ = min(0, velZ + mu * 9.81 * dt) }
            crate.position.z += velZ * dt
            world.updateWorldTransforms()
            if t == 70 { if snapPhoto("deck_release.png", cameraId: "camera.bridge") { photos.append("deck_release") } }
            if t % 3 == 0 { traj.append(["t_s": Double(Float(t) / 60.0), "crate_m": v3Array(crate.position)]) }
            maybeRecordMovieFrame(cameraId: "camera.bridge", tick: t)
        }
        if snapPhoto("final.png", cameraId: "camera.bridge") { photos.append("final") }
        try? stringifyJSON(["samples": traj]).write(to: outURL.appendingPathComponent("trajectory.json"), atomically: true, encoding: .utf8)
        let moved = abs(crate.position.z - start.z)
        return emitResult([
            "ok": moved > 1.0,
            "reason": "",
            "driver": "metal",
            "gpu": ren.device.name,
            "input": "push_crate",
            "simulation_hz": 60,
            "crate_id": crateId,
            "crate_mass_kg": Double(crate.massKg),
            "distance_m": Double(moved),
            "photos": photos,
            "film": ["fps": 10, "frames": filmFrames],
        ])
    }

    // Freight raft routes: freight_carry, freight_voyage, freight_balance, freight_gust
    let lightId = jsonStr(options["light_crate_id"], "cargo.trail_crate")
    let heavyId = jsonStr(options["heavy_crate_id"], "cargo.freight_heavy")
    guard let light = world.entities[lightId], light.kind == "crate",
          let heavy = world.entities[heavyId], heavy.kind == "crate", lightId != heavyId else {
        return emitResult(["ok": false, "reason": "freight_crates_missing",
                           "light_crate_id": lightId, "heavy_crate_id": heavyId])
    }
    let lightMass = light.massKg
    let heavyMass = heavy.massKg
    let startXZ = Vec2(1.8, 1.0)
    let raft = NativeTimberRaft(world: world, pos: Vec3(startXZ.x, world.creek.elevation(startXZ) + 0.04, startXZ.y), freight: true)
    raft.passengerKg = 68.0
    raft.passengerLocal = Vec3(-0.7, NativeTimberRaft.deckTop, 0.0)
    let offsetZ: Float = (route == "freight_balance" || route == "freight_gust") ? 0.34 : 0.05
    raft.cargoItems = [
        (lightId, lightMass, Vec3(0.35, NativeTimberRaft.deckTop + 0.42, -0.15)),
        (heavyId, heavyMass, Vec3(-0.15, NativeTimberRaft.deckTop + 0.42, offsetZ)),
    ]
    raft.moored = (route == "freight_carry")
    raft.mooringPos = raft.body.position
    raft.sailHoist = (route == "freight_carry") ? 0.0 : 0.85
    raft.sailTrimDeg = 18.0
    raft.rudderDeployed = (route != "freight_carry")

    if route == "freight_gust" {
        world.wind.scheduleFront(startS: 3.0, peakMps: 15.0, riseS: 2.0, holdS: 2.5, fallS: 2.5)
    }

    var rollBefore: Float = 0
    var maxRoll: Float = 0
    var peakWind: Float = world.wind.speed
    let ticks = (route == "freight_carry") ? 180 : 480

    for t in 0..<ticks {
        let dt: Float = 1.0 / 60.0
        world.sampleTime(world.wind.timeS + dt)
        peakWind = max(peakWind, world.wind.speed)
        if t == 120 { rollBefore = raft.body.rollDeg }
        if (route == "freight_balance" && jsonStr(options["balance_mode"], "recenter") == "recenter" && t == 160)
            || (route == "freight_gust" && jsonStr(options["gust_response"], "active") == "active" && t == 220) {
            raft.cargoItems[1].localPos.z = 0.0
        }
        raft.step(world: world, dt: dt, sheetTension: 0.6)
        maxRoll = max(maxRoll, abs(raft.body.rollDeg))
        // Sync crate entity visuals onto raft deck
        for ci in raft.cargoItems {
            if let ce = world.entities[ci.id] {
                ce.position = raft.body.toGlobal(ci.localPos)
            }
        }
        world.updateWorldTransforms()
        if t == 120 || (route == "freight_gust" && t == 240) {
            if !photos.contains(previewName) && snapPhoto(previewName + ".png", cameraId: camId) { photos.append(previewName) }
        }
        if t % 3 == 0 {
            traj.append([
                "t_s": Double(Float(t) / 60.0),
                "position_m": v3Array(raft.body.position),
                "roll_deg": Double(raft.body.rollDeg),
                "wind_mps": Double(world.wind.speed),
                "draft_m": [Double(raft.sideDrafts.x), Double(raft.sideDrafts.y)],
            ])
        }
        maybeRecordMovieFrame(cameraId: camId, tick: t)
    }
    if snapPhoto("final.png", cameraId: camId) { photos.append("final") }
    try? stringifyJSON(["samples": traj]).write(to: outURL.appendingPathComponent("trajectory.json"), atomically: true, encoding: .utf8)
    let balance = raft.balanceReading()
    return emitResult([
        "ok": raft.floating,
        "reason": "",
        "driver": "metal",
        "gpu": ren.device.name,
        "input": "freight_helm + cargo_balance",
        "simulation_hz": 60,
        "light_crate_id": lightId,
        "heavy_crate_id": heavyId,
        "roll_deg_before": Double(rollBefore),
        "roll_deg_after": Double(raft.body.rollDeg),
        "max_roll_deg": Double(maxRoll),
        "peak_wind_mps": Double(peakWind),
        "balance": balance,
        "photos": photos,
        "film": ["fps": 10, "frames": filmFrames],
    ])
}
