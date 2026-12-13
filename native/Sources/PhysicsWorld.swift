import Foundation
import simd

// ============================================================================
// Venus Physics Material & Global Profile Loader
// ============================================================================

struct VenusMaterialProps {
    var name: String = "wood"
    var dynamicFriction: Float = 0.70
    var staticFriction: Float = 0.70
    var wetFriction: Float = 0.42
    var restitution: Float = 0.25
    var densityRatio: Float = 0.60      // Relative to water (1.0 = 1000 kg/m^3); <1 floats, >1 sinks
    var dragCoeff: Float = 0.80
    var flammable: Bool = false
    var conductive: Bool = false
    var meltable: Bool = false
}

struct VenusFluidProps {
    var name: String = "water"
    var densityKgM3: Float = 1000.0
    var linearDampingXZ: Float = 0.01
    var linearDampingY: Float = 0.04
    var angularDamping: Float = 0.05
    var resistanceFactor: Float = 40.0
    var charBuoyancyScale: Float = 1.0
    var charViscousDragScale: Float = 1.0
}

final class VenusPhysicsProfile {
    static let shared = VenusPhysicsProfile()

    var gravity: Float = 9.81
    var playerGravity: Float = 17.0
    var airDensity: Float = 1.225
    var waterDensity: Float = 1000.0
    var defaultAngularDamping: Float = 0.025
    var maxLinearSpeed: Float = 90.0
    var maxAngularSpeed: Float = 100.0
    var substeps: Int = 3

    // Paraglider constants
    var paraForwardSpeed: Float = 6.8
    var paraSinkSpeed: Float = 1.45
    var paraTurnRate: Float = 2.4
    var paraAccel: Float = 12.0
    var paraUpdraftGain: Float = 1.15
    var paraMaxClimb: Float = 7.5
    var paraWindCoupling: Float = 0.65

    // Player swimming & deep-water diving constants
    var playerWaterEffectiveHeight: Float = 1.4
    var playerSwimSpeed: Float = 3.2
    var playerSwimSprintSpeed: Float = 4.8
    var playerDiveSpeed: Float = 2.6
    var playerPlungeBuoyancy: Float = 6.8
    var playerBreathDurationS: Float = 30.0
    var playerWadeDrag: Float = 0.55
    var playerCurrentCoupling: Float = 0.85

    // Deep-water hydrodynamics & Venus water reaction constants
    var addedMassSphere: Float = 0.50
    var addedMassRotScale: Float = 0.35
    var slammingDragCoeff: Float = 1.85
    var magnusLiftCoeff: Float = 0.35
    var plateGlideLiftCoeff: Float = 1.15
    var atmosphericPressurePa: Float = 101325.0
    var entrySplashMinSpeed: Float = 1.1
    var floatMoveWakeThreshold: Float = 2.0

    // Thermal constants
    var burnWarmAirRadius: Float = 4.3
    var burnUpdraftHeight: Float = 16.0
    var burnUpdraftSpeed: Float = 8.5

    var materials: [String: VenusMaterialProps] = [:]
    var fluids: [String: VenusFluidProps] = [:]

    private init() {
        loadDefaults()
        loadFromProfile()
    }

    private func loadDefaults() {
        materials["wood"]       = VenusMaterialProps(name: "wood", dynamicFriction: 0.70, staticFriction: 0.70, wetFriction: 0.42, restitution: 0.35, densityRatio: 0.60, dragCoeff: 0.82, flammable: true)
        materials["light_wood"] = VenusMaterialProps(name: "light_wood", dynamicFriction: 0.67, staticFriction: 0.67, wetFriction: 0.40, restitution: 0.30, densityRatio: 0.35, dragCoeff: 0.85, flammable: true)
        materials["stone"]      = VenusMaterialProps(name: "stone", dynamicFriction: 0.70, staticFriction: 0.70, wetFriction: 0.46, restitution: 0.10, densityRatio: 2.40, dragCoeff: 0.78)
        materials["metal"]      = VenusMaterialProps(name: "metal", dynamicFriction: 0.45, staticFriction: 0.45, wetFriction: 0.32, restitution: 0.50, densityRatio: 2.60, dragCoeff: 0.65, conductive: true)
        materials["ice"]        = VenusMaterialProps(name: "ice", dynamicFriction: 0.04, staticFriction: 0.05, wetFriction: 0.02, restitution: 0.20, densityRatio: 0.90, dragCoeff: 0.55, meltable: true)
        materials["alloy"]      = VenusMaterialProps(name: "alloy", dynamicFriction: 0.45, staticFriction: 0.50, wetFriction: 0.35, restitution: 0.20, densityRatio: 0.80, dragCoeff: 0.55, conductive: true)
        materials["sled"]       = VenusMaterialProps(name: "sled", dynamicFriction: 0.05, staticFriction: 0.05, wetFriction: 0.03, restitution: 0.00, densityRatio: 0.80, dragCoeff: 0.50)
        materials["cloth"]      = VenusMaterialProps(name: "cloth", dynamicFriction: 0.70, staticFriction: 0.70, wetFriction: 0.55, restitution: 0.15, densityRatio: 0.40, dragCoeff: 1.25, flammable: true)
        materials["rubber"]     = VenusMaterialProps(name: "rubber", dynamicFriction: 0.95, staticFriction: 1.05, wetFriction: 0.75, restitution: 0.72, densityRatio: 0.92, dragCoeff: 0.70)
        materials["soil"]       = VenusMaterialProps(name: "soil", dynamicFriction: 0.65, staticFriction: 0.65, wetFriction: 0.42, restitution: 0.25, densityRatio: 1.80, dragCoeff: 0.90)
        materials["snow"]       = VenusMaterialProps(name: "snow", dynamicFriction: 1.00, staticFriction: 1.00, wetFriction: 0.30, restitution: 0.00, densityRatio: 0.55, dragCoeff: 0.95)
        materials["sand"]       = VenusMaterialProps(name: "sand", dynamicFriction: 0.70, staticFriction: 0.70, wetFriction: 0.55, restitution: 0.05, densityRatio: 1.90, dragCoeff: 0.90)

        fluids["water"]    = VenusFluidProps(name: "water", densityKgM3: 1000, linearDampingXZ: 0.01, linearDampingY: 0.04, angularDamping: 0.05, resistanceFactor: 40)
        fluids["hotwater"] = VenusFluidProps(name: "hotwater", densityKgM3: 1000, linearDampingXZ: 0.01, linearDampingY: 0.04, angularDamping: 0.05, resistanceFactor: 40)
        fluids["lava"]     = VenusFluidProps(name: "lava", densityKgM3: 2400, linearDampingXZ: 0.04, linearDampingY: 0.10, angularDamping: 0.20, resistanceFactor: 80)
        fluids["bog"]      = VenusFluidProps(name: "bog", densityKgM3: 1200, linearDampingXZ: 0.15, linearDampingY: 0.25, angularDamping: 1.00, resistanceFactor: 400)
    }

    private func loadFromProfile() {
        let doc = ResourcePaths.profileJSON("venus_physics_profile.json")
        if let g = doc["global"] as? [String: Any] {
            gravity = jsonFloat(g["gravity_mps2"], gravity)
            playerGravity = jsonFloat(g["player_gravity_mps2"], playerGravity)
            airDensity = jsonFloat(g["air_density_kg_m3"], airDensity)
            waterDensity = jsonFloat(g["water_density_kg_m3"], waterDensity)
            defaultAngularDamping = jsonFloat(g["default_angular_damping"], defaultAngularDamping)
            maxLinearSpeed = jsonFloat(g["max_linear_speed_mps"], maxLinearSpeed)
            maxAngularSpeed = jsonFloat(g["max_angular_speed_rads"], maxAngularSpeed)
            substeps = max(2, min(6, jsonInt(g["substeps"], substeps)))
        }
        if let mats = doc["materials"] as? [String: [String: Any]] {
            for (k, m) in mats {
                var p = materials[k] ?? VenusMaterialProps(name: k)
                p.dynamicFriction = jsonFloat(m["dynamic_friction"], p.dynamicFriction)
                p.staticFriction  = jsonFloat(m["static_friction"], p.staticFriction)
                p.wetFriction     = jsonFloat(m["wet_friction"], p.wetFriction)
                p.restitution     = jsonFloat(m["restitution"], p.restitution)
                p.densityRatio    = jsonFloat(m["density_ratio"], p.densityRatio)
                p.dragCoeff       = jsonFloat(m["drag_coeff"], p.dragCoeff)
                p.flammable       = jsonBool(m["flammable"], p.flammable)
                p.conductive      = jsonBool(m["conductive"], p.conductive)
                p.meltable        = jsonBool(m["meltable"], p.meltable)
                materials[k] = p
            }
        }
        if let fls = doc["fluids"] as? [String: [String: Any]] {
            for (k, f) in fls {
                var fp = fluids[k] ?? VenusFluidProps(name: k)
                fp.densityKgM3          = jsonFloat(f["density_kg_m3"], fp.densityKgM3)
                fp.linearDampingXZ      = jsonFloat(f["linear_damping_xz"], fp.linearDampingXZ)
                fp.linearDampingY       = jsonFloat(f["linear_damping_y"], fp.linearDampingY)
                fp.angularDamping       = jsonFloat(f["angular_damping"], fp.angularDamping)
                fp.resistanceFactor     = jsonFloat(f["resistance_factor"], fp.resistanceFactor)
                fp.charBuoyancyScale    = jsonFloat(f["character_buoyancy_scale"], fp.charBuoyancyScale)
                fp.charViscousDragScale = jsonFloat(f["character_viscous_drag_scale"], fp.charViscousDragScale)
                fluids[k] = fp
            }
        }
        if let aero = doc["aerodynamics"] as? [String: Any] {
            if let p = aero["paraglider"] as? [String: Any] {
                paraForwardSpeed = jsonFloat(p["glide_forward_speed_mps"], paraForwardSpeed)
                paraSinkSpeed    = jsonFloat(p["glide_sink_speed_mps"], paraSinkSpeed)
                paraTurnRate     = jsonFloat(p["glide_turn_rate_rads"], paraTurnRate)
                paraAccel        = jsonFloat(p["glide_accel_mps2"], paraAccel)
                paraUpdraftGain  = jsonFloat(p["updraft_lift_gain"], paraUpdraftGain)
                paraMaxClimb     = jsonFloat(p["updraft_max_climb_mps"], paraMaxClimb)
                paraWindCoupling = jsonFloat(p["wind_coupling"], paraWindCoupling)
            }
            if let th = aero["thermal_updraft"] as? [String: Any] {
                burnWarmAirRadius = jsonFloat(th["burn_warm_air_radius_m"], burnWarmAirRadius)
                burnUpdraftHeight = jsonFloat(th["default_height_m"], burnUpdraftHeight)
                burnUpdraftSpeed  = jsonFloat(th["default_updraft_mps"], burnUpdraftSpeed)
            }
        }
        if let hydro = doc["hydrodynamics"] as? [String: Any] {
            if let pl = hydro["player"] as? [String: Any] {
                playerWaterEffectiveHeight = jsonFloat(pl["water_effective_height_m"], playerWaterEffectiveHeight)
                playerSwimSpeed            = jsonFloat(pl["swim_speed_mps"], playerSwimSpeed)
                playerSwimSprintSpeed      = jsonFloat(pl["swim_sprint_speed_mps"], playerSwimSprintSpeed)
                playerDiveSpeed            = jsonFloat(pl["dive_speed_mps"], playerDiveSpeed)
                playerPlungeBuoyancy       = jsonFloat(pl["plunge_buoyancy_mps2"], playerPlungeBuoyancy)
                playerBreathDurationS      = jsonFloat(pl["breath_duration_s"], playerBreathDurationS)
                playerWadeDrag             = jsonFloat(pl["wade_drag_factor"], playerWadeDrag)
                playerCurrentCoupling      = jsonFloat(pl["current_coupling"], playerCurrentCoupling)
            }
            if let bu = hydro["buoyancy"] as? [String: Any] {
                addedMassSphere       = jsonFloat(bu["added_mass_sphere"], addedMassSphere)
                addedMassRotScale     = jsonFloat(bu["added_mass_rotational_scale"], addedMassRotScale)
                slammingDragCoeff     = jsonFloat(bu["slamming_drag_coeff"], slammingDragCoeff)
                magnusLiftCoeff       = jsonFloat(bu["magnus_lift_coeff"], magnusLiftCoeff)
                plateGlideLiftCoeff   = jsonFloat(bu["plate_glide_lift_coeff"], plateGlideLiftCoeff)
                atmosphericPressurePa = jsonFloat(bu["atmospheric_pressure_pa"], atmosphericPressurePa)
            }
            if let rx = hydro["water_reactions"] as? [String: Any] {
                entrySplashMinSpeed    = jsonFloat(rx["entry_splash_min_speed_mps"], entrySplashMinSpeed)
                floatMoveWakeThreshold = jsonFloat(rx["threshold_float_move_mps"], floatMoveWakeThreshold)
            }
        }
    }

    func material(_ name: String) -> VenusMaterialProps {
        materials[name.lowercased()] ?? materials["wood"]!
    }

    func fluid(_ name: String) -> VenusFluidProps {
        fluids[name.lowercased()] ?? fluids["water"]!
    }
}

// ============================================================================
// Fluid, Wind, Aerofoil, Hydrofoil, Thruster, Joint & Elemental Descriptors
// ============================================================================

struct FluidSample {
    var inFluid: Bool = false
    var surfaceY: Float = -1e6
    var bedY: Float = -1e6
    var depthBelowSurface: Float = 0
    var surfaceNormal: Vec3 = Vec3(0, 1, 0)
    var flowVelocity: Vec3 = .zero          // Current + deep stratified + whirlpool + wave orbital velocity
    var waveOrbitalVel: Vec3 = .zero        // Pure deep-water wave orbital velocity (decays exp(-k*depth))
    var hydrostaticPressurePa: Float = 101325.0
    var fluidDensity: Float = 1000.0
    var dampingXZ: Float = 1.0
    var dampingY: Float = 1.0
    var angularDamping: Float = 1.0
    var fluidKind: String = "water"
    var entityId: String = ""
}

struct WaterReactionEvent {
    var kind: String            // "water_enter", "water_exit", "water_submerge", "water_surface"
    var entityId: String
    var waterEntityId: String
    var position: Vec3
    var impactSpeedMps: Float
    var splashRadiusM: Float
    var timeS: Float
}

struct WaterSplashVisual {
    var entity: SceneEntity
    var position: Vec3
    var ageS: Float
    var lifetimeS: Float
    var startRadius: Float
    var maxRadius: Float
    var isBubble: Bool
    var riseSpeed: Float
}

struct BuoyancyVoxel {
    var localCenter: Vec3
    var halfExtents: Vec3
    var weight: Float           // normalized volume weight (sum == 1.0)
}

struct AirSample {
    var velocity: Vec3 = .zero
    var thermalTemp: Float = 0.0   // 0..1+ warm thermal column intensity
    var inUpdraft: Bool = false
    var inFanJet: Bool = false
}

struct WaterVolumeDef {
    var entityId: String
    var halfExtents: Vec3       // XZ half-size + Y half-depth
    var centerLocal: Vec3       // local offset to box center
    var fluidKind: String
    var densityKgM3: Float
    var flowVelocity: Vec3
    var deepFlowVelocity: Vec3  // stratified deep-water current below thermocline
    var thermoclineDepthM: Float
    var swirlRadS: Float        // whirlpool tangential angular speed
    var vortexPullMps: Float    // whirlpool radial inward suction
    var vortexSinkMps: Float    // whirlpool central downward suction
    var vortexRadiusM: Float    // active radius of whirlpool core
    var upwellingMps: Float     // vertical underwater spring/vent rise speed
    var waveHeightM: Float
    var waveWavelengthM: Float
    var waveSpeedMps: Float
    var dragScale: Float
}

struct WindZoneDef {
    var entityId: String
    var mode: String            // "updraft", "directional", "vortex"
    var direction: Vec3         // local or world unit vector
    var speedMps: Float
    var radiusM: Float
    var heightM: Float
    var boxSizeM: Vec3?         // optional box instead of cylinder
    var active: Bool
    var thermalTemp: Float      // >0 heats hot-air balloons
}

struct FireSourceDef {
    var entityId: String
    var active: Bool
    var radiusM: Float
    var updraftHeightM: Float
    var updraftSpeedMps: Float
    var heatRadiusM: Float
    var intensity: Float
}

struct AerofoilDef {
    var entityId: String
    var preset: String          // "wing", "sail", "stabilizer"
    var areaM2: Float
    var chordAxisLocal: Vec3    // forward direction in body-local space
    var normalAxisLocal: Vec3   // lift normal in body-local space (+Y for wing, +X/+Z for sail)
    var centerOfPressureLocal: Vec3
    var clSlope: Float
    var clZero: Float
    var clMax: Float
    var cd0: Float
    var aspectRatio: Float
    var stallAngleRad: Float
    var pitchStability: Float
    var rollDihedral: Float
    var yawWeathervane: Float
    var enabled: Bool
}

