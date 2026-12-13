import Foundation
import simd

// ============================================================================
// Wind, Rain, Creek, and Lighting Environment Simulation
// ============================================================================

final class WindState {
    struct Front {
        var startS: Float
        var peakMps: Float
        var riseS: Float
        var holdS: Float
        var fallS: Float
        var priorRun: Float
    }

    var bearing: Float = 90.0
    var baseSpeed: Float = 0.0
    var speed: Float = 0.0
    var direction: Vec2 = Vec2(1, 0)
    var seedPhase: Float = 0.0
    var timeS: Float = 0.0
    var phase: Float = 0.0
    var windRunM: Float = 0.0
    var fronts: [Front] = []

    func configure(settings: [String: Any], seed: Int) {
        bearing = jsonFloat(settings["wind_direction_deg"], 90.0)
        baseSpeed = jsonFloat(settings["wind_speed_mps"], 0.0)
        speed = baseSpeed
        fronts.removeAll()
        let angle = deg2rad(bearing)
        direction = Vec2(sinf(angle), -cosf(angle))
        seedPhase = fposmod(Float(seed) * 0.61803398875, 1.0) * TAU_F
        sample(timeS)
    }

    @discardableResult
    func scheduleFront(startS: Float, peakMps: Float, riseS: Float, holdS: Float, fallS: Float) -> Bool {
        var prevRun: Float = 0
        if let last = fronts.last {
            if startS < last.startS + last.riseS + last.holdS + last.fallS { return false }
            prevRun = last.priorRun + (last.peakMps - baseSpeed) * (0.5 * last.riseS + last.holdS + 0.5 * last.fallS)
        }
        fronts.append(Front(startS: startS, peakMps: max(baseSpeed, peakMps), riseS: max(0.01, riseS), holdS: max(0, holdS), fallS: max(0.01, fallS), priorRun: prevRun))
        return true
    }

    private func frontAt(_ seconds: Float, _ f: Front) -> Vec2 {
        let t = seconds - f.startS
        if t < f.riseS {
            let u = t / f.riseS
            return Vec2(smoothstep(0, 1, u), f.riseS * u * u * u * (1.0 - u * 0.5))
        }
        if t < f.riseS + f.holdS {
            return Vec2(1.0, f.riseS * 0.5 + t - f.riseS)
        }
        let v = clampf((t - f.riseS - f.holdS) / f.fallS, 0, 1)
        return Vec2(1.0 - smoothstep(0, 1, v), f.riseS * 0.5 + f.holdS + f.fallS * (v - v * v * v * (1.0 - v * 0.5)))
    }

    func sample(_ seconds: Float) {
        timeS = seconds
        speed = baseSpeed
        var extraRun: Float = 0
        for f in fronts.reversed() {
            if seconds < f.startS { continue }
            let env = frontAt(seconds, f)
            let inc = f.peakMps - baseSpeed
            speed += env.x * inc
            extraRun = f.priorRun + inc * env.y
            break
        }
        windRunM = baseSpeed * seconds + extraRun
        phase = fposmod((seconds * (0.70 + 0.062 * baseSpeed) + 0.062 * extraRun) * TAU_F / 9.0 + seedPhase, TAU_F)
    }

    func velocityAt(_ xz: Vec2) -> Vec3 {
        let down = simd_dot(xz, direction)
        let across = simd_dot(xz, Vec2(-direction.y, direction.x))
        let gust = 0.57 + 0.32 * sinf(2.0 * phase - down * 0.245 + 0.45 * sinf(across * 0.18)) + 0.11 * sinf(5.0 * phase - down * 0.67 + across * 0.16)
        return Vec3(direction.x, 0, direction.y) * speed * (1.0 + 0.32 * (gust - 0.57))
    }

    func describe() -> [String: Any] {
        [
            "direction_deg": Double(bearing),
            "speed_mps": Double(speed),
            "to_xz": [Double(direction.x), Double(direction.y)],
            "phase_rad": Double(phase),
            "time_s": Double(timeS),
        ]
    }
}

final class RainState {
    struct Segment {
        var start: Float
        var initial: Float
        var target: Float
        var span: Float
        var wood: Float
        var mud: Float
    }

    let palettes: [String: Any]
    var timeline: [Segment] = []
    var timeS: Float = 0
    var rate: Float = 0
    var wood: Float = 0
    var mud: Float = 0
    var recentRates: [Float] = Array(repeating: 0, count: 18)

    init() {
        let raw = ResourcePaths.profileJSON("rain_palette.json")
        self.palettes = raw["palettes"] as? [String: Any] ?? [:]
    }

    func reset(_ settings: [String: Any]) {
        timeline.removeAll()
        timeS = 0; rate = 0; wood = 0; mud = 0
        configure(settings)
    }

    func configure(_ settings: [String: Any]) {
        let weather = jsonStr(settings["weather"], "clear")
        let target: Float = weather == "rain" ? jsonFloat(settings["rain_intensity"], 0.75) : 0.0
        let span = jsonFloat(settings["rain_transition_s"], 8.0)
        if let last = timeline.last, last.target == target && last.span == span { return }
        let prev = timeline.isEmpty ? Vec3.zero : stateAt(timeS)
        while let last = timeline.last, last.start >= timeS { timeline.removeLast() }
        timeline.append(Segment(start: timeS, initial: prev.x, target: target, span: span, wood: prev.y, mud: prev.z))
    }

    private func segmentAt(_ t: Float) -> Segment {
        for s in timeline.reversed() { if t >= s.start { return s } }
        return timeline.first ?? Segment(start: 0, initial: 0, target: 0, span: 0, wood: 0, mud: 0)
    }

    func rateAt(_ t: Float) -> Float {
        if t < 0 || timeline.isEmpty { return 0 }
        let s = segmentAt(t)
        let f: Float = s.span <= 0 ? 1.0 : smoothstep(0, s.span, t - s.start)
        return lerpf(s.initial, s.target, f)
    }

    func stateAt(_ t: Float) -> Vec3 {
        let s = segmentAt(t)
        let age = max(0, t - s.start)
        let u: Float = s.span > 0 ? min(age / s.span, 1.0) : 1.0
        var dose = s.initial * min(age, s.span) + (s.target - s.initial) * s.span * (u * u * u - 0.5 * u * u * u * u)
        dose += s.target * max(0, age - s.span)
        var dryTime: Float = 0
        if s.target == 0 {
            dryTime = s.initial == 0 ? age : max(0, age - s.span)
        }
        let rainP = palettes["Rain"] as? [String: Any] ?? [:]
        let heavyP = palettes["HeavyRain"] as? [String: Any] ?? [:]
        let addRain = jsonFloat(rainP["AddMoisture"], 12.0)
        let addHeavy = jsonFloat(heavyP["AddMoisture"], 22.0)
        let moisture = lerpf(addRain, addHeavy, s.target) / 20.0
        let timber = (1.0 - (1.0 - s.wood) * expf(-0.23 * moisture * dose)) * expf(-dryTime / 23.0)
        let soil = (1.0 - (1.0 - s.mud) * expf(-0.135 * moisture * dose)) * expf(-dryTime / 49.0)
        return Vec3(rateAt(t), timber, soil)
    }

    func sample(_ seconds: Float) {
        timeS = seconds
        let st = stateAt(seconds)
        rate = st.x; wood = st.y; mud = st.z
        for i in 0..<18 {
            recentRates[i] = rateAt(seconds - Float(i) * 0.1)
        }
    }

    func describe() -> [String: Any] {
        [
            "time_s": Double(timeS),
            "rate": Double(rate),
            "wood_wetness": Double(wood),
            "mud_wetness": Double(mud),
        ]
    }
}

final class CreekState {
    static let waterLevel: Float = -0.24
    let profile: [String: Any]
    var settings: [String: Float] = ["flow_speed_mps": 0, "ripple_height_m": 0, "ripple_wavelength_m": 1.25]
    var bedHeights: [Float] = [] // 81 x 79
    var bedOrigin: Vec3 = .zero
    var streamOrigin: Vec3 = .zero
    var stones: [Vec4] = []
    var contacts: [Vec4] = []
    var timeS: Float = 0

    init() {
        self.profile = ResourcePaths.profileJSON("creek_profile.json")
        if let wd = profile["water_defaults"] as? [String: Any] {
            for (k, v) in wd { settings[k] = jsonFloat(v) }
        }
        bedHeights = [Float](repeating: 0, count: 81 * 79)
        for z in 0..<79 {
            for x in 0..<81 {
                bedHeights[z * 81 + x] = stationGround(Float(x - 40), Float(z - 39))
            }
        }
    }

    func configure(doc: [String: Any], entities: [String: SceneEntity]) {
        if let wd = profile["water_defaults"] as? [String: Any] {
            for (k, v) in wd { settings[k] = jsonFloat(v) }
        }
        streamOrigin = entities["water.creek"]?.position ?? .zero
        bedOrigin = entities["terrain.banks"]?.position ?? .zero
        let streamLevel = streamOrigin.y + Self.waterLevel
        stones.removeAll()
        for raw in (doc["entities"] as? [[String: Any]] ?? []) {
            let id = jsonStr(raw["id"])
            if id == "water.creek", let w = raw["water"] as? [String: Any] {
                for (k, v) in w { settings[k] = jsonFloat(v) }
            } else if jsonStr(raw["kind"]) == "rock", let ent = entities[id] {
                let sz = jsonFloat(raw["size"], 1.0)
                let center = ent.position + Vec3(0, 0.22 * sz, 0)
                let dy = (streamLevel - center.y) / (0.51 * sz)
                if abs(dy) < 1.0 && stones.count < 12 {
                    let cross = sz * sqrtf(1.0 - dy * dy)
                    stones.append(Vec4(center.x, center.z, 0.86 * cross, 0.69 * cross))
                }
            }
        }
    }

    func bedAt(_ p: Vec2) -> Float {
        let x = clampf(p.x - bedOrigin.x + 40.0, 0, 79.9999)
        let z = clampf(p.y - bedOrigin.z + 39.0, 0, 77.9999)
        let i = Int(floorf(x)), j = Int(floorf(z))
        let fx = x - Float(i), fz = z - Float(j)
        let b = bedHeights[j * 81 + (i + 1)]
        let c = bedHeights[(j + 1) * 81 + i]
        if fx + fz <= 1.0 {
            let a = bedHeights[j * 81 + i]
            return bedOrigin.y + a + (b - a) * fx + (c - a) * fz
        }
        let d = bedHeights[(j + 1) * 81 + (i + 1)]
        return bedOrigin.y + d + (c - d) * (1 - fx) + (b - d) * (1 - fz)
    }

    func inChannel(_ p: Vec2) -> Bool {
        let local = p - Vec2(streamOrigin.x, streamOrigin.z)
        return abs(local.x) < 40.0 && abs(local.y - creekChannelZ(local.x)) < 5.0 && bedAt(p) < streamOrigin.y + Self.waterLevel
    }

    func currentAt(_ p: Vec2) -> Vec3 {
        let x = p.x - streamOrigin.x
        let slope = (creekChannelZ(x + 0.25) - creekChannelZ(x - 0.25)) * 2.0
        return simd_normalize(Vec3(1, 0, slope)) * (settings["flow_speed_mps"] ?? 0)
    }

    func elevation(_ p: Vec2) -> Float {
        let x = p.x - streamOrigin.x
        let z = p.y - streamOrigin.z - creekChannelZ(x)
        let flow = settings["flow_speed_mps"] ?? 0
        let amp = settings["ripple_height_m"] ?? 0
        let wl = max(settings["ripple_wavelength_m"] ?? 1.25, 0.05)
        let travel = x - flow * timeS
        let k = TAU_F / wl
        let a = (0.91 * travel + 0.40 * z) * k - 2.05 * timeS + 1.04 * sinf(1.25 * z + 0.6 * x)
        let b = (0.41 * travel - 0.91 * z) * k * 1.57 - 2.50 * timeS
        let waves = amp * (0.72 + 0.28 * sinf(0.66 * travel + 0.9 * z)) * (0.65 * sinf(a) + 0.35 * sinf(b))
        return streamOrigin.y + Self.waterLevel + waves
    }

    func insideRock(_ p: Vec2) -> Bool {
        for st in stones {
            let d = Vec2((p.x - st.x) / max(st.z, 0.01), (p.y - st.y) / max(st.w, 0.01))
            if simd_length_squared(d) < 1.0 { return true }
        }
        return false
    }

    func describe() -> [String: Any] {
        var out: [String: Any] = [:]
        for (k, v) in settings { out[k] = Double(v) }
        return out
    }
}

struct LightingState {
    var zenith: Vec4 = .zero
    var horizon: Vec4 = .zero
    var lowerSky: Vec4 = .zero
    var cloudLight: Vec4 = .zero
    var cloudShade: Vec4 = .zero
    var cloudBacklight: Vec4 = Vec4(1.0, 0.92, 0.72, 1.2)
    var hemiGroundColor: Vec4 = Vec4(0.30, 0.36, 0.24, 0.45)
    var shadowTint: Vec4 = Vec4(0.22, 0.36, 0.56, 0.32)
    var fogColor: Vec4 = .zero
    var fogBegin: Float = 42.0
    var fogEnd: Float = 122.0
    var fogDensity: Float = 0.86
    var yFogColor: Vec4 = Vec4(0.70, 0.88, 0.82, 0.25)
    var yFogStart: Float = 1.5
    var yFogEnd: Float = 42.0
    var sunScatterStrength: Float = 0.55
    var ambientColor: Vec4 = .zero
    var ambientEnergy: Float = 0.53
    var sunDir: Vec3 = Vec3(0.4, 0.7, 0.5) // toward sun
    var sunColor: Vec4 = Vec4(1, 0.95, 0.85, 1)
    var sunEnergy: Float = 1.03
    var shadowOpacity: Float = 1.0
    var overcast: Bool = false

    // Authentic Venus Atmosphere & PostFX parameters
    var rayleighAmp: Float = 1.0
    var mieAmp: Float = 12.0
    var mieG: Float = 0.78
    var sunShaftStrength: Float = 0.22
    var nightFactor: Float = 0.0
    var isBloodMoon: Bool = false
    var cloudShadowStrength: Float = 0.32
    var exposure: Float = 1.08
    var saturation: Float = 1.175
    var bloomThreshold: Float = 1.15
    var bloomIntensity: Float = 0.14
    var ssaoStrength: Float = 0.42
    var rimStrength: Float = 0.58
    var renderStyle: Float = 0.0 // 0=venus, 1=cel, 2=painterly, 3=pbr
    var vignetteStrength: Float = 0.12

    private static let venusProfile: [String: Any] = {
        let p = ResourcePaths.profileDir + "/venus_render_profile.json"
        return readJSONDict(p) ?? [:]
    }()

    private struct Look {
        let top, horizon, ground, fog, cloud, under, sun, ambient, hemiGnd, shTint, yFog: String
        let energy, fill, density, mie, ray, bloomI, bloomT, yFogA: Float
    }