struct HydrofoilDef {
    var entityId: String
    var areaM2: Float
    var chordAxisLocal: Vec3    // forward along hull
    var normalAxisLocal: Vec3   // lateral normal (perpendicular to keel/rudder blade)
    var localOffset: Vec3       // application point (aft of CoM for rudder torque)
    var rudderAngleRad: Float   // steerable deflection angle around +Y
    var clSlope: Float
    var clMax: Float
    var cd0: Float
    var enabled: Bool
}

struct ThrusterDef {
    var entityId: String
    var kind: String            // "fan", "rocket", "balloon", "wheel"
    var thrustAxisLocal: Vec3   // direction of thrust force on body
    var localOffset: Vec3
    var thrustN: Float
    var active: Bool
    var burnTimeS: Float        // >0 for rocket finite burn; <=0 infinite
    var elapsedBurnS: Float = 0
    // Fan jet stream params
    var emitJet: Bool
    var jetSpeedMps: Float
    var jetRadiusM: Float
    var jetReachM: Float
    // Balloon / Wheel params
    var requireHeat: Bool
    var maxSpeedMps: Float
    var currentThrustN: Float = 0
}

struct JointDef {
    var entityA: String
    var entityB: String
    var kind: String            // "weld", "hinge", "spring"
    var localAnchorA: Vec3
    var localAnchorB: Vec3
    var relOrientation: Quat    // target qB * inv(qA) for weld
    var hingeAxisLocalA: Vec3
    var hingeAxisLocalB: Vec3
    var restLengthM: Float
    var stiffness: Float
    var damping: Float
    var ropeOnly: Bool
    var motorSpeedRadS: Float
    var maxTorqueNm: Float
    var broken: Bool = false
}

// ============================================================================
// Universal 6-DOF Dynamic Rigid Body
// ============================================================================

enum DynamicShape {
    case box(halfExtents: Vec3)
    case sphere(radius: Float)
    case cylinder(radius: Float, height: Float)
}

final class VenusRigidBody {
    let entityId: String
    var body: RigidBody6DOF
    var shape: DynamicShape
    var localCenterOffset: Vec3       // entity origin -> collider/mesh geometric center
    var boundingRadius: Float
    var halfExtents: Vec3             // OBB half extents (for box/cylinder/sphere)
    var volumeM3: Float
    var material: VenusMaterialProps
    var densityRatio: Float           // overrides material.densityRatio if specified
    var buoyancyScale: Float = 1.0
    var linearDragScale: Float = 1.0
    var gravityScale: Float = 1.0
    var restitution: Float
    var dryFriction: Float
    var wetFriction: Float
    var waterFlowScale: Float = 1.0

    // Runtime state & live force telemetry (for AI inspection & assertions!)
    var onGround: Bool = false
    var groundEntity: String = ""
    var inWater: Bool = false
    var prevInWater: Bool = false
    var wasFullySubmerged: Bool = false
    var submergedFraction: Float = 0.0
    var prevSubmergedFraction: Float = 0.0
    var submergedDepthM: Float = 0.0
    var maxSubmergedDepthM: Float = 0.0
    var hydrostaticPressurePa: Float = 101325.0
    var centerOfBuoyancyWorld: Vec3 = .zero
    var displacedVolumeM3: Float = 0.0
    var addedMassLocal: Vec3 = .zero
    var addedInertiaLocal: Vec3 = .zero
    var addedMassCoeffsLocal: Vec3 = Vec3(0.5, 0.5, 0.5)
    var lastEntrySpeedMps: Float = 0.0
    var waterEntityId: String = ""
    var buoyancyForceN: Vec3 = .zero
    var hydroDragForceN: Vec3 = .zero
    var hydroLiftForceN: Vec3 = .zero
    var aeroLiftForceN: Vec3 = .zero
    var aeroDragForceN: Vec3 = .zero
    var thrusterForceN: Vec3 = .zero
    var airVelAtCenter: Vec3 = .zero
    var thermalTemp: Float = 0.0
    var onFire: Bool = false
    var heatAccum: Float = 0.0
    var sleepCounter: Int = 0
    var isSleeping: Bool = false

    // Sample points & exact 27-voxel quadrature lattice for deep-water hydrostatics!
    var probePoints: [Vec3] = []
    var buoyancyVoxels: [BuoyancyVoxel] = []

    init(
        entityId: String,
        position: Vec3,
        orientation: Quat,
        localCenterOffset: Vec3,
        shape: DynamicShape,
        massKg: Float,
        material: VenusMaterialProps,
        densityRatio: Float? = nil,
        comOffsetLocal: Vec3 = .zero
    ) {
        self.entityId = entityId
        self.localCenterOffset = localCenterOffset
        self.shape = shape
        self.material = material
        self.densityRatio = densityRatio ?? material.densityRatio
        self.restitution = material.restitution
        self.dryFriction = material.dynamicFriction
        self.wetFriction = material.wetFriction

        let m = max(0.1, massKg)
        var inertia: Vec3
        switch shape {
        case .box(let h):
            self.halfExtents = simd_max(h, Vec3(0.05, 0.05, 0.05))
            self.boundingRadius = simd_length(self.halfExtents)
            let sx = self.halfExtents.x * 2, sy = self.halfExtents.y * 2, sz = self.halfExtents.z * 2
            self.volumeM3 = max(0.004, sx * sy * sz)
            inertia = Vec3(
                m * (sy * sy + sz * sz) / 12.0,
                m * (sx * sx + sz * sz) / 12.0,
                m * (sx * sx + sy * sy) / 12.0
            )
            // 8 OBB corners (inset slightly for buoyancy, full for contact)
            for ix in [-1, 1] as [Float] {
                for iy in [-1, 1] as [Float] {
                    for iz in [-1, 1] as [Float] {
                        probePoints.append(Vec3(ix * self.halfExtents.x, iy * self.halfExtents.y, iz * self.halfExtents.z))
                    }
                }
            }
        case .sphere(let r):
            let rr = max(0.05, r)
            self.halfExtents = Vec3(rr, rr, rr)
            self.boundingRadius = rr
            self.volumeM3 = max(0.004, (4.0 / 3.0) * PI_F * rr * rr * rr)
            let ii = 0.4 * m * rr * rr
            inertia = Vec3(ii, ii, ii)
            probePoints = [
                Vec3(0, -rr, 0), Vec3(0, rr, 0),
                Vec3(rr, 0, 0), Vec3(-rr, 0, 0),
                Vec3(0, 0, rr), Vec3(0, 0, -rr),
            ]
        case .cylinder(let r, let h):
            let rr = max(0.05, r), hh = max(0.08, h)
            self.halfExtents = Vec3(rr, hh * 0.5, rr)
            self.boundingRadius = hypotf(rr, hh * 0.5)
            self.volumeM3 = max(0.004, PI_F * rr * rr * hh)
            let ixz = m * (3 * rr * rr + hh * hh) / 12.0
            let iy = 0.5 * m * rr * rr
            inertia = Vec3(ixz, iy, ixz)
            for iyS in [-1, 1] as [Float] {
                let py = iyS * hh * 0.5
                for a in 0..<4 {
                    let ang = Float(a) * PI_F * 0.5
                    probePoints.append(Vec3(cosf(ang) * rr, py, sinf(ang) * rr))
                }
            }
        }

        // Build exact 3x3x3 = 27-voxel Gauss-centered quadrature lattice & directional added-mass coeffs!
        let hx = self.halfExtents.x, hy = self.halfExtents.y, hz = self.halfExtents.z
        let cellH = Vec3(hx / 3.0, hy / 3.0, hz / 3.0)
        var rawVoxels: [(Vec3, Float)] = []
        for ix in -1...1 {
            for iy in -1...1 {
                for iz in -1...1 {
                    let u = Vec3(Float(ix), Float(iy), Float(iz)) * (2.0 / 3.0)
                    let c = Vec3(u.x * hx, u.y * hy, u.z * hz)
                    var insideWeight: Float = 1.0
                    switch shape {
                    case .sphere:
                        let r2 = simd_length_squared(u)
                        if r2 > 1.05 { continue }
                        insideWeight = clampf(1.15 - 0.35 * r2, 0.25, 1.0)
                    case .cylinder:
                        let r2 = u.x * u.x + u.z * u.z
                        if r2 > 1.05 { continue }
                        insideWeight = clampf(1.10 - 0.25 * r2, 0.35, 1.0)
                    case .box:
                        insideWeight = 1.0
                    }
                    rawVoxels.append((c, insideWeight))
                }
            }
        }
        let wSum = max(rawVoxels.reduce(Float(0)) { $0 + $1.1 }, 1e-4)
        self.buoyancyVoxels = rawVoxels.map { BuoyancyVoxel(localCenter: $0.0, halfExtents: cellH, weight: $0.1 / wSum) }

        // Directional ellipsoid Added Mass coefficients (Lamb's Hydrodynamics approximation):
        // Broad face perpendicular to motion displaces more virtual fluid; sleek axis displaces less!
        switch shape {
        case .sphere:
            let cs = VenusPhysicsProfile.shared.addedMassSphere
            self.addedMassCoeffsLocal = Vec3(cs, cs, cs)
        default:
            let areaX = max(1e-4, hy * hz)
            let areaY = max(1e-4, hx * hz)
            let areaZ = max(1e-4, hx * hy)
            let geomMean = powf(areaX * areaY * areaZ, 1.0 / 3.0)
            self.addedMassCoeffsLocal = Vec3(
                clampf(0.45 * (areaX / geomMean), 0.14, 1.35),
                clampf(0.45 * (areaY / geomMean), 0.14, 1.35),
                clampf(0.45 * (areaZ / geomMean), 0.14, 1.35)
            )
        }

        // Physical body origin is placed at geometric center in world space!
        let centerWorld = position + simd_float3x3(orientation) * localCenterOffset
        self.body = RigidBody6DOF(
            position: centerWorld,
            orientation: simd_normalize(orientation),
            linearVel: .zero,
            angularVel: .zero,
            mass: m,
            inertiaLocal: simd_max(inertia, Vec3(repeating: 0.02)),
            comLocal: comOffsetLocal,
            linearDamp: 0.01,
            angularDamp: VenusPhysicsProfile.shared.defaultAngularDamping * 2.0
        )
    }

    var invMass: Float { 1.0 / max(body.mass, 0.1) }

    func invInertiaWorld() -> simd_float3x3 {
        let R = body.basis
        let invI = simd_float3x3(diagonal: Vec3(
            1.0 / max(body.inertiaLocal.x, 0.02),
            1.0 / max(body.inertiaLocal.y, 0.02),
            1.0 / max(body.inertiaLocal.z, 0.02)
        ))
        return R * invI * simd_transpose(R)
    }

    func wake() {
        isSleeping = false
        sleepCounter = 0
    }

    func applyWorldImpulse(_ j: Vec3, atWorldPoint pt: Vec3) {
        wake()
        let arm = pt - body.position
        body.applyImpulse(j, atArmFromOrigin: arm)
    }

    func applyWorldForce(_ f: Vec3, atWorldPoint pt: Vec3) {
        let arm = pt - body.position
        body.applyForce(f, atArmFromOrigin: arm)
    }

    /// Sync back to SceneEntity (converting geometric center back to authored entity origin).
    func syncToEntity(_ ent: SceneEntity) {
        let R = body.basis
        ent.position = body.position - R * localCenterOffset
        ent.orientationQuat = body.orientation
        // Also approximate Euler angles for JSON / UI readouts
        let q = body.orientation
        let sinrCosp = 2.0 * (q.real * q.imag.x + q.imag.y * q.imag.z)
        let cosrCosp = 1.0 - 2.0 * (q.imag.x * q.imag.x + q.imag.y * q.imag.y)
        let roll = atan2f(sinrCosp, cosrCosp)
        let sinp = clampf(2.0 * (q.real * q.imag.y - q.imag.z * q.imag.x), -1.0, 1.0)
        let pitch = asinf(sinp)
        let sinyCosp = 2.0 * (q.real * q.imag.z + q.imag.x * q.imag.y)
        let cosyCosp = 1.0 - 2.0 * (q.imag.y * q.imag.y + q.imag.z * q.imag.z)
        let yaw = atan2f(sinyCosp, cosyCosp)
        ent.rotationRad = Vec3(roll, pitch, yaw)
    }
}

// ============================================================================
// Unified Venus Physics World (Aerodynamics + Hydrodynamics + 6-DOF + Joints)
// ============================================================================

final class VenusPhysicsWorld {
    weak var world: VenusWorld?
    let profile = VenusPhysicsProfile.shared

    var bodies: [String: VenusRigidBody] = [:]
    var bodyList: [VenusRigidBody] = []
    var waterVolumes: [WaterVolumeDef] = []
    var windZones: [WindZoneDef] = []
    var fireSources: [FireSourceDef] = []
    var aerofoils: [AerofoilDef] = []
    var hydrofoils: [HydrofoilDef] = []
    var thrusters: [ThrusterDef] = []
    var joints: [JointDef] = []
    var jointConnectedPairs: Set<String> = []
    var waterEvents: [WaterReactionEvent] = []
    var splashVisuals: [WaterSplashVisual] = []
    var onWaterReaction: ((WaterReactionEvent) -> Void)? = nil
    var simTimeS: Float = 0.0
    private var splashIdSeq: Int = 0

    var hasActiveSimulation: Bool {
        !bodyList.isEmpty || !waterVolumes.isEmpty || !windZones.isEmpty || !fireSources.isEmpty
    }

    private func pairKey(_ a: String, _ b: String) -> String {
        a < b ? "\(a)|\(b)" : "\(b)|\(a)"
    }

    // ------------------------------------------------------------------------
    // Scene Setup: Parse Rigid Bodies & Physics Components
    // ------------------------------------------------------------------------

    func setup(world: VenusWorld, doc: [String: Any]) {
        self.world = world
        bodies.removeAll()
        bodyList.removeAll()
        waterVolumes.removeAll()
        windZones.removeAll()
        fireSources.removeAll()
        aerofoils.removeAll()
        hydrofoils.removeAll()
        thrusters.removeAll()
        joints.removeAll()
        jointConnectedPairs.removeAll()
        waterEvents.removeAll()
        splashVisuals.removeAll()
        simTimeS = 0.0
        splashIdSeq = 0

        let rawEntities = doc["entities"] as? [[String: Any]] ?? []
        var rawById: [String: [String: Any]] = [:]
        for r in rawEntities { rawById[jsonStr(r["id"])] = r }

        // Pass 1: Build rigid bodies + volumes + fields + foils + thrusters
        for raw in rawEntities {
            let eid = jsonStr(raw["id"])
            guard let ent = world.entities[eid] else { continue }
            let phys = raw["physics"] as? [String: Any] ?? [:]
            let comps = raw["components"] as? [[String: Any]] ?? []

            var hasBuoyComp = false
            var buoyComp: [String: Any] = [:]
            var hasDynamicOnlyComp = false

            for comp in comps {
                let ctype = jsonStr(comp["type"])
                switch ctype {
                case "water_volume":
                    let prim = raw["primitive"] as? [String: Any] ?? [:]
                    let shapeName = jsonStr(prim["shape"], "box")
                    let anchor = jsonStr(prim["anchor"], "bottom")
                    let primSz: Vec3? = prim["size_m"] != nil ? (jsonVec3(prim["size_m"]) * ent.scale) : nil
                    let box = ent.drawItems.first?.mesh.localBounds
                    let defSize = primSz ?? box.map { $0.size * ent.scale } ?? Vec3(10, 4, 10)
                    let sz = comp["size_m"] != nil ? jsonVec3(comp["size_m"], defSize) : defSize
                    let depth = jsonFloat(comp["depth_m"], max(sz.y, 2.0))
                    let half = Vec3(max(0.25, sz.x * 0.5), max(0.25, depth * 0.5), max(0.25, sz.z * 0.5))
                    // For anchor=bottom box/plane, top surface is at local Y = sz.y or 0; compute local center
                    var topLocalY: Float = 0
                    if shapeName == "plane" {
                        topLocalY = 0
                    } else if anchor == "bottom" {
                        topLocalY = sz.y
                    } else {
                        topLocalY = sz.y * 0.5
                    }
                    let centerLocal = Vec3(0, topLocalY - half.y, 0)
                    let fKind = jsonStr(comp["fluid"], "water")
                    let fp = profile.fluid(fKind)
                    let flowV = jsonVec3(comp["flow_mps"], .zero)
                    let deepFlowV = comp["deep_flow_mps"] != nil ? jsonVec3(comp["deep_flow_mps"], flowV) : flowV
                    let vortexR = jsonFloat(comp["vortex_radius_m"], min(half.x, half.z) * 0.85)
                    waterVolumes.append(WaterVolumeDef(
                        entityId: eid,
                        halfExtents: half,
                        centerLocal: centerLocal,
                        fluidKind: fKind,
                        densityKgM3: jsonFloat(comp["density_kg_m3"], fp.densityKgM3),
                        flowVelocity: flowV,
                        deepFlowVelocity: deepFlowV,
                        thermoclineDepthM: max(0.25, jsonFloat(comp["thermocline_depth_m"], max(1.5, depth * 0.4))),
                        swirlRadS: jsonFloat(comp["swirl_rads"], 0.0),
                        vortexPullMps: jsonFloat(comp["vortex_pull_mps"], abs(jsonFloat(comp["swirl_rads"], 0.0)) > 0.05 ? 0.85 : 0.0),
                        vortexSinkMps: jsonFloat(comp["vortex_sink_mps"], 0.0),
                        vortexRadiusM: max(0.8, vortexR),
                        upwellingMps: jsonFloat(comp["upwelling_mps"], 0.0),
                        waveHeightM: jsonFloat(comp["wave_height_m"], 0.05),
                        waveWavelengthM: max(0.4, jsonFloat(comp["wave_wavelength_m"], 2.4)),
                        waveSpeedMps: jsonFloat(comp["wave_speed_mps"], 1.2),
                        dragScale: jsonFloat(comp["drag_scale"], 1.0)
                    ))
                    // Water volumes must not act as solid static floor/wall colliders!
                    for ci in 0..<ent.colliders.count { ent.colliders[ci].enabled = false }

                case "wind_zone":
                    let mode = jsonStr(comp["mode"], "updraft")
                    var dir = jsonVec3(comp["direction"], mode == "updraft" ? Vec3(0, 1, 0) : Vec3(1, 0, 0))
                    if simd_length_squared(dir) < 1e-6 { dir = Vec3(0, 1, 0) }
                    dir = simd_normalize(dir)
                    let boxSz: Vec3? = comp["box_size_m"] != nil ? jsonVec3(comp["box_size_m"], Vec3(4, 12, 4)) : nil
                    windZones.append(WindZoneDef(
                        entityId: eid,
                        mode: mode,
                        direction: dir,
                        speedMps: jsonFloat(comp["speed_mps"], mode == "updraft" ? 9.5 : 10.0),
                        radiusM: max(0.3, jsonFloat(comp["radius_m"], 4.0)),
                        heightM: max(0.5, jsonFloat(comp["height_m"], 16.0)),
                        boxSizeM: boxSz,
                        active: jsonBool(comp["active"], true),
                        thermalTemp: jsonFloat(comp["thermal_temp"], mode == "updraft" ? 0.85 : 0.0)
                    ))

                case "fire_source":
                    fireSources.append(FireSourceDef(
                        entityId: eid,
                        active: jsonBool(comp["active"], true),
                        radiusM: max(0.4, jsonFloat(comp["radius_m"], profile.burnWarmAirRadius)),
                        updraftHeightM: max(1.0, jsonFloat(comp["updraft_height_m"], profile.burnUpdraftHeight)),
                        updraftSpeedMps: jsonFloat(comp["updraft_speed_mps"], profile.burnUpdraftSpeed),
                        heatRadiusM: max(0.5, jsonFloat(comp["heat_radius_m"], 3.2)),
                        intensity: clampf(jsonFloat(comp["intensity"], 1.0), 0.1, 3.0)
                    ))

                case "buoyancy":
                    hasBuoyComp = true
                    buoyComp = comp

                case "aerofoil":
                    hasDynamicOnlyComp = true
                    let preset = jsonStr(comp["preset"], "wing")
                    let isSail = preset == "sail"
                    let defaultChord = isSail ? Vec3(0, 0, -1) : Vec3(0, 0, -1)
                    let defaultNorm  = isSail ? Vec3(0, 0, 1)  : Vec3(0, 1, 0)
                    var chord = jsonVec3(comp["chord_axis"], defaultChord)
                    var norm  = jsonVec3(comp["normal_axis"], defaultNorm)
                    chord = simd_length_squared(chord) > 1e-6 ? simd_normalize(chord) : defaultChord
                    norm  = simd_length_squared(norm) > 1e-6 ? simd_normalize(norm) : defaultNorm
                    // Auto area from entity horizontal/vertical cross-section if omitted
                    let b = ent.drawItems.first?.mesh.localBounds.size ?? Vec3(2.4, 0.2, 1.8)
                    let scaledB = b * ent.scale
                    let autoArea = isSail ? max(0.5, scaledB.x * scaledB.y) : max(0.5, scaledB.x * scaledB.z)
                    aerofoils.append(AerofoilDef(
                        entityId: eid,
                        preset: preset,
                        areaM2: max(0.1, jsonFloat(comp["area_m2"], autoArea)),
                        chordAxisLocal: chord,
                        normalAxisLocal: norm,
                        centerOfPressureLocal: jsonVec3(comp["cop_offset_m"], isSail ? Vec3(0, 0.3, 0) : Vec3(0, 0, 0.12)),
                        clSlope: jsonFloat(comp["cl_slope"], isSail ? 4.2 : 5.4),
                        clZero: jsonFloat(comp["cl_zero"], isSail ? 0.0 : 0.38),
                        clMax: jsonFloat(comp["cl_max"], isSail ? 1.35 : 1.65),
                        cd0: jsonFloat(comp["cd0"], isSail ? 0.08 : 0.04),
                        aspectRatio: max(1.0, jsonFloat(comp["aspect_ratio"], isSail ? 2.5 : 5.5)),
                        stallAngleRad: deg2rad(jsonFloat(comp["stall_angle_deg"], isSail ? 28.0 : 20.0)),
                        pitchStability: jsonFloat(comp["pitch_stability"], isSail ? 0.0 : 2.6),
                        rollDihedral: jsonFloat(comp["roll_dihedral"], isSail ? 0.0 : 1.8),
                        yawWeathervane: jsonFloat(comp["yaw_weathervane"], isSail ? 0.2 : 1.4),
                        enabled: jsonBool(comp["enabled"], true)
                    ))

                case "hydrofoil":
                    hasDynamicOnlyComp = true
                    var chord = jsonVec3(comp["chord_axis"], Vec3(0, 0, -1))
                    var norm  = jsonVec3(comp["normal_axis"], Vec3(1, 0, 0))
                    chord = simd_length_squared(chord) > 1e-6 ? simd_normalize(chord) : Vec3(0, 0, -1)
                    norm  = simd_length_squared(norm) > 1e-6 ? simd_normalize(norm) : Vec3(1, 0, 0)
                    hydrofoils.append(HydrofoilDef(
                        entityId: eid,
                        areaM2: max(0.04, jsonFloat(comp["area_m2"], 0.45)),
                        chordAxisLocal: chord,
                        normalAxisLocal: norm,
                        localOffset: jsonVec3(comp["offset_m"], Vec3(0, -0.15, 0.85)),
                        rudderAngleRad: deg2rad(jsonFloat(comp["rudder_angle_deg"], 0.0)),
                        clSlope: jsonFloat(comp["cl_slope"], 4.8),
                        clMax: jsonFloat(comp["cl_max"], 1.35),
                        cd0: jsonFloat(comp["cd0"], 0.05),
                        enabled: jsonBool(comp["enabled"], true)
                    ))

                case "thruster":
                    let tKind = jsonStr(comp["kind"], "fan")
                    let defAxis: Vec3
                    let defThrust: Float
                    switch tKind {
                    case "balloon": defAxis = Vec3(0, 1, 0); defThrust = 520.0
                    case "rocket":  defAxis = Vec3(0, 0, -1); defThrust = 1800.0
                    case "wheel":   defAxis = Vec3(0, 0, -1); defThrust = 600.0
                    default:        defAxis = Vec3(0, 0, -1); defThrust = 450.0
                    }
                    var axis = jsonVec3(comp["direction"], defAxis)
                    axis = simd_length_squared(axis) > 1e-6 ? simd_normalize(axis) : defAxis
                    thrusters.append(ThrusterDef(
                        entityId: eid,
                        kind: tKind,
                        thrustAxisLocal: axis,
                        localOffset: jsonVec3(comp["offset_m"], .zero),
                        thrustN: jsonFloat(comp["thrust_n"], defThrust),
                        active: jsonBool(comp["active"], true),
                        burnTimeS: jsonFloat(comp["burn_time_s"], tKind == "rocket" ? 3.0 : 0.0),
                        elapsedBurnS: 0,
                        emitJet: jsonBool(comp["emit_jet"], tKind == "fan"),
                        jetSpeedMps: jsonFloat(comp["jet_speed_mps"], 16.0),
                        jetRadiusM: max(0.3, jsonFloat(comp["jet_radius_m"], 2.2)),
                        jetReachM: max(1.0, jsonFloat(comp["jet_reach_m"], 14.0)),
                        requireHeat: jsonBool(comp["require_heat"], tKind == "balloon"),
                        maxSpeedMps: jsonFloat(comp["max_speed_mps"], tKind == "wheel" ? 11.0 : 45.0)
                    ))

                default: break
                }
            }

            // Should this entity have a 6-DOF dynamic rigid body?
            let explicitRigid = ent.isRigid || jsonStr(phys["body"]) == "rigid"
            let autoRigid = (explicitRigid || (ent.kind == "primitive" && hasDynamicOnlyComp && jsonStr(phys["body"]) != "static"))
            if autoRigid {
                ent.isRigid = true
                let matName = jsonStr(phys["material"], ent.kind == "crate" ? "wood" : "wood")
                var mat = profile.material(matName)
                if phys["dry_friction"] != nil { mat.dynamicFriction = jsonFloat(phys["dry_friction"], mat.dynamicFriction); mat.staticFriction = mat.dynamicFriction }
                if phys["wet_friction"] != nil { mat.wetFriction = jsonFloat(phys["wet_friction"], mat.wetFriction) }
                if phys["restitution"] != nil  { mat.restitution = jsonFloat(phys["restitution"], mat.restitution) }

                let (shape, localCenter) = extractDynamicShape(ent: ent)
                let q0 = eulerXYZToQuat(ent.rotationRad)
                let comOff = jsonVec3(phys["com_offset_m"], .zero)
                let densOverride: Float? = (buoyComp["density_ratio"] != nil) ? jsonFloat(buoyComp["density_ratio"]) : (phys["density_ratio"] != nil ? jsonFloat(phys["density_ratio"]) : nil)

                let rb = VenusRigidBody(
                    entityId: eid,
                    position: ent.position,
                    orientation: q0,
                    localCenterOffset: localCenter,
                    shape: shape,
                    massKg: max(0.1, ent.massKg),
                    material: mat,
                    densityRatio: densOverride,
                    comOffsetLocal: comOff
                )
                if hasBuoyComp {
                    rb.buoyancyScale = jsonFloat(buoyComp["buoyancy_scale"], 1.0)
                    rb.waterFlowScale = jsonFloat(buoyComp["water_flow_scale"], 1.0)
                } else if phys["buoyancy_scale"] != nil {
                    rb.buoyancyScale = jsonFloat(phys["buoyancy_scale"], 1.0)
                }
                if phys["drag"] != nil { rb.linearDragScale = max(0.0, jsonFloat(phys["drag"], 1.0)) }
                if phys["gravity_scale"] != nil { rb.gravityScale = jsonFloat(phys["gravity_scale"], 1.0) }
                if phys["linear_velocity_mps"] != nil {
                    rb.body.linearVel = jsonVec3(phys["linear_velocity_mps"])
                }
                if phys["angular_velocity_rads"] != nil {
                    rb.body.angularVel = jsonVec3(phys["angular_velocity_rads"])
                }
                if phys["angular_damping"] != nil {
                    rb.body.angularDamp = max(0, jsonFloat(phys["angular_damping"], rb.body.angularDamp))
                }
                bodies[eid] = rb
                bodyList.append(rb)
            }
        }

        // Pass 2: Build Ultrahand joints (now that all rigid bodies exist)
        for raw in rawEntities {
            let eid = jsonStr(raw["id"])
            for comp in (raw["components"] as? [[String: Any]] ?? []) where jsonStr(comp["type"]) == "joint" {
                let targetId = jsonStr(comp["target_entity"])
                guard !targetId.isEmpty, targetId != eid,
                      let rbA = bodies[eid], let rbB = bodies[targetId] else { continue }
                let jKind = jsonStr(comp["kind"], "weld")
                let midWorld = (rbA.body.position + rbB.body.position) * 0.5
                let anchorWorld = comp["anchor_world_m"] != nil ? jsonVec3(comp["anchor_world_m"], midWorld) : midWorld
                let locA = comp["anchor_a_m"] != nil
                    ? jsonVec3(comp["anchor_a_m"])
                    : (simd_transpose(rbA.body.basis) * (anchorWorld - rbA.body.position))
                let locB = comp["anchor_b_m"] != nil
                    ? jsonVec3(comp["anchor_b_m"])
                    : (simd_transpose(rbB.body.basis) * (anchorWorld - rbB.body.position))
                let relQ = simd_normalize(simd_inverse(rbA.body.orientation) * rbB.body.orientation)
                var axisA = jsonVec3(comp["axis"], Vec3(1, 0, 0))
                axisA = simd_length_squared(axisA) > 1e-6 ? simd_normalize(axisA) : Vec3(1, 0, 0)
                let axisWorld = rbA.body.basis * axisA
                let axisB = simd_normalize(simd_transpose(rbB.body.basis) * axisWorld)
                let pA = rbA.body.toGlobal(locA)
                let pB = rbB.body.toGlobal(locB)
                let autoRest = simd_distance(pA, pB)

                joints.append(JointDef(
                    entityA: eid,
                    entityB: targetId,
                    kind: jKind,
                    localAnchorA: locA,
                    localAnchorB: locB,
                    relOrientation: relQ,
                    hingeAxisLocalA: axisA,
                    hingeAxisLocalB: axisB,
                    restLengthM: jsonFloat(comp["rest_length_m"], autoRest),
                    stiffness: jsonFloat(comp["stiffness"], 120.0),
                    damping: jsonFloat(comp["damping"], 12.0),
                    ropeOnly: jsonBool(comp["rope_only"], false),
                    motorSpeedRadS: deg2rad(jsonFloat(comp["motor_speed_deg_s"], 0.0)),
                    maxTorqueNm: jsonFloat(comp["max_torque_nm"], 200.0)
                ))
                jointConnectedPairs.insert(pairKey(eid, targetId))
            }
        }
    }

    private func extractDynamicShape(ent: SceneEntity) -> (DynamicShape, Vec3) {
        if let col = ent.colliders.first {
            let offset = col.localTransform.translationVec * ent.scale
            switch col.kind {
            case .box(let half):
                return (.box(halfExtents: simd_abs(half * ent.scale)), offset)
            case .sphere(let r):
                let s = max(ent.scale.x, max(ent.scale.y, ent.scale.z))
                return (.sphere(radius: r * s), offset)
            case .cylinder(let r, let h):
                return (.cylinder(radius: r * max(ent.scale.x, ent.scale.z), height: h * ent.scale.y), offset)
            case .capsule(let r, let h):
                return (.cylinder(radius: r * max(ent.scale.x, ent.scale.z), height: h * ent.scale.y), offset)
            case .trimesh:
                break
            }
        }
        if let di = ent.drawItems.first {
            let b = di.mesh.localBounds
            if b.isValid {
                let half = simd_max(b.size * ent.scale * 0.5, Vec3(0.08, 0.08, 0.08))
                let off = (di.localTransform.translationVec + b.center) * ent.scale
                return (.box(halfExtents: half), off)
            }
        }
        return (.box(halfExtents: Vec3(0.42, 0.42, 0.42)), Vec3(0, 0.42, 0))
    }

    // ------------------------------------------------------------------------
    // Unified 3D Airfield Query (Global Wind + Wind Zones + Thermals + Fan Jets)
    // ------------------------------------------------------------------------