    private static let hours: [Float] = [0.0, 5.0, 6.5, 12.0, 16.0, 18.5, 20.5, 24.0]
    private static let lookKeys = ["night", "night", "dawn", "noon", "afternoon", "dusk", "night", "night"]
    private static let angles: [Vec2] = [
        Vec2(-27, -190), Vec2(-12, -258), Vec2(-10, -281), Vec2(-43, -392),
        Vec2(-29, -449), Vec2(-12.5, -521), Vec2(-17, -538), Vec2(-27, -550),
    ]
    // Daylight and overcast defaults
    private static let clearPalette: [String: Look] = [
        "night":     Look(top: "#102836", horizon: "#2B565C", ground: "#1F363B", fog: "#2A4E55", cloud: "#4E787F", under: "#1A323D", sun: "#7CC4EE", ambient: "#5C92AE", hemiGnd: "#263B3A", shTint: "#162A44", yFog: "#2B5962", energy: 0.24, fill: 0.34, density: 0.86, mie: 4.0, ray: 0.25, bloomI: 0.20, bloomT: 0.85, yFogA: 0.32),
        "dawn":      Look(top: "#4B97C4", horizon: "#FFCE91", ground: "#8D9E8E", fog: "#E2C3A3", cloud: "#FFE5BA", under: "#8FA1BC", sun: "#FFCC88", ambient: "#B6D2E8", hemiGnd: "#748668", shTint: "#46689E", yFog: "#F4D39E", energy: 1.05, fill: 0.50, density: 0.84, mie: 48.0, ray: 1.0, bloomI: 0.16, bloomT: 1.05, yFogA: 0.36),
        "noon":      Look(top: "#2282C8", horizon: "#B7EAE3", ground: "#9FC2A4", fog: "#9AD9D8", cloud: "#FFFBF0", under: "#8FB6CD", sun: "#FFF2CE", ambient: "#A6D4F0", hemiGnd: "#7B9866", shTint: "#3E6EA8", yFog: "#C8EAE0", energy: 1.25, fill: 0.56, density: 0.80, mie: 14.0, ray: 1.0, bloomI: 0.13, bloomT: 1.18, yFogA: 0.22),
        "afternoon": Look(top: "#3D8EC9", horizon: "#F7DBA9", ground: "#9BB094", fog: "#D7CEB5", cloud: "#FFF0C2", under: "#99A6BE", sun: "#FFD58E", ambient: "#B4CFE8", hemiGnd: "#7C8F62", shTint: "#45689C", yFog: "#EBDAB0", energy: 1.20, fill: 0.52, density: 0.82, mie: 38.0, ray: 1.0, bloomI: 0.15, bloomT: 1.10, yFogA: 0.28),
        "dusk":      Look(top: "#4B629D", horizon: "#FFA86E", ground: "#847D8F", fog: "#DC9E93", cloud: "#FFD299", under: "#7D7294", sun: "#FF9F5A", ambient: "#9CB4DF", hemiGnd: "#6A5D68", shTint: "#3D4E88", yFog: "#F0A87E", energy: 1.12, fill: 0.52, density: 0.88, mie: 92.0, ray: 1.0, bloomI: 0.18, bloomT: 0.98, yFogA: 0.34),
    ]
    private static let overcastPalette: [String: Look] = [
        "night":     Look(top: "#182838", horizon: "#3D515E", ground: "#2C3B44", fog: "#3A4E59", cloud: "#526976", under: "#243544", sun: "#7EA2BA", ambient: "#7693A8", hemiGnd: "#314242", shTint: "#20334A", yFog: "#344C57", energy: 0.14, fill: 0.34, density: 0.92, mie: 2.0, ray: 0.20, bloomI: 0.18, bloomT: 0.85, yFogA: 0.30),
        "dawn":      Look(top: "#5F7E94", horizon: "#CBB8A5", ground: "#7F8A8C", fog: "#A1A9AF", cloud: "#C2B8B4", under: "#5A6C80", sun: "#DFC3AE", ambient: "#BBD0DC", hemiGnd: "#6E7B6D", shTint: "#48607D", yFog: "#BAC2BC", energy: 0.48, fill: 0.68, density: 0.92, mie: 10.0, ray: 0.65, bloomI: 0.15, bloomT: 1.12, yFogA: 0.35),
        "noon":      Look(top: "#68859A", horizon: "#C4D6D2", ground: "#8AA298", fog: "#9EB9BC", cloud: "#C8D7D8", under: "#5E7990", sun: "#E6F2EB", ambient: "#C2D8DF", hemiGnd: "#718771", shTint: "#4A6A87", yFog: "#B8CFCB", energy: 0.56, fill: 0.72, density: 0.90, mie: 6.0, ray: 0.50, bloomI: 0.14, bloomT: 1.16, yFogA: 0.32),
        "afternoon": Look(top: "#698299", horizon: "#D2CEBE", ground: "#889793", fog: "#ADBABA", cloud: "#C9CECA", under: "#63798F", sun: "#F0DFC2", ambient: "#C3D2DC", hemiGnd: "#74836E", shTint: "#4C6684", yFog: "#C2CBC2", energy: 0.56, fill: 0.68, density: 0.91, mie: 10.0, ray: 0.55, bloomI: 0.14, bloomT: 1.14, yFogA: 0.32),
        "dusk":      Look(top: "#4B597A", horizon: "#D8A18A", ground: "#737481", fog: "#9E99A8", cloud: "#B8A5AA", under: "#495470", sun: "#EDB690", ambient: "#AEB9D2", hemiGnd: "#64616D", shTint: "#3E4B73", yFog: "#B5A1A3", energy: 0.44, fill: 0.58, density: 0.94, mie: 18.0, ray: 0.55, bloomI: 0.16, bloomT: 1.05, yFogA: 0.36),
    ]

    private func samplePalette(paletteName: String, cloudy: Bool, hour: Float) -> [String: Any]? {
        guard let palettes = Self.venusProfile["palettes"] as? [String: Any],
              let pGroup = palettes[paletteName] as? [String: Any],
              let slots = pGroup[cloudy ? "overcast" : "clear"] as? [[String: Any]],
              !slots.isEmpty else { return nil }
        if slots.count == 1 { return slots[0] }
        var a = slots.last!, b = slots.first!
        var t: Float = 0
        for idx in 0..<slots.count {
            let cur = slots[idx]
            let nxt = slots[(idx + 1) % slots.count]
            let ha = jsonFloat(cur["hour"], 0)
            let hbRaw = jsonFloat(nxt["hour"], 24)
            let hb = hbRaw > ha ? hbRaw : (hbRaw + 24.0)
            let hAdj = hour < ha && hbRaw <= ha ? (hour + 24.0) : hour
            if hAdj >= ha && hAdj <= hb {
                a = cur; b = nxt
                t = smoothstep(ha, hb, hAdj)
                break
            }
        }
        func lerpArr(_ key: String, _ def: Vec3) -> [Float] {
            let va = jsonVec3(a[key], def), vb = jsonVec3(b[key], def)
            let m = va + (vb - va) * t
            return [m.x, m.y, m.z]
        }
        return [
            "sun_color": lerpArr("sun_color", Vec3(1, 0.92, 0.75)),
            "fog_color": lerpArr("fog_color", Vec3(0.585, 1, 0.806)),
            "y_fog_color": lerpArr("y_fog_color", Vec3(0.7, 0.9, 0.8)),
            "y_fog_alpha": lerpf(jsonFloat(a["y_fog_alpha"], 0.3), jsonFloat(b["y_fog_alpha"], 0.3), t),
            "cloud_highlight": lerpArr("cloud_highlight", Vec3(1, 0.92, 0.7)),
            "cloud_shadow": lerpArr("cloud_shadow", Vec3(0.286, 0.376, 0.372)),
            "cloud_backlight": lerpArr("cloud_backlight", Vec3(1, 0.92, 0.7)),
            "cloud_backlight_power": lerpf(jsonFloat(a["cloud_backlight_power"], 1.2), jsonFloat(b["cloud_backlight_power"], 1.2), t),
            "cloud_shadows": jsonBool(a["cloud_shadows"], false) || jsonBool(b["cloud_shadows"], false),
            "mie_amplifier": lerpf(jsonFloat(a["mie_amplifier"], 12), jsonFloat(b["mie_amplifier"], 12), t),
            "mie_symmetrical": lerpf(jsonFloat(a["mie_symmetrical"], 0.78), jsonFloat(b["mie_symmetrical"], 0.78), t),
            "rayleigh_amplifier": lerpf(jsonFloat(a["rayleigh_amplifier"], 1.0), jsonFloat(b["rayleigh_amplifier"], 1.0), t),
            "bloom_intensity": lerpf(jsonFloat(a["bloom_intensity"], 0.12), jsonFloat(b["bloom_intensity"], 0.12), t),
            "bloom_threshold": lerpf(jsonFloat(a["bloom_threshold"], 1.25), jsonFloat(b["bloom_threshold"], 1.25), t),
        ]
    }

    mutating func apply(settings: [String: Any], rainRate: Float, rainPalettes: [String: Any]) {
        let hour = fposmod(jsonFloat(settings["time_of_day_hours"], 12.0), 24.0)
        var i = 0
        while i < Self.hours.count - 2 && hour >= Self.hours[i + 1] { i += 1 }
        let t = smoothstep(Self.hours[i], Self.hours[i + 1], hour)
        let cloudy = jsonStr(settings["weather"], "clear") != "clear"
        overcast = cloudy
        let palName = jsonStr(settings["palette"], "meadow_field")
        isBloodMoon = (palName == "blood_moon")
        let pal = cloudy ? Self.overcastPalette : Self.clearPalette
        let a = pal[Self.lookKeys[i]]!, b = pal[Self.lookKeys[i + 1]]!

        func mixHex(_ ha: String, _ hb: String) -> Vec4 {
            let ca = parseHexColorSRGB(ha), cb = parseHexColorSRGB(hb)
            return srgbColorToLinear(ca + (cb - ca) * t)
        }
        zenith = mixHex(a.top, b.top)
        horizon = mixHex(a.horizon, b.horizon)
        lowerSky = mixHex(a.ground, b.ground)
        cloudLight = mixHex(a.cloud, b.cloud)
        cloudShade = mixHex(a.under, b.under)
        fogColor = mixHex(a.fog, b.fog)
        fogBegin = cloudy ? 28.0 : 38.0
        fogEnd = cloudy ? 94.0 : 124.0
        fogDensity = lerpf(a.density, b.density, t) * jsonFloat(settings["far_fog_strength"], 1.0)
        ambientColor = mixHex(a.ambient, b.ambient)
        ambientEnergy = lerpf(a.fill, b.fill, t) * jsonFloat(settings["ambient_strength"], 1.0)
        let hemiRGB = mixHex(a.hemiGnd, b.hemiGnd)
        hemiGroundColor = Vec4(hemiRGB.x, hemiRGB.y, hemiRGB.z, cloudy ? 0.52 : 0.44)
        let stRGB = mixHex(a.shTint, b.shTint)
        let yfRGB = mixHex(a.yFog, b.yFog)
        let yfAlpha = lerpf(a.yFogA, b.yFogA, t)
        yFogColor = Vec4(yfRGB.x, yfRGB.y, yfRGB.z, yfAlpha * jsonFloat(settings["fog_height_density"], 1.0))
        yFogStart = -1.5
        yFogEnd = 22.0

        sunColor = mixHex(a.sun, b.sun)
        shadowOpacity = cloudy ? 0.48 : 1.0
        sunEnergy = lerpf(a.energy, b.energy, t) * jsonFloat(settings["sun_strength"], 1.0)
        rayleighAmp = lerpf(a.ray, b.ray, t)
        mieAmp = lerpf(a.mie, b.mie, t)
        mieG = 0.78
        bloomIntensity = lerpf(a.bloomI, b.bloomI, t)
        bloomThreshold = lerpf(a.bloomT, b.bloomT, t)
        cloudBacklight = Vec4(cloudLight.x * 1.15, cloudLight.y * 1.08, cloudLight.z * 0.92, 1.25)

        // Blend in optional palette color harmony (sky_island / sphere_island / pasture / blood_moon)
        let profileKey = (palName == "pasture") ? "meadow_field" : palName
        if let venus = samplePalette(paletteName: profileKey, cloudy: cloudy, hour: hour) {
            let bl = jsonVec3(venus["cloud_backlight"], Vec3(1.0, 0.92, 0.72))
            cloudBacklight = Vec4(bl.x, bl.y, bl.z, jsonFloat(venus["cloud_backlight_power"], 1.2))
            mieG = clampf(jsonFloat(venus["mie_symmetrical"], 0.78), 0.45, 0.92)
            let venusSun = jsonVec3(venus["sun_color"], Vec3(1, 0.92, 0.75))
            sunColor = lerpColorLinear(sunColor, Vec4(venusSun.x, venusSun.y, venusSun.z, 1), 0.35)
            if palName == "sky_island" {
                // Golden-hour bright Sky Island boost (AncientSky aesthetic)
                zenith = lerpColorLinear(zenith, srgbColorToLinear(parseHexColorSRGB("#1C85CE")), 0.45)
                horizon = lerpColorLinear(horizon, srgbColorToLinear(parseHexColorSRGB("#E6F4D8")), 0.35)
                sunColor = lerpColorLinear(sunColor, srgbColorToLinear(parseHexColorSRGB("#FFE6A8")), 0.45)
                sunEnergy *= 1.12
                bloomIntensity *= 1.20
            } else if palName == "pasture" {
                // Lush warm Pasture pastoral harmony
                horizon = lerpColorLinear(horizon, srgbColorToLinear(parseHexColorSRGB("#DFF0DB")), 0.25)
                sunColor = lerpColorLinear(sunColor, srgbColorToLinear(parseHexColorSRGB("#FFE4B0")), 0.30)
                hemiGroundColor = Vec4(hemiRGB.x * 1.12, hemiRGB.y * 1.18, hemiRGB.z * 0.95, 0.48)
            } else if isBloodMoon {
                // Authentic Venus BloodyMoon_DarknessDragon palette!
                zenith = srgbColorToLinear(parseHexColorSRGB("#1A050A"))
                horizon = srgbColorToLinear(parseHexColorSRGB("#5C1018"))
                lowerSky = srgbColorToLinear(parseHexColorSRGB("#26070B"))
                cloudLight = srgbColorToLinear(parseHexColorSRGB("#D83228"))
                cloudShade = srgbColorToLinear(parseHexColorSRGB("#28060A"))
                cloudBacklight = Vec4(1.0, 0.18, 0.14, 1.8)
                fogColor = srgbColorToLinear(parseHexColorSRGB("#3B0A10"))
                yFogColor = Vec4(0.529, 0.083, 0.125, 0.55)
                sunColor = srgbColorToLinear(parseHexColorSRGB("#FF3C30"))
                ambientColor = srgbColorToLinear(parseHexColorSRGB("#7A2838"))
                hemiGroundColor = Vec4(0.28, 0.06, 0.08, 0.5)
                sunEnergy = 0.72 * jsonFloat(settings["sun_strength"], 1.0)
                ambientEnergy = 0.42 * jsonFloat(settings["ambient_strength"], 1.0)
                bloomIntensity = 0.28
                bloomThreshold = 0.80
                rayleighAmp = 0.12
                mieAmp = 140.0
            }
        }

        let ang = Self.angles[i] + (Self.angles[i + 1] - Self.angles[i]) * t
        let pitchRad = deg2rad(ang.x)
        let yawRad = deg2rad(wrapf(ang.y, -180, 180))
        let rotM = Mat4.eulerYXZ(Vec3(pitchRad, yawRad, 0))
        sunDir = simd_normalize(rotM.transformDir(Vec3(0, 0, 1)))

        // Night factor smoothly transitions around sunrise/sunset
        let dayAmt = smoothstep(4.8, 6.4, hour) * (1.0 - smoothstep(18.8, 20.4, hour))
        nightFactor = isBloodMoon ? 1.0 : (1.0 - dayAmt)

        // Cloud shadows active on bright days (scaled by user/AI cloud_shadows multiplier [0..2], default 1.0)
        let defaultCloudSh: Float = (cloudy || nightFactor > 0.6) ? 0.0 : 0.34
        cloudShadowStrength = clampf(defaultCloudSh * jsonFloat(settings["cloud_shadows"], 1.0), 0.0, 0.85)
        shadowTint = Vec4(isBloodMoon ? 0.28 : stRGB.x, isBloodMoon ? 0.04 : stRGB.y, isBloodMoon ? 0.08 : stRGB.z, cloudShadowStrength)

        sunScatterStrength = cloudy ? 0.18 : (0.52 + 0.35 * (1.0 - abs(dayAmt * 2.0 - 1.0)))
        sunShaftStrength = (cloudy ? 0.06 : 0.24) * (1.0 - 0.55 * nightFactor) * jsonFloat(settings["sun_shafts"], 1.0)

        // PostFX parameters from master_field.baglccr (saturation = 1.175!) & user overrides
        let postCfg = Self.venusProfile["postfx"] as? [String: Any] ?? [:]
        exposure = jsonFloat(settings["exposure"], 1.08)
        saturation = jsonFloat(settings["saturation"], jsonFloat(postCfg["saturation"], 1.175))
        bloomIntensity = clampf(bloomIntensity * jsonFloat(settings["bloom_intensity"], 1.0), 0.0, 1.5)
        ssaoStrength = clampf(jsonFloat(settings["ssao_strength"], 0.42), 0.0, 1.0)
        rimStrength = clampf(jsonFloat(settings["rim_strength"], 0.62), 0.0, 2.0)
        vignetteStrength = 0.11

        let styleName = jsonStr(settings["render_style"], "venus").lowercased()
        switch styleName {
        case "cel":       renderStyle = 1.0
        case "painterly": renderStyle = 2.0
        case "pbr":       renderStyle = 3.0
        default:          renderStyle = 0.0 // "venus"
        }

        if rainRate > 0 {
            let wet = rainPalettes["Rain"] as? [String: Any] ?? [:]
            let heavy = rainPalettes["HeavyRain"] as? [String: Any] ?? [:]
            func rgbOf(_ d: Any?) -> Vec4 {
                guard let m = d as? [String: Any] else { return Vec4(1, 1, 1, 1) }
                return Vec4(jsonFloat(m["R"], 1), jsonFloat(m["G"], 1), jsonFloat(m["B"], 1), 1)
            }
            let fc = lerpColorLinear(rgbOf(wet["FeatureColor"]), rgbOf(heavy["FeatureColor"]), rainRate * rainRate)
            let tint = lerpColorLinear(Vec4(1, 1, 1, 1), fc, rainRate * 0.68)
            let mist = lerpColorLinear(Vec4(1, 1, 1, 1), rgbOf(wet["FeatureFogColor"]), rainRate)
            zenith *= tint; horizon *= tint; cloudLight *= tint; cloudShade *= tint
            fogBegin *= 1.0 - 0.24 * rainRate
            fogEnd *= 1.0 - 0.10 * rainRate
            fogColor = lerpColorLinear(fogColor * mist, horizon, 0.42 * rainRate)
            yFogColor.w = min(0.65, yFogColor.w + 0.16 * rainRate)
            ambientColor *= lerpColorLinear(Vec4(1, 1, 1, 1), tint, 0.45)
            sunEnergy *= lerpf(1.0, jsonFloat(wet["CalcRayleigh"], 0.60), rainRate)
            shadowOpacity *= 1.0 - 0.56 * rainRate
            bloomIntensity *= lerpf(1.0, 1.25, rainRate)
            cloudShadowStrength *= (1.0 - rainRate)
            shadowTint.w = cloudShadowStrength
        }
    }
}