    func sampleAirVelocity(at worldPos: Vec3, excludeThrusterEntity: String? = nil) -> AirSample {
        var out = AirSample()
        guard let world = world else { return out }

        // 1. Global Valley Wind (gentle altitude boost above ground)
        let baseWind = world.wind.velocityAt(Vec2(worldPos.x, worldPos.z))
        let altFactor: Float = 1.0 + clampf((worldPos.y - 2.0) * 0.025, 0.0, 0.45)
        out.velocity = baseWind * altFactor

        // 2. Authored Wind Zones (updraft columns, canyon drafts, vortices)
        for wz in windZones where wz.active {
            guard let ent = world.entities[wz.entityId], ent.visible else { continue }
            let origin = ent.worldTransform.translationVec
            let rel = worldPos - origin
            var inside = false
            var falloff: Float = 1.0
            if let bsz = wz.boxSizeM {
                let half = bsz * 0.5
                let localRel = simd_transpose(Mat4.rotationY(ent.rotationRad.y).upperLeft3x3) * rel
                if abs(localRel.x) <= half.x && localRel.y >= -0.3 && localRel.y <= bsz.y && abs(localRel.z) <= half.z {
                    inside = true
                    let edgeX = 1.0 - smoothstep(half.x * 0.78, half.x, abs(localRel.x))
                    let edgeZ = 1.0 - smoothstep(half.z * 0.78, half.z, abs(localRel.z))
                    let topFade = 1.0 - smoothstep(bsz.y * 0.85, bsz.y, localRel.y)
                    falloff = edgeX * edgeZ * topFade
                }
            } else {
                let radial = hypotf(rel.x, rel.z)
                if radial <= wz.radiusM && rel.y >= -0.35 && rel.y <= wz.heightM {
                    inside = true
                    let rFade = 1.0 - smoothstep(wz.radiusM * 0.72, wz.radiusM, radial)
                    let hFade = 1.0 - smoothstep(wz.heightM * 0.82, wz.heightM, rel.y)
                    falloff = rFade * hFade
                }
            }
            if inside && falloff > 0.01 {
                if wz.mode == "vortex" {
                    let radial = Vec3(rel.x, 0, rel.z)
                    let rLen = simd_length(radial)
                    let tang = rLen > 0.05 ? simd_normalize(Vec3(-rel.z, 0, rel.x)) : Vec3(1, 0, 0)
                    out.velocity += (tang * wz.speedMps * 0.75 + Vec3(0, wz.speedMps * 0.85, 0)) * falloff
                    out.inUpdraft = true
                } else {
                    let worldDir = simd_normalize(ent.worldTransform.normalMatrix.transformDir(wz.direction))
                    out.velocity += worldDir * (wz.speedMps * falloff)
                    if worldDir.y > 0.4 { out.inUpdraft = true }
                }
                if wz.thermalTemp > 0 {
                    out.thermalTemp = max(out.thermalTemp, wz.thermalTemp * falloff)
                }
            }
        }

        // 3. Fire-Generated Rising Thermal Updraft Columns (Venus DefaultBurnWarmAir!)
        for fs in fireSources where fs.active {
            guard let ent = world.entities[fs.entityId], ent.visible else { continue }
            let origin = ent.worldTransform.translationVec
            let rel = worldPos - origin
            let radial = hypotf(rel.x, rel.z)
            // Column widens subtly as hot air rises
            let effRadius = fs.radiusM * (1.0 + clampf(rel.y / max(fs.updraftHeightM, 1.0), 0, 1) * 0.30)
            if radial <= effRadius && rel.y >= -0.3 && rel.y <= fs.updraftHeightM {
                let rFade = 1.0 - smoothstep(effRadius * 0.65, effRadius, radial)
                let hFade = 1.0 - smoothstep(fs.updraftHeightM * 0.82, fs.updraftHeightM, rel.y)
                let strength = rFade * hFade * fs.intensity
                if strength > 0.01 {
                    // Gentle swirling thermal convection
                    let swirl = Vec3(-rel.z, 0, rel.x) * (0.28 / max(radial, 0.35))
                    out.velocity += (Vec3(0, fs.updraftSpeedMps, 0) + swirl) * strength
                    out.thermalTemp = max(out.thermalTemp, 1.0 * strength)
                    out.inUpdraft = true
                }
            }
        }

        // Secondary updraft from burning flammable rigid bodies!
        for rb in bodyList where rb.onFire {
            let rel = worldPos - rb.body.position
            let radial = hypotf(rel.x, rel.z)
            if radial <= 2.6 && rel.y >= 0 && rel.y <= 9.0 {
                let str = (1.0 - radial / 2.6) * (1.0 - rel.y / 9.0)
                out.velocity.y += 5.5 * str
                out.thermalTemp = max(out.thermalTemp, 0.7 * str)
                out.inUpdraft = true
            }
        }

        // 4. Ancient Fan Jet Streams (conical airflow stream emitted behind/ahead of active fans!)
        for th in thrusters where th.active && th.emitJet {
            if let excl = excludeThrusterEntity, excl == th.entityId { continue }
            guard let ent = world.entities[th.entityId], ent.visible else { continue }
            // Exhaust blows OPPOSITE to thrust vector (Newton's 3rd law — push craft forward, blow air backward!)
            // Wait: if fan is stationary (static) and mounted as blower, direction = +thrustAxisLocal blows air in direction!
            // If fan is rigid (mounted on craft), thrust pushes body along thrustAxisLocal and jet blows opposite (-thrustAxisLocal);
            // UNLESS entity is static, in which case `direction` IS the jet blow direction!
            let isRigidFan = bodies[th.entityId] != nil
            let basis: simd_float3x3
            let origin: Vec3
            if let rb = bodies[th.entityId] {
                basis = rb.body.basis
                origin = rb.body.toGlobal(th.localOffset)
            } else {
                basis = ent.worldTransform.upperLeft3x3
                origin = ent.worldTransform.transformPoint(th.localOffset)
            }
            let rawDir = basis * th.thrustAxisLocal
            let jetDir = simd_length_squared(rawDir) > 1e-6 ? simd_normalize(isRigidFan ? -rawDir : rawDir) : Vec3(0, 0, 1)
            let rel = worldPos - origin
            let along = simd_dot(rel, jetDir)
            if along > 0.15 && along <= th.jetReachM {
                let perp = rel - jetDir * along
                let r = simd_length(perp)
                let coneR = th.jetRadiusM * (0.75 + 0.45 * (along / th.jetReachM))
                if r <= coneR {
                    let rFade = 1.0 - smoothstep(coneR * 0.65, coneR, r)
                    let dFade = 1.0 - smoothstep(th.jetReachM * 0.55, th.jetReachM, along)
                    let spd = th.jetSpeedMps * rFade * dFade
                    if spd > 0.05 {
                        out.velocity += jetDir * spd
                        out.inFanJet = true
                        if jetDir.y > 0.4 { out.inUpdraft = true }
                    }
                }
            }
        }

        return out
    }

    // ------------------------------------------------------------------------
    // Unified 3D Fluid / Water Query (Water Volumes + Station Creek)
    // ------------------------------------------------------------------------

    /// Evaluate authentic 3-train deep-water Gerstner wave height, surface normal,
    /// and Airy exponential depth-attenuated orbital particle velocity (exp(-k * depth)).
    /// Matches GPU motion_type == 4 in VenusShaders.metal!
    func evaluateDeepWaterWave(worldPos: Vec3, wv: WaterVolumeDef, worldTopBase: Float) -> (surfY: Float, normal: Vec3, orbitalVel: Vec3) {
        let amp = wv.waveHeightM
        if amp <= 1e-4 {
            return (worldTopBase, Vec3(0, 1, 0), .zero)
        }
        let k1 = TAU_F / max(wv.waveWavelengthM, 0.4)
        let k2 = k1 * 1.48
        let k3 = k1 * 2.15
        // Deep-water gravity wave dispersion: omega = sqrt(g * k) scaled softly by waveSpeedMps
        let speedRatio = max(0.25, wv.waveSpeedMps / 1.2)
        let w1 = sqrtf(profile.gravity * k1) * speedRatio
        let w2 = sqrtf(profile.gravity * k2) * speedRatio
        let w3 = sqrtf(profile.gravity * k3) * speedRatio

        let d1 = simd_length_squared(Vec2(wv.flowVelocity.x, wv.flowVelocity.z)) > 1e-4
            ? simd_normalize(Vec2(wv.flowVelocity.x, wv.flowVelocity.z))
            : Vec2(0.92, 0.39)
        let d2 = simd_normalize(Vec2(-d1.y * 0.72 + d1.x * 0.69, d1.x * 0.72 + d1.y * 0.69))
        let d3 = simd_normalize(Vec2(d1.x * 0.35 + d1.y * 0.94, -d1.x * 0.94 + d1.y * 0.35))

        let a1 = amp * 0.58
        let a2 = amp * 0.28
        let a3 = amp * 0.14

        let ph1 = (worldPos.x * d1.x + worldPos.z * d1.y) * k1 - w1 * simTimeS
        let ph2 = (worldPos.x * d2.x + worldPos.z * d2.y) * k2 - w2 * simTimeS + 1.3
        let ph3 = (worldPos.x * d3.x + worldPos.z * d3.y) * k3 - w3 * simTimeS + 2.7

        let eta = a1 * sinf(ph1) + a2 * sinf(ph2) + a3 * sinf(ph3)
        let surfY = worldTopBase + eta

        // Exact analytical wave slope normal
        let dEtaDx = a1 * k1 * d1.x * cosf(ph1) + a2 * k2 * d2.x * cosf(ph2) + a3 * k3 * d3.x * cosf(ph3)
        let dEtaDz = a1 * k1 * d1.y * cosf(ph1) + a2 * k2 * d2.y * cosf(ph2) + a3 * k3 * d3.y * cosf(ph3)
        let normal = simd_normalize(Vec3(-dEtaDx, 1.0, -dEtaDz))

        // Airy deep-water orbital velocity decaying exponentially with depth (calm deep water!)
        let depth = max(0.0, surfY - worldPos.y)
        let e1 = expf(-k1 * depth)
        let e2 = expf(-k2 * depth)
        let e3 = expf(-k3 * depth)
        let orb1 = Vec3(d1.x * sinf(ph1), -cosf(ph1), d1.y * sinf(ph1)) * (a1 * w1 * e1)
        let orb2 = Vec3(d2.x * sinf(ph2), -cosf(ph2), d2.y * sinf(ph2)) * (a2 * w2 * e2)
        let orb3 = Vec3(d3.x * sinf(ph3), -cosf(ph3), d3.y * sinf(ph3)) * (a3 * w3 * e3)
        return (surfY, normal, orb1 + orb2 + orb3)
    }

    func sampleFluid(at worldPos: Vec3) -> FluidSample {
        var best = FluidSample()
        guard let world = world else { return best }

        // 1. Check all authored water_volume components
        for wv in waterVolumes {
            guard let ent = world.entities[wv.entityId], ent.visible else { continue }
            let invM = simd_inverse(ent.worldTransform)
            let localPt = invM.transformPoint(worldPos) - wv.centerLocal
            if abs(localPt.x) <= wv.halfExtents.x && abs(localPt.z) <= wv.halfExtents.z {
                let worldTopBase = ent.worldTransform.transformPoint(wv.centerLocal + Vec3(0, wv.halfExtents.y, 0)).y
                let worldBed = ent.worldTransform.transformPoint(wv.centerLocal - wv.halfExtents.y * Vec3(0, 1, 0)).y
                let wEval = evaluateDeepWaterWave(worldPos: worldPos, wv: wv, worldTopBase: worldTopBase)
                var surfY = wEval.surfY
                // Rankine vortex Bernoulli free-surface funnel depression toward the low-pressure whirlpool eye!
                let centerW = ent.worldTransform.transformPoint(wv.centerLocal)
                let vdx = worldPos.x - centerW.x
                let vdz = worldPos.z - centerW.z
                let vr = hypotf(vdx, vdz)
                let rCore = max(0.8, wv.vortexRadiusM)
                if abs(wv.swirlRadS) > 1e-4 {
                    let vMax = abs(wv.swirlRadS) * rCore
                    let maxDrop = min(wv.halfExtents.y * 0.55, (vMax * vMax) / (2.0 * profile.gravity) * 0.45)
                    let funnelShape = 1.0 / (1.0 + (vr / (rCore * 0.75)) * (vr / (rCore * 0.75)))
                    surfY -= maxDrop * funnelShape
                }
                if worldPos.y <= surfY + 0.45 && worldPos.y >= worldBed - 0.5 {
                    let depth = surfY - worldPos.y
                    if !best.inFluid || surfY > best.surfaceY {
                        let depthPos = max(0.0, depth)
                        // Stratified surface -> deep current across thermocline
                        let thermoT = smoothstep(wv.thermoclineDepthM * 0.55, wv.thermoclineDepthM * 1.45, depthPos)
                        var flow = wv.flowVelocity * (1.0 - thermoT) + wv.deepFlowVelocity * thermoT

                        // Authentic Venus Oceanic Whirlpool (Rankine vortex + Bernoulli low-pressure inward pull + core downwelling!)
                        if abs(wv.swirlRadS) > 1e-4 || abs(wv.vortexPullMps) > 1e-4 || abs(wv.vortexSinkMps) > 1e-4 {
                            let falloff = 1.0 / (1.0 + (vr / rCore) * (vr / rCore))
                            if vr > 0.05 {
                                let radOut = Vec3(vdx / vr, 0, vdz / vr)
                                let tang = Vec3(-vdz / vr, 0, vdx / vr)
                                let tangSpeed = wv.swirlRadS * min(vr, rCore) * (vr <= rCore ? 1.0 : (rCore / vr))
                                flow += tang * tangSpeed
                                // Combine authored inward suction + Bernoulli pressure-gradient balance against centrifugal fling
                                let pressurePull = wv.vortexPullMps * (0.45 + 0.75 * falloff) + min(abs(tangSpeed) * 0.45, 3.2) * falloff
                                flow -= radOut * pressurePull
                            }
                            if abs(wv.vortexSinkMps) > 1e-4 {
                                let coreMask = expf(-(vr * vr) / max(0.5, rCore * rCore * 0.45))
                                flow.y -= wv.vortexSinkMps * coreMask
                            }
                        }

                        // Underwater spring / upwelling vent
                        if abs(wv.upwellingMps) > 1e-4 {
                            flow.y += wv.upwellingMps
                        }

                        // Combine macroscopic currents + depth-attenuated wave orbital velocity
                        let totalFlow = flow + wEval.orbitalVel
                        let pressurePa = profile.atmosphericPressurePa + wv.densityKgM3 * profile.gravity * depthPos

                        best = FluidSample(
                            inFluid: true,
                            surfaceY: surfY,
                            bedY: worldBed,
                            depthBelowSurface: depth,
                            surfaceNormal: wEval.normal,
                            flowVelocity: totalFlow,
                            waveOrbitalVel: wEval.orbitalVel,
                            hydrostaticPressurePa: pressurePa,
                            fluidDensity: wv.densityKgM3,
                            dampingXZ: wv.dragScale,
                            dampingY: wv.dragScale,
                            angularDamping: wv.dragScale,
                            fluidKind: wv.fluidKind,
                            entityId: wv.entityId
                        )
                    }
                }
            }
        }

        // 2. Station creek fallback (for Station scenes)
        if !best.inFluid && world.layout != "blank" {
            let p2 = Vec2(worldPos.x, worldPos.z)
            if world.creek.inChannel(p2) && !world.creek.insideRock(p2) {
                let surfY = world.creek.elevation(p2)
                let bedY = world.creek.bedAt(p2)
                if worldPos.y <= surfY + 0.35 && worldPos.y >= bedY - 0.5 {
                    let depth = surfY - worldPos.y
                    best = FluidSample(
                        inFluid: true,
                        surfaceY: surfY,
                        bedY: bedY,
                        depthBelowSurface: depth,
                        surfaceNormal: Vec3(0, 1, 0),
                        flowVelocity: world.creek.currentAt(p2),
                        waveOrbitalVel: .zero,
                        hydrostaticPressurePa: profile.atmosphericPressurePa + profile.waterDensity * profile.gravity * max(0, depth),
                        fluidDensity: profile.waterDensity,
                        dampingXZ: 1.0,
                        dampingY: 1.0,
                        angularDamping: 1.0,
                        fluidKind: "water",
                        entityId: "water.creek"
                    )
                }
            }
        }

        return best
    }

    // ------------------------------------------------------------------------
    // Dynamic Venus Splash Ring & Underwater Bubble Plume VFX Pool
    // ------------------------------------------------------------------------

    func spawnWaterSplash(at pos: Vec3, impactSpeed: Float, radiusHint: Float = 0.65, fluidKind: String = "water") {
        guard let world = world, splashVisuals.count < 48 else { return }
        let strength = clampf(impactSpeed / 6.0, 0.35, 2.2)
        let startR = clampf(radiusHint * 0.55, 0.25, 1.4)
        let maxR = startR + 1.15 * strength

        // Expanding crisp white-foam Venus splash ring on the water surface!
        splashIdSeq += 1
        let ringId = "fx.water_splash.\(splashIdSeq)"
        let ringEnt = SceneEntity(raw: ["id": ringId, "name": V("Ripples"), "kind": "vfx", "pick_code": 0])
        var ringMat = MaterialSpec()
        ringMat.baseColor = fluidKind == "lava" ? Vec4(1.0, 0.52, 0.14, 0.90) : Vec4(0.96, 0.99, 1.0, 0.90)
        ringMat.emissionColor = fluidKind == "lava" ? Vec3(1.0, 0.42, 0.08) : Vec3(0.84, 0.97, 1.0)
        ringMat.emissionEnergy = fluidKind == "lava" ? 1.8 : 0.95
        ringMat.alphaMode = "BLEND"
        ringMat.doubleSided = true
        ringMat.shadingClass = 5
        let ringMesh = MeshBuilder.cylinder(bottomRadius: 1.0, topRadius: 0.72, height: 0.10, sides: 18)
        let di = DrawItem(entityId: ringId, pickCode: 0, nodeName: "WaterSplashRing", mesh: ringMesh, material: ringMat)
        di.castShadow = false
        ringEnt.drawItems.append(di)
        ringEnt.position = Vec3(pos.x, pos.y + 0.09, pos.z)
        ringEnt.scale = Vec3(startR, 1.0, startR)
        world.entities[ringId] = ringEnt
        world.entityList.append(ringEnt)
        splashVisuals.append(WaterSplashVisual(entity: ringEnt, position: ringEnt.position, ageS: 0, lifetimeS: 0.95 + 0.35 * strength, startRadius: startR, maxRadius: maxR, isBubble: false, riseSpeed: 0))

        // Spawn 3 rising underwater bubbles for deep-water plunges!
        if impactSpeed >= 2.2 && fluidKind != "lava" {
            for bi in 0..<3 {
                splashIdSeq += 1
                let bid = "fx.water_bubble.\(splashIdSeq)"
                let bEnt = SceneEntity(raw: ["id": bid, "name": V("Bubbles"), "kind": "vfx", "pick_code": 0])
                var bMat = MaterialSpec()
                bMat.baseColor = Vec4(0.84, 0.96, 1.0, 0.62)
                bMat.emissionColor = Vec3(0.65, 0.90, 0.98)
                bMat.emissionEnergy = 0.35
                bMat.alphaMode = "BLEND"
                bMat.shadingClass = 5
                let bMesh = MeshBuilder.sphere(radius: 0.11 + Float(bi) * 0.03, segments: 8, rings: 5)
                let bdi = DrawItem(entityId: bid, pickCode: 0, nodeName: "WaterBubble", mesh: bMesh, material: bMat)
                bdi.castShadow = false
                bEnt.drawItems.append(bdi)
                let ang = Float(bi) * (TAU_F / 3.0) + simTimeS * 2.1
                let bPos = Vec3(pos.x + cosf(ang) * startR * 0.6, pos.y - 0.35 - Float(bi) * 0.32, pos.z + sinf(ang) * startR * 0.6)
                bEnt.position = bPos
                world.entities[bid] = bEnt
                world.entityList.append(bEnt)
                splashVisuals.append(WaterSplashVisual(entity: bEnt, position: bPos, ageS: 0, lifetimeS: 0.85 + Float(bi) * 0.2, startRadius: 1.0, maxRadius: 1.25, isBubble: true, riseSpeed: 1.15 + Float(bi) * 0.25))
            }
        }
    }