// ============================================================================
// VenusWorld — Complete Native Scene Graph & World Builder
// ============================================================================

final class VenusWorld {
    var stream = RegionStream()
    var doc: [String: Any] = [:]
    var layout: String = "station"
    var seedValue: Int = 7241
    var entities: [String: SceneEntity] = [:]
    var entityList: [SceneEntity] = []
    var cameras: [CameraSpec] = []
    // Samples belong to the tile with the higher lower edge. Outer edges
    // remain closed. Keep the old single-tile extrapolation for legacy maps.
    private struct Tile {
        var id: String
        var center: Vec3
        var half: Vec2
        var spec: [String: Any]
        var program:TerrainProgram30
    }
    private var terrainTiles: [Tile] = []
    var activeTerrainSpec: [String: Any] = [:]
    var activeTerrainOffset: Vec3 = .zero
    var playerEntityId: String = ""
    var activeIndex: CollisionCandidates?
    var cachedIndex: CollisionCandidates?
    private(set) var modelLoadErrors: [String] = []
    private var modelPaths = Set<String>()
    var modelsCurrent: Bool { modelLoadErrors.isEmpty && GLBLoader.shared.modelsCurrent(modelPaths) }

    var wind = WindState()
    var rain = RainState()
    var creek = CreekState()
    var lighting = LightingState()
    var contact = SurfacePhysics()
    var courier24:CourierRig24?
    var animator = NativeSkeletonAnimator()

    var beaconOn: Bool = false
    var beaconWindows: [(entityId: String, localMat: Mat4)] = []
    var beaconLightPos: Vec3? = nil
    var towerRotorItems: [(DrawItem, Mat4, Mat4)] = [] // (drawItem, pivotInEntity, localFromPivot)

    func build(doc source: [String: Any]) {
        let doc=layerView24(source,jsonInt(source["surface_layer"]))
        GLBLoader.shared.beginScene()
        defer { GLBLoader.shared.endScene() }
        modelLoadErrors.removeAll()
        modelPaths.removeAll()
        stream = RegionStream()
        self.doc = doc
        self.layout = jsonStr(doc["layout"], "station")
        self.seedValue = jsonInt(doc["seed"], 7241)
        entities.removeAll()
        entityList.removeAll()
        cameras.removeAll()
        beaconWindows.removeAll()
        towerRotorItems.removeAll()
        beaconLightPos = nil
        beaconOn = false
        playerEntityId = ""
        courier24=nil
        animator = NativeSkeletonAnimator()

        let rawEntities = doc["entities"] as? [[String: Any]] ?? []
        terrainTiles = rawEntities.compactMap { row -> Tile? in
            guard jsonStr(row["kind"]) == "blank_ground", jsonInt(row["layer"]) == jsonInt(doc["surface_layer"]) else { return nil }
            let at = jsonVec2(row["at"])
            let center = Vec3(at.x, 0, at.y) + jsonVec3(row["offset_m"])
            let spec = row["terrain"] as? [String: Any] ?? [:]
            let half = jsonVec2(spec["size_m"], Vec2(80, 80)) * 0.5
            return Tile(id: jsonStr(row["id"]), center: center, half: half, spec: spec, program:TerrainProgram30(spec))
        }.sorted { a, b in
            if a.center.x != b.center.x { return a.center.x > b.center.x }
            if a.center.z != b.center.z { return a.center.z > b.center.z }
            return a.id < b.id
        }
        let main = terrainTiles.first(where: { $0.id == "ground" }) ?? terrainTiles.first
        activeTerrainSpec = main?.spec ?? [:]
        activeTerrainOffset = main?.center ?? .zero

        let env = doc["environment"] as? [String: Any] ?? [:]
        wind.configure(settings: env, seed: seedValue)
        rain.reset(env)
        for front in doc["weather_fronts"] as? [[String:Any]] ?? [] {
            let at=jsonFloat(front["time_s"])
            if at>rain.timeS && at.isFinite {
                rain.sample(at)
                rain.configure(front)
            }
        }
        rain.sample(0)
        lighting.apply(settings: env, rainRate: 0, rainPalettes: rain.palettes)

        // Precompute meadow plots if station
        let meadowPlots: [String: ([Mat4], [Mat4])] = (layout != "blank") ? computeMeadowPlots(rawEntities: rawEntities) : [:]
        let tuftPlain = (layout != "blank") ? MeshBuilder.meadowTuft(flowers: false) : nil
        let tuftFlower = (layout != "blank") ? MeshBuilder.meadowTuft(flowers: true) : nil
        let distantFir = (layout != "blank") ? MeshBuilder.distantFir() : nil

        for raw in rawEntities {
            let ent = SceneEntity(raw: raw)
            entities[ent.id] = ent
            entityList.append(ent)

            let at = jsonVec2(raw["at"])
            let off = jsonVec3(raw["offset_m"])
            let yawRad = deg2rad(jsonFloat(raw["yaw"], 0))

            switch ent.kind {
            case "blank_ground":
                ent.authoredPosition = Vec3(at.x, 0, at.y)
                buildBlankGround(ent)
            case "terrain":
                ent.authoredPosition = .zero
                buildStationTerrain(ent)
            case "water":
                ent.authoredPosition = .zero
                buildWater(ent)
            case "trail":
                ent.authoredPosition = .zero
                buildStationTrail(ent)
            case "path":
                ent.authoredPosition = .zero
                buildPath(ent)
            case "bridge", "rails":
                ent.authoredPosition = Vec3(at.x, 0.47, at.y)
                buildBridge(ent, rails: ent.kind == "rails")
            case "tower", "tower_roof", "sails", "cabin":
                ent.authoredPosition = Vec3(at.x, stationGround(at.x, at.y), at.y)
                buildBuilding(ent)
            case "pennant":
                ent.authoredPosition = Vec3(at.x, stationGround(at.x, at.y), at.y)
                buildPennant(ent)
            case "lamp", "lever", "sign", "marker":
                ent.authoredPosition = Vec3(at.x, stationGround(at.x, at.y), at.y)
                buildProp(ent)
            case "ridge":
                ent.authoredPosition = Vec3(at.x, -1.0, at.y)
                buildRidge(ent, distantFir: distantFir!)
            case "pine", "broadleaf":
                ent.authoredPosition = Vec3(at.x, stationGround(at.x, at.y), at.y)
                buildTree(ent)
            case "rock":
                ent.authoredPosition = Vec3(at.x, stationGround(at.x, at.y), at.y)
                buildRock(ent)
            case "grass":
                ent.authoredPosition = Vec3(at.x, stationGround(at.x, at.y), at.y)
                buildGrass(ent, plots: meadowPlots[ent.id], tuftPlain: tuftPlain, tuftFlower: tuftFlower)
            case "crate":
                let y = surfaceHeight(at.x, at.y)
                ent.authoredPosition = Vec3(at.x, y + 0.42 + 0.065, at.y)
                ent.isRigid = true
                ent.massKg = jsonFloat((raw["physics"] as? [String: Any])?["mass_kg"], 20.0)
                buildCrate(ent)
            case "primitive":
                ent.authoredPosition = authoredBasePosition(raw)
                buildPrimitive(ent)
            case "light":
                ent.authoredPosition = authoredBasePosition(raw, defaultYOffset: 2.5)
                buildLight(ent)
            case "library":
                ent.authoredPosition = authoredBasePosition(raw)
                buildLibraryInstance(ent)
            case "player":
                ent.authoredPosition = authoredBasePosition(raw)
                playerEntityId = ent.id
                buildTravelerFallback(ent)
            case "traveler":
                ent.authoredPosition = Vec3(at.x, stationGround(at.x, at.y), at.y)
                buildTravelerFallback(ent)
            default:
                ent.authoredPosition = authoredBasePosition(raw)
            }

            finishPlacement24(ent,raw,at,off,yawRad)
        }

        // Compute world transforms for hierarchy
        updateWorldTransforms()

        // Attach an optional project mannequin if player/traveler exists
        if courier24 == nil, let trav = entities["actor.traveler"] {
            _ = animator.attach(entity: trav)
            updateWorldTransforms()
        } else if courier24 == nil, !playerEntityId.isEmpty, let pl = entities[playerEntityId] {
            let pcfg = pl.raw["player"] as? [String: Any] ?? [:]
            if jsonBool(pcfg["use_mannequin"], true) {
                _ = animator.attach(entity: pl)
                updateWorldTransforms()
            }
        }

        if layout != "blank" {
            creek.configure(doc: doc, entities: entities)
        }
        decoratePhysicsVisuals()
        scatterIslandMeadowIfNeeded()
        addMeadowPatches()
        regionalFlora30()
        updateWorldTransforms()
        assignShadingClasses()
        contact.configure(doc: doc)
        updateCameras()
        sampleTime(0.0)
    }