    func emitWaterReaction(_ ev: WaterReactionEvent) {
        if waterEvents.count < 256 {
            waterEvents.append(ev)
        }
        onWaterReaction?(ev)
    }

    private func stepSplashVisuals(dt: Float) {
        guard let world = world, !splashVisuals.isEmpty else { return }
        var alive: [WaterSplashVisual] = []
        alive.reserveCapacity(splashVisuals.count)
        for var sv in splashVisuals {
            sv.ageS += dt
            let t = sv.ageS / max(sv.lifetimeS, 0.05)
            if t >= 1.0 {
                sv.entity.visible = false
                world.entities.removeValue(forKey: sv.entity.id)
                world.entityList.removeAll { $0.id == sv.entity.id }
                continue
            }
            if sv.isBubble {
                sv.position.y += sv.riseSpeed * dt
                let wobble = sinf(sv.ageS * 9.0 + sv.position.x * 3.0) * 0.04
                sv.entity.position = Vec3(sv.position.x + wobble, sv.position.y, sv.position.z - wobble)
                let fade = (1.0 - t) * 0.62
                if let di = sv.entity.drawItems.first { di.material.baseColor.w = fade }
            } else {
                let rad = lerpf(sv.startRadius, sv.maxRadius, 1.0 - (1.0 - t) * (1.0 - t))
                sv.entity.scale = Vec3(rad, max(0.3, 1.0 - t * 0.6), rad)
                let fade = (1.0 - t) * (1.0 - t) * 0.82
                if let di = sv.entity.drawItems.first { di.material.baseColor.w = fade }
            }
            alive.append(sv)
        }
        splashVisuals = alive
    }

    // ------------------------------------------------------------------------
    // Main 60 Hz Physics Step (3 Substeps = 180 Hz Internal Integration)
    // ------------------------------------------------------------------------

    func step(dt: Float) {
        guard let world = world else { return }
        simTimeS += dt
        if bodyList.isEmpty && fireSources.isEmpty { return }

        // Elemental check: extinguish fire_source if submerged in water!
        for i in 0..<fireSources.count where fireSources[i].active {
            if let ent = world.entities[fireSources[i].entityId] {
                let fl = sampleFluid(at: ent.worldTransform.translationVec + Vec3(0, 0.25, 0))
                if fl.inFluid && fl.depthBelowSurface > 0.08 && fl.fluidKind != "lava" {
                    fireSources[i].active = false
                    for di in ent.drawItems where di.nodeName == "FireFlame" { di.visible = false }
                    for li in 0..<ent.lights.count { ent.lights[li].visible = false }
                }
            }
        }

        // Update animated flame flicker for active fire sources
        for fs in fireSources where fs.active {
            if let ent = world.entities[fs.entityId] {
                let pulse = 1.0 + 0.14 * sinf(simTimeS * 14.0) + 0.08 * sinf(simTimeS * 23.0)
                for li in 0..<ent.lights.count { ent.lights[li].energy = 3.2 * fs.intensity * pulse }
            }
        }

        if bodyList.isEmpty {
            stepSplashVisuals(dt: dt)
            world.updateWorldTransforms()
            return
        }

        let nSub = max(2, profile.substeps)
        let subDt = dt / Float(nSub)
        let dynamicIds = Set(bodyList.map { $0.entityId })

        for sub in 0..<nSub {
            let isFirstSub = (sub == 0)

            // Reset per-tick telemetry on first substep
            if isFirstSub {
                for rb in bodyList {
                    rb.prevInWater = rb.inWater
                    rb.prevSubmergedFraction = rb.submergedFraction
                    rb.buoyancyForceN = .zero
                    rb.hydroDragForceN = .zero
                    rb.hydroLiftForceN = .zero
                    rb.aeroLiftForceN = .zero
                    rb.aeroDragForceN = .zero
                    rb.thrusterForceN = .zero
                    rb.addedMassLocal = .zero
                    rb.addedInertiaLocal = .zero
                    rb.onGround = false
                    rb.groundEntity = ""
                    rb.inWater = false
                    rb.submergedFraction = 0
                }
            }

            // 1. External Forces: Deep-Water Buoyancy, Added Mass, Hydrodynamics, Aerodynamics, Airfoils, Hydrofoils, Thrusters
            for rb in bodyList {
                applyFluidAndBuoyancy(rb: rb, dt: subDt)
                applyAmbientAeroDrag(rb: rb)
                updateChemistry(rb: rb, dt: subDt)
            }
            applyAerofoils(dt: subDt)
            applyHydrofoils(dt: subDt)
            applyThrusters(dt: subDt)
            applySpringJointForces()

            // 2. Integrate Velocities & Positions (with directional hydrodynamic Added Mass!)
            for rb in bodyList {
                if rb.isSleeping { continue }
                let gEff = profile.gravity * rb.gravityScale
                rb.body.integrateWithAddedMass(
                    dt: subDt,
                    gravity: gEff,
                    addedMassLocal: rb.addedMassLocal,
                    addedInertiaLocal: rb.addedInertiaLocal
                )
                // Speed safety clamp (Venus MaxLinearSpeed = 90 m/s, MaxAngularSpeed = 100 rad/s)
                let spd = simd_length(rb.body.linearVel)
                if spd > profile.maxLinearSpeed {
                    rb.body.linearVel *= profile.maxLinearSpeed / spd
                }
                let wSpd = simd_length(rb.body.angularVel)
                if wSpd > profile.maxAngularSpeed {
                    rb.body.angularVel *= profile.maxAngularSpeed / wSpd
                }
            }

            // 3. Solve Contacts (Static World + Dynamic-Dynamic OBB/Sphere) & Stiff Ultrahand Joints
            for rb in bodyList {
                if rb.isSleeping { continue }
                resolveStaticContacts(rb: rb, world: world, excludeDynamic: dynamicIds, dt: subDt)
            }
            resolveDynamicPairContacts(dt: subDt)

            // 4. Iterative Joint Constraint Projection (Ultrahand Weld + Hinge)
            if !joints.isEmpty {
                for _ in 0..<6 {
                    solveConstraints(dt: subDt)
                }
            }
        }

        // Detect Venus WaterReaction transitions (WaterEnter / WaterExit / WaterSubmerge / WaterSurface) & animate splashes!
        for rb in bodyList {
            detectWaterTransitions(rb: rb)
        }
        stepSplashVisuals(dt: dt)

        // Sleep / settle check + sync rigid body transforms back to SceneEntity
        for rb in bodyList {
            let linSpd = simd_length(rb.body.linearVel)
            let angSpd = simd_length(rb.body.angularVel)
            let netDrive = simd_length(rb.thrusterForceN) + simd_length(rb.aeroLiftForceN)
            if rb.onGround && !rb.inWater && netDrive < 1.0 && linSpd < 0.045 && angSpd < 0.06 {
                rb.sleepCounter += 1
                if rb.sleepCounter >= 24 {
                    rb.body.linearVel = .zero
                    rb.body.angularVel = .zero
                    rb.isSleeping = true
                }
            } else {
                rb.sleepCounter = 0
                rb.isSleeping = false
            }
            if let ent = world.entities[rb.entityId] {
                rb.syncToEntity(ent)
            }
        }
        world.updateWorldTransforms()
    }

    // ------------------------------------------------------------------------
    // Deep-Water Hydrostatics & Hydrodynamics:
    //   27-Voxel Quadrature Buoyancy + Exact Center of Buoyancy + Directional Added Mass
    //   + Water Entry Slamming + Magnus Lift + Flat-Plate Sinking Glide + Quadratic Drag
    // ------------------------------------------------------------------------

    private func detectWaterTransitions(rb: VenusRigidBody) {
        let nowSub = rb.submergedFraction
        let prevSub = rb.prevSubmergedFraction
        // 1. WaterEnter (plunge splash on entry!)
        if prevSub < 0.06 && nowSub >= 0.06 {
            let impactSpd = max(0, -rb.body.linearVel.y)
            rb.lastEntrySpeedMps = impactSpd
            if impactSpd >= profile.entrySplashMinSpeed {
                let fl = sampleFluid(at: rb.body.position)
                let surfPt = Vec3(rb.body.position.x, fl.inFluid ? fl.surfaceY : rb.body.position.y, rb.body.position.z)
                spawnWaterSplash(at: surfPt, impactSpeed: impactSpd, radiusHint: rb.boundingRadius, fluidKind: fl.fluidKind)
                emitWaterReaction(WaterReactionEvent(
                    kind: "water_enter",
                    entityId: rb.entityId,
                    waterEntityId: rb.waterEntityId,
                    position: surfPt,
                    impactSpeedMps: impactSpd,
                    splashRadiusM: rb.boundingRadius * (0.7 + 0.25 * impactSpd),
                    timeS: simTimeS
                ))
            }
        }
        // 2. WaterExit (breaching out of water!)
        if prevSub >= 0.08 && nowSub < 0.04 {
            let exitSpd = max(0, rb.body.linearVel.y)
            emitWaterReaction(WaterReactionEvent(
                kind: "water_exit",
                entityId: rb.entityId,
                waterEntityId: rb.waterEntityId,
                position: rb.body.position,
                impactSpeedMps: exitSpd,
                splashRadiusM: rb.boundingRadius * 0.75,
                timeS: simTimeS
            ))
        }
        // 3. WaterSubmerge (Venus WaterIn: fully submerged beneath deep water!)
        if !rb.wasFullySubmerged && nowSub >= 0.92 {
            rb.wasFullySubmerged = true
            emitWaterReaction(WaterReactionEvent(
                kind: "water_submerge",
                entityId: rb.entityId,
                waterEntityId: rb.waterEntityId,
                position: rb.body.position,
                impactSpeedMps: simd_length(rb.body.linearVel),
                splashRadiusM: rb.boundingRadius * 0.6,
                timeS: simTimeS
            ))
        }
        // 4. WaterSurface (Venus WaterOut: rising back through surface from deep water!)
        if rb.wasFullySubmerged && nowSub < 0.72 {
            rb.wasFullySubmerged = false
            if rb.body.linearVel.y > 0.25 {
                let fl = sampleFluid(at: rb.body.position)
                let surfPt = Vec3(rb.body.position.x, fl.inFluid ? fl.surfaceY : rb.body.position.y, rb.body.position.z)
                spawnWaterSplash(at: surfPt, impactSpeed: max(1.4, rb.body.linearVel.y * 0.9), radiusHint: rb.boundingRadius * 0.8, fluidKind: fl.fluidKind)
                emitWaterReaction(WaterReactionEvent(
                    kind: "water_surface",
                    entityId: rb.entityId,
                    waterEntityId: rb.waterEntityId,
                    position: surfPt,
                    impactSpeedMps: rb.body.linearVel.y,
                    splashRadiusM: rb.boundingRadius * 0.9,
                    timeS: simTimeS
                ))
            }
        }
    }