    /// Add iconic Venus visuals for water_volume, fire_source, wind_zone, and Ancient thruster components!
    private func decoratePhysicsVisuals() {
        for ent in entityList {
            let comps = ent.raw["components"] as? [[String: Any]] ?? []
            if comps.isEmpty { continue }
            for comp in comps {
                let ctype = jsonStr(comp["type"])
                switch ctype {
                case "water_volume":
                    let fluidKind = jsonStr(comp["fluid"], "water")
                    let isLava = fluidKind == "lava"
                    let boxB = ent.drawItems.first?.mesh.localBounds
                    let defSize = boxB.map { $0.size * ent.scale } ?? Vec3(10, 4, 10)
                    let sz = comp["size_m"] != nil ? jsonVec3(comp["size_m"], defSize) : defSize
                    let depth = jsonFloat(comp["depth_m"], max(sz.y, 2.0))
                    let waveH = jsonFloat(comp["wave_height_m"], 0.05)
                    let waveWL = max(0.4, jsonFloat(comp["wave_wavelength_m"], 2.4))
                    let waveSpd = jsonFloat(comp["wave_speed_mps"], 1.2)
                    let prim = ent.raw["primitive"] as? [String: Any] ?? [:]
                    let shapeName = jsonStr(prim["shape"], "box")
                    let anchor = jsonStr(prim["anchor"], "bottom")
                    let topLocalY: Float = (shapeName == "plane") ? 0 : ((anchor == "bottom") ? sz.y : (sz.y * 0.5))

                    if isLava {
                        for di in ent.drawItems {
                            di.material.baseColor = Vec4(0.85, 0.22, 0.04, 0.96)
                            di.material.emissionColor = Vec3(1.0, 0.35, 0.06)
                            di.material.emissionEnergy = 1.6
                            di.material.shadingClass = 5
                        }
                    } else {
                        // Build subdivided 36x36 Gerstner wave surface mesh + translucent deep-water volume skirts!
                        let nx = 36, nz = 36
                        var verts: [VertexGPU] = []
                        var inds: [UInt32] = []
                        verts.reserveCapacity((nx + 1) * (nz + 1))
                        inds.reserveCapacity(nx * nz * 6)
                        let hw = sz.x * 0.5, hd = sz.z * 0.5
                        for iz in 0...nz {
                            let v = Float(iz) / Float(nz)
                            let z = lerpf(-hd, hd, v)
                            for ix in 0...nx {
                                let u = Float(ix) / Float(nx)
                                let x = lerpf(-hw, hw, u)
                                verts.append(VertexGPU(
                                    position: Vec3(x, topLocalY, z),
                                    normal: Vec3(0, 1, 0),
                                    uv: Vec2(u, v),
                                    uv2: Vec2(u, v),
                                    color: Vec4(1, 1, 1, 1),
                                    tangent: Vec4(1, 0, 0, 1)
                                ))
                            }
                        }
                        let row = UInt32(nx + 1)
                        for iz in 0..<nz {
                            for ix in 0..<nx {
                                let a = UInt32(iz) * row + UInt32(ix)
                                let b = a + 1
                                let c = a + row
                                let d = c + 1
                                inds.append(contentsOf: [a, c, b, b, c, d])
                            }
                        }
                        var surfMat = MaterialSpec()
                        surfMat.baseColor = fluidKind == "bog" ? Vec4(0.24, 0.28, 0.16, 0.88) : Vec4(0.11, 0.52, 0.62, 0.72)
                        surfMat.roughness = 0.08
                        surfMat.alphaMode = "BLEND"
                        surfMat.doubleSided = true
                        surfMat.motionType = 4
                        surfMat.shadingClass = 6
                        // Encode physical deep-water wave params in uvScale/uvOffset -> DrawUniforms.uvTransform!
                        surfMat.uvScale = Vec2(waveH, waveWL)
                        surfMat.uvOffset = Vec2(waveSpd, depth)

                        let surfItem = DrawItem(entityId: ent.id, pickCode: ent.pickCode, nodeName: "WaterWaveSurface", mesh: MeshData(vertices: verts, indices: inds), material: surfMat)
                        surfItem.castShadow = false

                        // Draw translucent deep-water volume tint safely below deepest wave trough (so troughs never clip!)
                        ent.drawItems.removeAll()
                        let clearBelow = max(0.22, waveH * 1.35 + 0.14)
                        if depth > clearBelow + 0.25 {
                            let bodyH = depth - clearBelow
                            var bodyMat = MaterialSpec()
                            let depthT = clampf(depth / 10.0, 0.0, 1.0)
                            bodyMat.baseColor = fluidKind == "bog"
                                ? Vec4(0.16, 0.20, 0.10, 0.55)
                                : Vec4(lerpf(0.06, 0.02, depthT), lerpf(0.36, 0.15, depthT), lerpf(0.54, 0.42, depthT), 0.36)
                            bodyMat.roughness = 0.25
                            bodyMat.alphaMode = "BLEND"
                            bodyMat.doubleSided = true
                            bodyMat.shadingClass = 0
                            let bodyItem = DrawItem(
                                entityId: ent.id, pickCode: ent.pickCode, nodeName: "WaterVolumeBody",
                                mesh: MeshBuilder.box(Vec3(sz.x - 0.04, bodyH, sz.z - 0.04)),
                                material: bodyMat,
                                localTransform: Mat4.translation(Vec3(0, topLocalY - clearBelow - bodyH * 0.5, 0))
                            )
                            bodyItem.castShadow = false
                            ent.drawItems.append(bodyItem)
                        }
                        ent.drawItems.append(surfItem)
                    }

                case "fire_source":
                    if jsonBool(comp["active"], true) {
                        var coreMat = MaterialSpec()
                        coreMat.baseColor = parseHexColorLinear("#FFF2A8")
                        coreMat.emissionColor = parseHexColorLinear("#FFCF4A").xyz_vec3
                        coreMat.emissionEnergy = 2.8
                        coreMat.shadingClass = 5
                        var outerMat = MaterialSpec()
                        outerMat.baseColor = parseHexColorLinear("#FF6A1A")
                        outerMat.emissionColor = parseHexColorLinear("#FF5A14").xyz_vec3
                        outerMat.emissionEnergy = 2.1
                        outerMat.shadingClass = 5
                        let b = ent.drawItems.first?.mesh.localBounds
                        let topY = (b?.isValid == true ? b!.max.y : 0.35)
                        let f1 = DrawItem(entityId: ent.id, pickCode: ent.pickCode, nodeName: "FireFlame", mesh: MeshBuilder.cylinder(bottomRadius: 0.28, topRadius: 0.02, height: 0.85, sides: 8), material: outerMat, localTransform: Mat4.translation(Vec3(0, topY + 0.38, 0)))
                        let f2 = DrawItem(entityId: ent.id, pickCode: ent.pickCode, nodeName: "FireFlame", mesh: MeshBuilder.cylinder(bottomRadius: 0.15, topRadius: 0.01, height: 0.62, sides: 7), material: coreMat, localTransform: Mat4.translation(Vec3(0, topY + 0.32, 0)))
                        f1.castShadow = false; f2.castShadow = false
                        ent.drawItems.append(f1)
                        ent.drawItems.append(f2)
                        ent.lights.append(LightItem(entityId: ent.id, isSpot: false, color: parseHexColorLinear("#FF9436").xyz_vec3, energy: 3.2, range: 9.0, spotAngleDeg: 45, localPosition: Vec3(0, topY + 0.65, 0), visible: true))
                    }

                case "wind_zone":
                    if jsonBool(comp["active"], true) && jsonBool(comp["show_visual"], true) {
                        let mode = jsonStr(comp["mode"], "updraft")
                        let r = clampf(jsonFloat(comp["radius_m"], 4.0), 0.6, 8.0)
                        let h = clampf(jsonFloat(comp["height_m"], 12.0), 2.0, 22.0)
                        var wispMat = MaterialSpec()
                        wispMat.baseColor = Vec4(0.74, 0.96, 0.98, 0.32)
                        wispMat.emissionColor = Vec3(0.55, 0.92, 0.96)
                        wispMat.emissionEnergy = 0.55
                        wispMat.alphaMode = "BLEND"
                        wispMat.doubleSided = true
                        wispMat.shadingClass = 5
                        if mode == "updraft" || mode == "vortex" {
                            // Gossamer Venus rising cyan wind ribbons in gentle spiral
                            for k in 0..<5 {
                                let ang = Float(k) * (TAU_F / 5.0)
                                let rr = r * (0.42 + 0.14 * Float(k % 2))
                                let y0 = (Float(k) + 0.5) * (h * 0.18)
                                let ribbon = DrawItem(
                                    entityId: ent.id, pickCode: ent.pickCode, nodeName: "WindWisp",
                                    mesh: MeshBuilder.box(Vec3(0.045, min(2.4, h * 0.22), 0.045)),
                                    material: wispMat,
                                    localTransform: Mat4.translation(Vec3(cosf(ang) * rr, y0, sinf(ang) * rr)) * Mat4.rotationZ(0.08 * sinf(ang))
                                )
                                ribbon.castShadow = false
                                ent.drawItems.append(ribbon)
                            }
                        }
                    }

                case "combatant":
                    if ent.kind == "primitive" {
                        let role = jsonStr(comp["role"], "dummy")
                        let b = ent.drawItems.first?.mesh.localBounds
                        let totalH = clampf((b?.isValid == true ? b!.size.y : 1.8), 1.1, 3.2)
                        let baseR = clampf((b?.isValid == true ? max(b!.size.x, b!.size.z) * 0.5 : 0.45), 0.28, 0.85)
                        ent.drawItems.removeAll()

                        func makeMat(_ hex: String, rough: Float = 0.68, metal: Float = 0.0, emitHex: String? = nil, emitEnergy: Float = 0.0, cls: UInt32 = 1) -> MaterialSpec {
                            var m = MaterialSpec()
                            m.baseColor = parseHexColorLinear(hex)
                            m.roughness = rough
                            m.metallic = metal
                            if let eh = emitHex {
                                m.emissionColor = parseHexColorLinear(eh).xyz_vec3
                                m.emissionEnergy = emitEnergy
                            }
                            m.shadingClass = cls
                            return m
                        }
                        func appendPart(_ name: String, _ mesh: MeshData, _ mat: MaterialSpec, _ xf: Mat4) {
                            ent.drawItems.append(DrawItem(entityId: ent.id, pickCode: ent.pickCode, nodeName: name, mesh: mesh, material: mat, localTransform: xf))
                        }

                        if role == "dummy" {
                            // Stylized Wooden Dojo Knight / Scarecrow Practice Post
                            let woodMat = makeMat("#7A5638", rough: 0.82)
                            let darkWood = makeMat("#543A24", rough: 0.86)
                            let strawMat = makeMat("#D4B672", rough: 0.90)
                            let ironMat  = makeMat("#3D434B", rough: 0.42, metal: 0.65)
                            let redMat   = makeMat("#B83B32", rough: 0.62)
                            let creamMat = makeMat("#EFE4CE", rough: 0.72)

                            // Stone plinth & timber post
                            appendPart("DummyPlinth", MeshBuilder.cylinder(bottomRadius: baseR * 0.92, topRadius: baseR * 0.78, height: 0.16, sides: 10), makeMat("#7E817A", rough: 0.88), Mat4.translation(Vec3(0, 0.08, 0)))
                            appendPart("DummyPost", MeshBuilder.cylinder(bottomRadius: 0.09, topRadius: 0.075, height: totalH * 0.88, sides: 8), darkWood, Mat4.translation(Vec3(0, totalH * 0.44, 0)))
                            // Bundled straw torso + iron bands
                            appendPart("DummyTorso", MeshBuilder.cylinder(bottomRadius: baseR * 0.68, topRadius: baseR * 0.60, height: totalH * 0.44, sides: 12), strawMat, Mat4.translation(Vec3(0, totalH * 0.56, 0)))
                            appendPart("DummyBand1", MeshBuilder.cylinder(bottomRadius: baseR * 0.71, topRadius: baseR * 0.71, height: 0.055, sides: 12), ironMat, Mat4.translation(Vec3(0, totalH * 0.43, 0)))
                            appendPart("DummyBand2", MeshBuilder.cylinder(bottomRadius: baseR * 0.66, topRadius: baseR * 0.66, height: 0.055, sides: 12), ironMat, Mat4.translation(Vec3(0, totalH * 0.67, 0)))
                            // Crossbar timber arms
                            appendPart("DummyArms", MeshBuilder.box(Vec3(baseR * 2.75, 0.10, 0.10)), woodMat, Mat4.translation(Vec3(0, totalH * 0.66, 0)))
                            // Painted target shield on chest
                            appendPart("DummyTargetOuter", MeshBuilder.cylinder(bottomRadius: baseR * 0.46, topRadius: baseR * 0.46, height: 0.05, sides: 12), redMat, Mat4.translation(Vec3(0, totalH * 0.56, baseR * 0.68)) * Mat4.rotationX(PI_F * 0.5))
                            appendPart("DummyTargetInner", MeshBuilder.cylinder(bottomRadius: baseR * 0.24, topRadius: baseR * 0.24, height: 0.06, sides: 12), creamMat, Mat4.translation(Vec3(0, totalH * 0.56, baseR * 0.69)) * Mat4.rotationX(PI_F * 0.5))
                            // Head & woven conical kasa hat
                            appendPart("DummyHead", MeshBuilder.sphere(radius: baseR * 0.42, segments: 12, rings: 8), strawMat, Mat4.translation(Vec3(0, totalH * 0.87, 0)))
                            appendPart("DummyHat", MeshBuilder.cylinder(bottomRadius: baseR * 0.88, topRadius: 0.04, height: 0.28, sides: 12), makeMat("#BC9450", rough: 0.85), Mat4.translation(Vec3(0, totalH * 1.04, 0)))
                        } else {
                            // Stylized Ancient Ancient Shrine Construct / Sentinel Guardian!
                            let isCrimson = ent.id.contains("sentinel") || ent.id.contains("raider") || ent.id.contains("crimson") || jsonBool(comp["patrol"], false)
                            let glowHex = isCrimson ? "#FF5442" : "#38F2D6"
                            let stoneArmor = makeMat("#3D4950", rough: 0.62, metal: 0.22)
                            let darkCore   = makeMat("#262E34", rough: 0.55, metal: 0.35)
                            let goldTrim   = makeMat("#CFA654", rough: 0.34, metal: 0.68)
                            let glowMat    = makeMat(glowHex, rough: 0.22, metal: 0.0, emitHex: glowHex, emitEnergy: 2.8, cls: 5)

                            // Hovering/planted carved stone base & lower greaves
                            appendPart("ConstructBase", MeshBuilder.cylinder(bottomRadius: baseR * 0.82, topRadius: baseR * 0.56, height: totalH * 0.28, sides: 8), darkCore, Mat4.translation(Vec3(0, totalH * 0.14, 0)))
                            appendPart("ConstructWaistRing", MeshBuilder.cylinder(bottomRadius: baseR * 0.64, topRadius: baseR * 0.64, height: 0.07, sides: 10), goldTrim, Mat4.translation(Vec3(0, totalH * 0.32, 0)))
                            // Sculpted armored torso + glowing core rune
                            appendPart("ConstructTorso", MeshBuilder.cylinder(bottomRadius: baseR * 0.58, topRadius: baseR * 0.84, height: totalH * 0.36, sides: 8), stoneArmor, Mat4.translation(Vec3(0, totalH * 0.52, 0)))
                            appendPart("ConstructCore", MeshBuilder.cylinder(bottomRadius: baseR * 0.30, topRadius: baseR * 0.30, height: 0.08, sides: 10), glowMat, Mat4.translation(Vec3(0, totalH * 0.54, baseR * 0.72)) * Mat4.rotationX(PI_F * 0.5))
                            // Layered gold pauldrons
                            for side in [Float(-1), Float(1)] {
                                appendPart("ConstructPauldron", MeshBuilder.box(Vec3(baseR * 0.64, 0.24, baseR * 0.84)), goldTrim, Mat4.translation(Vec3(side * baseR * 0.96, totalH * 0.68, 0)) * Mat4.rotationZ(-side * 0.28))
                                appendPart("ConstructArm", MeshBuilder.cylinder(bottomRadius: 0.11, topRadius: 0.14, height: totalH * 0.32, sides: 8), stoneArmor, Mat4.translation(Vec3(side * baseR * 1.04, totalH * 0.48, 0.08)) * Mat4.rotationX(-0.22))
                            }
                            // Ancient energy blade (right) + hexagonal buckler (left)
                            appendPart("ConstructBlade", MeshBuilder.box(Vec3(0.08, 0.08, totalH * 0.56)), glowMat, Mat4.translation(Vec3(baseR * 1.06, totalH * 0.38, totalH * 0.34)) * Mat4.rotationX(0.18))
                            appendPart("ConstructShield", MeshBuilder.cylinder(bottomRadius: baseR * 0.52, topRadius: baseR * 0.46, height: 0.07, sides: 6), goldTrim, Mat4.translation(Vec3(-baseR * 1.08, totalH * 0.46, baseR * 0.44)) * Mat4.rotationX(PI_F * 0.45))
                            // Crested Construct helm + glowing cyclops visor
                            appendPart("ConstructHelm", MeshBuilder.cylinder(bottomRadius: baseR * 0.56, topRadius: baseR * 0.22, height: totalH * 0.28, sides: 8), stoneArmor, Mat4.translation(Vec3(0, totalH * 0.84, 0)))
                            appendPart("ConstructCrest", MeshBuilder.box(Vec3(0.08, totalH * 0.22, baseR * 0.82)), goldTrim, Mat4.translation(Vec3(0, totalH * 0.96, -0.04)))
                            appendPart("ConstructEye", MeshBuilder.sphere(radius: baseR * 0.22, segments: 10, rings: 8), glowMat, Mat4.translation(Vec3(0, totalH * 0.81, baseR * 0.42)))
                            // Floating ancient hollow golden halo ring behind back (12 arched segments)
                            let haloR = baseR * 0.86
                            let haloY = totalH * 0.82
                            let haloZ = -baseR * 0.56
                            for seg in 0..<12 {
                                let ang = Float(seg) * (TAU_F / 12.0)
                                let segX = cosf(ang) * haloR
                                let segY = haloY + sinf(ang) * haloR
                                appendPart(
                                    "ConstructHalo",
                                    MeshBuilder.box(Vec3(0.065, haloR * 0.56, 0.055)),
                                    goldTrim,
                                    Mat4.translation(Vec3(segX, segY, haloZ)) * Mat4.rotationZ(ang)
                                )
                            }
                            ent.lights.append(LightItem(entityId: ent.id, isSpot: false, color: parseHexColorLinear(glowHex).xyz_vec3, energy: 2.2, range: 6.0, spotAngleDeg: 45, localPosition: Vec3(0, totalH * 0.82, baseR * 0.5), visible: true))
                        }
                    }

                case "thruster":
                    let tKind = jsonStr(comp["kind"], "fan")
                    if tKind == "fan" || tKind == "rocket" || tKind == "balloon" {
                        var alloyMat = MaterialSpec()
                        let hex = tKind == "rocket" ? "#FF9238" : "#34F0C2"
                        alloyMat.baseColor = parseHexColorLinear(hex)
                        alloyMat.emissionColor = parseHexColorLinear(hex).xyz_vec3
                        alloyMat.emissionEnergy = 1.65
                        alloyMat.shadingClass = 5
                        let b = ent.drawItems.first?.mesh.localBounds
                        let sz = (b?.isValid == true) ? b!.size : Vec3(0.6, 0.6, 0.6)
                        let c = (b?.isValid == true) ? (ent.drawItems[0].localTransform.translationVec + b!.center) : Vec3(0, 0.3, 0)
                        let ring = DrawItem(
                            entityId: ent.id, pickCode: ent.pickCode, nodeName: "AncientGlow",
                            mesh: MeshBuilder.cylinder(bottomRadius: max(0.18, min(sz.x, sz.z) * 0.42), topRadius: max(0.16, min(sz.x, sz.z) * 0.38), height: 0.08, sides: 12),
                            material: alloyMat,
                            localTransform: Mat4.translation(c + Vec3(0, sz.y * 0.32, 0))
                        )
                        ring.castShadow = false
                        ent.drawItems.append(ring)
                    }

                default: break
                }
            }
        }
    }

    /// Tag every DrawItem with its semantic Venus shading class (world, character, foliage, cloth, terrain, emissive).
    private func assignShadingClasses(_ subset:[SceneEntity]?=nil) {
        for ent in subset ?? entityList {
            for di in ent.drawItems {
                if di.material.shadingClass == 6 { continue } // Preserve translucent Venus water_volume class
                if di.material.isBeaconGlass || di.material.isLampGlass || di.material.emissionEnergy > 0.25 {
                    di.material.shadingClass = 5
                    continue
                }
                switch ent.kind {
                case "traveler", "player":
                    di.material.shadingClass = 1 // Crisp Venus toon_1114 character cel-shading + strong rim
                case "grass":
                    di.material.shadingClass = 2 // Backlit grass / foliage translucency + upward normal blend
                case "pine", "broadleaf":
                    if di.material.surfaceKind == 7 {
                        di.material.shadingClass = 0
                    } else if di.material.alphaMode == "MASK" || di.material.doubleSided || di.material.surfaceKind == 3
                                || di.nodeName.lowercased().contains("leaf") || di.nodeName.lowercased().contains("bush") {
                        di.material.shadingClass = 2
                    } else {
                        di.material.shadingClass = 0
                    }
                case "sails", "pennant":
                    di.material.shadingClass = (di.material.surfaceKind == 7) ? 0 : 3 // Backlit translucent cloth
                case "terrain", "blank_ground", "trail", "path", "rock", "ridge":
                    di.material.shadingClass = (di.nodeName == "Treeline" || di.nodeName == "IslandMeadowGrass" || di.nodeName == "IslandMeadowFlowers") ? 2 : 4
                case "library":
                    let isVeg = ent.tags.contains("vegetation") || ent.id.lowercased().contains("tree") || ent.id.lowercased().contains("bush")
                    if isVeg && (di.material.alphaMode == "MASK" || di.material.doubleSided) {
                        di.material.shadingClass = 2
                    } else {
                        di.material.shadingClass = 0
                    }
                default:
                    if ent.tags.contains("npc") || ent.id.hasPrefix("npc.") || ent.id.hasPrefix("actor.")
                        || di.nodeName.hasPrefix("Dummy") || di.nodeName.hasPrefix("Construct") {
                        di.material.shadingClass = 1
                    } else {
                        di.material.shadingClass = 0
                    }
                }
            }
        }
    }

    private func terrainHeight(_ x: Float, _ z: Float) -> Float {
        for tile in terrainTiles {
            let dx = x - tile.center.x, dz = z - tile.center.z
            if terrainTiles.count == 1 || (abs(dx) <= tile.half.x && abs(dz) <= tile.half.y) {
                return tile.program.sample(dx,dz) + tile.center.y
            }
        }
        return 0
    }