    private func applyFluidAndBuoyancy(rb: VenusRigidBody, dt: Float) {
        let voxels = rb.buoyancyVoxels
        guard !voxels.isEmpty else { return }

        // Quick broadphase fluid check at body bottom so dry bodies cost ~0 ns!
        let R = rb.body.basis
        let quickFl = sampleFluid(at: rb.body.position - Vec3(0, rb.boundingRadius, 0))
        if !quickFl.inFluid {
            let midFl = sampleFluid(at: rb.body.position)
            if !midFl.inFluid {
                rb.submergedDepthM = 0
                rb.hydrostaticPressurePa = profile.atmosphericPressurePa
                rb.displacedVolumeM3 = 0
                rb.centerOfBuoyancyWorld = rb.body.position
                return
            }
        }

        // Exact effective fluid-displacing volume derived from mass & material density ratio:
        // At densityRatio = 0.60, fully submerged buoyancy = (mass / 0.60) * g -> floats at EXACTLY 60% submerged!
        let effVolume = rb.body.mass / max(profile.waterDensity * max(rb.densityRatio, 0.05), 1.0)
        // Row 1 of R (world Y projection of body-local X, Y, Z axes) for exact rotated voxel height!
        let ry0 = abs(R.columns.0.y), ry1 = abs(R.columns.1.y), ry2 = abs(R.columns.2.y)

        var subFracSum: Float = 0
        var cbAccum = Vec3.zero
        var flowAccum = Vec3.zero
        var surfYAccum: Float = 0
        var densityAccum: Float = 0
        var dampXZAccum: Float = 0
        var dampYAccum: Float = 0
        var totalBuoy = Vec3.zero
        var totalDrag = Vec3.zero
        var totalLift = Vec3.zero
        var activeFluidId = ""
        var activeFluidKind = "water"

        for vox in voxels {
            let arm = R * vox.localCenter
            let wp = rb.body.position + arm
            let fl = sampleFluid(at: wp)
            if !fl.inFluid { continue }
            // Exact vertical extent of this rotated sub-voxel cell
            let cellH = max(0.06, 2.0 * (ry0 * vox.halfExtents.x + ry1 * vox.halfExtents.y + ry2 * vox.halfExtents.z))
            let frac = clampf((fl.surfaceY - wp.y + cellH * 0.5) / cellH, 0.0, 1.0)
            if frac <= 0.001 { continue }

            let wf = vox.weight * frac
            subFracSum += wf
            cbAccum += wp * wf
            flowAccum += fl.flowVelocity * wf
            surfYAccum += fl.surfaceY * wf
            densityAccum += fl.fluidDensity * wf
            dampXZAccum += fl.dampingXZ * wf
            dampYAccum += fl.dampingY * wf
            activeFluidId = fl.entityId
            activeFluidKind = fl.fluidKind
            rb.inWater = true

            // 1. Exact Voxel Archimedes Buoyancy Force -> naturally yields exact metacentric righting torque!
            let buoyMag = effVolume * wf * fl.fluidDensity * profile.gravity * rb.buoyancyScale
            let buoyF = Vec3(0, buoyMag, 0)
            rb.body.applyForce(buoyF, atArmFromOrigin: arm)
            totalBuoy += buoyF

            // 2. Anisotropic Hydrodynamic Form + Viscous Drag at Sub-Voxel Arm (includes wave orbital velocity!)
            let ptVel = rb.body.velocityAtOffset(arm)
            let rel = fl.flowVelocity * rb.waterFlowScale - ptVel
            let relSpd = simd_length(rel)
            var projArea = powf(rb.volumeM3, 2.0 / 3.0)
            if relSpd > 1e-4 {
                let localDir = simd_abs(simd_transpose(R) * (rel / relSpd))
                let h = rb.halfExtents
                projArea = 4.0 * (localDir.x * h.y * h.z + localDir.y * h.x * h.z + localDir.z * h.x * h.y)
            }
            let cellArea = max(0.008, projArea * wf)
            // Surface wave-making radiation damping is strong near the waterline (0 < sub < 0.92),
            // while fully submerged deep water has pure quadratic form drag + gentle viscous damping!
            let shapeCd: Float = {
                if case .sphere = rb.shape { return 0.45 }
                return 0.58
            }()
            // Blend geometric drag area smoothly with effective displaced scale so user-specified mass/size stay physically balanced
            let volScale = clampf(powf(effVolume / max(rb.volumeM3, 1e-4), 2.0 / 3.0), 0.28, 1.35)
            let quadCoeff = 0.5 * fl.fluidDensity * shapeCd * (cellArea * volScale) * fl.dampingXZ
            let surfaceBand = (frac > 0.02 && frac < 0.95) ? Float(1.0) : Float(0.22)
            let linXZ = rb.body.mass * wf * (0.45 + 0.70 * surfaceBand) * fl.dampingXZ
            let linY  = rb.body.mass * wf * (0.35 + 2.15 * surfaceBand) * fl.dampingY

            var dragF = Vec3(
                rel.x * (linXZ + quadCoeff * relSpd),
                rel.y * (linY  + quadCoeff * relSpd),
                rel.z * (linXZ + quadCoeff * relSpd)
            )
            // Stability clamp based on effective mass (mass + added mass) so substeps never overshoot!
            let cellEffMass = max(0.05, (rb.body.mass + effVolume * fl.fluidDensity * 0.5) * wf)
            let maxF = cellEffMass * relSpd / max(dt, 1e-4) * 0.45
            let dLen = simd_length(dragF)
            if dLen > maxF && maxF > 1e-4 { dragF *= maxF / dLen }
            rb.body.applyForce(dragF, atArmFromOrigin: arm)
            totalDrag += dragF
        }

        let avgSub = clampf(subFracSum, 0.0, 1.0)
        rb.submergedFraction = max(rb.submergedFraction, avgSub)
        if avgSub <= 0.001 {
            rb.submergedDepthM = 0
            rb.hydrostaticPressurePa = profile.atmosphericPressurePa
            rb.displacedVolumeM3 = 0
            rb.centerOfBuoyancyWorld = rb.body.position
            return
        }

        rb.wake()
        let avgFluidDensity = densityAccum / subFracSum
        let avgSurfY = surfYAccum / subFracSum
        let avgFlow = flowAccum / subFracSum
        let cbWorld = cbAccum / subFracSum
        let displacedVol = effVolume * avgSub
        let centerDepth = max(0.0, avgSurfY - rb.body.position.y)

        rb.waterEntityId = activeFluidId
        rb.centerOfBuoyancyWorld = cbWorld
        rb.displacedVolumeM3 = displacedVol
        rb.submergedDepthM = centerDepth
        rb.maxSubmergedDepthM = max(rb.maxSubmergedDepthM, centerDepth)
        rb.hydrostaticPressurePa = profile.atmosphericPressurePa + avgFluidDensity * profile.gravity * centerDepth

        // 3. Directional Added Mass (Virtual Fluid Mass) & Rotational Added Inertia!
        //    Displaced water mass = rho_f * V_displaced; scales by directional ellipsoid coeffs!
        let displacedMass = avgFluidDensity * displacedVol
        rb.addedMassLocal = rb.addedMassCoeffsLocal * displacedMass
        let rGyr2 = max(0.04, (rb.halfExtents.x * rb.halfExtents.x + rb.halfExtents.y * rb.halfExtents.y + rb.halfExtents.z * rb.halfExtents.z) / 3.0)
        let rotAddScale = profile.addedMassRotScale * displacedMass * rGyr2
        rb.addedInertiaLocal = Vec3(
            rotAddScale * max(rb.addedMassCoeffsLocal.y, rb.addedMassCoeffsLocal.z),
            rotAddScale * max(rb.addedMassCoeffsLocal.x, rb.addedMassCoeffsLocal.z),
            rotAddScale * max(rb.addedMassCoeffsLocal.x, rb.addedMassCoeffsLocal.y)
        )

        // 4. Water Entry Slamming Impact (von Karman impact drag on high-speed plunge!)
        let dSubDt = (avgSub - rb.prevSubmergedFraction) / max(dt * Float(profile.substeps), 1e-4)
        if dSubDt > 0.35 && rb.body.linearVel.y < -1.2 {
            let vDown = -rb.body.linearVel.y
            let volScaleS = clampf(powf(effVolume / max(rb.volumeM3, 1e-4), 2.0 / 3.0), 0.28, 1.35)
            let bottomArea = 4.0 * rb.halfExtents.x * rb.halfExtents.z * volScaleS
            let slamMag = min(rb.body.mass * vDown / max(dt, 1e-4) * 0.08, 0.5 * avgFluidDensity * (profile.slammingDragCoeff * 0.45) * bottomArea * vDown * min(dSubDt * 0.06, 0.8))
            let slamF = Vec3(0, slamMag, 0)
            rb.body.applyForce(slamF, atArmFromOrigin: cbWorld - rb.body.position)
            totalDrag += slamF
        }

        // 5. Underwater Hydrodynamic Lift: Magnus Effect (spinning bodies) + Flat-Plate Sinking Glide!
        let relCenter = avgFlow * rb.waterFlowScale - rb.body.linearVel
        let relSpd = simd_length(relCenter)
        if relSpd > 0.15 {
            // 5a. Magnus Effect: F_M = C_M * rho_f * V_sub * (omega x (-v_rel)) = C_M * rho_f * V_sub * (v_rel x omega)
            let wSpd = simd_length(rb.body.angularVel)
            if wSpd > 0.3 {
                // Note: body velocity through fluid is v_body_rel = -relCenter; Magnus force ~ omega x v_body_rel
                let magnusRaw = simd_cross(rb.body.angularVel, -relCenter) * (profile.magnusLiftCoeff * avgFluidDensity * displacedVol)
                let maxM = (rb.body.mass + displacedMass) * 18.0
                let mLen = simd_length(magnusRaw)
                let magnusF = mLen > maxM ? (magnusRaw * (maxM / mLen)) : magnusRaw
                rb.body.applyForce(magnusF, atArmFromOrigin: .zero)
                totalLift += magnusF
            }

            // 5b. Flat-Plate / Sinking Slab Hydrodynamic Glide Lift (only when fully submerged so fluid flows over both faces!)
            let h = rb.halfExtents
            let minH = min(h.x, min(h.y, h.z))
            let maxH = max(h.x, max(h.y, h.z))
            if maxH / max(minH, 0.02) >= 2.2 && avgSub >= 0.88 {
                // Broad face normal is the thinnest local axis
                let thinLocal: Vec3 = (h.y <= h.x && h.y <= h.z) ? Vec3(0, 1, 0) : ((h.x <= h.z) ? Vec3(1, 0, 0) : Vec3(0, 0, 1))
                let faceN = simd_normalize(R * thinLocal)
                let flowDir = relCenter / relSpd
                let cosPhi = simd_dot(flowDir, faceN) // sin(angle of attack)
                let sin2a = 2.0 * cosPhi * sqrtf(max(0, 1.0 - cosPhi * cosPhi))
                if abs(sin2a) > 0.04 {
                    // Lift perpendicular to flow in the (flowDir, faceN) plane
                    let liftRaw = faceN - flowDir * cosPhi
                    if simd_length_squared(liftRaw) > 1e-5 {
                        let liftDir = simd_normalize(liftRaw) * (cosPhi >= 0 ? 1.0 : -1.0)
                        let volScaleG = clampf(powf(effVolume / max(rb.volumeM3, 1e-4), 2.0 / 3.0), 0.28, 1.35)
                        let broadArea = ((h.y <= h.x && h.y <= h.z) ? (4.0 * h.x * h.z) : ((h.x <= h.z) ? (4.0 * h.y * h.z) : (4.0 * h.x * h.y))) * volScaleG
                        let qW = 0.5 * avgFluidDensity * relSpd * relSpd
                        var glideF = liftDir * (qW * broadArea * profile.plateGlideLiftCoeff * abs(sin2a) * avgSub * 0.45)
                        let maxG = (rb.body.mass + displacedMass) * 14.0
                        let gLen = simd_length(glideF)
                        if gLen > maxG { glideF *= maxG / gLen }
                        rb.body.applyForce(glideF, atArmFromOrigin: .zero)
                        totalLift += glideF
                    }
                }
            }
        }

        // 6. Quadratic + Viscous Rotational Water Drag
        //    Smooth spheres have low viscous rotational shear (allowing real underwater Magnus spin!),
        //    while boxes/hulls experience strong paddle-like pitch/roll hydrodynamic resistance!
        let isSphere: Bool = {
            if case .sphere = rb.shape { return true }
            return false
        }()
        let w = rb.body.angularVel
        let wMag = simd_length(w)
        if wMag > 1e-4 {
            let rotCd: Float = isSphere ? 0.035 : 0.28
            let quadRotTorque = -w * (rotCd * avgFluidDensity * displacedVol * rGyr2 * wMag * avgSub)
            rb.body.applyTorque(quadRotTorque)
        }
        let prRate: Float = isSphere ? 0.45 : 2.6
        let yawRate: Float = isSphere ? 0.45 : 1.05
        let prDamp = expf(-prRate * avgSub * dt)
        let yawDamp = expf(-yawRate * avgSub * dt)
        rb.body.angularVel.x *= prDamp
        rb.body.angularVel.y *= yawDamp
        rb.body.angularVel.z *= prDamp

        // Extinguish fire on submerged bodies
        if avgSub > 0.35 && rb.onFire {
            rb.onFire = false
            rb.heatAccum = 0
        }

        let invSub = 1.0 / Float(max(1, profile.substeps))
        rb.buoyancyForceN += totalBuoy * invSub
        rb.hydroDragForceN += totalDrag * invSub
        rb.hydroLiftForceN += totalLift * invSub
        _ = activeFluidKind
        _ = dampXZAccum
        _ = dampYAccum
    }

    // ------------------------------------------------------------------------
    // Ambient Air Drag & Wind Push on All Rigid Bodies
    // ------------------------------------------------------------------------

    private func applyAmbientAeroDrag(rb: VenusRigidBody) {
        let air = sampleAirVelocity(at: rb.body.position, excludeThrusterEntity: rb.entityId)
        rb.airVelAtCenter = air.velocity
        rb.thermalTemp = air.thermalTemp

        // Streamlined airfoils compute their own accurate polar drag in applyAerofoils()!
        let hasWing = aerofoils.contains { $0.entityId == rb.entityId && $0.enabled && $0.preset != "sail" }
        if hasWing { return }

        // Only the exposed (above-water) portion of a body feels ambient air wind!
        let exposed = clampf(1.0 - rb.submergedFraction, 0.0, 1.0)
        if exposed <= 0.02 { return }

        let rel = air.velocity - rb.body.linearVel
        let relSpd = simd_length(rel)
        if relSpd < 0.01 { return }

        // Cross-sectional area approximation
        let crossArea = 4.0 * (rb.halfExtents.x * rb.halfExtents.y + rb.halfExtents.y * rb.halfExtents.z + rb.halfExtents.x * rb.halfExtents.z) / 3.0
        let cd = rb.material.dragCoeff * rb.linearDragScale
        let dragF = rel * (0.5 * profile.airDensity * cd * crossArea * exposed * relSpd)
        if simd_length(dragF) > 0.5 { rb.wake() }
        rb.body.applyForce(dragF, atArmFromOrigin: .zero)
        rb.aeroDragForceN += dragF / Float(max(1, profile.substeps))
    }

    // ------------------------------------------------------------------------
    // Elemental Chemistry Coupling (Fire Heating -> Ignition -> Secondary Thermal)
    // ------------------------------------------------------------------------

    private func updateChemistry(rb: VenusRigidBody, dt: Float) {
        guard rb.material.flammable, !rb.inWater, let world = world else { return }
        if rb.onFire { return }
        for fs in fireSources where fs.active {
            guard let ent = world.entities[fs.entityId] else { continue }
            let d = simd_distance(rb.body.position, ent.worldTransform.translationVec)
            if d <= fs.heatRadiusM {
                rb.heatAccum += dt * fs.intensity
                if rb.heatAccum >= 1.2 {
                    rb.onFire = true
                }
            }
        }
    }

    // ------------------------------------------------------------------------
    // True Airfoil / Ancient Wing & Sail Aerodynamics
    // ------------------------------------------------------------------------

    private func applyAerofoils(dt: Float) {
        for af in aerofoils where af.enabled {
            guard let rb = bodies[af.entityId] else { continue }
            let R = rb.body.basis
            let copArm = R * af.centerOfPressureLocal
            let copWorld = rb.body.position + copArm
            let air = sampleAirVelocity(at: copWorld, excludeThrusterEntity: af.entityId)
            let ptVel = rb.body.velocityAtOffset(copArm)
            let vRel = air.velocity - ptVel // wind vector seen by airfoil

            // Decompose vRel onto airfoil chord/normal/span frame
            let chordW = simd_normalize(R * af.chordAxisLocal)
            let normalW = simd_normalize(R * af.normalAxisLocal)
            let spanW = simd_normalize(simd_cross(chordW, normalW))

            // In-plane velocity (chord + normal components)
            let vChord = simd_dot(vRel, chordW)   // airflow coming from front has negative vChord!
            let vNorm  = simd_dot(vRel, normalW)
            let vPlane = chordW * vChord + normalW * vNorm
            let speedSq = simd_length_squared(vPlane)
            if speedSq < 0.02 { continue }
            let speed = sqrtf(speedSq)
            let q = 0.5 * profile.airDensity * speedSq

            if af.preset == "sail" {
                // Sail physics: wind pushing directly against cloth normal + aerodynamic lift on crosswind!
                let flowDir = vRel / max(simd_length(vRel), 1e-4)
                let cosHit = simd_dot(flowDir, normalW)
                // Pressure force along sail normal (pushing downwind) + slight camber lift
                let pushDir = cosHit >= 0 ? normalW : -normalW
                let cdPush: Float = 1.35 * abs(cosHit) + 0.12
                let clCross: Float = 1.15 * sinf(2.0 * acosf(clampf(abs(cosHit), 0, 1)))
                let dragF = flowDir * (q * af.areaM2 * cdPush * 0.45)
                let normalF = pushDir * (q * af.areaM2 * (abs(cosHit) * 1.25 + clCross * 0.35))
                let totalF = dragF + normalF
                if simd_length(totalF) > 0.5 { rb.wake() }
                rb.body.applyForce(totalF, atArmFromOrigin: copArm)
                rb.aeroLiftForceN += normalF / Float(max(1, profile.substeps))
                rb.aeroDragForceN += dragF / Float(max(1, profile.substeps))
            } else {
                // True Airfoil / Ancient Wing Polar Curve (thin airfoil + smooth post-stall!)
                // Airflow approaching nose along -chordW gives positive forward airspeed u = -vChord.
                // Air pushing upward against wing underside (vNorm > 0) = POSITIVE angle of attack (+alpha)!
                let forwardAir = -vChord
                let alpha = atan2f(vNorm, max(abs(forwardAir), 0.15))
                let absAlpha = abs(alpha)

                // Pre-stall linear lift + post-stall flat-plate blend
                let clLinear = clampf(af.clZero + af.clSlope * sinf(alpha), -af.clMax, af.clMax)
                let clFlat = 1.15 * sinf(2.0 * alpha)
                let stallBlend = smoothstep(af.stallAngleRad * 0.85, af.stallAngleRad * 1.45, absAlpha)
                var cl = lerpf(clLinear, clFlat, stallBlend)
                if forwardAir < 0 { cl *= 0.35 }

                // Parasitic + induced + post-stall pressure drag
                let cdInduced = (cl * cl) / max(PI_F * af.aspectRatio * 0.82, 0.5)
                let cd = af.cd0 + cdInduced + 1.15 * sinf(absAlpha) * sinf(absAlpha) * stallBlend

                let dragDir = vPlane / speed
                // Lift direction is perpendicular to relative airflow in the chord-normal plane
                var liftDir = simd_cross(spanW, dragDir)
                if simd_dot(liftDir, normalW) < 0 { liftDir = -liftDir }
                if simd_length_squared(liftDir) > 1e-6 { liftDir = simd_normalize(liftDir) } else { liftDir = normalW }

                let liftF = liftDir * (q * af.areaM2 * cl)
                let dragF = dragDir * (q * af.areaM2 * cd)

                // Clamp extreme transient aerodynamic impulses safely
                let maxAeroF = rb.body.mass * 45.0
                let lLen = simd_length(liftF)
                let safeLift = lLen > maxAeroF ? (liftF * (maxAeroF / lLen)) : liftF
                let dLen = simd_length(dragF)
                let safeDrag = dLen > maxAeroF ? (dragF * (maxAeroF / dLen)) : dragF

                rb.wake()
                // Apply lift/drag with subtle CoP lever (prevents excessive nose-down pitching when fans sit on deck)
                rb.body.applyForce(safeLift + safeDrag, atArmFromOrigin: copArm * 0.35)
                rb.aeroLiftForceN += safeLift / Float(max(1, profile.substeps))
                rb.aeroDragForceN += safeDrag / Float(max(1, profile.substeps))

                // Inherent Ancient Wing Flight Stability (Pitch weathervane, Roll dihedral, Yaw weathervane)
                let velNorm = clampf(speed / 5.5, 0.35, 2.2)
                if af.pitchStability > 0.01 {
                    let pitchErr = clampf(0.03 - chordW.y, -0.75, 0.75) // gently level/slightly nose-up glide trim!
                    let pitchRate = simd_dot(rb.body.angularVel, spanW)
                    let pitchTorque = spanW * (pitchErr * af.pitchStability * rb.body.inertiaLocal.x * 2.2 * velNorm - pitchRate * af.pitchStability * 1.1 * rb.body.inertiaLocal.x)
                    rb.body.angularVel += (rb.invInertiaWorld() * pitchTorque) * dt
                }
                if af.rollDihedral > 0.01 {
                    let rollErr = spanW.y
                    let rollRate = simd_dot(rb.body.angularVel, chordW)
                    let rollTorque = chordW * (rollErr * af.rollDihedral * rb.body.inertiaLocal.z * 2.0 * velNorm - rollRate * af.rollDihedral * 1.0 * rb.body.inertiaLocal.z)
                    rb.body.angularVel += (rb.invInertiaWorld() * rollTorque) * dt
                }
                if af.yawWeathervane > 0.01 && speed > 1.2 {
                    // Weathervane stability: air hitting from +spanW (vRel.spanW > 0, nose yawed right)
                    // must turn nose back left (+omega around +normalW)!
                    let sideslip = simd_dot(vRel, spanW) / max(speed, 1.0)
                    let yawRate = simd_dot(rb.body.angularVel, normalW)
                    let yawTorque = normalW * (sideslip * af.yawWeathervane * rb.body.inertiaLocal.y * 1.8 * velNorm - yawRate * af.yawWeathervane * 1.0 * rb.body.inertiaLocal.y)
                    rb.body.angularVel += (rb.invInertiaWorld() * yawTorque) * dt
                }
            }
        }
    }