    func surfaceHeight(_ x: Float, _ z: Float) -> Float {
        if layout != "blank" { return stationGround(x, z) }
        if terrainTiles.count <= 1 { return terrainHeight(x,z) }
        // Match the a-c-b / b-c-d triangles used for physical ray casts.
        // Shared vertices are sampled from a single deterministic owner.
        for tile in terrainTiles {
            let dx = x - tile.center.x, dz = z - tile.center.z
            if abs(dx) > tile.half.x || abs(dz) > tile.half.y { continue }
            if tile.spec["stamps"] == nil && tile.spec["base_y_m"] == nil { return tile.center.y }
            let n = Float(max(8, min(jsonInt(tile.spec["resolution"],80),160)))
            let sx = 2 * tile.half.x / n, sz = 2 * tile.half.y / n
            let u = (dx + tile.half.x) / sx, v = (dz + tile.half.y) / sz
            let i = min(floorf(u), n-1), j = min(floorf(v), n-1)
            let a = u-i, b = v-j
            let px = tile.center.x - tile.half.x + i*sx
            let pz = tile.center.z - tile.half.y + j*sz
            if a+b <= 1 {
                return (1-a-b)*terrainHeight(px,pz) + a*terrainHeight(px+sx,pz) + b*terrainHeight(px,pz+sz)
            }
            return (a+b-1)*terrainHeight(px+sx,pz+sz) + (1-b)*terrainHeight(px+sx,pz) + (1-a)*terrainHeight(px,pz+sz)
        }
        return 0
    }

    private func authoredBasePosition(_ raw: [String: Any], defaultYOffset: Float = 0.0) -> Vec3 {
        let at = jsonVec2(raw["at"])
        if let ay = raw["at_y"], !(ay is NSNull) { return Vec3(at.x, jsonFloat(ay), at.y) }
        if raw["parent"] is String { return Vec3(at.x, defaultYOffset, at.y) }
        return Vec3(at.x, surfaceHeight(at.x, at.y) + defaultYOffset, at.y)
    }

    private func finishPlacement24(_ ent:SceneEntity,_ raw:[String:Any],_ at:Vec2,_ off:Vec3,_ yawRad:Float) {
            if ent.parentId != nil {
                ent.position = Vec3(at.x, jsonFloat(raw["at_y"], 0), at.y) + off
            } else {
                ent.position = ent.authoredPosition + off
            }
            if let rdeg = raw["rotation_deg"] as? [Any], rdeg.count >= 3 {
                ent.rotationRad = Vec3(deg2rad(jsonFloat(rdeg[0])), deg2rad(jsonFloat(rdeg[1])), deg2rad(jsonFloat(rdeg[2])))
            } else {
                ent.rotationRad = Vec3(0, yawRad, 0)
            }
            ent.scale = jsonVec3(raw["scale"], Vec3(1, 1, 1))
            applyLibrarySurfaceIfAny(ent)
    }

    func makePage24(_ rows:[[String:Any]]) -> [SceneEntity] {
        let built=rows.map { raw -> SceneEntity in
            let ent=SceneEntity(raw:raw)
            ent.authoredPosition=authoredBasePosition(raw)
            if ent.kind=="library" {buildLibraryInstance(ent)} else {buildPrimitive(ent)}
            finishPlacement24(ent,raw,jsonVec2(raw["at"]),jsonVec3(raw["offset_m"]),deg2rad(jsonFloat(raw["yaw"])))
            ent.worldTransform=ent.localTransform
            for di in ent.drawItems {di.worldTransform=ent.worldTransform * di.localTransform}
            return ent
        }
        assignShadingClasses(built)
        return built
    }

    func updateWorldTransforms() {
        cachedIndex = nil
        // Parent order is not significant in a JSON scene. Walk iteratively so a
        // long authored chain cannot exhaust the stack; break corrupt cycles.
        var computed = Set<String>()
        var path: [SceneEntity] = []
        var pending = Set<String>()
        let dirty=stream.cells.isEmpty ? entityList : stream.live
        for ent in dirty where !computed.contains(ent.id) {
            var cursor = ent
            while !computed.contains(cursor.id) {
                pending.insert(cursor.id)
                path.append(cursor)
                guard let pid = cursor.parentId, let parent = entities[pid] else { break }
                if pending.contains(pid) {
                    cursor.parentId = nil
                    fputs("Venus: ignored circular parent on \(cursor.id)\n", stderr)
                    break
                }
                cursor = parent
            }
            while let current = path.popLast() {
                let local = current.localTransform
                if let pid = current.parentId, let parent = entities[pid] {
                    current.worldTransform = parent.worldTransform * local
                } else {
                    current.worldTransform = local
                }
                for di in current.drawItems {
                    di.worldTransform = current.worldTransform * di.localTransform
                }
                pending.remove(current.id)
                computed.insert(current.id)
            }
        }
    }

    func isVisibleInTree(_ ent: SceneEntity) -> Bool {
        var cur: SceneEntity? = ent
        while let c = cur {
            if !c.visible { return false }
            cur = c.parentId.flatMap { entities[$0] }
        }
        return true
    }

    func isAncestor(_ aId: String, of bId: String) -> Bool {
        var cur = entities[bId]?.parentId
        while let c = cur {
            if c == aId { return true }
            cur = entities[c]?.parentId
        }
        return false
    }

    func entityWorldAABB(_ ent: SceneEntity) -> AABB {
        var box = AABB.empty
        for di in ent.drawItems where di.visible {
            if di.instances.isEmpty {
                box.merge(di.worldBounds())
            } else {
                for inst in di.instances {
                    box.merge(di.mesh.localBounds.transformed(di.worldTransform * inst))
                }
            }
        }
        return box
    }

    func sampleTime(_ seconds: Float) {
        wind.sample(seconds)
        rain.sample(seconds)
        contact.sample(wood: rain.wood, mud: rain.mud)
        creek.timeS = seconds
        var env = doc["environment"] as? [String: Any] ?? [:]
        if let day=doc["day_seconds"],jsonFloat(day)>60 {
            env["time_of_day_hours"]=fposmod(jsonFloat(env["time_of_day_hours"],12)+24*seconds/jsonFloat(day),24)
        }
        lighting.apply(settings: env, rainRate: (layout != "blank" || doc["world_id"] != nil) ? rain.rate : 0, rainPalettes: rain.palettes)
        // Update wetness on wettable draw items
        for ent in entityList {
            for di in ent.drawItems where di.material.wettable != 0 {
                di.material.wetness = di.material.wettable == 1 ? rain.wood : rain.mud
            }
        }
        // Rotate windmill blades around rotor hub pivot
        if !towerRotorItems.isEmpty, let sailsEnt = entities["tower.sails"] {
            for (di, pivot, rel) in towerRotorItems {
                let axis = simd_normalize(sailsEnt.worldTransform.transformDir(Vec3(pivot.columns.2.x, pivot.columns.2.y, pivot.columns.2.z)))
                let along = simd_dot(Vec3(wind.direction.x, 0, wind.direction.y), axis)
                di.localTransform = pivot * Mat4.rotationZ(-wind.windRunM * along * 0.09) * rel
                di.worldTransform = sailsEnt.worldTransform * di.localTransform
            }
        }
    }

    func setLampLit(_ on: Bool) {
        beaconOn = on
        for ent in entityList {
            for di in ent.drawItems where di.material.isBeaconGlass || di.material.isLampGlass {
                di.material.emissionColor = parseHexColorLinear("#FFBD69").xyz_vec3
                di.material.emissionEnergy = on ? (di.material.emissionKey != nil ? 4.0 : 2.1) : 0.0
            }
            for i in 0..<ent.lights.count {
                if ent.kind == "tower" || ent.kind == "lamp" {
                    ent.lights[i].visible = on
                }
            }
        }
    }

    private func updateCameras() {
        cameras.removeAll()
        for raw in (doc["cameras"] as? [[String: Any]] ?? []) {
            cameras.append(CameraSpec(
                id: jsonStr(raw["id"]),
                name: jsonStr(raw["name"]),
                position: jsonVec3(raw["position"]),
                target: jsonVec3(raw["target"]),
                fov: jsonFloat(raw["fov"], 50.0)
            ))
        }
        if let bridge = entities["bridge.deck"] {
            let off = bridge.position - bridge.authoredPosition
            for key in ["bridge_camera", "waterline_camera", "raft_camera", "sail_camera", "station_camera"] {
                guard let preset = creek.profile[key] as? [String: Any] else { continue }
                let cid = jsonStr(preset["id"])
                if !cameras.contains(where: { $0.id == cid }) {
                    cameras.append(CameraSpec(
                        id: cid,
                        name: jsonStr(preset["name"], cid),
                        position: jsonVec3(preset["position"]) + off,
                        target: jsonVec3(preset["target"]) + off,
                        fov: jsonFloat(preset["fov"], 48.0)
                    ))
                }
            }
        }
    }

    func resolveCameraSpec(cameraId: String, viewSpec: [String: Any]) -> (spec: CameraSpec?, error: [String: Any]?) {
        if viewSpec.isEmpty {
            if let found = cameras.first(where: { $0.id == cameraId }) { return (found, nil) }
            return (nil, ["error": "camera_missing", "camera": cameraId])
        }
        let fov = jsonFloat(viewSpec["fov"], 48.0)
        if viewSpec["position"] != nil && viewSpec["target"] != nil {
            let spec = CameraSpec(
                id: jsonStr(viewSpec["id"], "camera.adhoc"),
                name: jsonStr(viewSpec["name"], V("Free Camera")),
                position: jsonVec3(viewSpec["position"]),
                target: jsonVec3(viewSpec["target"]),
                fov: fov
            )
            return (spec, nil)
        }
        let preset = jsonStr(viewSpec["preset"])
        var center = Vec3.zero
        var radius: Float = 2.0
        var hasFocus = false
        if let focus = viewSpec["focus"] {
            if let fid = focus as? String {
                guard let ent = entities[fid] else { return (nil, ["error": "focus_missing", "focus": fid]) }
                let box = entityWorldAABB(ent)
                if box.isValid {
                    center = box.center
                    radius = max(0.45, simd_length(box.size) * 0.5)
                } else {
                    center = ent.worldTransform.translationVec
                    radius = 1.5
                }
                hasFocus = true
            } else if let arr = focus as? [Any], arr.count == 3 {
                center = jsonVec3(arr)
                radius = 2.0
                hasFocus = true
            }
        }
        if !hasFocus {
            var sceneBox = AABB.empty
            let skipKinds: Set<String> = ["ridge", "terrain", "blank_ground", "water", "light"]
            for ent in entityList where !skipKinds.contains(ent.kind) {
                sceneBox.merge(entityWorldAABB(ent))
            }
            if sceneBox.isValid {
                center = sceneBox.center
                radius = max(2.5, simd_length(sceneBox.size) * 0.5)
            } else {
                center = Vec3(0, 0.8, 0)
                radius = 5.0
            }
        }
        if let off = viewSpec["target_offset_m"] { center += jsonVec3(off) }
        let presets: [String: (Float, Float)] = [
            "front": (0, 15), "back": (180, 15), "right": (90, 15), "left": (-90, 15),
            "top_down": (0, 82), "iso": (42, 30), "overview": (35, 36),
        ]
        let def = presets[preset] ?? (35, 22)
        let az = deg2rad(jsonFloat(viewSpec["azimuth_deg"], def.0))
        let el = deg2rad(clampf(jsonFloat(viewSpec["elevation_deg"], def.1), -85, 85))
        let dist: Float
        if viewSpec["distance_m"] != nil {
            dist = jsonFloat(viewSpec["distance_m"], 6.0)
        } else {
            let halfFov = deg2rad(clampf(fov, 15, 120) * 0.42)
            dist = clampf((radius / max(sinf(halfFov), 0.15)) * 1.18, 1.35, 165.0)
        }
        let dir = Vec3(sinf(az) * cosf(el), sinf(el), cosf(az) * cosf(el))
        let spec = CameraSpec(
            id: jsonStr(viewSpec["id"], "camera.adhoc"),
            name: jsonStr(viewSpec["name"], preset.isEmpty ? V("Free Camera") : preset),
            position: center + dir * dist,
            target: center,
            fov: fov
        )
        return (spec, nil)
    }

    // ========================================================================
    // Entity Builders
    // ========================================================================

    private func fieldMat(for ent: SceneEntity, shade: Float = 1.0, fixed: String = "", motion: Int = 0) -> MaterialSpec {
        let mdict = ent.raw["material"] as? [String: Any] ?? [:]
        let hex = fixed.isEmpty ? jsonStr(mdict["base_color"], "#C8C4B8") : fixed
        var m = MaterialSpec()
        m.baseColor = parseHexColorLinear(hex, shade: shade)
        m.roughness = jsonFloat(mdict["roughness"], 0.85)
        m.doubleSided = true
        let isGlass = (ent.kind == "tower" && fixed == "#514F49") || (ent.kind == "lamp" && fixed.isEmpty)
        if motion == 3 {
            m.isWater = true
            m.motionType = 3
        } else if isGlass {
            m.isFieldShader = false
            m.isBeaconGlass = ent.kind == "tower"
            m.isLampGlass = ent.kind == "lamp"
        } else {
            m.isFieldShader = true
            m.motionType = motion
            m.surfaceKind = surfaceKind(ent, fixed: fixed)
            if ["bridge", "rails", "trail"].contains(ent.kind) {
                m.wettable = ent.kind == "trail" ? 2 : 1
            }
        }
        return m
    }

    private func surfaceKind(_ ent: SceneEntity, fixed: String) -> Int {
        switch ent.kind {
        case "terrain": return 1
        case "blank_ground": return ent.raw["terrain"] != nil ? 1 : 0
        case "grass": return 2
        case "broadleaf", "pine": return fixed.isEmpty ? 3 : 7
        case "ridge": return fixed.isEmpty ? 4 : 3
        case "trail", "path": return 6
        case "bridge", "rails", "sign": return 7
        case "tower_roof": return 8
        case "sails": return fixed.isEmpty ? 9 : 7
        case "pennant": return fixed.isEmpty ? 10 : 7
        case "traveler", "player": return 11
        case "tower", "rock": return 12
        default: return 0
        }
    }

    func addPiece(_ ent: SceneEntity, _ mesh: MeshData, pos: Vec3 = .zero, rot: Mat4 = .identity, scale: Vec3 = Vec3(1, 1, 1), shade: Float = 1.0, fixed: String = "", motion: Int = 0, castShadow: Bool = true) {
        let di = DrawItem(entityId: ent.id, pickCode: ent.pickCode, mesh: mesh, material: fieldMat(for: ent, shade: shade, fixed: fixed, motion: motion), localTransform: Mat4.translation(pos) * rot * Mat4.scale(scale))
        di.castShadow = castShadow
        ent.drawItems.append(di)
    }

    private func addBeam(_ ent: SceneEntity, _ a: Vec3, _ b: Vec3, width: Float, shade: Float = 1.0, fixed: String = "") {
        let len = simd_distance(a, b)
        let dir = len > 1e-5 ? (b - a) / len : Vec3(0, 1, 0)
        let q = quatFromTo(Vec3(0, 1, 0), dir)
        addPiece(ent, MeshBuilder.box(Vec3(width, len, width)), pos: (a + b) * 0.5, rot: Mat4(q), shade: shade, fixed: fixed)
    }

    private func buildBlankGround(_ ent: SceneEntity) {
        if let spec = ent.raw["terrain"] as? [String: Any], !spec.isEmpty {
            var mesh = TerrainMath.buildMesh(spec)
            if terrainTiles.count > 1, let tile = terrainTiles.first(where: { $0.id == ent.id }) {
                let res = max(8, min(jsonInt(spec["resolution"], 80), 160))
                // All cells sample the same world-space height/normal at
                // seams, including shared corner vertices and collision BVHs.
                for i in mesh.vertices.indices {
                    let column = i % (res+1), row = i / (res+1)
                    if column > 0 && column < res && row > 0 && row < res { continue }
                    let p = mesh.vertices[i].position + tile.center
                    mesh.vertices[i].position.y = terrainHeight(p.x, p.z) - tile.center.y
                    let dx = terrainHeight(p.x-0.35,p.z)-terrainHeight(p.x+0.35,p.z)
                    let dz = terrainHeight(p.x,p.z-0.35)-terrainHeight(p.x,p.z+0.35)
                    mesh.vertices[i].normal = simd_normalize(Vec3(dx,0.7,dz))
                }
                mesh = MeshData(vertices: mesh.vertices, indices: mesh.indices)
            }
            addPiece(ent, mesh)
            if let di = ent.drawItems.last, mesh.localBounds.isValid, (mesh.localBounds.max.y - mesh.localBounds.min.y) > 4.5 {
                // Multi-elevation open-world sculpted island: enable per-pixel Venus biome terrain (sand/meadow/stratified cliff/alpine snow)!
                di.material.surfaceKind = 13
                di.material.uvScale = Vec2(jsonFloat(spec["water_level_m"], -0.35), jsonFloat(spec["snow_line_m"], 12.6))
            }
            ent.colliders.append(ColliderShape(entityId: ent.id, localTransform: .identity, kind: .trimesh(MeshBVH(mesh: mesh))))
        } else {
            addPiece(ent, MeshBuilder.plane(width: 80, depth: 80))
            ent.colliders.append(ColliderShape(entityId: ent.id, localTransform: Mat4.translation(Vec3(0, -0.08, 0)), kind: .box(halfExtents: Vec3(40, 0.08, 40))))
        }
    }