    // ------------------------------------------------------------------------
    // Hydrofoil / Keel / Rudder Hydrodynamics (Underwater Lift & Steering!)
    // ------------------------------------------------------------------------

    private func applyHydrofoils(dt: Float) {
        for hf in hydrofoils where hf.enabled {
            guard let rb = bodies[hf.entityId] else { continue }
            let R = rb.body.basis
            let arm = R * hf.localOffset
            let ptW = rb.body.position + arm
            let fl = sampleFluid(at: ptW)
            if !fl.inFluid || fl.depthBelowSurface < -0.15 { continue }
            let immersion = clampf((fl.depthBelowSurface + 0.15) / 0.40, 0.0, 1.0)
            if immersion < 0.05 { continue }

            // Rotate rudder chord & normal around body +Y by rudderAngleRad
            let rotRudder = Mat4.rotationY(hf.rudderAngleRad).upperLeft3x3
            let chordW = simd_normalize(R * (rotRudder * hf.chordAxisLocal))
            let normalW = simd_normalize(R * (rotRudder * hf.normalAxisLocal))

            let ptVel = rb.body.velocityAtOffset(arm)
            let vRel = fl.flowVelocity - ptVel
            // Horizontal flow past rudder/keel blade
            let vChord = simd_dot(vRel, chordW)
            let vNorm  = simd_dot(vRel, normalW)
            let vPlane = chordW * vChord + normalW * vNorm
            let speedSq = simd_length_squared(vPlane)
            if speedSq < 0.004 { continue }
            let speed = sqrtf(speedSq)

            let alpha = atan2f(vNorm, max(abs(vChord), 0.15))
            let cl = clampf(hf.clSlope * sinf(alpha), -hf.clMax, hf.clMax)
            let cd = hf.cd0 + 0.35 * sinf(alpha) * sinf(alpha)
            let q = 0.5 * fl.fluidDensity * speedSq * immersion

            let dragDir = vPlane / speed
            // Lateral lift force pushes along normalW in direction of vNorm (resisting leeway + steering!)
            let liftDir = normalW
            var liftF = liftDir * (q * hf.areaM2 * cl)
            var dragF = dragDir * (q * hf.areaM2 * cd)

            let maxF = rb.body.mass * 28.0
            let lLen = simd_length(liftF)
            if lLen > maxF { liftF *= maxF / lLen }
            let dLen = simd_length(dragF)
            if dLen > maxF { dragF *= maxF / dLen }

            rb.wake()
            rb.body.applyForce(liftF + dragF, atArmFromOrigin: arm)
            rb.hydroDragForceN += (liftF + dragF) / Float(max(1, profile.substeps))
        }
        _ = dt
    }

    // ------------------------------------------------------------------------
    // Ancient Propulsion (Fan, Rocket, Hot-Air Balloon, Motorized Wheel)
    // ------------------------------------------------------------------------

    private func applyThrusters(dt: Float) {
        for i in 0..<thrusters.count {
            thrusters[i].currentThrustN = 0
            guard thrusters[i].active else { continue }
            let th = thrusters[i]
            guard let rb = bodies[th.entityId] else { continue }

            // Finite rocket burn timer
            if th.burnTimeS > 0 {
                thrusters[i].elapsedBurnS += dt
                if thrusters[i].elapsedBurnS >= th.burnTimeS {
                    thrusters[i].active = false
                    continue
                }
            }

            let R = rb.body.basis
            let arm = R * th.localOffset
            let dirW = simd_normalize(R * th.thrustAxisLocal)

            switch th.kind {
            case "balloon":
                // Hot-air balloon rises strongly when heated by fire/thermal OR if requireHeat == false!
                var heatFactor: Float = th.requireHeat ? 0.0 : 1.0
                if th.requireHeat {
                    let airBelow = sampleAirVelocity(at: rb.body.position - Vec3(0, rb.halfExtents.y + 0.5, 0))
                    let airMid   = sampleAirVelocity(at: rb.body.position)
                    let t = max(airBelow.thermalTemp, airMid.thermalTemp)
                    if t > 0.05 {
                        heatFactor = clampf(t * 1.25, 0.0, 1.5)
                    } else if let world = world {
                        // Also check directly below for an active fire_source (e.g. campfire on balloon deck!)
                        for fs in fireSources where fs.active {
                            if let fe = world.entities[fs.entityId] {
                                let d = simd_distance(rb.body.position, fe.worldTransform.translationVec)
                                if d <= fs.radiusM + 1.5 && rb.body.position.y >= fe.worldTransform.translationVec.y - 0.5 {
                                    heatFactor = max(heatFactor, fs.intensity)
                                }
                            }
                        }
                    }
                }
                if heatFactor > 0.02 {
                    // Authentic Venus hot-air balloon: gentle buoyancy lift that smoothly caps at maxSpeedMps!
                    let vy = rb.body.linearVel.y
                    let speedGain = clampf(1.0 - max(0, vy) / max(th.maxSpeedMps, 0.5), -0.4, 1.0)
                    let netLift = th.thrustN * heatFactor * (0.45 + 0.55 * speedGain)
                    let liftF = Vec3(0, max(0, netLift), 0)
                    // Apply slightly above center so balloon stays naturally upright!
                    let topArm = R * Vec3(0, rb.halfExtents.y * 0.65, 0)
                    rb.wake()
                    rb.body.applyForce(liftF, atArmFromOrigin: topArm)
                    // Strong vertical air resistance on large balloon envelope caps climb smoothly
                    if vy > th.maxSpeedMps * 0.65 {
                        let excess = vy - th.maxSpeedMps * 0.65
                        rb.body.applyForce(Vec3(0, -excess * th.thrustN * 0.55, 0))
                    }
                    // Gentle upright righting torque keeps balloon & gondola level
                    let upW = R * Vec3(0, 1, 0)
                    let tiltAxis = simd_cross(upW, Vec3(0, 1, 0))
                    rb.body.angularVel += (tiltAxis * 4.5 - Vec3(rb.body.angularVel.x, 0, rb.body.angularVel.z) * 2.5) * dt
                    thrusters[i].currentThrustN = simd_length(liftF)
                    rb.thrusterForceN += liftF / Float(max(1, profile.substeps))
                }

            case "wheel":
                // Motorized wheel drives along ground tangent when near/on ground!
                let curSpdAlong = simd_dot(rb.body.linearVel, dirW)
                if curSpdAlong < th.maxSpeedMps {
                    let groundProx = rb.onGround || isNearGround(rb: rb)
                    if groundProx {
                        let gain = clampf(1.0 - curSpdAlong / max(th.maxSpeedMps, 0.5), 0.1, 1.0)
                        let driveF = Vec3(dirW.x, 0, dirW.z) * (th.thrustN * gain)
                        rb.wake()
                        rb.body.applyForce(driveF, atArmFromOrigin: .zero)
                        thrusters[i].currentThrustN = simd_length(driveF)
                        rb.thrusterForceN += driveF / Float(max(1, profile.substeps))
                    }
                }

            case "rocket":
                let force = dirW * th.thrustN
                rb.wake()
                rb.body.applyForce(force, atArmFromOrigin: arm)
                thrusters[i].currentThrustN = th.thrustN
                rb.thrusterForceN += force / Float(max(1, profile.substeps))

            default: // "fan"
                // Smooth quadratic top-speed taper gives crisp Ancient Fan cruise thrust!
                let curSpdAlong = max(0, simd_dot(rb.body.linearVel, dirW))
                let ratio = curSpdAlong / max(th.maxSpeedMps, 1.0)
                let taper = clampf(1.0 - ratio * ratio, 0.12, 1.0)
                let force = dirW * (th.thrustN * taper)
                rb.wake()
                rb.body.applyForce(force, atArmFromOrigin: arm)
                thrusters[i].currentThrustN = simd_length(force)
                rb.thrusterForceN += force / Float(max(1, profile.substeps))
            }
        }
    }

    private func isNearGround(rb: VenusRigidBody) -> Bool {
        guard let world = world else { return false }
        let start = rb.body.position
        let end = start - Vec3(0, rb.halfExtents.y + 0.45, 0)
        return PhysicsEngine.raycast(world: world, from: start, to: end, exclude: Set(bodyList.map { $0.entityId })) != nil
    }

    // ------------------------------------------------------------------------
    // Spring / Tether Joint Forces
    // ------------------------------------------------------------------------

    private func applySpringJointForces() {
        for j in joints where !j.broken && j.kind == "spring" {
            guard let rbA = bodies[j.entityA], let rbB = bodies[j.entityB] else { continue }
            let pA = rbA.body.toGlobal(j.localAnchorA)
            let pB = rbB.body.toGlobal(j.localAnchorB)
            let delta = pB - pA
            let dist = simd_length(delta)
            if dist < 1e-5 { continue }
            let stretch = dist - j.restLengthM
            if j.ropeOnly && stretch <= 0 { continue }
            let dir = delta / dist
            let vA = rbA.body.velocityAtOffset(pA - rbA.body.position)
            let vB = rbB.body.velocityAtOffset(pB - rbB.body.position)
            let relV = simd_dot(vB - vA, dir)
            let fMag = stretch * j.stiffness + relV * j.damping
            let f = dir * fMag
            rbA.wake(); rbB.wake()
            rbA.applyWorldForce(f, atWorldPoint: pA)
            rbB.applyWorldForce(-f, atWorldPoint: pB)
        }
    }

    // ------------------------------------------------------------------------
    // 6-DOF Contact Resolution vs Static Terrain & Static World Colliders
    // ------------------------------------------------------------------------

    private func resolveStaticContacts(rb: VenusRigidBody, world: VenusWorld, excludeDynamic: Set<String>, dt: Float) {
        let R = rb.body.basis
        let invIA = rb.invInertiaWorld()
        let invMA = rb.invMass
        let wetness = max(world.rain.wood, world.rain.mud)
        let bodyMu = lerpf(rb.dryFriction, rb.wetFriction, wetness)

        // Generate contact test spheres based on shape
        var testPoints: [(Vec3, Float)] = [] // (worldPoint, sphereRadius)
        switch rb.shape {
        case .sphere(let r):
            testPoints.append((rb.body.position, r))
        case .box(let h):
            let minH = min(h.x, min(h.y, h.z))
            let cornerR = clampf(minH * 0.25, 0.02, 0.14)
            let inset = simd_max(h - Vec3(repeating: cornerR), .zero)
            for ix in [-1, 1] as [Float] {
                for iy in [-1, 1] as [Float] {
                    for iz in [-1, 1] as [Float] {
                        let lp = Vec3(ix * inset.x, iy * inset.y, iz * inset.z)
                        testPoints.append((rb.body.position + R * lp, cornerR))
                    }
                }
            }
            // Add bottom & top face center probes for flat landing on narrow ridges/ramps
            testPoints.append((rb.body.position + R * Vec3(0, -inset.y, 0), cornerR))
            testPoints.append((rb.body.position + R * Vec3(0, inset.y, 0), cornerR))
        case .cylinder(let r, let h):
            let cornerR = clampf(min(r, h * 0.5) * 0.28, 0.02, 0.14)
            let rr = max(0, r - cornerR)
            let hy = max(0, h * 0.5 - cornerR)
            for iy in [-1, 1] as [Float] {
                for a in 0..<4 {
                    let ang = Float(a) * PI_F * 0.5
                    let lp = Vec3(cosf(ang) * rr, iy * hy, sinf(ang) * rr)
                    testPoints.append((rb.body.position + R * lp, cornerR))
                }
            }
        }

        // Collect all static contacts
        var maxPosCorr = Vec3.zero
        for (pt, rad) in testPoints {
            let contacts = PhysicsEngine.collideSphere(world: world, center: pt, radius: rad, exclude: excludeDynamic, layerMask: 1 | 8)
            for ct in contacts {
                if ct.penetration <= 0.0002 { continue }
                let n = ct.normal
                // Accumulate gentle Baumgarte positional correction (keep largest per axis to avoid double push)
                let corr = n * (ct.penetration * 0.55)
                if simd_length_squared(corr) > simd_length_squared(maxPosCorr) { maxPosCorr = corr }

                if n.y > 0.45 {
                    rb.onGround = true
                    rb.groundEntity = ct.entityId
                }

                let contactPt = ct.position
                let rArm = contactPt - rb.body.worldCOM
                let vPt = rb.body.linearVel + simd_cross(rb.body.angularVel, rArm)
                let vn = simd_dot(vPt, n)

                // Effective normal mass K = 1/m + n . ((I^-1 (r x n)) x r)
                let rXn = simd_cross(rArm, n)
                let kn = invMA + simd_dot(n, simd_cross(invIA * rXn, rArm))
                if kn < 1e-6 { continue }

                var jn: Float = 0
                if vn < 0 {
                    let e: Float = (-vn > 1.2) ? rb.restitution : 0.0
                    jn = -(1.0 + e) * vn / kn
                }
                // Subtle positional velocity bias prevents slow sinking without bounce
                let slop: Float = 0.003
                let bias = max(0, ct.penetration - slop) * 0.22 / max(dt, 1e-4)
                let jTotal = max(0, jn + bias / kn * 0.15)

                if jTotal > 0 {
                    let impulseN = n * jTotal
                    rb.body.linearVel += impulseN * invMA
                    rb.body.angularVel += invIA * simd_cross(rArm, impulseN)

                    // Coulomb Friction (combines body material friction & surface friction!)
                    let vPt2 = rb.body.linearVel + simd_cross(rb.body.angularVel, rArm)
                    let vtVec = vPt2 - n * simd_dot(vPt2, n)
                    let vtSpd = simd_length(vtVec)
                    if vtSpd > 1e-4 {
                        let tDir = vtVec / vtSpd
                        let rXt = simd_cross(rArm, tDir)
                        let kt = invMA + simd_dot(tDir, simd_cross(invIA * rXt, rArm))
                        if kt > 1e-6 {
                            let surfMu = world.contact.surfaces[ct.entityId] != nil ? world.contact.friction(ct.entityId) : 0.65
                            // Geometric mean matches Dynamics friction table (ice 0.04 vs soil 0.65 -> ~0.08 slippery!)
                            let mu = (rb.material.name == "ice" || rb.material.name == "sled") ? min(bodyMu * 1.4, sqrtf(bodyMu * surfMu)) : sqrtf(bodyMu * surfMu)
                            var jt = -vtSpd / kt
                            let maxFric = mu * jTotal
                            jt = clampf(jt, -maxFric, maxFric)
                            let impulseT = tDir * jt
                            rb.body.linearVel += impulseT * invMA
                            rb.body.angularVel += invIA * simd_cross(rArm, impulseT)
                        }
                    }
                }
            }
        }
        if simd_length_squared(maxPosCorr) > 1e-10 {
            rb.body.position += maxPosCorr
        }
    }

    // ------------------------------------------------------------------------
    // 6-DOF Dynamic-vs-Dynamic Collisions (Sphere-Sphere, Sphere-OBB, OBB-OBB SAT)
    // ------------------------------------------------------------------------