    /// Scatter wind-swaying Venus meadow grass & wildflowers over lush sculpted island hills!
    private func addMeadowPatches() {
        let patches=entityList.filter{$0.raw["meadow"] != nil}
        if patches.isEmpty {return}
        let meshes=[MeshBuilder.meadowTuft(flowers:false),MeshBuilder.meadowTuft(flowers:true)]
        for ground in patches {
            guard let rows=ground.raw["meadow"] as? [[NSNumber]] else {continue}
            var groups=[SIMD3<Int>:[Mat4]]()
            for row in rows.prefix(40000) where row.count==6 {
                let p=Vec3(row[0].floatValue,row[1].floatValue,row[2].floatValue)
                if !p.x.isFinite || !p.y.isFinite || !p.z.isFinite || simd_length(p)>5000 {continue}
                let key=SIMD3(Int(floorf(p.x/16)),Int(floorf(p.z/16)),row[5].boolValue ? 1 : 0)
                let m=Mat4.translation(p) * Mat4.rotationY(row[3].floatValue)
                groups[key,default:[]].append(m * Mat4.scale(Vec3(repeating:row[4].floatValue)))
            }
            var mat=fieldMat(for:ground,motion:1)
            mat.surfaceKind=2;mat.shadingClass=2
            for key in groups.keys.sorted(by:{ ($0.x,$0.y,$0.z)<($1.x,$1.y,$1.z) }) {
                let item=DrawItem(entityId:ground.id,pickCode:ground.pickCode,nodeName:"Patch",mesh:meshes[key.z],material:mat)
                item.instances=groups[key] ?? [];item.castShadow=false
                ground.drawItems.append(item)
            }
        }
    }

    // Scatter on the actual collision triangles. Avoid authored paths, steep
    // slopes and the snow line without evaluating thousands of stamp stacks.
    private func regionalFlora30() {
        for ground in entityList where ground.tags.contains("regional_flora") && ground.raw["meadow"]==nil {
            guard let mesh=ground.drawItems.first?.mesh,
                  let spec=ground.raw["terrain"] as? [String:Any] else {continue}
            let snow=jsonFloat(spec["snow_line_m"],24),water=jsonFloat(spec["water_level_m"],-16)
            var paths=[(Vec2,Vec2,Float)]()
            for e in entityList where e.kind=="path" {
                guard let path=e.raw["path"] as? [String:Any] else {continue}
                let points=(path["points_xz"] as? [Any] ?? []).map{jsonVec2($0)}
                for (u,v) in zip(points,points.dropFirst()) {
                    paths.append((u,v-u,jsonFloat(path["width_m"],3)/2+0.23))
                }
            }
            var rng=SeededRNG(seed:Int64(seedValue ^ 0x731B))
            var groups=[[Mat4](),[Mat4]()]
            for i in stride(from:0,to:mesh.indices.count-2,by:3) {
                let a=mesh.vertices[Int(mesh.indices[i])],b=mesh.vertices[Int(mesh.indices[i+1])],c=mesh.vertices[Int(mesh.indices[i+2])]
                if a.normal.y<0.87 || a.position.y>snow-1 || a.position.y<water+0.4 {continue}
                let u=rng.nextFloat(),v=(1-u)*rng.nextFloat()
                let p=a.position*u+b.position*v+c.position*(1-u-v)
                let patch=0.26*sinf(p.x*0.26+p.z*0.13)+0.17*cosf(p.z*0.41)
                if rng.nextFloat()>0.48+patch || abs(p.x)>95 || abs(p.z)>95 {continue}
                let q=Vec2(p.x+ground.position.x,p.z+ground.position.z)
                if paths.contains(where:{ start,ab,radius in
                    let t=clampf(simd_dot(q-start,ab)/max(0.00001,simd_length_squared(ab)),0,1)
                    return simd_length_squared(q-start-ab*t)<radius*radius
                }) {continue}
                let scale=rng.range(0.84,1.6)
                let transform=Mat4.translation(p-Vec3(0,0.025,0))*Mat4.rotationY(rng.nextFloat()*TAU_F)
                groups[patch>0 && rng.nextFloat()<0.23 ? 1 : 0].append(transform*Mat4.scale(Vec3(repeating:scale)))
            }
            var mat=fieldMat(for:ground,motion:1)
            mat.surfaceKind=2;mat.shadingClass=2
            for j in groups.indices where !groups[j].isEmpty {
                let item=DrawItem(entityId:ground.id,pickCode:ground.pickCode,nodeName:"RegionalFlora",
                                  mesh:MeshBuilder.meadowTuft(flowers:j==1),material:mat)
                item.instances=groups[j];item.castShadow=false
                ground.drawItems.append(item)
            }
        }
    }

    private func scatterIslandMeadowIfNeeded() {
        guard layout == "blank", !activeTerrainSpec.isEmpty, let ground = entities["ground"] else { return }
        let sz = jsonVec2(activeTerrainSpec["size_m"], Vec2(80, 80))
        guard let gb = ground.drawItems.first?.mesh.localBounds, gb.isValid else { return }
        let relief = gb.max.y - gb.min.y
        guard (sz.x >= 140 && relief > 6.0) || ground.tags.contains("poetic_meadow") else { return }

        // Gather avoidance footprints: paths, water_volumes, architecture & static buildings
        var pathSegs: [(Vec2, Vec2, Float)] = []
        var avoidCircles: [(Vec2, Float)] = []
        var waterBoxes: [(Vec2, Vec2, Float)] = []
        for ent in entityList {
            if ent.kind == "path", let ps = ent.raw["path"] as? [String: Any], let pts = ps["points_xz"] as? [[Any]], pts.count >= 2 {
                let halfW = jsonFloat(ps["width_m"], 2.4) * 0.5 + 0.85
                for i in 1..<pts.count {
                    pathSegs.append((jsonVec2(pts[i - 1]), jsonVec2(pts[i]), halfW * halfW))
                }
            }
            let comps = ent.raw["components"] as? [[String: Any]] ?? []
            for comp in comps where jsonStr(comp["type"]) == "water_volume" {
                let prim = ent.raw["primitive"] as? [String: Any] ?? [:]
                let wsz = comp["size_m"] != nil ? jsonVec3(comp["size_m"], Vec3(10, 4, 10)) : jsonVec3(prim["size_m"], Vec3(10, 4, 10))
                let c = Vec2(ent.position.x, ent.position.z)
                let top = jsonStr(prim["shape"]) == "plane" ? 0 : (jsonStr(prim["anchor"], "bottom") == "bottom" ? wsz.y : wsz.y * 0.5)
                let crest = ent.position.y + top + jsonFloat(comp["wave_height_m"], 0.05)
                waterBoxes.append((c, Vec2(wsz.x * 0.5 + 1.2, wsz.z * 0.5 + 1.2), crest))
            }
            if ent.kind == "library", let a = ent.raw["asset"] as? [String: Any], jsonStr(a["category"]) == "model" {
                let bounds = entityWorldAABB(ent)
                if bounds.isValid {
                    let radius = 0.5 * max(bounds.size.x, bounds.size.z) + 0.3
                    avoidCircles.append((Vec2(bounds.center.x, bounds.center.z), radius))
                }
            } else if ent.kind == "library", let a = ent.raw["asset"] as? [String: Any], jsonStr(a["category"]) == "architecture" {
                avoidCircles.append((Vec2(ent.position.x, ent.position.z), 7.5))
            }
        }

        let waterY = jsonFloat(activeTerrainSpec["water_level_m"], -0.35)
        let snowY  = jsonFloat(activeTerrainSpec["snow_line_m"], 12.6)
        let hx = sz.x * 0.44, hz = sz.y * 0.44
        let step: Float = max(0.85, min(1.15, sz.x / 220.0))
        let cols = Int(floorf((hx * 2) / step))
        let rows = Int(floorf((hz * 2) / step))
        var rng = SeededRNG(seed: Int64(seedValue ^ 0x5A3F19))
        var plainXF: [Mat4] = []
        var flowerXF: [Mat4] = []
        plainXF.reserveCapacity(14000)
        flowerXF.reserveCapacity(3200)

        for iz in 0..<rows {
            for ix in 0..<cols {
                if plainXF.count + flowerXF.count >= 16500 { break }
                let wx = -hx + (Float(ix) + rng.range(0.06, 0.94)) * step
                let wz = -hz + (Float(iz) + rng.range(0.06, 0.94)) * step
                let y = surfaceHeight(wx, wz)
                if y < waterY + 1.15 || y > snowY - 1.4 { continue }
                let hL = surfaceHeight(wx - 0.6, wz), hR = surfaceHeight(wx + 0.6, wz)
                let hU = surfaceHeight(wx, wz - 0.6), hD = surfaceHeight(wx, wz + 0.6)
                let n = simd_normalize(Vec3((hL - hR) / 1.2, 1.0, (hU - hD) / 1.2))
                if n.y < 0.88 { continue }

                let p = Vec2(wx, wz)
                var blocked = false
                for (wc, wh, crest) in waterBoxes where y <= crest + 0.25 {
                    if abs(p.x - wc.x) < wh.x && abs(p.y - wc.y) < wh.y { blocked = true; break }
                }
                if blocked { continue }
                for (ac, ar) in avoidCircles {
                    if simd_distance_squared(p, ac) < ar * ar { blocked = true; break }
                }
                if blocked { continue }
                for (a, b, r2) in pathSegs {
                    let ab = b - a
                    let l2 = simd_length_squared(ab)
                    let t = l2 > 1e-6 ? clampf(simd_dot(p - a, ab) / l2, 0, 1) : 0
                    if simd_distance_squared(p, a + ab * t) < r2 { blocked = true; break }
                }
                if blocked { continue }

                let patch = 0.54 + 0.26 * sinf(wx * 0.16 + wz * 0.12) + 0.16 * cosf(wz * 0.28 - wx * 0.14)
                if rng.nextFloat() > 0.56 + patch * 0.40 { continue }
                let sc = rng.range(0.92, 1.62) * lerpf(0.84, 1.24, patch)
                let xf = Mat4.translation(Vec3(wx, y - 0.04, wz)) * Mat4.rotationY(rng.nextFloat() * TAU_F) * Mat4.scale(Vec3(repeating: sc))
                if patch > 0.55 && rng.nextFloat() < 0.22 {
                    flowerXF.append(xf)
                } else {
                    plainXF.append(xf)
                }
            }
        }

        let tuftPlain = MeshBuilder.meadowTuft(flowers: false)
        let tuftFlower = MeshBuilder.meadowTuft(flowers: true)
        var grassMat = fieldMat(for: ground, motion: 1)
        grassMat.surfaceKind = 2
        grassMat.shadingClass = 2
        for (mesh, arr, name) in [(tuftPlain, plainXF, "IslandMeadowGrass"), (tuftFlower, flowerXF, "IslandMeadowFlowers")] where !arr.isEmpty {
            let di = DrawItem(entityId: ground.id, pickCode: ground.pickCode, nodeName: name, mesh: mesh, material: grassMat)
            di.instances = arr
            di.castShadow = false
            ground.drawItems.append(di)
        }
    }

    private func buildStationTerrain(_ ent: SceneEntity) {
        let mesh = MeshBuilder.stationTerrain()
        addPiece(ent, mesh)
        ent.colliders.append(ColliderShape(entityId: ent.id, localTransform: .identity, kind: .trimesh(MeshBVH(mesh: mesh))))
    }

    private func buildWater(_ ent: SceneEntity) {
        let mesh = MeshBuilder.creekRibbon()
        addPiece(ent, mesh, pos: Vec3(0, CreekState.waterLevel, 0), motion: 3, castShadow: false)
    }

    private func buildStationTrail(_ ent: SceneEntity) {
        let rawPaths = (ent.raw["paths"] as? [Any] ?? []).map { p -> [[Float]] in
            (p as? [Any] ?? []).compactMap { pt -> [Float]? in
                guard let a = pt as? [Any], a.count >= 2 else { return nil }
                return [jsonFloat(a[0]), jsonFloat(a[1])]
            }
        }
        let mesh = MeshBuilder.stationTrail(rawPaths)
        addPiece(ent, mesh)
        ent.colliders.append(ColliderShape(entityId: ent.id, localTransform: .identity, kind: .trimesh(MeshBVH(mesh: mesh)), isBackfaceSolid: true))
    }

    private func buildPath(_ ent: SceneEntity) {
        let spec = ent.raw["path"] as? [String: Any] ?? [:]
        let mesh = MeshBuilder.pathRibbon(spec, surfaceHeight: { [weak self] x, z in self?.surfaceHeight(x, z) ?? 0 })
        if !mesh.vertices.isEmpty {
            addPiece(ent, mesh)
            let colMode = jsonStr((ent.raw["collision"] as? [String: Any])?["mode"], "auto")
            if colMode != "none" {
                ent.colliders.append(ColliderShape(entityId: ent.id, localTransform: .identity, kind: .trimesh(MeshBVH(mesh: mesh)), isBackfaceSolid: true))
            }
        }
    }

    private func buildBridge(_ ent: SceneEntity, rails: Bool) {
        if !rails {
            for i in 0..<24 {
                let p = Vec3(0, 0, -4.6 + Float(i) * 0.4)
                let sz = Vec3(2.5, 0.18, 0.383)
                addPiece(ent, MeshBuilder.timberBox(sz, origin: p), pos: p, shade: 0.94 + 0.035 * Float(i % 4))
            }
            for side in [Float(-1), Float(1)] {
                let p = Vec3(side * 0.8, -0.19, 0)
                addPiece(ent, MeshBuilder.timberBox(Vec3(0.22, 0.34, 9.7), origin: p), pos: p, shade: 0.76)
            }
            // Main deck box collider + 2 angled approach ramps
            ent.colliders.append(ColliderShape(entityId: ent.id, localTransform: Mat4.translation(Vec3(0, -0.055, 0)), kind: .box(halfExtents: Vec3(1.25, 0.145, 4.78))))
            for side in [Float(-1), Float(1)] {
                let inner = Vec2(side * 4.57, 0.091)
                let outer = Vec2(side * 5.84, stationGround(ent.authoredPosition.x, side * 5.84) - ent.authoredPosition.y + 0.025)
                let size = Vec3(2.5, 0.16, simd_distance(inner, outer) + 0.08)
                let center = (inner + outer) * 0.5
                let pos = Vec3(0, center.y - 0.08, center.x)
                let pitch = -atanf((outer.y - inner.y) / (outer.x - inner.x))
                let rot = Mat4.rotationX(pitch)
                addPiece(ent, MeshBuilder.timberBox(size, origin: pos), pos: pos, rot: rot, shade: 0.95)
                ent.colliders.append(ColliderShape(entityId: ent.id, localTransform: Mat4.translation(pos) * rot, kind: .box(halfExtents: size * 0.5)))
            }
        } else {
            for side in [Float(-1), Float(1)] {
                for i in 0..<5 {
                    let z = -4.45 + Float(i) * 2.225
                    addPiece(ent, MeshBuilder.timberBox(Vec3(0.13, 1.68, 0.16), origin: Vec3(side * 1.22, 0.34, z)), pos: Vec3(side * 1.22, 0.34, z))
                    addPiece(ent, MeshBuilder.timberBox(Vec3(0.17, 0.12, 0.19), origin: Vec3(side * 1.22, 0.92, z)), pos: Vec3(side * 1.22, 0.92, z), shade: 1.2)
                }
                addPiece(ent, MeshBuilder.timberBox(Vec3(0.11, 0.11, 9.1), origin: Vec3(side * 1.22, 0.95, 0)), pos: Vec3(side * 1.22, 0.95, 0), shade: 1.08)
                addPiece(ent, MeshBuilder.timberBox(Vec3(0.075, 0.075, 8.95), origin: Vec3(side * 1.22, 0.52, 0)), pos: Vec3(side * 1.22, 0.52, 0))
                ent.colliders.append(ColliderShape(entityId: ent.id, localTransform: Mat4.translation(Vec3(side * 1.22, 0.48, 0)), kind: .box(halfExtents: Vec3(0.06, 0.475, 4.5))))
            }
        }
    }

    private func buildBuilding(_ ent: SceneEntity) {
        if let binding = ent.raw["building_model"] as? [String: Any], !binding.isEmpty,
           let file = binding["file"] as? String,
           let partName = binding["part"] as? String,
           let full = ResourcePaths.libraryPath(file),
           let sub = GLBLoader.shared.loadSubtree(path: full, partName: partName) {
            let fit = binding["fit"] as? [String: Any] ?? [:]
            let yawRad = deg2rad(jsonFloat(fit["yaw_deg"]))
            let sc = jsonFloat(fit["scale"], 1.0)
            let oxz = jsonVec2(fit["origin_xz"])
            let gOff = jsonFloat(fit["ground_offset_m"])
            let rotScale = Mat4.rotationY(yawRad) * Mat4.scale(Vec3(repeating: sc))
            let fitPos = rotScale.transformDir(Vec3(-oxz.x, 0, -oxz.y)) + Vec3(0, gOff, 0)
            let fitMat = Mat4.translation(fitPos) * rotScale

            for p in sub.pieces {
                var mat = p.material
                if p.nodeName == "BeaconGlass" {
                    mat.isBeaconGlass = true
                    mat.emissionEnergy = 0
                }
                let localM = fitMat * p.localTransform
                let di = DrawItem(entityId: ent.id, pickCode: ent.pickCode, nodeName: p.nodeName, mesh: p.mesh, material: mat, localTransform: localM)
                ent.drawItems.append(di)
                if ent.kind == "sails" {
                    let pivot = fitMat * sub.partTransform
                    let rel = simd_inverse(pivot) * localM
                    towerRotorItems.append((di, pivot, rel))
                }
                if (ent.kind == "cabin" || ent.kind == "tower") && p.nodeName != "BeaconGlass" {
                    ent.colliders.append(ColliderShape(entityId: ent.id, localTransform: localM, kind: .trimesh(MeshBVH(mesh: p.mesh))))
                }
            }
            if ent.kind == "tower" {
                var frontPos: Vec3? = nil
                var frontMat = Mat4.identity
                for (name, m) in sub.sockets where name.hasPrefix("BeaconPane") {
                    let wm = fitMat * m
                    beaconWindows.append((ent.id, wm))
                    if frontPos == nil || wm.translationVec.z > frontPos!.z {
                        frontPos = wm.translationVec; frontMat = wm
                    }
                }
                if let fp = frontPos {
                    let zDir = simd_normalize(frontMat.transformDir(Vec3(0, 0, 1)))
                    let lp = fp + zDir * 0.35
                    beaconLightPos = lp
                    ent.lights.append(LightItem(entityId: ent.id, isSpot: false, color: parseHexColorLinear("#FFC47F").xyz_vec3, energy: 2.8, range: 4.5, spotAngleDeg: 45, localPosition: lp, visible: false))
                }
            }
            return
        }
        // Whitebox procedural fallback
        switch ent.kind {
        case "tower":
            addPiece(ent, MeshBuilder.cylinder(bottomRadius: 2.25, topRadius: 2.14, height: 0.65, sides: 10), pos: Vec3(0, 0.21, 0), shade: 0.87)
            addPiece(ent, MeshBuilder.cylinder(bottomRadius: 1.95, topRadius: 1.42, height: 6.05, sides: 10), pos: Vec3(0, 3.15, 0))
            addPiece(ent, MeshBuilder.cylinder(bottomRadius: 1.65, topRadius: 1.76, height: 0.43, sides: 10), pos: Vec3(0, 6.1, 0), shade: 0.83)
            addPiece(ent, MeshBuilder.cylinder(bottomRadius: 1.41, topRadius: 1.43, height: 0.89, sides: 10), pos: Vec3(0, 6.64, 0), shade: 0.85, fixed: "#927966")
            for face in 0..<8 {
                let a = TAU_F * Float(face) / 8.0
                let pos = Vec3(sinf(a) * 1.45, 6.61, cosf(a) * 1.45)
                let rot = Mat4.rotationY(a)
                addPiece(ent, MeshBuilder.box(Vec3(0.57, 0.53, 0.09)), pos: pos, rot: rot, shade: 1, fixed: "#514F49")
                beaconWindows.append((ent.id, Mat4.translation(pos) * rot))
            }
            ent.lights.append(LightItem(entityId: ent.id, isSpot: false, color: parseHexColorLinear("#FFC47F").xyz_vec3, energy: 2.8, range: 5.5, spotAngleDeg: 45, localPosition: Vec3(0, 6.8, 0), visible: false))
            ent.colliders.append(ColliderShape(entityId: ent.id, localTransform: Mat4.translation(Vec3(0, 3.225, 0)), kind: .cylinder(radius: 1.85, height: 6.45)))
        case "tower_roof":
            addPiece(ent, MeshBuilder.cylinder(bottomRadius: 2.08, topRadius: 2.13, height: 0.24, sides: 8), pos: Vec3(0, 7.12, 0), shade: 0.85)
            addPiece(ent, MeshBuilder.cylinder(bottomRadius: 2.12, topRadius: 0.36, height: 1.50, sides: 8), pos: Vec3(0, 7.97, 0))
            addPiece(ent, MeshBuilder.cylinder(bottomRadius: 0.37, topRadius: 0.16, height: 0.18, sides: 8), pos: Vec3(0, 8.79, 0), shade: 0.83)
        case "sails":
            let hub = Vec3(0, 5.35, 1.86)
            for blade in 0..<4 {
                let a = deg2rad(26.0 + 90.0 * Float(blade))
                let along = Vec3(sinf(a), cosf(a), 0)
                let across = Vec3(cosf(a), -sinf(a), 0)
                addBeam(ent, hub + along * 0.1, hub + along * 3.40, width: 0.125, fixed: "#79634E")
                addPiece(ent, MeshBuilder.box(Vec3(0.62, 2.0, 0.07)), pos: hub + along * 2.24 + across * 0.34, rot: Mat4.rotationZ(-a))
            }
            addPiece(ent, MeshBuilder.sphere(radius: 0.5, segments: 10, rings: 6), pos: hub + Vec3(0, 0, 0.10), scale: Vec3(0.54, 0.54, 0.42), fixed: "#6E5945")
        case "cabin":
            addPiece(ent, MeshBuilder.box(Vec3(3.5, 2.15, 2.85)), pos: Vec3(0, 1.05, 0))
            ent.colliders.append(ColliderShape(entityId: ent.id, localTransform: Mat4.translation(Vec3(0, 1.05, 0)), kind: .box(halfExtents: Vec3(1.75, 1.075, 1.425))))
            for side in [Float(-1), Float(1)] {
                addPiece(ent, MeshBuilder.box(Vec3(4.0, 0.20, 1.98)), pos: Vec3(0, 2.51, side * 0.83), rot: Mat4.rotationX(side * 0.43), fixed: "#506F6F")
            }
        default: break
        }
    }

    private func buildPennant(_ ent: SceneEntity) {
        addPiece(ent, MeshBuilder.cylinder(bottomRadius: 0.052, topRadius: 0.04, height: 1.30, sides: 7), pos: Vec3(0, 9.46, 0), fixed: "#705F4E")
        addPiece(ent, MeshBuilder.pennantCloth(), motion: 2)
    }

    private func buildProp(_ ent: SceneEntity) {
        switch ent.kind {
        case "sign":
            addPiece(ent, MeshBuilder.box(Vec3(0.18, 1.45, 0.16)), pos: Vec3(0, 0.72, 0), shade: 0.80)
            addPiece(ent, MeshBuilder.box(Vec3(1.38, 0.34, 0.14)), pos: Vec3(0.07, 1.32, 0.06), rot: Mat4.rotationZ(0.055))
            addPiece(ent, MeshBuilder.box(Vec3(0.96, 0.19, 0.13)), pos: Vec3(0.27, 0.96, 0.05), shade: 0.88)
        case "marker":
            addPiece(ent, MeshBuilder.cylinder(bottomRadius: 0.35, topRadius: 0.22, height: 1.0, sides: 5), pos: Vec3(0, 0.50, 0))
            addPiece(ent, MeshBuilder.cylinder(bottomRadius: 0.25, topRadius: 0.08, height: 0.19, sides: 5), pos: Vec3(0, 1.04, 0), shade: 1.12)
        case "lamp":
            addPiece(ent, MeshBuilder.box(Vec3(0.15, 2.78, 0.15)), pos: Vec3(0, 1.39, 0), fixed: "#816950")
            addPiece(ent, MeshBuilder.box(Vec3(0.68, 0.12, 0.16)), pos: Vec3(0.24, 2.72, 0), fixed: "#816950")
            addPiece(ent, MeshBuilder.box(Vec3(0.37, 0.56, 0.36)), pos: Vec3(0.49, 2.25, 0))
            ent.lights.append(LightItem(entityId: ent.id, isSpot: false, color: parseHexColorLinear("#FFC47F").xyz_vec3, energy: 2.6, range: 5.0, spotAngleDeg: 45, localPosition: Vec3(0.49, 2.25, 0), visible: false))
            addPiece(ent, MeshBuilder.cylinder(bottomRadius: 0.32, topRadius: 0.15, height: 0.17, sides: 4), pos: Vec3(0.49, 2.59, 0), fixed: "#665C4E")
            addPiece(ent, MeshBuilder.box(Vec3(0.41, 0.10, 0.41)), pos: Vec3(0.49, 1.94, 0), fixed: "#756754")
        case "lever":
            addPiece(ent, MeshBuilder.cylinder(bottomRadius: 0.36, topRadius: 0.31, height: 0.69, sides: 6), pos: Vec3(0, 0.32, 0), fixed: "#B7B3A1")
            addBeam(ent, Vec3(0, 0.67, 0), Vec3(0, 0.99, 0.22), width: 0.09, shade: 0.75)
            addPiece(ent, MeshBuilder.box(Vec3(0.33, 0.12, 0.13)), pos: Vec3(0, 0.99, 0.22))
        default: break
        }
    }

    private func buildRidge(_ ent: SceneEntity, distantFir: MeshData) {
        addPiece(ent, MeshBuilder.ridgeMesh(ent.raw), castShadow: false)
        if ent.id != "ridge.horizon" {
            let count = ent.id == "ridge.near" ? 740 : 500
            let span = jsonFloat(ent.raw["span"], 100.0)
            var rng = SeededRNG(seed: Int64(seedValue &+ jsonInt(ent.raw["appearance_seed"], Int(ent.pickCode))))
            var inst: [Mat4] = []
            inst.reserveCapacity(count)
            for _ in 0..<count {
                let x = rng.range(-0.51, 0.51) * span
                let slope = 0.43 + 0.12 * sinf(x * 0.15) + rng.range(-0.24, 0.35)
                let anchor = MeshBuilder.ridgeSurfacePoint(ent.raw, x, slope) - Vec3(0, 0.22, 0)
                let h = rng.range(0.83, 2.16)
                let m = Mat4.translation(anchor) * Mat4.rotationY(rng.nextFloat() * TAU_F) * Mat4.scale(Vec3(0.82 * h, h, 0.82 * h))
                inst.append(m)
            }
            var mat = fieldMat(for: ent, fixed: ent.id == "ridge.near" ? "#557D70" : "#6D898B")
            var mesh = distantFir
            if let tb = ent.raw["treeline_model"] as? [String: Any], let sprite = tb["sprite"] as? String {
                mesh = MeshBuilder.crossedTree(aspect: 1.0)
                mat = MaterialSpec()
                mat.albedoKey = sprite
                mat.alphaMode = "MASK"
                mat.alphaCutoff = 0.21
                mat.doubleSided = true
                mat.roughness = 1.0
            }
            let di = DrawItem(entityId: ent.id, pickCode: ent.pickCode, nodeName: "Treeline", mesh: mesh, material: mat)
            di.instances = inst
            di.castShadow = false
            ent.drawItems.append(di)
        }
    }

    private func buildTree(_ ent: SceneEntity) {
        let h = jsonFloat(ent.raw["height"], 4.0)
        ent.colliders.append(ColliderShape(entityId: ent.id, localTransform: Mat4.translation(Vec3(0, h * 0.28, 0)), kind: .cylinder(radius: h * 0.062, height: h * 0.56)))
        if let binding = ent.raw["library_model"] as? [String: Any], !binding.isEmpty,
           let file = binding["file"] as? String,
           let full = ResourcePaths.libraryPath(file),
           let scene = GLBLoader.shared.load(path: full), scene.localBounds.isValid {
            let rootY = max(Float(0), scene.localBounds.min.y)
            let targetH = jsonFloat(binding["height_m"], h)
            let factor = targetH / max(0.01, scene.localBounds.max.y - rootY)
            let fitM = Mat4.translation(Vec3(0, -rootY * factor, 0)) * Mat4.scale(Vec3(repeating: factor))
            for p in scene.pieces {
                ent.drawItems.append(DrawItem(entityId: ent.id, pickCode: ent.pickCode, nodeName: p.nodeName, mesh: p.mesh, material: p.material, localTransform: fitM * p.localTransform))
            }
            return
        }
        let phase = Float(jsonInt(ent.raw["appearance_seed"], Int(ent.pickCode)) % 17) * 0.66
        addPiece(ent, MeshBuilder.cylinder(bottomRadius: h * 0.055, topRadius: h * 0.034, height: h * 0.54, sides: 8), pos: Vec3(0, h * 0.26, 0), fixed: "#80654B")
        if ent.kind == "pine" {
            for lvl in 0..<3 {
                addPiece(ent, MeshBuilder.pineWhorl(h: h, level: lvl, phase: phase), shade: 0.87 + Float(lvl) * 0.075)
            }
        } else {
            for b in 0..<4 {
                let a = Float(b) * 2.40 + phase
                addBeam(ent, Vec3(0, 0.32 * h, 0), Vec3(cosf(a) * 0.21, 0.59, sinf(a) * 0.21) * h, width: h * 0.049, fixed: "#80654B")
            }
            addPiece(ent, MeshBuilder.sphere(radius: 0.5, segments: 9, rings: 6), pos: Vec3(0, 0.72 * h, 0), scale: Vec3(0.63, 0.55, 0.60) * h, shade: 0.97)
        }
    }

    private func buildRock(_ ent: SceneEntity) {
        let s = jsonFloat(ent.raw["size"], 1.0)
        let sp1 = MeshBuilder.sphere(radius: 0.5, segments: 8, rings: 5)
        addPiece(ent, sp1, pos: Vec3(0, 0.22 * s, 0), scale: Vec3(1.72, 1.02, 1.38) * s)
        addPiece(ent, sp1, pos: Vec3(0.66 * s, 0.12 * s, 0.40 * s), scale: Vec3(0.76, 0.55, 0.70) * s, shade: 0.94)
        ent.colliders.append(ColliderShape(entityId: ent.id, localTransform: Mat4.translation(Vec3(0, 0.22 * s, 0)) * Mat4.scale(Vec3(1.72, 1.02, 1.38) * s), kind: .sphere(radius: 0.5)))
    }

    private func computeMeadowPlots(rawEntities: [[String: Any]]) -> [String: ([Mat4], [Mat4])] {
        var anchors: [(String, Vec2)] = []
        var plots: [String: ([Mat4], [Mat4])] = [:]
        var segments: [(Vec2, Vec2)] = []
        var buildings: [Vec2] = []
        for raw in rawEntities {
            let kind = jsonStr(raw["kind"])
            let id = jsonStr(raw["id"])
            let pos = jsonVec2(raw["at"])
            if kind == "grass" { anchors.append((id, pos)); plots[id] = ([], []) }
            if kind == "tower" || kind == "cabin" { buildings.append(pos) }
            if kind == "trail", let paths = raw["paths"] as? [[[Any]]] {
                for path in paths {
                    for i in 1..<path.count {
                        segments.append((jsonVec2(path[i - 1]), jsonVec2(path[i])))
                    }
                }
            }
        }
        if anchors.isEmpty { return plots }
        var rng = SeededRNG(seed: Int64(seedValue))
        for iz in -73..<51 {
            for ix in -78..<79 {
                let p = Vec2(Float(ix) + rng.range(-0.44, 0.44), Float(iz) + rng.range(-0.44, 0.44)) * 0.43
                if abs(p.y - creekChannelZ(p.x)) < 3.28 { continue }
                let patch = 0.54 + 0.25 * sinf(p.x * 0.56 + p.y * 0.14) + 0.15 * sinf(p.y * 1.14 - p.x * 0.25)
                if rng.nextFloat() > 0.49 + patch * 0.48 { continue }
                var clearance: Float = .greatestFiniteMagnitude
                for (a, b) in segments {
                    let ab = b - a
                    let l2 = simd_length_squared(ab)
                    let t = l2 > 1e-8 ? clampf(simd_dot(p - a, ab) / l2, 0, 1) : 0
                    clearance = min(clearance, simd_distance_squared(p, a + ab * t))
                }
                for b in buildings { clearance = min(clearance, simd_distance_squared(p, b) * 0.24) }
                if clearance < 1.05 { continue }
                var closest = anchors[0].0
                var bestD = simd_distance_squared(p, anchors[0].1)
                for (eid, ap) in anchors.dropFirst() {
                    let d = simd_distance_squared(p, ap)
                    if d < bestD { bestD = d; closest = eid }
                }
                var sz = rng.range(0.61, 1.24) * lerpf(0.76, 1.22, patch)
                sz *= lerpf(0.64, 1.0, smoothstep(1.05, 2.8, clearance))
                let xf = Mat4.translation(Vec3(p.x, stationGround(p.x, p.y) - 0.025, p.y)) * Mat4.rotationY(rng.nextFloat() * TAU_F) * Mat4.scale(Vec3(repeating: sz))
                let flowers = patch > 0.64 && rng.nextFloat() < 0.085
                if flowers { plots[closest]!.1.append(xf) } else { plots[closest]!.0.append(xf) }
            }
        }
        return plots
    }