    private func resolveDynamicPairContacts(dt: Float) {
        let count = bodyList.count
        if count < 2 { return }
        for i in 0..<count {
            for j in (i + 1)..<count {
                let a = bodyList[i], b = bodyList[j]
                if a.isSleeping && b.isSleeping { continue }
                if jointConnectedPairs.contains(pairKey(a.entityId, b.entityId)) { continue }

                // Broadphase bounding sphere reject
                let dCenter = b.body.position - a.body.position
                let rSum = a.boundingRadius + b.boundingRadius
                if simd_length_squared(dCenter) > rSum * rSum { continue }

                guard let (normalAB, penetration, contactPt) = detectDynamicContact(a, b) else { continue }
                if penetration <= 0.0005 { continue }

                a.wake(); b.wake()
                // Positional separation proportional to inverse mass
                let invSum = a.invMass + b.invMass
                if invSum < 1e-6 { continue }
                let sep = normalAB * (max(0, penetration - 0.002) * 0.65 / invSum)
                a.body.position -= sep * a.invMass
                b.body.position += sep * b.invMass

                // Track stacking ground flag when resting on another body
                if normalAB.y > 0.55 { b.onGround = true; b.groundEntity = a.entityId }
                if normalAB.y < -0.55 { a.onGround = true; a.groundEntity = b.entityId }

                let rA = contactPt - a.body.worldCOM
                let rB = contactPt - b.body.worldCOM
                let invIA = a.invInertiaWorld()
                let invIB = b.invInertiaWorld()
                let vA = a.body.linearVel + simd_cross(a.body.angularVel, rA)
                let vB = b.body.linearVel + simd_cross(b.body.angularVel, rB)
                let rv = vB - vA
                let vn = simd_dot(rv, normalAB)
                if vn > 0 { continue }

                let rAxN = simd_cross(rA, normalAB)
                let rBxN = simd_cross(rB, normalAB)
                let kn = invSum + simd_dot(normalAB, simd_cross(invIA * rAxN, rA) + simd_cross(invIB * rBxN, rB))
                if kn < 1e-6 { continue }

                let e: Float = (-vn > 1.0) ? min(a.restitution, b.restitution) : 0.0
                let jn = -(1.0 + e) * vn / kn
                let impN = normalAB * jn
                a.body.linearVel -= impN * a.invMass
                a.body.angularVel -= invIA * simd_cross(rA, impN)
                b.body.linearVel += impN * b.invMass
                b.body.angularVel += invIB * simd_cross(rB, impN)

                // Tangential friction impulse
                let vA2 = a.body.linearVel + simd_cross(a.body.angularVel, rA)
                let vB2 = b.body.linearVel + simd_cross(b.body.angularVel, rB)
                let rv2 = vB2 - vA2
                let vtVec = rv2 - normalAB * simd_dot(rv2, normalAB)
                let vtSpd = simd_length(vtVec)
                if vtSpd > 1e-4 {
                    let tDir = vtVec / vtSpd
                    let rAxT = simd_cross(rA, tDir)
                    let rBxT = simd_cross(rB, tDir)
                    let kt = invSum + simd_dot(tDir, simd_cross(invIA * rAxT, rA) + simd_cross(invIB * rBxT, rB))
                    if kt > 1e-6 {
                        let mu = sqrtf(a.dryFriction * b.dryFriction)
                        let jt = clampf(-vtSpd / kt, -mu * jn, mu * jn)
                        let impT = tDir * jt
                        a.body.linearVel -= impT * a.invMass
                        a.body.angularVel -= invIA * simd_cross(rA, impT)
                        b.body.linearVel += impT * b.invMass
                        b.body.angularVel += invIB * simd_cross(rB, impT)
                    }
                }
                _ = dt
            }
        }
    }

    /// Narrowphase contact detection (normal points from A to B).
    private func detectDynamicContact(_ a: VenusRigidBody, _ b: VenusRigidBody) -> (Vec3, Float, Vec3)? {
        switch (a.shape, b.shape) {
        case (.sphere(let ra), .sphere(let rb)):
            let diff = b.body.position - a.body.position
            let d = simd_length(diff)
            if d >= ra + rb { return nil }
            let n = d > 1e-5 ? (diff / d) : Vec3(0, 1, 0)
            return (n, ra + rb - d, a.body.position + n * ra)

        case (.sphere(let ra), _):
            return sphereVsOBB(sphereCenter: a.body.position, radius: ra, obb: b, flip: false)

        case (_, .sphere(let rb)):
            return sphereVsOBB(sphereCenter: b.body.position, radius: rb, obb: a, flip: true)

        default:
            return obbVsOBB(a, b)
        }
    }

    private func sphereVsOBB(sphereCenter: Vec3, radius: Float, obb: VenusRigidBody, flip: Bool) -> (Vec3, Float, Vec3)? {
        let R = obb.body.basis
        let localC = simd_transpose(R) * (sphereCenter - obb.body.position)
        let h = obb.halfExtents
        let clamped = simd_clamp(localC, -h, h)
        let diff = localC - clamped
        let d2 = simd_length_squared(diff)
        if d2 >= radius * radius { return nil }
        let d = sqrtf(d2)
        let localN: Vec3
        let pen: Float
        if d > 1e-5 {
            localN = diff / d // points from OBB toward sphere
            pen = radius - d
        } else {
            let dists = h - simd_abs(localC)
            if dists.y <= dists.x && dists.y <= dists.z { localN = Vec3(0, localC.y >= 0 ? 1 : -1, 0); pen = dists.y + radius }
            else if dists.x <= dists.z { localN = Vec3(localC.x >= 0 ? 1 : -1, 0, 0); pen = dists.x + radius }
            else { localN = Vec3(0, 0, localC.z >= 0 ? 1 : -1); pen = dists.z + radius }
        }
        let worldN = simd_normalize(R * localN) // OBB -> Sphere
        let contactPt = obb.body.position + R * clamped
        // If flip == false: A is sphere, B is OBB -> normal A->B = -worldN
        // If flip == true:  A is OBB, B is sphere -> normal A->B = +worldN
        return (flip ? worldN : -worldN, pen, contactPt)
    }

    /// 15-axis Separating Axis Theorem (SAT) for OBB vs OBB with clean contact point.
    private func obbVsOBB(_ a: VenusRigidBody, _ b: VenusRigidBody) -> (Vec3, Float, Vec3)? {
        let Ra = a.body.basis, Rb = b.body.basis
        let axesA = [Ra.columns.0, Ra.columns.1, Ra.columns.2]
        let axesB = [Rb.columns.0, Rb.columns.1, Rb.columns.2]
        let ha = a.halfExtents, hb = b.halfExtents
        let t = b.body.position - a.body.position

        var minOverlap: Float = .greatestFiniteMagnitude
        var bestAxis = Vec3(0, 1, 0)

        func testAxis(_ rawAxis: Vec3) -> Bool {
            let len2 = simd_length_squared(rawAxis)
            if len2 < 1e-6 { return true }
            let axis = rawAxis / sqrtf(len2)
            let projA = ha.x * abs(simd_dot(axesA[0], axis)) + ha.y * abs(simd_dot(axesA[1], axis)) + ha.z * abs(simd_dot(axesA[2], axis))
            let projB = hb.x * abs(simd_dot(axesB[0], axis)) + hb.y * abs(simd_dot(axesB[1], axis)) + hb.z * abs(simd_dot(axesB[2], axis))
            let dist = abs(simd_dot(t, axis))
            let overlap = projA + projB - dist
            if overlap <= 0 { return false }
            if overlap < minOverlap {
                minOverlap = overlap
                bestAxis = simd_dot(t, axis) >= 0 ? axis : -axis
            }
            return true
        }

        for ax in axesA { if !testAxis(ax) { return nil } }
        for ax in axesB { if !testAxis(ax) { return nil } }
        for i in 0..<3 {
            for j in 0..<3 {
                if !testAxis(simd_cross(axesA[i], axesB[j])) { return nil }
            }
        }

        // Approximate contact point as average of deepest penetrating support points
        let supA = a.body.position
            + axesA[0] * (simd_dot(axesA[0], bestAxis) >= 0 ? ha.x : -ha.x)
            + axesA[1] * (simd_dot(axesA[1], bestAxis) >= 0 ? ha.y : -ha.y)
            + axesA[2] * (simd_dot(axesA[2], bestAxis) >= 0 ? ha.z : -ha.z)
        let supB = b.body.position
            - axesB[0] * (simd_dot(axesB[0], bestAxis) >= 0 ? hb.x : -hb.x)
            - axesB[1] * (simd_dot(axesB[1], bestAxis) >= 0 ? hb.y : -hb.y)
            - axesB[2] * (simd_dot(axesB[2], bestAxis) >= 0 ? hb.z : -hb.z)
        let contactPt = (supA + supB) * 0.5
        return (bestAxis, minOverlap, contactPt)
    }

    // ------------------------------------------------------------------------
    // Ultrahand Joint Constraint Solver (Weld & Hinge)
    // ------------------------------------------------------------------------

    private func solveConstraints(dt: Float) {
        let invDt = 1.0 / max(dt, 1e-4)
        for j in joints where !j.broken {
            guard j.kind == "weld" || j.kind == "hinge",
                  let a = bodies[j.entityA], let b = bodies[j.entityB] else { continue }

            let invMA = a.invMass, invMB = b.invMass
            let invMSum = invMA + invMB
            if invMSum < 1e-6 { continue }
            let invIA = a.invInertiaWorld()
            let invIB = b.invInertiaWorld()

            // 1. Point-to-Point Anchor Lock (Position + Velocity)
            let pA = a.body.toGlobal(j.localAnchorA)
            let pB = b.body.toGlobal(j.localAnchorB)
            let posErr = pB - pA
            let rA = pA - a.body.worldCOM
            let rB = pB - b.body.worldCOM

            // Positional correction (stiff Baumgarte projection keeps Ultrahand welds rock-solid!)
            if simd_length_squared(posErr) > 1e-8 {
                let corr = posErr * (0.42 / invMSum)
                a.body.position += corr * invMA
                b.body.position -= corr * invMB
            }

            // Velocity impulse matching at anchor (sequential per-axis exact projection)
            for ax in [Vec3(1, 0, 0), Vec3(0, 1, 0), Vec3(0, 0, 1)] {
                let vA = a.body.linearVel + simd_cross(a.body.angularVel, rA)
                let vB = b.body.linearVel + simd_cross(b.body.angularVel, rB)
                let dv = (vB - vA) + posErr * (0.20 * invDt)
                let rAx = simd_cross(rA, ax)
                let rBx = simd_cross(rB, ax)
                let k = invMSum + simd_dot(ax, simd_cross(invIA * rAx, rA) + simd_cross(invIB * rBx, rB))
                if k < 1e-6 { continue }
                let lam = -simd_dot(dv, ax) / k
                let imp = ax * lam
                a.body.linearVel -= imp * invMA
                a.body.angularVel -= invIA * simd_cross(rA, imp)
                b.body.linearVel += imp * invMB
                b.body.angularVel += invIB * simd_cross(rB, imp)
            }

            // 2. Angular Constraint
            if j.kind == "weld" {
                // Target orientation for B is qA * relOrientation
                let targetQB = simd_normalize(a.body.orientation * j.relOrientation)
                var qErr = targetQB * simd_inverse(b.body.orientation)
                if qErr.real < 0 { qErr = -qErr }
                let rotVec = Vec3(qErr.imag.x, qErr.imag.y, qErr.imag.z) * 2.0
                let dw = (b.body.angularVel - a.body.angularVel) - rotVec * (0.28 * invDt)

                // Match angular velocity cleanly via inverse inertia sum
                let invI = invIA + invIB
                let det = simd_determinant(invI)
                if abs(det) > 1e-8 {
                    let angImp = simd_inverse(invI) * (-dw)
                    a.body.angularVel -= invIA * angImp
                    b.body.angularVel += invIB * angImp
                }
                // Direct small orientation nudge for zero drift
                if simd_length_squared(rotVec) > 1e-7 {
                    let wa = invMA / invMSum, wb = invMB / invMSum
                    let dqA = Quat(angle: -simd_length(rotVec) * 0.25 * wa, axis: simd_normalize(rotVec))
                    let dqB = Quat(angle:  simd_length(rotVec) * 0.25 * wb, axis: simd_normalize(rotVec))
                    a.body.orientation = simd_normalize(dqA * a.body.orientation)
                    b.body.orientation = simd_normalize(dqB * b.body.orientation)
                }
            } else if j.kind == "hinge" {
                // Align hinge axes + optional motor torque around hinge axis
                let axA = simd_normalize(a.body.basis * j.hingeAxisLocalA)
                let axB = simd_normalize(b.body.basis * j.hingeAxisLocalB)
                let alignErr = simd_cross(axB, axA)
                let relW = b.body.angularVel - a.body.angularVel
                let perpW = relW - axA * simd_dot(relW, axA)
                let corrW = perpW - alignErr * (0.25 * invDt)
                let invI = invIA + invIB
                if abs(simd_determinant(invI)) > 1e-8 {
                    let angImp = simd_inverse(invI) * (-corrW)
                    a.body.angularVel -= invIA * angImp
                    b.body.angularVel += invIB * angImp
                }
                if abs(j.motorSpeedRadS) > 1e-4 {
                    let curSpin = simd_dot(b.body.angularVel - a.body.angularVel, axA)
                    let errSpin = j.motorSpeedRadS - curSpin
                    let motorImp = axA * clampf(errSpin * 4.0, -j.maxTorqueNm * dt, j.maxTorqueNm * dt)
                    a.body.angularVel -= invIA * motorImp
                    b.body.angularVel += invIB * motorImp
                }
            }
        }
    }

    // ------------------------------------------------------------------------
    // Runtime Control & AI/JS Inspection Helpers
    // ------------------------------------------------------------------------

    func applyImpulse(entityId: String, impulse: Vec3, worldOffset: Vec3 = .zero) -> Bool {
        guard let rb = bodies[entityId] else { return false }
        rb.applyWorldImpulse(impulse, atWorldPoint: rb.body.position + worldOffset)
        return true
    }

    func applyForce(entityId: String, force: Vec3, worldOffset: Vec3 = .zero) -> Bool {
        guard let rb = bodies[entityId] else { return false }
        rb.wake()
        rb.applyWorldForce(force, atWorldPoint: rb.body.position + worldOffset)
        return true
    }

    func setThrusterActive(entityId: String, active: Bool) -> Bool {
        var found = false
        for i in 0..<thrusters.count where thrusters[i].entityId == entityId {
            thrusters[i].active = active
            if active { thrusters[i].elapsedBurnS = 0 }
            bodies[entityId]?.wake()
            found = true
        }
        return found
    }

    func setRudderAngle(entityId: String, angleDeg: Float) -> Bool {
        var found = false
        for i in 0..<hydrofoils.count where hydrofoils[i].entityId == entityId {
            hydrofoils[i].rudderAngleRad = deg2rad(clampf(angleDeg, -45.0, 45.0))
            bodies[entityId]?.wake()
            found = true
        }
        return found
    }

    func bodySnapshot(_ eid: String) -> [String: Any]? {
        guard let rb = bodies[eid] else { return nil }
        let activeThrust = thrusters.filter { $0.entityId == eid }.reduce(Float(0)) { $0 + $1.currentThrustN }
        return [
            "id": eid,
            "material": rb.material.name,
            "mass_kg": Double(rb.body.mass),
            "density_ratio": Double(rb.densityRatio),
            "position_m": v3Array(rb.body.position),
            "velocity_mps": v3Array(rb.body.linearVel),
            "speed_mps": Double(simd_length(rb.body.linearVel)),
            "angular_velocity_rads": v3Array(rb.body.angularVel),
            "on_ground": rb.onGround,
            "ground_entity": rb.groundEntity,
            "in_water": rb.inWater,
            "submerged_fraction": Double(rb.submergedFraction),
            "submerged_depth_m": Double(rb.submergedDepthM),
            "max_submerged_depth_m": Double(rb.maxSubmergedDepthM),
            "displaced_volume_m3": Double(rb.displacedVolumeM3),
            "center_of_buoyancy_m": v3Array(rb.centerOfBuoyancyWorld),
            "hydrostatic_pressure_pa": Double(rb.hydrostaticPressurePa),
            "added_mass_kg": v3Array(rb.addedMassLocal),
            "last_entry_speed_mps": Double(rb.lastEntrySpeedMps),
            "buoyancy_n": v3Array(rb.buoyancyForceN),
            "hydro_drag_n": v3Array(rb.hydroDragForceN),
            "hydro_lift_n": v3Array(rb.hydroLiftForceN),
            "aero_lift_n": v3Array(rb.aeroLiftForceN),
            "aero_drag_n": v3Array(rb.aeroDragForceN),
            "thrust_n": Double(activeThrust),
            "air_velocity_mps": v3Array(rb.airVelAtCenter),
            "thermal_temp": Double(rb.thermalTemp),
            "on_fire": rb.onFire,
            "sleeping": rb.isSleeping,
        ]
    }

    func snapshot() -> [String: Any] {
        var bDict: [String: Any] = [:]
        for rb in bodyList {
            if let s = bodySnapshot(rb.entityId) {
                bDict[rb.entityId] = s
            }
        }
        let wEvs: [[String: Any]] = waterEvents.map { ev in
            [
                "kind": ev.kind,
                "entity": ev.entityId,
                "water_entity": ev.waterEntityId,
                "position_m": v3Array(ev.position),
                "impact_speed_mps": Double(ev.impactSpeedMps),
                "splash_radius_m": Double(ev.splashRadiusM),
                "time_s": Double(ev.timeS),
            ]
        }
        return [
            "substeps": profile.substeps,
            "body_count": bodyList.count,
            "water_volume_count": waterVolumes.count,
            "wind_zone_count": windZones.count,
            "fire_source_count": fireSources.count,
            "aerofoil_count": aerofoils.count,
            "hydrofoil_count": hydrofoils.count,
            "thruster_count": thrusters.count,
            "joint_count": joints.count,
            "water_event_count": wEvs.count,
            "water_events": wEvs,
            "bodies": bDict,
        ]
    }
}

// ============================================================================
// Quaternion Helper (Euler XYZ -> Quaternion matching Mat4.trs)
// ============================================================================

func eulerXYZToQuat(_ r: Vec3) -> Quat {
    let qx = Quat(angle: r.x, axis: Vec3(1, 0, 0))
    let qy = Quat(angle: r.y, axis: Vec3(0, 1, 0))
    let qz = Quat(angle: r.z, axis: Vec3(0, 0, 1))
    // Matches Mat4.trs: rotationY * rotationX * rotationZ
    return simd_normalize(qy * qx * qz)
}