    private func buildGrass(_ ent: SceneEntity, plots: ([Mat4], [Mat4])?, tuftPlain: MeshData?, tuftFlower: MeshData?) {
        if let pl = plots, let tp = tuftPlain, let tf = tuftFlower {
            let yawRad = deg2rad(jsonFloat(ent.raw["yaw"], 0))
            let invGroup = simd_inverse(Mat4.translation(ent.authoredPosition) * Mat4.rotationY(yawRad))
            for (mesh, arr) in [(tp, pl.0), (tf, pl.1)] where !arr.isEmpty {
                let di = DrawItem(entityId: ent.id, pickCode: ent.pickCode, mesh: mesh, material: fieldMat(for: ent, motion: 1))
                di.instances = arr.map { invGroup * $0 }
                di.castShadow = false
                ent.drawItems.append(di)
            }
        }
        if let binding = ent.raw["library_model"] as? [String: Any], !binding.isEmpty,
           let file = binding["file"] as? String,
           let full = ResourcePaths.libraryPath(file),
           let scene = GLBLoader.shared.load(path: full), scene.localBounds.isValid {
            let rootY = max(Float(0), scene.localBounds.min.y)
            let factor = jsonFloat(binding["height_m"], 0.9) / max(0.01, scene.localBounds.max.y - rootY)
            let fitM = Mat4.translation(Vec3(0, -rootY * factor, 0)) * Mat4.scale(Vec3(repeating: factor))
            for p in scene.pieces {
                ent.drawItems.append(DrawItem(entityId: ent.id, pickCode: ent.pickCode, nodeName: p.nodeName, mesh: p.mesh, material: p.material, localTransform: fitM * p.localTransform))
            }
        }
    }

    private func buildCrate(_ ent: SceneEntity) {
        let size = Vec3(0.84, 0.84, 0.84)
        addPiece(ent, MeshBuilder.box(size - Vec3(0.045, 0.042, 0.045)), shade: 0.77)
        for side in [Float(-1), Float(1)] {
            for yBand in [Float(-0.407), Float(0.407)] {
                addPiece(ent, MeshBuilder.box(Vec3(0.858, 0.080, 0.016)), pos: Vec3(0, yBand, side * 0.423), shade: 0.94, fixed: "#655344")
                addPiece(ent, MeshBuilder.box(Vec3(0.016, 0.080, 0.858)), pos: Vec3(side * 0.423, yBand, 0), shade: 0.94, fixed: "#655344")
            }
        }
        ent.colliders.append(ColliderShape(entityId: ent.id, localTransform: .identity, kind: .box(halfExtents: size * 0.5), layer: 1 | 4))
    }

    private func buildPrimitive(_ ent: SceneEntity) {
        let prim = ent.raw["primitive"] as? [String: Any] ?? [:]
        let shape = jsonStr(prim["shape"], "box")
        let anchor = jsonStr(prim["anchor"], "bottom")
        let colMode = jsonStr((ent.raw["collision"] as? [String: Any])?["mode"], "auto")
        let mdict = ent.raw["material"] as? [String: Any] ?? [:]
        let phys = ent.raw["physics"] as? [String: Any] ?? [:]
        ent.isRigid = jsonStr(phys["body"], "static") == "rigid"
        ent.massKg = jsonFloat(phys["mass_kg"], 10.0)

        var mesh: MeshData
        var colKind: ColliderKind
        var yOff: Float = 0
        var isPlane = false

        switch shape {
        case "sphere":
            let r = jsonFloat(prim["radius_m"], 0.5)
            mesh = MeshBuilder.sphere(radius: r)
            colKind = .sphere(radius: r)
            if anchor == "bottom" { yOff = r }
        case "cylinder":
            let r = jsonFloat(prim["radius_m"], 0.5)
            let h = jsonFloat(prim["height_m"], 1.5)
            mesh = MeshBuilder.cylinder(bottomRadius: r, topRadius: r, height: h)
            colKind = .cylinder(radius: r, height: h)
            if anchor == "bottom" { yOff = h * 0.5 }
        case "capsule":
            let r = jsonFloat(prim["radius_m"], 0.5)
            let h = jsonFloat(prim["height_m"], 1.5)
            mesh = MeshBuilder.capsule(radius: r, height: h)
            colKind = .capsule(radius: r, height: h)
            if anchor == "bottom" { yOff = h * 0.5 }
        case "plane":
            let sz = jsonVec3(prim["size_m"], Vec3(4, 0, 4))
            mesh = MeshBuilder.plane(width: sz.x, depth: sz.z)
            colKind = .box(halfExtents: Vec3(sz.x * 0.5, 0.03, sz.z * 0.5))
            isPlane = true
        case "ramp":
            let sz = jsonVec3(prim["size_m"], Vec3(2, 1, 3))
            mesh = MeshBuilder.ramp(sz)
            colKind = .trimesh(MeshBVH(mesh: mesh))
            yOff = anchor == "bottom" ? 0 : -sz.y * 0.5
        default: // box
            let sz = jsonVec3(prim["size_m"], Vec3(1, 1, 1))
            mesh = MeshBuilder.box(sz)
            colKind = .box(halfExtents: sz * 0.5)
            if anchor == "bottom" { yOff = sz.y * 0.5 }
        }

        var mat = MaterialSpec()
        mat.baseColor = parseHexColorLinear(jsonStr(mdict["base_color"], "#C8C4B8"))
        mat.roughness = jsonFloat(mdict["roughness"], 0.78)
        mat.metallic = jsonFloat(mdict["metallic"], 0.0)
        mat.emissionColor = parseHexColorLinear(jsonStr(mdict["emission_color"], "#000000")).xyz_vec3
        mat.emissionEnergy = jsonFloat(mdict["emission_energy"], 0.0)
        mat.doubleSided = isPlane
        ent.drawItems.append(DrawItem(entityId: ent.id, pickCode: ent.pickCode, nodeName: "PrimitiveMesh", mesh: mesh, material: mat, localTransform: Mat4.translation(Vec3(0, yOff, 0))))

        if colMode != "none" {
            let cy = isPlane ? (yOff - 0.03) : yOff
            if colMode == "box" {
                let sz = simd_max(mesh.localBounds.size, Vec3(0.05, 0.06, 0.05))
                let c = mesh.localBounds.center
                ent.colliders.append(ColliderShape(entityId: ent.id, localTransform: Mat4.translation(Vec3(c.x, yOff + c.y, c.z)), kind: .box(halfExtents: sz * 0.5)))
            } else if colMode == "trimesh" || colMode == "convex" {
                ent.colliders.append(ColliderShape(entityId: ent.id, localTransform: Mat4.translation(Vec3(0, yOff, 0)), kind: .trimesh(MeshBVH(mesh: mesh))))
            } else {
                ent.colliders.append(ColliderShape(entityId: ent.id, localTransform: Mat4.translation(Vec3(0, cy, 0)), kind: colKind))
            }
        }
    }

    private func buildLight(_ ent: SceneEntity) {
        let spec = ent.raw["light"] as? [String: Any] ?? [:]
        let ltype = jsonStr(spec["type"], "omni")
        ent.lights.append(LightItem(
            entityId: ent.id,
            isSpot: ltype == "spot",
            color: parseHexColorLinear(jsonStr(spec["color"], "#FFF2D6")).xyz_vec3,
            energy: jsonFloat(spec["energy"], 2.5),
            range: jsonFloat(spec["range_m"], 12.0),
            spotAngleDeg: jsonFloat(spec["spot_angle_deg"], 45.0),
            localPosition: .zero,
            visible: true
        ))
    }

    private func buildLibraryInstance(_ ent: SceneEntity) {
        let asset = ent.raw["asset"] as? [String: Any] ?? [:]
        let cat = jsonStr(asset["category"])
        let file = jsonStr(asset["file"])
        let colMode = jsonStr((ent.raw["collision"] as? [String: Any])?["mode"], "none")
        switch cat {
        case "vegetation", "architecture", "model":
            let projectModel = cat == "model"
            let path = projectModel ? ResourcePaths.projectModelPath(asset) : ResourcePaths.libraryPath(file)
            guard let full = path, let scene = GLBLoader.shared.load(path: full, expectedSHA: projectModel ? asset["sha256"] as? String : nil) else {
                if projectModel {
                    modelLoadErrors.append(ent.id)
                    fputs(V("Venus model error (path, checksum or GLB data) {0}\n", ent.id), stderr)
                }
                return
            }
            if projectModel { modelPaths.insert(full) }
            // Visual proxies share the entity identity; collision remains full detail.
            if let proxy = ent.raw["lod_asset"] as? [String: Any] {
                let kind = jsonStr(proxy["category"], cat)
                let url = kind == "model" ? ResourcePaths.projectModelPath(proxy) : ResourcePaths.libraryPath(jsonStr(proxy["file"]))
                if let url, let distant = GLBLoader.shared.load(path: url, expectedSHA: proxy["sha256"] as? String) {
                    if kind == "model" { modelPaths.insert(url) }
                    ent.lodDistance = max(1, jsonFloat(ent.raw["lod_m"], 96))
                    ent.distantItems = distant.pieces.map { piece in
                        DrawItem(entityId: ent.id, pickCode: ent.pickCode, nodeName: piece.nodeName, mesh: piece.mesh, material: piece.material, localTransform: piece.localTransform)
                    }
                } else {
                    fputs(V("Venus invalid LOD. Using original model {0}\n", ent.id), stderr)
                }
            }
            for p in scene.pieces {
                var mat = p.material
                if cat == "architecture" && p.nodeName == "BeaconGlass" {
                    mat.emissionEnergy = 0
                }
                let di = DrawItem(entityId: ent.id, pickCode: ent.pickCode, nodeName: p.nodeName, mesh: p.mesh, material: mat, localTransform: p.localTransform)
                di.tightBounds = projectModel
                ent.drawItems.append(di)
            }
            if colMode != "none" {
                let eff = colMode == "auto" ? (cat == "vegetation" ? "box" : "trimesh") : colMode
                if eff == "trimesh" || eff == "convex" {
                    for p in scene.pieces {
                        let bvh = p.mesh.resource?.collision(for: p.mesh) ?? MeshBVH(mesh: p.mesh)
                        ent.colliders.append(ColliderShape(entityId: ent.id, localTransform: p.localTransform, kind: .trimesh(bvh)))
                    }
                } else if scene.localBounds.isValid {
                    let sz = simd_max(scene.localBounds.size, Vec3(0.05, 0.05, 0.05))
                    ent.colliders.append(ColliderShape(entityId: ent.id, localTransform: Mat4.translation(scene.localBounds.center), kind: .box(halfExtents: sz * 0.5)))
                }
            }
        case "material", "texture":
            let mesh = cat == "material" ? MeshBuilder.sphere(radius: 0.5) : MeshBuilder.box(Vec3(1, 1, 1))
            let mat = loadLibrarySurface(asset)
            ent.drawItems.append(DrawItem(entityId: ent.id, pickCode: ent.pickCode, mesh: mesh, material: mat, localTransform: Mat4.translation(Vec3(0, 0.5, 0))))
        default:
            break
        }
    }

    private func buildTravelerFallback(_ ent: SceneEntity) {
        if jsonStr((ent.raw["player"] as? [String:Any])?["avatar"])=="courier24" || !jsonBool((ent.raw["player"] as? [String:Any])?["use_mannequin"], true) || ResourcePaths.libraryPath("Rigs/TrailBot.glb") == nil {
            courier24=CourierRig24(self,ent)
            return
        }
        addPiece(ent, MeshBuilder.cylinder(bottomRadius: 0.34, topRadius: 0.24, height: 0.69, sides: 8), pos: Vec3(0, 0.83, 0))
        addPiece(ent, MeshBuilder.sphere(radius: 0.22, segments: 10, rings: 6), pos: Vec3(0, 1.38, 0), fixed: "#BFA182")
        for side in [Float(-1), Float(1)] {
            addPiece(ent, MeshBuilder.box(Vec3(0.16, 0.50, 0.18)), pos: Vec3(side * 0.13, 0.28, 0), fixed: "#635F54")
        }
    }

    private func applyLibrarySurfaceIfAny(_ ent: SceneEntity) {
        let binding = ent.raw["library_surface"] as? [String: Any] ?? [:]
        let building = ent.raw["building_model"] as? [String: Any] ?? [:]
        let assetCat = jsonStr((ent.raw["asset"] as? [String: Any])?["category"])
        let isLibMesh = !building.isEmpty || ["architecture", "vegetation", "material", "texture", "model"].contains(assetCat)
        if binding.isEmpty && !isLibMesh { return }

        let props = ent.raw["material"] as? [String: Any] ?? [:]
        let ref = (binding["reference"] as? [String: Any]) ?? (building["reference"] as? [String: Any]) ?? (isLibMesh ? ["base_color": "#FFFFFF", "roughness": 0.8] : props)
        let baseHex = jsonStr(props["base_color"], "#FFFFFF")
        let refHex = jsonStr(ref["base_color"], "#FFFFFF")
        let tintLinear = (baseHex.uppercased() == refHex.uppercased()) ? Vec4(1, 1, 1, 1) : parseHexColorLinear(baseHex)
        let propRough = jsonFloat(props["roughness"], 0.8)
        let refRough = jsonFloat(ref["roughness"], 0.8)
        let overrideRough: Float? = abs(propRough - refRough) < 1e-4 ? nil : propRough
        let hasEmit = jsonFloat(props["emission_energy"], 0) > 0

        if !binding.isEmpty {
            var mat = loadLibrarySurface(binding)
            if ["bridge", "rails", "trail", "path"].contains(ent.kind) && mat.albedoKey != nil && mat.normalKey != nil && mat.alphaMode == "OPAQUE" {
                mat.isFieldShader = true
                mat.libraryGrain = true
                mat.surfaceKind = (ent.kind == "trail" || ent.kind == "path") ? 6 : 7
                mat.wettable = (ent.kind == "trail" || ent.kind == "path") ? 2 : 1
                mat.baseColor = parseHexColorLinear(baseHex) * mat.baseColor
            } else {
                mat.baseColor *= tintLinear
            }
            if let r = overrideRough { mat.roughness = r }
            if props["metallic"] != nil { mat.metallic = jsonFloat(props["metallic"]) }
            if hasEmit {
                mat.emissionColor = parseHexColorLinear(jsonStr(props["emission_color"], "#000000")).xyz_vec3
                mat.emissionEnergy = jsonFloat(props["emission_energy"])
            }
            if ent.kind == "primitive" && mat.albedoKey != nil, let b = ent.drawItems.first?.mesh.localBounds, b.isValid {
                let sz = b.size * ent.scale
                let tileU = max(1.0, roundf(max(sz.x, sz.z) / 2.6))
                let tileV = max(1.0, roundf(max(sz.y, min(sz.x, sz.z)) / 2.6))
                mat.uvScale = Vec2(tileU, tileV)
            }
            for di in ent.drawItems where !di.material.isBeaconGlass && di.nodeName != "Treeline" {
                di.material = mat
            }
        } else if isLibMesh && (tintLinear != Vec4(1, 1, 1, 1) || overrideRough != nil || props["metallic"] != nil || hasEmit) {
            for di in ent.drawItems where !di.material.isBeaconGlass {
                di.material.baseColor *= tintLinear
                if let r = overrideRough { di.material.roughness = r }
                if props["metallic"] != nil { di.material.metallic = jsonFloat(props["metallic"]) }
                if hasEmit {
                    di.material.emissionColor = parseHexColorLinear(jsonStr(props["emission_color"], "#000000")).xyz_vec3
                    di.material.emissionEnergy = jsonFloat(props["emission_energy"])
                }
            }
        }
    }
}

extension Vec4 {
    var xyz_vec3: Vec3 { Vec3(x, y, z) }
}
