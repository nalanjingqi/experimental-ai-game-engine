#include <metal_stdlib>
using namespace metal;

constant float PI_F = 3.14159265359;
constant float TAU_F = 6.28318530718;
// Rayleigh scattering coefficients
constant float3 VENUS_RAYLEIGH_COEFF = float3(0.00411, 0.01127, 0.02836);

// ============================================================================
// Shared Vertex & Uniform Layouts (must match SceneDoc.swift byte-for-byte!)
// ============================================================================

struct VertexIn {
    float3 position [[attribute(0)]];
    float3 normal   [[attribute(1)]];
    float2 uv       [[attribute(2)]];
    float2 uv2      [[attribute(3)]];
    float4 color    [[attribute(4)]];
    float4 tangent  [[attribute(5)]];
};

struct PointLightGPU {
    float4 posRange;     // xyz = world pos, w = range
    float4 colorEnergy;  // rgb = linear color, w = energy
    float4 dirSpot;      // xyz = spot forward dir, w = cos(halfAngle) (> -1.5 means spot, <= -1.5 omni)
};

struct FrameUniforms {
    float4x4 viewProj;
    float4x4 view;
    float4x4 invViewProj;
    float4x4 shadowViewProj;
    float4x4 farShadowViewProj;
    float4 cameraPos;       // xyz = world eye, w = time_s
    float4 sunDirEnergy;    // xyz = direction TOWARD sun, w = sun energy
    float4 sunColorShadow;  // rgb = linear sun color, w = shadow opacity
    float4 ambientColor;    // rgb = linear sky ambient color, w = ambient energy
    float4 fogColorDensity; // rgb = linear fog color, w = fog density
    float4 fogRange;        // x = begin, y = end, z = curve, w = overcast (0/1)
    float4 skyZenith;       // rgb linear
    float4 skyHorizon;      // rgb linear
    float4 skyLower;        // rgb linear
    float4 cloudLight;      // rgb linear
    float4 cloudShade;      // rgb linear
    float4 hemiGroundColor; // rgb = linear ground bounce, w = hemi strength
    float4 shadowTint;      // rgb = sky-tinted shadow color, w = cloudShadowStrength
    float4 yFogColor;       // rgb = linear valley height fog, w = yFogDensity
    float4 yFogParams;      // x = yFogStart, y = yFogEnd, z = sunScatterStrength, w = nightFactor
    float4 atmoParams;      // x = rayleighAmp, y = mieAmp, z = mieG, w = sunShaftStrength
    float4 cloudBacklight;  // rgb = sunlit cloud silver lining, w = backlightPower
    float4 postParams;      // x = exposure, y = saturation, z = bloomThreshold, w = bloomIntensity
    float4 postParams2;     // x = ssaoStrength, y = rimStrength, z = renderStyle (0..3), w = vignetteStrength
    float4 sunScreen;       // xy = sun UV (0..1), z = sunFacingWeight, w = isBloodMoon (0/1)
    float4 windParams;      // xy = wind_to, z = wind_speed, w = wind_phase
    float4 creekParams;     // x = stream_time, y = flow_speed_mps, z = ripple_height_m, w = ripple_wavelength_m
    float4 rainParams;      // x = rain_amount, y = wood_wet, z = mud_wet, w = has_rain_field (0/1)
    float4 bedOrigin;       // xyz = bed_origin, w = stone_count
    float4 waveGrid;        // xy = origin, z = cell, w = contact_count
    float4 dropGrid;        // xy = origin, z = cell, w = point_light_count
    float4 stones[12];
    float4 contacts[12];
    float4 recentRates[5];  // 18 floats packed in 5 float4s
    PointLightGPU lights[16];
};

struct DrawUniforms {
    float4x4 model;
    float4x4 normalMatrix;
    float4 baseColor;       // rgba linear
    float4 emission;        // rgb linear, w = emission energy
    float4 materialParams;  // x = roughness, y = metallic, z = alphaCutoff, w = flags bitmask
    // flags: bit0=hasAlbedo, bit1=hasNormal, bit2=hasRoughness, bit3=hasMetallic,
    //        bit4=hasAO, bit5=hasEmission, bit6=alphaScissor, bit7=libraryGrain,
    //        bit8=isFieldShader, bit9=inspectLayers, bit10=inspectRain, bit11=alphaBlend
    float4 customParams;    // x = surface_kind, y = motion_type, z = wettable (0/1/2), w = wetness
    float4 uvTransform;     // xy = scale, zw = offset
    uint4 pickInfo;         // x = pick_code, y = isInstanced (0/1), z = shadingClass (0..5), w = UV1 texture bitmask
    float4 textureParams;   // x = normal scale, y = occlusion strength
};

struct PostUniforms {
    float4 texelSize;       // xy = 1/srcW, 1/srcH; zw = blurDir / radius
    float4 params;          // x = threshold, y = clampMax, z = spread, w = unused
};

// ============================================================================
// Procedural Noise, Cloud Shadow, Atmosphere & Motion Helpers
// ============================================================================

inline float brush_hash(float2 p) {
    float3 v = fract(float3(p.x, p.y, p.x) * float3(0.1031, 0.1030, 0.0973));
    v += dot(v, v.yzx + 33.33);
    return fract((v.x + v.y) * v.z);
}

inline float brush_noise(float2 p) {
    float2 i = floor(p);
    float2 f = fract(p);
    f = f * f * (3.0 - 2.0 * f);
    return mix(
        mix(brush_hash(i), brush_hash(i + float2(1.0, 0.0)), f.x),
        mix(brush_hash(i + float2(0.0, 1.0)), brush_hash(i + float2(1.0, 1.0)), f.x),
        f.y
    );
}

inline float fbm3(float2 p) {
    float v = 0.0;
    float a = 0.54;
    for (int i = 0; i < 3; i++) {
        v += a * brush_noise(p);
        p = p * 2.03 + float2(17.1, 31.7);
        a *= 0.48;
    }
    return v;
}

inline float wind_response(float wind_speed) {
    return 1.0 - exp(-0.20 * wind_speed);
}

inline float gust_at(float2 xz, float2 wind_to, float wind_phase) {
    float down = dot(xz, wind_to);
    float across = dot(xz, float2(-wind_to.y, wind_to.x));
    return 0.57
        + 0.32 * sin(2.0 * wind_phase - down * 0.245 + 0.45 * sin(across * 0.18))
        + 0.11 * sin(5.0 * wind_phase - down * 0.67 + across * 0.16);
}

// Open-world drifting Venus cumulus cloud shadows (CloudShadowOnOff)
inline float cloud_shadow_factor(float2 worldXZ, constant FrameUniforms &f) {
    float strength = f.shadowTint.w;
    if (strength <= 0.001) return 1.0;
    float2 drift = f.windParams.xy * (f.cameraPos.w * (0.45 + 0.12 * f.windParams.z));
    float2 p = (worldXZ - drift) * 0.024 + float2(1.7, -0.9);
    float n = fbm3(p);
    float patchMask = smoothstep(0.47, 0.72, n);
    return 1.0 - patchMask * strength;
}

inline float3x3 inverse_mat3(float3x3 m) {
    float3 c0 = cross(m[1], m[2]);
    float3 c1 = cross(m[2], m[0]);
    float3 c2 = cross(m[0], m[1]);
    float det = dot(m[0], c0);
    if (abs(det) < 1e-8) return float3x3(1.0);
    float invDet = 1.0 / det;
    return transpose(float3x3(c0 * invDet, c1 * invDet, c2 * invDet));
}

inline float3 apply_wind_vertex(float3 local, float2 uv, float4x4 model, float4 windParams, int motion_type) {
    if (motion_type == 0) return local;
    float2 wind_to = windParams.xy;
    float wind_speed = windParams.z;
    float wind_phase = windParams.w;
    float2 crosswind = float2(-wind_to.y, wind_to.x);
    float strength = wind_response(wind_speed);
    float3 origin = model[3].xyz;
    float gust = gust_at(origin.xz, wind_to, wind_phase);
    float3x3 m3 = float3x3(model[0].xyz, model[1].xyz, model[2].xyz);
    if (motion_type == 1) {
        float lever = local.y * length(model[1].xyz) * uv.y;
        float roll = sin(5.0 * wind_phase - dot(origin.xz, wind_to) * 0.69 + uv.y * 1.8);
        float2 bend = strength * lever * (wind_to * (0.28 + 1.18 * gust) + crosswind * 0.15 * roll);
        return local + inverse_mat3(m3) * float3(bend.x, -0.24 * length(bend), bend.y);
    }
    if (motion_type == 2) {
        float free_end = uv.x;
        float span = local.x * length(model[0].xyz);
        float2 calm = normalize(model[0].xz + float2(1e-6, 0.0));
        float ripple = sin(6.0 * wind_phase - free_end * 9.0 - dot(origin.xz, wind_to) * 0.53 + uv.y * 0.46);
        float2 trail = mix(calm * 0.22, wind_to * (0.72 + 0.43 * gust), strength);
        float2 offset = span * trail + crosswind * (0.25 + 0.36 * gust) * strength * free_end * ripple;
        float3 pinned = (model * float4(0.0, local.y, 0.0, 1.0)).xyz;
        float sag = free_end * (0.86 * (1.0 - strength) + 0.09 * strength * (1.0 - gust));
        float3 world = pinned + float3(offset.x, -sag + strength * free_end * (0.24 * (gust - 0.5) + 0.12 * ripple), offset.y);
        return inverse_mat3(m3) * (world - origin);
    }
    if (motion_type == 4) {
        // Animated translucent water_volume waves
        float3 wp = (model * float4(local, 1.0)).xyz;
        float t = wind_phase * 2.2;
        float wave = 0.045 * (0.65 * sin(wp.x * 2.4 - t * 1.8 + wp.z * 0.9) + 0.35 * sin(wp.z * 3.1 - t * 2.3 - wp.x * 1.1));
        return local + float3(0.0, wave, 0.0);
    }
    return local;
}

inline float creek_wave(float2 p, float4 creekParams) {
    float stream_time = creekParams.x;
    float flow_speed_mps = creekParams.y;
    float ripple_height_m = creekParams.z;
    float ripple_wavelength_m = max(creekParams.w, 0.05);
    float travel = p.x - flow_speed_mps * stream_time;
    float k = TAU_F / ripple_wavelength_m;
    float a = (0.91 * travel + 0.40 * p.y) * k - 2.05 * stream_time + 1.04 * sin(p.y * 1.25 + 0.6 * p.x);
    float b = (0.41 * travel - 0.91 * p.y) * k * 1.57 - 2.50 * stream_time;
    float group = 0.72 + 0.28 * sin(0.66 * travel + 0.9 * p.y);
    return ripple_height_m * group * (0.65 * sin(a) + 0.35 * sin(b));
}

inline float drop_period(float seed) { return 1.28 + 0.83 * seed; }

inline float drop_gate(float seed, float cycle, float amount) {
    float gate = fract(seed * 7.91 + fmod(cycle, 64.0) * 0.618034);
    return smoothstep(gate, gate + 0.065, amount);
}

inline float sample_recent_rate(constant FrameUniforms &f, int idx) {
    int i = clamp(idx, 0, 17);
    return f.recentRates[i / 4][i % 4];
}

inline float sample_resolved_wave(float2 p, constant FrameUniforms &f, texture2d<float> waveField, sampler linSamp) {
    if (f.rainParams.w < 0.5) return 0.0;
    float2 sz = float2(waveField.get_width(), waveField.get_height());
    if (sz.x < 1.0 || sz.y < 1.0) return 0.0;
    float2 uv = ((p - f.waveGrid.xy) / max(f.waveGrid.z, 0.001) + 0.5) / sz;
    return waveField.sample(linSamp, uv, level(0)).r;
}

// ============================================================================
// 1. Authentic Venus Physical Rayleigh + Mie Sky, Painterly Clouds & Moon/Stars
// ============================================================================

struct SkyOut {
    float4 position [[position]];
    float2 ndc;
};

vertex SkyOut sky_vertex(uint vid [[vertex_id]]) {
    float2 pos[3] = { float2(-1.0, -1.0), float2(3.0, -1.0), float2(-1.0, 3.0) };
    SkyOut out;
    out.position = float4(pos[vid], 0.999999, 1.0);
    out.ndc = pos[vid];
    return out;
}

inline float hg_phase(float cosTheta, float g) {
    float g2 = g * g;
    float denom = max(0.001, 1.0 + g2 - 2.0 * g * cosTheta);
    return (1.0 - g2) / (4.0 * PI_F * pow(denom, 1.5));
}

inline float sky_oval(float2 p, float2 c, float2 radii) {
    return (length((p - c) / radii) - 1.0) * min(radii.x, radii.y);
}

inline float2 sky_cloud(float2 dir, float2 center, float scale) {
    float dx = fmod(dir.x - center.x + PI_F + TAU_F * 4.0, TAU_F) - PI_F;
    float2 p = float2(dx, dir.y - center.y) / scale;
    p.x *= center.x > 0.0 ? -1.0 : 1.0;
    p.y += 0.030 * sin(p.x * 5.0 + center.x * 12.0) + 0.052 * (brush_noise(p * 3.2) - 0.5);
    float d = sky_oval(p, float2(-0.22, 0.02), float2(0.78, 0.135));
    d = min(d, sky_oval(p, float2(-0.53, 0.13), float2(0.32, 0.175)));
    d = min(d, sky_oval(p, float2(-0.20, 0.22), float2(0.33, 0.285)));
    d = min(d, sky_oval(p, float2(0.11, 0.18), float2(0.30, 0.205)));
    d = min(d, sky_oval(p, float2(0.43, 0.11), float2(0.31, 0.155)));
    d = min(d, sky_oval(p, float2(0.72, 0.04), float2(0.37, 0.082)));
    d = min(d, sky_oval(p, float2(-0.97, 0.065), float2(0.19, 0.064)));
    d = min(d, sky_oval(p, float2(0.52, 0.175), float2(0.16, 0.125)));
    d = min(d, sky_oval(p, float2(1.06, 0.015), float2(0.16, 0.040)));
    float grain = brush_noise(p * 17.0) * 0.042 + brush_noise(p * 5.2) * 0.080;
    d += grain - 0.034;
    float coverage = 1.0 - smoothstep(-0.006, 0.014, d);
    float ledge = p.y + 0.080 * sin(p.x * 10.0) + 0.22 * (brush_noise(p * 5.0) - 0.5);
    float light = 0.24 + 0.44 * smoothstep(-0.020, 0.038, ledge) + 0.32 * smoothstep(0.11, 0.17, ledge);
    return float2(coverage, light);
}

inline float3 eval_venus_sky_base(float3 ray, constant FrameUniforms &f) {
    float y = ray.y;
    float gradient = pow(clamp(y * 2.35, 0.0, 1.0), 0.62);
    float3 col = mix(f.skyHorizon.rgb, f.skyZenith.rgb, gradient);
    if (y < 0.0) {
        col = mix(f.skyHorizon.rgb, f.skyLower.rgb, smoothstep(0.0, 0.55, -y));
    }
    bool overcast = f.fogRange.w > 0.5;
    float night = f.yFogParams.w;
    bool bloodMoon = f.sunScreen.w > 0.5;

    // Authentic Venus Rayleigh atmospheric turquoise scattering lift
    if (!overcast && !bloodMoon && y > -0.05) {
        float opticalDepth = 1.0 / (max(y, 0.02) + 0.18);
        float3 rayTint = VENUS_RAYLEIGH_COEFF * (18.0 * f.atmoParams.x * (1.0 - 0.72 * night));
        float horizonGlow = exp(-max(y, 0.0) * 4.5);
        col += rayTint * (0.35 + 0.45 * horizonGlow) * (1.0 - exp(-opticalDepth * 0.18));
    }

    // Mie forward solar glow around sun direction
    float3 sunDir = normalize(f.sunDirEnergy.xyz);
    float toward = max(dot(ray, sunDir), 0.0);
    if (!overcast) {
        float miePhase = hg_phase(toward, clamp(f.atmoParams.z, 0.45, 0.90));
        float mieGain = clamp(f.atmoParams.y / 28.0, 0.15, 2.4) * (1.0 - 0.75 * night);
        float horizonBoost = 0.55 + 0.75 * exp(-max(y, 0.0) * 3.8);
        col += f.sunColorShadow.rgb * miePhase * mieGain * horizonBoost * 0.42;
    }
    return col;
}

fragment float4 sky_fragment(SkyOut in [[stage_in]], constant FrameUniforms &f [[buffer(0)]]) {
    float4 worldFar = f.invViewProj * float4(in.ndc, 1.0, 1.0);
    float3 ray = normalize(worldFar.xyz / worldFar.w - f.cameraPos.xyz);
    float y = ray.y;
    bool overcast = f.fogRange.w > 0.5;
    float night = f.yFogParams.w;
    bool bloodMoon = f.sunScreen.w > 0.5;

    float3 col = eval_venus_sky_base(ray, f);
    float3 sunDir = normalize(f.sunDirEnergy.xyz);

    // Night Starfield & Luminous Venus Moon (or Crimson Blood Moon!)
    if ((night > 0.08 || bloodMoon) && !overcast && y > 0.02) {
        float starMask = (bloodMoon ? 0.55 : smoothstep(0.18, 0.75, night)) * smoothstep(0.03, 0.25, y);
        float2 skyUV = ray.xz / (y + 0.35);
        float2 cell = floor(skyUV * 46.0);
        float2 fr = fract(skyUV * 46.0) - 0.5;
        float h = brush_hash(cell);
        if (h > 0.955) {
            float twinkle = 0.65 + 0.35 * sin(f.cameraPos.w * (1.8 + 4.0 * fract(h * 19.7)) + h * 50.0);
            float dStar = length(fr - (float2(brush_hash(cell + 3.1), brush_hash(cell + 7.4)) - 0.5) * 0.6);
            float star = smoothstep(0.16, 0.02, dStar) * twinkle * starMask;
            float3 starCol = bloodMoon ? float3(1.0, 0.55, 0.45) : float3(0.82, 0.97, 1.0);
            col += starCol * star * 1.65;
        }
        // Moon disc framed gracefully above valley peaks (night emerald moon or crimson Blood Moon!)
        float3 moonDir = normalize(bloodMoon ? float3(-0.22, 0.24, -0.95) : float3(-0.34, 0.25, -0.91));
        float mDot = dot(ray, moonDir);
        float moonHalo = pow(max(mDot, 0.0), bloodMoon ? 16.0 : 28.0);
        float moonDisc = smoothstep(bloodMoon ? 0.9974 : 0.9985, bloodMoon ? 0.9979 : 0.9988, mDot);
        float3 mTint = bloodMoon ? float3(1.0, 0.14, 0.10) : float3(0.75, 0.98, 0.95);
        float mAlpha = bloodMoon ? 1.0 : smoothstep(0.20, 0.70, night);
        col += mTint * moonHalo * (bloodMoon ? 1.10 : 0.45) * mAlpha;
        if (moonDisc > 0.001) {
            float crater = 0.76 + 0.24 * brush_noise(ray.xy * 72.0 + float2(3.1, 7.4));
            float rimRing = 1.0 - smoothstep(0.0, 0.35, (mDot - (bloodMoon ? 0.9975 : 0.9985)) / 0.0025);
            float3 discCol = bloodMoon
                ? mix(float3(1.85, 0.18, 0.12) * crater, float3(2.8, 0.38, 0.22), rimRing * 0.55)
                : float3(1.95, 2.25, 2.15) * crater;
            col = mix(col, discCol, moonDisc * mAlpha);
        }
    }

    if (overcast && y > 0.0) {
        float2 plane = ray.xz / (0.22 + y);
        float2 windShift = f.windParams.xy * (f.cameraPos.w * 0.012);
        float2 p = (plane - windShift) * float2(2.1, 3.6) + float2(4.7, 11.3);
        float broad = brush_noise(p * 0.46);
        float flecks = brush_noise(p * 2.2 + float2(1.4, broad));
        float billow = 0.43 * broad + 0.41 * brush_noise(p + 2.4 * broad) + 0.16 * flecks;
        float ledge = smoothstep(0.26, 0.77, billow + 0.08 * flecks);
        float tiers = 0.32 * smoothstep(0.24, 0.37, ledge)
                    + 0.42 * smoothstep(0.41, 0.54, ledge)
                    + 0.26 * smoothstep(0.65, 0.79, ledge);
        float wisps = brush_noise(p * float2(3.8, 6.5) + float2(broad, 2.0 * flecks));
        float3 sheet = mix(f.cloudShade.rgb, f.cloudLight.rgb, 0.28 + 0.60 * mix(ledge, tiers, 0.42) + 0.07 * wisps);
        sheet = mix(sheet, f.skyHorizon.rgb, 0.22 + 0.18 * smoothstep(0.15, 0.8, y));
        float base = 0.012 + 0.038 * brush_noise(plane * 2.0);
        col = mix(col, sheet, smoothstep(base, 0.18 + base, y) * 0.88);
    } else if (!overcast && y > 0.008) {
        float driftAz = f.cameraPos.w * 0.0045 * (0.4 + 0.1 * f.windParams.z);
        float2 dir = float2(atan2(ray.x, -ray.z) - driftAz, y);
        float angular = sin(dir.x * 5.0 + y * 17.0);
        float cirrus = brush_noise(float2(cos(dir.x) * 6.0 + angular * 0.2, y * 82.0 + sin(dir.x) * 6.0));
        col = mix(col, f.cloudLight.rgb, 0.08 * smoothstep(0.66, 0.90, cirrus) * smoothstep(0.03, 0.22, y));

        // Layered painterly cumulus silhouettes with Venus silver-lining backlight!
        float2 a = sky_cloud(dir, float2(-0.62, 0.224), 0.182);
        float2 b = sky_cloud(dir, float2(0.255, 0.218), 0.152);
        float2 c = sky_cloud(dir, float2(0.51, 0.155), 0.068);
        float other = floor((dir.x + PI_F) / 1.30) * 1.30 - PI_F + 0.63;
        float2 d = abs(other) > 0.76 ? sky_cloud(dir, float2(other, 0.125 + 0.05 * cos(other * 2.0)), 0.195) : float2(0.0);
        float2 cl = a.x > b.x ? a : b;
        cl = c.x > cl.x ? c : cl;
        cl = d.x > cl.x ? d : cl;

        float toward = max(dot(ray, sunDir), 0.0);
        float rimEdge = cl.x * (1.0 - smoothstep(0.35, 0.92, cl.y)) * pow(toward, 4.0) * f.cloudBacklight.w;
        float3 cloudCol = mix(f.cloudShade.rgb, f.cloudLight.rgb, cl.y);
        cloudCol += f.cloudBacklight.rgb * (0.38 * rimEdge + 0.18 * pow(toward, 7.0) * cl.y) * (1.0 - 0.7 * night);
        // Atmospheric perspective softly blends distant low clouds into horizon mist
        cloudCol = mix(f.skyHorizon.rgb, cloudCol, smoothstep(0.015, 0.14, y));
        col = mix(col, cloudCol, cl.x * 0.92);

        // HDR Sun disc + radiant Venus corona (triggers warm bloom!)
        float sunEnergy = f.sunDirEnergy.w * (1.0 - night);
        if (sunEnergy > 0.001 && !bloodMoon) {
            float corona = (0.16 * pow(toward, 14.0) + 0.55 * pow(toward, 160.0));
            col += sunEnergy * (1.0 - 0.80 * cl.x) * f.sunColorShadow.rgb * corona;
            float disc = smoothstep(0.99945, 0.99978, toward);
            col = mix(col, f.sunColorShadow.rgb * 3.2, min(1.0, sunEnergy) * (1.0 - 0.85 * cl.x) * disc);
        }
    }
    return float4(col, 1.0);
}

// ============================================================================
// 2. Shadow Map Pass
// ============================================================================

struct ShadowOut {
    float4 position [[position]];
    float2 uv;
    float alpha;
};

vertex ShadowOut shadow_vertex(
    VertexIn in [[stage_in]],
    constant FrameUniforms &f [[buffer(0)]],
    constant DrawUniforms &d [[buffer(1)]],
    const device float4x4 *instances [[buffer(2)]],
    uint iid [[instance_id]]
) {
    float4x4 M = (d.pickInfo.y != 0) ? (d.model * instances[iid]) : d.model;
    float3 pos = apply_wind_vertex(in.position, in.uv, M, f.windParams, int(d.customParams.y));
    ShadowOut out;
    out.position = f.shadowViewProj * (M * float4(pos, 1.0));
    out.uv = (d.pickInfo.w & 1u) ? in.uv2 : (in.uv * d.uvTransform.xy + d.uvTransform.zw);
    out.alpha = in.color.a * d.baseColor.a;
    return out;
}

// Use the same coverage as the color and ID passes, including cutout geometry.
fragment void shadow_mask_fragment(
    ShadowOut in [[stage_in]],
    constant DrawUniforms &d [[buffer(1)]],
    texture2d<float> albedoTex [[texture(0)]],
    sampler texSampler [[sampler(0)]]
) {
    if (albedoTex.sample(texSampler, in.uv).a * in.alpha < d.materialParams.z) {
        discard_fragment();
    }
}

// ============================================================================
// 3. Unified Venus Stylized / Cel / Painterly / PBR HDR Main Pass
// ============================================================================

struct MainOut {
    float4 position [[position]];
    float3 worldPos;
    float3 localPos;
    float3 worldNormal;
    float3 worldTangent;
    float3 worldBitangent;
    float2 uv;
    float2 uv2;
    float4 color;
    float4 shadowPos;
};

vertex MainOut main_vertex(
    VertexIn in [[stage_in]],
    constant FrameUniforms &f [[buffer(0)]],
    constant DrawUniforms &d [[buffer(1)]],
    const device float4x4 *instances [[buffer(2)]],
    uint iid [[instance_id]]
) {
    float4x4 M = (d.pickInfo.y != 0) ? (d.model * instances[iid]) : d.model;
    float3 local = in.position;
    int mtype = int(d.customParams.y + 0.5);
    float3 displaced = (mtype == 4) ? local : apply_wind_vertex(local, in.uv, M, f.windParams, mtype);
    float4 wp = M * float4(displaced, 1.0);
    float3x3 nm = float3x3(M[0].xyz, M[1].xyz, M[2].xyz);
    if (d.pickInfo.y == 0) {
        nm = float3x3(d.normalMatrix[0].xyz, d.normalMatrix[1].xyz, d.normalMatrix[2].xyz);
    } else {
        // Preserve correct normal directions for nonuniform instance scaling.
        float3 a = nm[0], b = nm[1], c = nm[2];
        nm = float3x3(cross(b,c), cross(c,a), cross(a,b)) * sign(dot(a,cross(b,c)));
    }
    float3 wn = normalize(nm * in.normal);
    if (mtype == 4 && wn.y > 0.5) {
        // Exact 3-train deep-water Gerstner dispersion waves matching CPU VenusPhysicsWorld.evaluateDeepWaterWave!
        float amp = d.uvTransform.x;
        float wl  = max(d.uvTransform.y, 0.4);
        float spd = d.uvTransform.z;
        float t   = f.cameraPos.w;
        if (amp > 0.0001) {
            float k1 = TAU_F / wl;
            float k2 = k1 * 1.48;
            float k3 = k1 * 2.15;
            float sr = max(0.25, spd / 1.2);
            float w1 = sqrt(9.81 * k1) * sr;
            float w2 = sqrt(9.81 * k2) * sr;
            float w3 = sqrt(9.81 * k3) * sr;
            float2 d1 = float2(0.92, 0.39);
            float2 d2 = normalize(float2(-d1.y * 0.72 + d1.x * 0.69, d1.x * 0.72 + d1.y * 0.69));
            float2 d3 = normalize(float2(d1.x * 0.35 + d1.y * 0.94, -d1.x * 0.94 + d1.y * 0.35));
            float a1 = amp * 0.58, a2 = amp * 0.28, a3 = amp * 0.14;
            float ph1 = dot(wp.xz, d1) * k1 - w1 * t;
            float ph2 = dot(wp.xz, d2) * k2 - w2 * t + 1.3;
            float ph3 = dot(wp.xz, d3) * k3 - w3 * t + 2.7;
            float eta = a1 * sin(ph1) + a2 * sin(ph2) + a3 * sin(ph3);
            wp.y += eta;
            float dEx = a1 * k1 * d1.x * cos(ph1) + a2 * k2 * d2.x * cos(ph2) + a3 * k3 * d3.x * cos(ph3);
            float dEz = a1 * k1 * d1.y * cos(ph1) + a2 * k2 * d2.y * cos(ph2) + a3 * k3 * d3.y * cos(ph3);
            wn = normalize(float3(-dEx, 1.0, -dEz));
        }
    }
    // A tangent is a direction, not a normal. Mirrored nodes also reverse the TBN basis.
    float3x3 linear = float3x3(M[0].xyz, M[1].xyz, M[2].xyz);
    float3 tangent = linear * in.tangent.xyz;
    float3 wt = normalize(tangent - wn * dot(wn, tangent));
    float handedness = determinant(linear) < 0.0 ? -1.0 : 1.0;
    float3 wb = cross(wn, wt) * (in.tangent.w < 0.0 ? -handedness : handedness);
    MainOut out;
    out.position = f.viewProj * wp;
    out.worldPos = wp.xyz;
    out.localPos = local;
    out.worldNormal = wn;
    out.worldTangent = wt;
    out.worldBitangent = wb;
    out.uv = in.uv * d.uvTransform.xy + d.uvTransform.zw;
    out.uv2 = in.uv2;
    out.color = in.color;
    // Slight normal offset prevents shadow acne on slopes & characters
    float4 shadowWorld = float4(wp.xyz + wn * 0.035, 1.0);
    out.shadowPos = f.shadowViewProj * shadowWorld;
    return out;
}

// Smooth 12-tap Poisson-disk PCF shadow (clean graphic Venus shadow edges!)
inline float compute_shadow(float4 shadowPos, float2 fragXY, depth2d<float> shadowMap, float shadowOpacity) {
    if (shadowOpacity <= 0.001) return 1.0;
    float3 proj = shadowPos.xyz / max(shadowPos.w, 1e-5);
    float2 uv = proj.xy * float2(0.5, -0.5) + 0.5;
    if (uv.x < 0.0 || uv.x > 1.0 || uv.y < 0.0 || uv.y > 1.0 || proj.z <= 0.0 || proj.z >= 1.0) {
        return 1.0;
    }
    constexpr sampler s(coord::normalized, filter::linear, address::clamp_to_edge, compare_func::less_equal);
    const float2 poisson[12] = {
        float2(-0.326, -0.406), float2(-0.840, -0.074), float2(-0.696,  0.457),
        float2(-0.203,  0.621), float2( 0.962, -0.195), float2( 0.473, -0.480),
        float2( 0.519,  0.767), float2( 0.185, -0.893), float2( 0.507,  0.064),
        float2( 0.896,  0.412), float2(-0.322, -0.933), float2(-0.792, -0.598)
    };
    float angle = brush_hash(floor(fragXY)) * TAU_F;
    float cs = cos(angle), sn = sin(angle);
    float2x2 rot = float2x2(float2(cs, sn), float2(-sn, cs));
    float2 texel = (1.35 / float2(shadowMap.get_width(), shadowMap.get_height()));
    float bias = 0.0012;
    float lit = 0.0;
    for (int i = 0; i < 12; i++) {
        lit += shadowMap.sample_compare(s, uv + (rot * poisson[i]) * texel, proj.z - bias);
    }
    lit /= 12.0;
    return mix(1.0, lit, shadowOpacity);
}

// Layered Venus Aerial Perspective: Distance Fog + Sun Mie In-Scattering + Valley Height Fog (YFog)
inline float3 apply_venus_fog(float3 color, float3 worldPos, constant FrameUniforms &f) {
    float3 toFrag = worldPos - f.cameraPos.xyz;
    float dist = length(toFrag);
    float3 rayDir = toFrag / max(dist, 0.0001);
    float density = f.fogColorDensity.w;
    if (density > 0.0001) {
        float begin = f.fogRange.x;
        float end = max(f.fogRange.y, begin + 0.1);
        float curve = max(f.fogRange.z, 0.01);
        float t = clamp((dist - begin) / (end - begin), 0.0, 1.0);
        float factor = clamp(pow(t, curve) * density, 0.0, 1.0);
        // Sun Mie in-scattering warms distant mist when looking toward sun!
        float sunAmt = max(dot(rayDir, normalize(f.sunDirEnergy.xyz)), 0.0);
        float scatter = pow(sunAmt, 5.0) * f.yFogParams.z * (1.0 - 0.65 * f.yFogParams.w);
        float3 aerialColor = mix(f.fogColorDensity.rgb, f.sunColorShadow.rgb * 1.15, clamp(scatter, 0.0, 0.62));
        color = mix(color, aerialColor, factor);
    }
    // Low-lying Valley Height Fog (Venus YFogColor / YFogStart)
    float yDens = f.yFogColor.w;
    if (yDens > 0.001) {
        float hNorm = clamp((worldPos.y - f.yFogParams.x) / max(f.yFogParams.y - f.yFogParams.x, 1.0), 0.0, 1.0);
        float heightMask = exp(-hNorm * 3.2);
        float distMask = smoothstep(8.0, 75.0, dist);
        float yFactor = clamp(heightMask * distMask * yDens * 0.72, 0.0, 0.68);
        color = mix(color, f.yFogColor.rgb, yFactor);
    }
    return color;
}

fragment float4 main_fragment(
    MainOut in [[stage_in]],
    bool isFrontFace [[front_facing]],
    constant FrameUniforms &f [[buffer(0)]],
    constant DrawUniforms &d [[buffer(1)]],
    texture2d<float> albedoTex [[texture(0)]],
    texture2d<float> normalTex [[texture(1)]],
    texture2d<float> roughTex  [[texture(2)]],
    texture2d<float> metalTex  [[texture(3)]],
    texture2d<float> aoTex     [[texture(4)]],
    texture2d<float> emitTex   [[texture(5)]],
    depth2d<float>   shadowMap [[texture(6)]],
    depth2d<float>   farShadowMap [[texture(7)]],
    sampler texSampler         [[sampler(0)]]
) {
    uint flags = uint(d.materialParams.w + 0.5);
    bool hasAlbedo    = (flags & 1u) != 0;
    bool hasNormal    = (flags & 2u) != 0;
    bool hasRough     = (flags & 4u) != 0;
    bool hasMetal     = (flags & 8u) != 0;
    bool hasAO        = (flags & 16u) != 0;
    bool hasEmit      = (flags & 32u) != 0;
    bool alphaScissor = (flags & 64u) != 0;
    bool libraryGrain = (flags & 128u) != 0;
    bool isField      = (flags & 256u) != 0;
    uint shadingClass = d.pickInfo.z; // 0=world/arch, 1=char, 2=foliage, 3=cloth, 4=terrain/rock, 5=emissive
    int renderStyle   = int(f.postParams2.z + 0.5); // 0=venus, 1=cel, 2=painterly, 3=pbr

    float3 N = normalize(in.worldNormal);
    if (!isFrontFace) N = -N;

    uint uv1 = d.pickInfo.w;
    float4 texSample = hasAlbedo ? albedoTex.sample(texSampler, (uv1 & 1u) ? in.uv2 : in.uv) : float4(1.0);
    float alpha = texSample.a * d.baseColor.a * in.color.a;
    if (alphaScissor && alpha < d.materialParams.z) {
        discard_fragment();
    }

    if (hasNormal && !libraryGrain) {
        float3 mapN = normalTex.sample(texSampler, (uv1 & 2u) ? in.uv2 : in.uv).xyz * 2.0 - 1.0;
        mapN.xy *= d.textureParams.x;
        float3 T = normalize(in.worldTangent);
        float3 B = normalize(in.worldBitangent);
        if (length(T) > 0.1 && length(B) > 0.1) {
            N = normalize(T * mapN.x + B * mapN.y + N * mapN.z);
        }
    }

    float3 V = normalize(f.cameraPos.xyz - in.worldPos);
    float3 L = normalize(f.sunDirEnergy.xyz);
    float2 nearUV = abs(in.shadowPos.xy / max(in.shadowPos.w,1e-5));
    float split = smoothstep(0.78, 0.98, max(nearUV.x, nearUV.y));
    float shadow = split >= 1 ? 1 : compute_shadow(in.shadowPos, in.position.xy, shadowMap, f.sunColorShadow.w);
    if (split > 0) {
        float4 farPos = f.farShadowViewProj * float4(in.worldPos, 1);
        float2 farUV = abs(farPos.xy / max(farPos.w,1e-5));
        float fade = 1.0 - smoothstep(0.87, 0.99, max(farUV.x,farUV.y));
        float distant = compute_shadow(farPos, in.position.xy, farShadowMap, f.sunColorShadow.w * fade);
        shadow = mix(shadow, distant, split);
    }
    float cloudSh = cloud_shadow_factor(in.worldPos.xz, f);
    float litShadow = shadow * cloudSh;
    float3 sunCol = f.sunColorShadow.rgb * f.sunDirEnergy.w;

    // Hemisphere Sky/Ground Ambient Fill (rich sky-blue top + warm grass/earth ground bounce!)
    float hemiT = clamp(0.5 + 0.5 * N.y, 0.0, 1.0);
    float3 hemiFill = mix(f.hemiGroundColor.rgb, f.ambientColor.rgb, hemiT) * f.ambientColor.w;
    // Saturated sky-tinted shadow color prevents muddy gray shadows
    float3 shadowAmbient = mix(hemiFill, hemiFill * 0.65 + f.shadowTint.rgb * 0.42, 0.45);
    float rimScale = f.postParams2.y;

    float3 color = float3(0.0);

    if (isField) {
        int surface_kind = int(d.customParams.x + 0.5);
        float3 paint = d.baseColor.rgb;
        float2 xz = in.worldPos.xz;
        float patch = brush_noise(xz * 0.39 + in.worldPos.y * 0.27);
        if (surface_kind == 1 || surface_kind == 2) {
            float meadow = brush_noise(xz * 0.28) + 0.28 * brush_noise(xz * 0.91);
            float3 low = float3(0.62, 0.85, 0.72);
            float3 high = float3(1.24, 1.12, 0.78);
            paint *= mix(low, high, smoothstep(0.28, 0.94, meadow));
            if (surface_kind == 1) {
                float brush = brush_noise(xz * float2(1.8, 4.2));
                paint *= 0.93 + 0.13 * brush + 0.06 * smoothstep(0.64, 0.72, brush);
            } else {
                // Blend grass blade normals upward so grass seamlessly merges into the painted meadow (classic Adventure/Venus trick!)
                N = normalize(mix(N, float3(0.0, 1.0, 0.0), 0.72));
                paint *= mix(float3(0.58, 0.74, 0.64), float3(1.28, 1.18, 0.92), smoothstep(0.0, 0.88, in.uv.y));
                if (in.color.r > 0.9 && in.color.b < 0.2) {
                    paint = mix(float3(0.95, 0.68, 0.16), float3(1.12, 0.96, 0.50), in.uv.y);
                }
            }
            // Sunlit emerald-gold wind waves shimmering across the grass sea
            float windWave = wind_response(f.windParams.z) * smoothstep(0.46, 0.86, gust_at(xz, f.windParams.xy, f.windParams.w));
            paint *= 1.0 + 0.16 * windWave;
        } else if (surface_kind == 3) {
            float leaves = 0.7 * patch + 0.30 * brush_noise((xz + in.worldPos.y) * 2.7);
            paint *= mix(float3(0.68, 0.84, 0.90), float3(1.12, 1.10, 0.85), smoothstep(0.36, 0.68, leaves));
        } else if (surface_kind == 4) {
            float strata = brush_noise(xz * 0.18 + in.worldPos.y * float2(0.1, 0.42));
            paint *= mix(float3(0.68, 0.84, 0.92), float3(1.16, 1.14, 1.03), smoothstep(0.32, 0.69, strata));
            float snow = smoothstep(0.73, 0.80, in.uv.y + 0.10 * (strata - 0.5) + 0.10 * N.y);
            paint = mix(paint, float3(0.72, 0.84, 0.86), snow * 0.84);
        } else if (surface_kind == 6) {
            float clay = brush_noise(xz * 1.65);
            float grit = brush_noise(xz * 9.0);
            paint *= 0.88 + 0.17 * clay + 0.10 * smoothstep(0.68, 0.78, grit);
        } else if (surface_kind == 7) {
            paint *= 0.89 + 0.17 * brush_noise(in.localPos.xz * float2(2.3, 29.0) + in.localPos.y * 1.7);
        } else if (surface_kind == 8) {
            float row = in.localPos.y * 5.0;
            float seam = smoothstep(0.85, 0.98, fract(row));
            float tile = brush_noise(float2(atan2(in.localPos.z, in.localPos.x) * 9.0, floor(row)));
            paint *= 0.86 + 0.25 * tile - 0.13 * seam;
        } else if (surface_kind == 9) {
            paint *= mix(0.86, 1.02, smoothstep(0.01, 0.075, abs(fract(in.localPos.y * 2.4) - 0.5)));
        } else if (surface_kind == 10) {
            float stripe = 1.0 - smoothstep(0.027, 0.041, abs(in.uv.x - 0.30 - 0.18 * abs(2.0 * in.uv.y - 1.0)));
            float hem = smoothstep(0.87, 0.97, abs(2.0 * in.uv.y - 1.0));
            paint = mix(paint, float3(0.96, 0.78, 0.36), max(stripe, 0.68 * hem));
            paint *= 0.82 + 0.18 * cos(in.uv.x * 11.0 - f.windParams.w * 6.0) * wind_response(f.windParams.z);
        } else if (surface_kind == 12) {
            float wash = brush_noise(in.worldPos.xz * 1.5 + in.worldPos.y * float2(0.46, 1.3));
            paint *= 0.91 + 0.12 * patch + 0.07 * smoothstep(0.4, 0.58, wash);
        } else if (surface_kind == 13) {
            // Open-world Venus island biome terrain: coastal sand -> sunlit emerald meadow -> stratified mossy cliff -> alpine snow!
            float waterY = d.uvTransform.x;
            float snowY  = d.uvTransform.y;
            float bioNoise = brush_noise(xz * 0.055) * 2.0 - 1.0;
            float meadow = brush_noise(xz * 0.22) + 0.30 * brush_noise(xz * 0.78);
            float brush = brush_noise(xz * float2(1.5, 3.6));
            float3 grassCol = paint * mix(float3(0.58, 0.84, 0.66), float3(1.26, 1.15, 0.74), smoothstep(0.24, 0.94, meadow));
            grassCol *= 0.92 + 0.14 * brush + 0.05 * smoothstep(0.64, 0.74, brush);
            float windWave = wind_response(f.windParams.z) * smoothstep(0.44, 0.86, gust_at(xz, f.windParams.xy, f.windParams.w));
            grassCol *= 1.0 + 0.17 * windWave;

            // Warm coastal sand & wet shore pebbles transitioning smoothly into seabed
            float sandGrain = brush_noise(xz * 1.9);
            float3 drySand = float3(0.74, 0.63, 0.43) * (0.92 + 0.14 * sandGrain);
            float3 wetSand = float3(0.36, 0.31, 0.23) * (0.90 + 0.14 * sandGrain);
            float3 seaBed  = float3(0.14, 0.28, 0.30) * (0.88 + 0.18 * sandGrain);
            float wetT = smoothstep(waterY + 0.65, waterY - 0.15, in.worldPos.y);
            float bedT = smoothstep(waterY - 0.35, waterY - 2.4, in.worldPos.y);
            float3 shoreCol = mix(mix(drySand, wetSand, wetT), seaBed, bedT);
            float beachMask = smoothstep(waterY + 1.55 + 0.45 * bioNoise, waterY + 0.30 + 0.25 * bioNoise, in.worldPos.y);

            // Stratified Adventure limestone cliffs + crisp rocky crevices + creeping emerald cliff moss
            float strata = brush_noise(xz * 0.16 + in.worldPos.y * float2(0.08, 0.72));
            float rockCrag = brush_noise(xz * 0.58 + in.worldPos.y * float2(0.32, 0.48));
            float strataBand = 0.5 + 0.5 * sin(in.worldPos.y * 2.15 + strata * 5.2);
            float3 cliffBase = mix(float3(0.24, 0.24, 0.25), float3(0.56, 0.50, 0.40), smoothstep(0.18, 0.80, strata * 0.55 + strataBand * 0.25 + rockCrag * 0.25));
            float3 cliffMoss = float3(0.20, 0.42, 0.18) * (0.82 + 0.28 * brush);
            float mossCap = smoothstep(0.54, 0.78, N.y) * smoothstep(0.22, 0.68, brush_noise(xz * 0.34));
            float3 cliffCol = mix(cliffBase, cliffMoss, mossCap * 0.62);
            float cliffMask = smoothstep(0.85, 0.64, N.y + 0.05 * bioNoise);

            // Crisp sunlit alpine snow crown with subtle cool periwinkle wind-drifts
            float snowDrift = brush_noise(xz * 0.48 + float2(in.worldPos.y * 0.2, 0.0));
            float3 snowCol = mix(float3(0.76, 0.84, 0.92), float3(0.95, 0.97, 0.99), smoothstep(0.25, 0.80, snowDrift));
            float snowMask = smoothstep(snowY - 2.4 + 1.4 * bioNoise, snowY + 0.9 + 1.1 * bioNoise, in.worldPos.y) * smoothstep(0.52, 0.74, N.y);

            paint = mix(grassCol, shoreCol, beachMask);
            paint = mix(paint, cliffCol, cliffMask);
            paint = mix(paint, snowCol, snowMask);
        } else {
            paint *= 0.96 + 0.08 * patch;
        }
        paint *= in.color.rgb;
        if (libraryGrain && hasAlbedo) {
            float3 source = texSample.rgb;
            float value = dot(source, float3(0.2126, 0.7152, 0.0722));
            float midtone = (surface_kind == 6) ? 0.081 : 0.041;
            float detail = clamp(pow(max(value, 0.001) / midtone, 0.70), 0.20, 2.25);
            paint = mix(paint * detail, pow(max(source, float3(0.0)), float3(0.67)), 0.42);
            if (hasNormal) {
                float3 mapN = (normalTex.sample(texSampler, in.uv).xyz * 2.0 - 1.0) * float3(0.65, 0.65, 1.0);
                float3 T = normalize(in.worldTangent);
                float3 B = normalize(in.worldBitangent);
                if (length(T) > 0.1 && length(B) > 0.1) {
                    N = normalize(T * mapN.x + B * mapN.y + N * mapN.z);
                }
            }
        }
        float rough = d.materialParams.x;
        float3 emit = float3(0.0);
        int wettable = int(d.customParams.z + 0.5);
        float wetness = d.customParams.w;
        if (wettable != 0 && wetness > 0.0) {
            float top = smoothstep(0.14, 0.90, N.y);
            float grain = brush_noise(in.worldPos.xz * (wettable == 1 ? float2(1.7, 13.0) : float2(1.8, 1.8)));
            float film = wetness * (0.32 + 0.68 * top) * smoothstep(-0.42, 0.55, wetness + 0.37 * grain - 0.20);
            float pool = smoothstep(0.35, 0.78, wetness + 0.62 * (grain - 0.44)) * top;
            paint = paint * mix(float3(1.0), wettable == 1 ? float3(0.45, 0.50, 0.54) : float3(0.40, 0.34, 0.30), film);
            float grazing = pow(1.0 - max(dot(N, V), 0.0), 2.5);
            paint = mix(paint, f.skyHorizon.rgb * 0.55, film * pool * (0.08 + 0.38 * grazing));
            emit = f.skyHorizon.rgb * 0.16 * film * pool * grazing;
            rough = mix(rough, 0.16, film * pool);
        }

        float n = dot(N, L);
        if (surface_kind == 2) n = 0.42 + 0.54 * abs(n);
        if (surface_kind == 3) n = 0.20 + 0.78 * n;
        if (surface_kind == 10 || surface_kind == 9) n = 0.22 + 0.72 * abs(n);
        float softness = (renderStyle == 1) ? 0.035 : ((surface_kind == 1 || surface_kind == 2 || surface_kind == 4 || surface_kind == 13) ? 0.18 : 0.065);
        float mid = smoothstep(-0.06 - softness, -0.06 + softness, n);
        float high = smoothstep(0.52 - softness, 0.52 + softness, n);
        // Venus warm-lit / cool-shadow color-temperature ramp
        float3 band = float3(0.08, 0.14, 0.22) + mid * float3(0.48, 0.47, 0.39) + high * float3(0.48, 0.43, 0.32);

        // Backlit Foliage & Cloth Translucency (Venus EffectLeafCurve)
        float3 sss = float3(0.0);
        if (shadingClass == 2 || shadingClass == 3) {
            float back = pow(max(dot(V, -L), 0.0), 3.0);
            float tipMask = (surface_kind == 2) ? smoothstep(0.25, 1.0, in.uv.y) : 1.0;
            float3 sssTint = (shadingClass == 3) ? float3(1.10, 0.92, 0.68) : float3(0.95, 1.15, 0.42);
            sss = paint * sunCol * sssTint * (0.28 * back + 0.10 * smoothstep(-0.2, 0.5, -n)) * tipMask * litShadow;
        }

        // Stylized Fresnel Rim Light
        float fresnel = pow(1.0 - max(dot(N, V), 0.0), 3.4);
        float3 rim = float3(0.0);
        if (surface_kind == 3 || surface_kind == 11 || surface_kind == 8 || surface_kind == 10) {
            rim = sunCol * fresnel * smoothstep(-0.05, 0.65, n) * (0.26 * rimScale) * litShadow;
        }

        float glint = pow(max(dot(N, normalize(L + V)), 0.0), mix(64.0, 14.0, rough));
        float3 spec = sunCol * smoothstep(0.84, 0.96, glint) * (1.0 - rough) * 0.18 * litShadow;
        float3 amb = mix(shadowAmbient, hemiFill, litShadow);
        color = paint * (amb + sunCol * band * litShadow) + sss + rim + spec + emit;
    } else if (renderStyle == 3) {
        // Explicit PBR mode (pure Cook-Torrance GGX when user selects render_style="pbr")
        float3 albedo = d.baseColor.rgb * texSample.rgb * in.color.rgb;
        float rough = clamp(d.materialParams.x * (hasRough ? roughTex.sample(texSampler, (uv1 & 4u) ? in.uv2 : in.uv).g : 1.0), 0.04, 1.0);
        float metal = clamp(d.materialParams.y * (hasMetal ? metalTex.sample(texSampler, (uv1 & 8u) ? in.uv2 : in.uv).b : 1.0), 0.0, 1.0);
        float ao = hasAO ? mix(1.0, aoTex.sample(texSampler, (uv1 & 16u) ? in.uv2 : in.uv).r, d.textureParams.y) : 1.0;
        float3 F0 = mix(float3(0.04), albedo, metal);
        float3 H = normalize(L + V);
        float NdotL = max(dot(N, L), 0.0);
        float NdotV = max(dot(N, V), 0.001);
        float NdotH = max(dot(N, H), 0.0);
        float a = rough * rough;
        float a2 = a * a;
        float denom = (NdotH * NdotH * (a2 - 1.0) + 1.0);
        float D = a2 / (PI_F * denom * denom + 1e-6);
        float k = (rough + 1.0) * (rough + 1.0) * 0.125;
        float G = (NdotV / (NdotV * (1.0 - k) + k)) * (NdotL / (NdotL * (1.0 - k) + k));
        float3 F = F0 + (1.0 - F0) * pow(1.0 - max(dot(H, V), 0.0), 5.0);
        float3 spec = (D * G * F) / max(4.0 * NdotV * NdotL, 0.001);
        float3 kD = (1.0 - F) * (1.0 - metal);
        float3 direct = (kD * albedo / PI_F + spec) * sunCol * NdotL * litShadow;
        float3 ambient = albedo * hemiFill * ao;
        float3 emit = d.emission.rgb * d.emission.w * (hasEmit ? emitTex.sample(texSampler, (uv1 & 32u) ? in.uv2 : in.uv).rgb : float3(1.0));
        color = ambient + direct + emit;
    } else {
        // ====================================================================
        // Authentic Venus Stylized Hybrid Shader for ALL .glb Models, Characters,
        // Buildings, Trees, Props & Primitives! (toon_1114 / EffectLeafCurve / toon_HL)
        // ====================================================================
        float3 albedo = d.baseColor.rgb * texSample.rgb * in.color.rgb;
        float rough = clamp(d.materialParams.x * (hasRough ? roughTex.sample(texSampler, (uv1 & 4u) ? in.uv2 : in.uv).g : 1.0), 0.06, 1.0);
        float metal = clamp(d.materialParams.y * (hasMetal ? metalTex.sample(texSampler, (uv1 & 8u) ? in.uv2 : in.uv).b : 1.0), 0.0, 1.0);
        float ao = hasAO ? mix(1.0, aoTex.sample(texSampler, (uv1 & 16u) ? in.uv2 : in.uv).r, d.textureParams.y) : 1.0;

        float NdotL = dot(N, L);
        float NdotV = max(dot(N, V), 0.001);
        float3 H = normalize(L + V);
        float NdotH = max(dot(N, H), 0.0);

        float3 directDiff = float3(0.0);
        float3 specTerm = float3(0.0);
        float3 rimTerm = float3(0.0);
        float3 sssTerm = float3(0.0);

        if (shadingClass == 1 || renderStyle == 1) {
            // Character / Cel-Shaded Class (Venus toon_1114 crisp 2-step + warm terminator + luminous rim!)
            float litVal = NdotL * litShadow;
            float celSoft = (renderStyle == 1) ? 0.045 : 0.085;
            float celBand = smoothstep(0.02 - celSoft, 0.02 + celSoft, litVal);
            float hiBand  = smoothstep(0.58 - celSoft, 0.58 + celSoft, litVal);
            // Subtle warm terminator bounce right on the shadow line (iconic anime/Venus touch!)
            float termBand = exp(-pow((litVal - 0.03) * 7.5, 2.0)) * 0.14;
            float3 toonRamp = mix(f.shadowTint.rgb * 0.28, float3(0.94, 0.93, 0.88), celBand)
                            + hiBand * float3(0.18, 0.16, 0.10)
                            + termBand * float3(0.85, 0.52, 0.30);
            directDiff = albedo * sunCol * toonRamp;

            // Stylized crisp toon highlight (toon_HL)
            float specPow = mix(56.0, 12.0, rough);
            float specMask = smoothstep(0.62, 0.82, pow(NdotH, specPow)) * (1.0 - 0.65 * rough);
            float3 specTint = mix(float3(1.0), albedo, metal);
            specTerm = sunCol * specTint * specMask * (0.34 + 0.45 * metal) * litShadow;

            // Iconic Venus luminous silhouette rim light!
            float fresnel = pow(1.0 - NdotV, 2.75);
            float rimStep = smoothstep(0.28, 0.68, fresnel);
            float sunRimMask = smoothstep(-0.25, 0.55, NdotL) * litShadow;
            float skyRimMask = smoothstep(-0.2, 0.7, N.y);
            rimTerm = sunCol * rimStep * sunRimMask * (0.42 * rimScale)
                    + f.skyHorizon.rgb * fresnel * skyRimMask * (0.16 * rimScale);
        } else if (shadingClass == 2) {
            // Foliage / ArtLibrary Trees & Bushes (Venus EffectLeafCurve: soft wrapped light + golden backlit SSS!)
            float wrapped = clamp((NdotL + 0.45) / 1.45, 0.0, 1.0);
            float band1 = smoothstep(0.18, 0.48, wrapped);
            float band2 = smoothstep(0.60, 0.85, wrapped);
            float3 leafRamp = float3(0.12, 0.18, 0.22) + band1 * float3(0.56, 0.58, 0.46) + band2 * float3(0.36, 0.34, 0.22);
            directDiff = albedo * sunCol * leafRamp * litShadow;
            // Warm backlit translucency glowing through leaves
            float back = pow(max(dot(V, -L), 0.0), 2.8);
            sssTerm = albedo * sunCol * float3(1.05, 1.20, 0.48) * (0.42 * back + 0.14 * (1.0 - wrapped)) * litShadow;
            float fresnel = pow(1.0 - NdotV, 3.2);
            rimTerm = sunCol * fresnel * smoothstep(0.0, 0.7, NdotL) * (0.28 * rimScale) * litShadow;
        } else if (shadingClass == 6) {
            // Stylized Venus Deep-Water Volume (Beer-Lambert depth absorption + 3D Gerstner slope + caustics + Fresnel!)
            float t = f.cameraPos.w;
            float2 p = in.worldPos.xz;
            float depthM = max(d.uvTransform.w, 1.0);
            float depthFactor = 1.0 - exp(-depthM * 0.22); // Beer-Lambert optical absorption (shallow aqua -> deep sapphire!)
            float2 warp = float2(
                brush_noise(p * 0.42 + float2(t * 0.25, -t * 0.18)),
                brush_noise(p * 0.42 + float2(-t * 0.21, t * 0.28) + 7.3)
            );
            float n1 = brush_noise((p + warp * 1.35) * 0.95 - float2(t * 0.65, t * 0.22));
            float n2 = brush_noise((p - warp * 0.90) * 1.85 + float2(t * 0.35, -t * 0.55));
            float dx = brush_noise((p + float2(0.18, 0.0) + warp * 1.1) * 1.1 - float2(t * 0.65, 0.0)) - n1;
            float dz = brush_noise((p + float2(0.0, 0.18) + warp * 1.1) * 1.1 - float2(t * 0.65, 0.0)) - n1;
            float3 wN = normalize(N + float3(dx * 0.48, 0.0, dz * 0.48));
            float fresnel = clamp(0.08 + 0.86 * pow(1.0 - max(dot(wN, V), 0.0), 3.6), 0.08, 0.92);
            float3 reflSky = mix(f.skyHorizon.rgb, f.skyZenith.rgb, clamp(0.32 + 0.55 * V.y, 0.0, 1.0));
            // Organic wispy Venus water caustic threads & wave-crest whitecaps
            float ridge = 1.0 - abs(n1 * 2.0 - 1.0);
            float ridge2 = 1.0 - abs(n2 * 2.0 - 1.0);
            float caust = smoothstep(0.68, 0.95, ridge * 0.62 + ridge2 * 0.45);
            float waveSlope = clamp(1.0 - N.y, 0.0, 1.0);
            float crest = smoothstep(0.80, 0.95, n1 * 0.65 + n2 * 0.35 + waveSlope * 2.8);
            float3 shallowCol = albedo * float3(0.75, 1.08, 1.08);
            float3 midCol     = albedo * float3(0.38, 0.74, 0.92);
            float3 abyssCol   = float3(0.03, 0.17, 0.36); // Iconic Meadow deep ocean sapphire!
            float3 baseTint   = mix(shallowCol, mix(midCol, abyssCol, depthFactor), clamp(depthFactor * 0.85 + 0.15, 0.0, 1.0));
            float3 waterBody  = mix(baseTint, shallowCol * 1.08, clamp(n1 * 0.32 + caust * (0.55 - 0.25 * depthFactor), 0.0, 1.0));
            waterBody = mix(waterBody, float3(0.96, 0.99, 1.0), crest * 0.48);
            float3 Hw = normalize(L + V);
            float sunGlint = pow(max(dot(wN, Hw), 0.0), 88.0) * litShadow * (1.0 - f.yFogParams.w * 0.75);
            directDiff = mix(waterBody * (0.48 + 0.62 * max(dot(wN, L), 0.0) * litShadow), reflSky * 1.04, fresnel * 0.62);
            specTerm = sunCol * (sunGlint * 1.35 + caust * 0.10 * litShadow);
            alpha = clamp(d.baseColor.a * (0.76 + 0.22 * depthFactor) + fresnel * 0.24 + crest * 0.16, 0.56, 0.93);
        } else {
            // World / Architecture / Buildings / Props (Painterly Venus 3-band hybrid preserving hand-painted texture!)
            float soft = (renderStyle == 2) ? 0.22 : 0.13;
            float mid  = smoothstep(-0.04 - soft, -0.04 + soft, NdotL);
            float high = smoothstep(0.54 - soft, 0.54 + soft, NdotL);
            float3 archRamp = float3(0.06, 0.10, 0.16) + mid * float3(0.56, 0.54, 0.47) + high * float3(0.42, 0.39, 0.31);
            // Preserve metallic look on hardware/metal parts while keeping stone/plaster/wood painterly
            float3 diffAlbedo = albedo * (1.0 - 0.65 * metal);
            directDiff = diffAlbedo * sunCol * archRamp * litShadow;

            float specPow = mix(72.0, 14.0, rough);
            float glint = pow(NdotH, specPow);
            float specVal = mix(smoothstep(0.76, 0.94, glint) * 0.22, glint * 0.75, metal) * (1.0 - 0.72 * rough);
            float3 F0 = mix(float3(0.06), albedo, metal);
            specTerm = sunCol * (F0 + 0.28) * specVal * litShadow;

            float fresnel = pow(1.0 - NdotV, 3.8);
            rimTerm = sunCol * fresnel * smoothstep(0.05, 0.75, NdotL) * (0.18 * rimScale) * litShadow
                    + f.skyHorizon.rgb * fresnel * max(N.y, 0.0) * (0.08 * rimScale);
        }

        // Sky-tinted ambient in shadows, luminous hemisphere fill in lit areas
        float3 amb = mix(shadowAmbient, hemiFill, clamp(litShadow * 0.65 + 0.35, 0.0, 1.0)) * ao;
        float3 emit = d.emission.rgb * d.emission.w * (hasEmit ? emitTex.sample(texSampler, (uv1 & 32u) ? in.uv2 : in.uv).rgb : float3(1.0));
        // Emissive glass/lanterns boost cleanly into HDR bloom range!
        if (shadingClass == 5) {
            emit *= 1.35;
        }
        color = albedo * amb + directDiff + sssTerm + specTerm + rimTerm + emit;
    }

    // Dynamic Point / Spot Lights (e.g. Pasture warm orange lanterns!)
    int lightCount = int(f.dropGrid.w + 0.5);
    float3 albedoForLights = d.baseColor.rgb * texSample.rgb;
    for (int i = 0; i < lightCount && i < 16; i++) {
        float3 lpos = f.lights[i].posRange.xyz;
        float range = max(f.lights[i].posRange.w, 0.01);
        float3 toL = lpos - in.worldPos;
        float dist = length(toL);
        if (dist >= range) continue;
        float3 ld = toL / max(dist, 0.0001);
        float atten = pow(clamp(1.0 - dist / range, 0.0, 1.0), 1.85);
        if (f.lights[i].dirSpot.w > -1.5) {
            float spotCos = dot(-ld, normalize(f.lights[i].dirSpot.xyz));
            atten *= smoothstep(f.lights[i].dirSpot.w, min(1.0, f.lights[i].dirSpot.w + 0.08), spotCos);
        }
        float ndl = 0.25 + 0.75 * max(dot(N, ld), 0.0);
        color += albedoForLights * f.lights[i].colorEnergy.rgb * f.lights[i].colorEnergy.w * ndl * atten * 0.58;
    }

    color = apply_venus_fog(color, in.worldPos, f);
    return float4(color, alpha);
}

// ============================================================================
// 4. Stylized Venus Creek Water Shader (Caustics + Sky Reflection + HDR Glints)
// ============================================================================

struct WaterOut {
    float4 position [[position]];
    float3 surfaceWorld;
    float2 river;
};

vertex WaterOut water_vertex(
    VertexIn in [[stage_in]],
    constant FrameUniforms &f [[buffer(0)]],
    constant DrawUniforms &d [[buffer(1)]],
    texture2d<float> waveField [[texture(0)]],
    sampler linSamp [[sampler(0)]]
) {
    float3 local = in.position;
    float2 worldXZ = (d.model * float4(local, 1.0)).xz;
    local.y += creek_wave(in.uv2, f.creekParams) + sample_resolved_wave(worldXZ, f, waveField, linSamp);
    float4 wp = d.model * float4(local, 1.0);
    WaterOut out;
    out.position = f.viewProj * wp;
    out.surfaceWorld = wp.xyz;
    out.river = in.uv2;
    return out;
}

inline float sample_bed_height(float2 worldXZ, constant FrameUniforms &f, texture2d<float> bedTex) {
    float2 grid = clamp(worldXZ - f.bedOrigin.xz + float2(40.0, 39.0), float2(0.0), float2(79.9999, 77.9999));
    uint2 i = uint2(floor(grid));
    float2 fr = fract(grid);
    float a = bedTex.read(i).r;
    float b = bedTex.read(i + uint2(1, 0)).r;
    float c = bedTex.read(i + uint2(0, 1)).r;
    float d = bedTex.read(i + uint2(1, 1)).r;
    return f.bedOrigin.y + (fr.x + fr.y <= 1.0 ? a + (b - a) * fr.x + (c - a) * fr.y : d + (c - d) * (1.0 - fr.x) + (b - d) * (1.0 - fr.y));
}

// Animated stylized Voronoi-interference water caustics on shallow creek bed
inline float water_caustics(float2 uv, float t) {
    float2 p1 = uv * 2.1 + float2(t * 0.42, sin(uv.y * 1.4 + t * 0.6) * 0.3);
    float2 p2 = uv * 2.8 - float2(t * 0.31, cos(uv.x * 1.3 - t * 0.5) * 0.25);
    float a = abs(brush_noise(p1) * 2.0 - 1.0);
    float b = abs(brush_noise(p2) * 2.0 - 1.0);
    float web = (1.0 - smoothstep(0.0, 0.22, a)) + (1.0 - smoothstep(0.0, 0.24, b));
    return clamp(web * 0.55, 0.0, 1.0);
}

inline float flow_marks(float2 p) {
    float2 cells = p * float2(0.61, 2.65);
    cells.y += 0.31 * sin(1.3 * p.x + 0.37 * p.y);
    float2 id = floor(cells);
    float2 xy = fract(cells) - 0.5;
    float seed = brush_hash(id);
    xy.y += 0.42 * (brush_hash(id + 7.0) - 0.5) + (1.5 * xy.x * xy.x - 0.05) * sin(seed * 17.0);
    float2 radius = float2(0.095 + 0.20 * seed, 0.026 + 0.046 * seed);
    float shape = length(xy / radius);
    return (1.0 - smoothstep(0.55, 1.25 + min(fwidth(shape), 1.0) * 0.5, shape)) * smoothstep(0.54, 0.94, seed);
}

inline float stone_foam(float2 xz, float drift, float mottling, constant FrameUniforms &f) {
    float foam = 0.0;
    int stoneCount = int(f.bedOrigin.w + 0.5);
    float flow = f.creekParams.y;
    for (int i = 0; i < stoneCount && i < 12; i++) {
        float4 stone = f.stones[i];
        float2 p = xz - stone.xy;
        float gap = (length(p / max(stone.zw, float2(0.015))) - 1.0) * min(stone.z, stone.w);
        float ring = 1.0 - smoothstep(0.023, 0.095, abs(gap - 0.085 - 0.065 * mottling));
        float along = p.x * (flow < 0.0 ? -1.0 : 1.0);
        float wake_z = abs(p.y) - (stone.w * 0.77 + along * 0.18 + 0.032 * sin(along * 8.0 - drift * 4.0));
        float wake = (1.0 - smoothstep(0.018, 0.066, abs(wake_z))) * smoothstep(0.05, 0.25, along)
            * (1.0 - smoothstep(0.45, 2.0, along)) * min(abs(flow), 1.0);
        foam = max(foam, max(ring, wake) * smoothstep(0.20, 0.56, mottling));
    }
    return foam;
}

inline float3 contact_crest(float2 p, float depth, constant FrameUniforms &f) {
    float3 sum = float3(0.0);
    int contactCount = int(f.waveGrid.w + 0.5);
    float stream_time = f.creekParams.x;
    float flow = f.creekParams.y;
    for (int i = 0; i < contactCount && i < 12; i++) {
        float4 hit = f.contacts[i];
        float age = stream_time - hit.z;
        if (age < 0.0 || age > 1.32) continue;
        float2 d = p - hit.xy - float2(flow * age * 0.32, 0.0);
        float power = abs(hit.w);
        float hull_mask = 1.0;
        if (hit.w < 0.0) {
            float along = d.x * (flow >= 0.0 ? 1.0 : -1.0);
            hull_mask = (1.0 - smoothstep(-0.08, 0.12, along)) * smoothstep(0.03, 0.18, abs(d.y));
            d.x *= 0.74;
            d.y *= 1.25;
        }
        float r = length(d);
        float edge = 0.067 + age * (0.73 + 0.18 * power);
        float dist = r - edge;
        float envelope = hull_mask * power * (1.0 - smoothstep(0.20, 1.32, age)) * smoothstep(0.008, 0.10, depth);
        float width = 0.018 + 0.013 * age + 0.35 * min(0.04, fwidth(r));
        float crest = 1.0 - smoothstep(width, 2.4 * width, abs(dist));
        float inner = (1.0 - smoothstep(width, 2.0 * width, abs(dist + 0.13))) * smoothstep(0.18, 0.34, age);
        float2 n = d / max(0.01, r);
        sum.xy += envelope * n * (0.42 * crest - 0.24 * inner) * clamp(dist / width, -1.0, 1.0);
        sum.z += envelope * (crest + 0.42 * inner) * (0.71 + 0.29 * sin(dot(n, float2(11.0, 7.0)) + 3.0 * age));
    }
    return sum;
}

inline float3 capillary_rings(float2 p, float depth, constant FrameUniforms &f, texture2d<float> impactTex) {
    if (f.rainParams.w < 0.5) return float3(0.0);
    int2 cell = int2(floor((p - f.dropGrid.xy) / max(f.dropGrid.z, 0.001)));
    int2 sz = int2(impactTex.get_width(), impactTex.get_height());
    float2 slope = float2(0.0);
    float ink = 0.0;
    float clock_s = f.creekParams.x;
    float flow = f.creekParams.y;
    for (int z = -1; z <= 1; z++) {
        for (int x = -1; x <= 1; x++) {
            int2 id = cell + int2(x, z);
            if (id.x < 0 || id.y < 0 || id.x >= sz.x || id.y >= sz.y) continue;
            float4 src = impactTex.read(uint2(id));
            if (src.w < 0.0) continue;
            float period = drop_period(src.w);
            float phase = clock_s / period + src.z;
            float age = fract(phase) * period;
            if (age > 0.78 || age > clock_s) continue;
            float bin = age * 10.0;
            int bi = int(bin);
            float amount = mix(sample_recent_rate(f, bi), sample_recent_rate(f, bi + 1), fract(bin));
            float power = drop_gate(src.w, floor(phase), amount);
            float2 delta = p - src.xy - float2(0.34 * flow * age, 0.0);
            float r = length(delta);
            float front = age * mix(0.53, 0.92, smoothstep(0.0, 0.7, depth));
            float d = r - front;
            float envelope = exp(-d * d / 0.0054) * exp(-2.8 * age) * smoothstep(0.0, 0.035, age)
                * (1.0 - smoothstep(0.60, 0.78, age)) * power;
            float angle = 85.0 * d;
            slope += delta / max(0.018, r) * cos(angle) * envelope * 0.21;
            float arc = 0.75 + 0.25 * dot(delta / max(r, 0.018), float2(-0.6, -0.8));
            ink = max(ink, arc * envelope * smoothstep(0.13, 0.90, cos(angle)));
        }
    }
    return float3(slope, ink);
}

fragment float4 water_fragment(
    WaterOut in [[stage_in]],
    constant FrameUniforms &f [[buffer(0)]],
    constant DrawUniforms &d [[buffer(1)]],
    texture2d<float> bedTex [[texture(0)]],
    texture2d<float> waveField [[texture(1)]],
    texture2d<float> impactTex [[texture(2)]],
    sampler linSamp [[sampler(0)]]
) {
    uint flags = uint(d.materialParams.w + 0.5);
    bool inspectLayers = (flags & 512u) != 0;
    bool inspectRain   = (flags & 1024u) != 0;

    float depth = max(in.surfaceWorld.y - sample_bed_height(in.surfaceWorld.xz, f, bedTex), 0.0);
    float shoal = 1.0 - smoothstep(0.05, 0.74, depth);
    float drift = f.creekParams.x * f.creekParams.y;
    float2 current = float2(in.river.x - drift, in.river.y);
    float2 bed = in.surfaceWorld.xz - f.bedOrigin.xz;
    float sand = brush_noise(bed * 2.8) + 0.3 * brush_noise(bed * 7.8);
    float3 shallow = mix(d.baseColor.rgb, float3(0.42, 0.54, 0.32), 0.58) * (0.84 + 0.30 * sand);
    float2 gravel = bed * float2(3.6, 4.8);
    float2 pebble = fract(gravel) - 0.5 + 0.35 * float2(brush_hash(floor(gravel)) - 0.5, brush_hash(floor(gravel) + 5.7) - 0.5);
    float stone = 1.0 - smoothstep(0.12, 0.21, length(pebble * float2(0.8, 1.25)));
    shallow *= 1.0 + stone * (0.25 * brush_hash(floor(gravel) + 2.0) - 0.16);
    float3 deep = d.baseColor.rgb * float3(0.48, 0.88, 0.96);
    float ribbons = brush_noise(current * float2(0.66, 2.7) + 0.29 * sin(in.river.yx * 1.2));
    float3 paint = mix(deep * (0.79 + 0.30 * ribbons + 0.08 * smoothstep(0.49, 0.62, ribbons)), shallow, shoal);

    float phase = creek_wave(in.river, f.creekParams);
    float dx = (creek_wave(in.river + float2(0.028, 0.0), f.creekParams) - phase) / 0.028;
    float dz = (creek_wave(in.river + float2(0.0, 0.028), f.creekParams) - phase) / 0.028;
    float2 p = in.surfaceWorld.xz;
    float3 rings = capillary_rings(p, depth, f, impactTex);
    float3 contact = contact_crest(p, depth, f);
    float microX = (brush_noise(current * float2(1.9, 3.3)) - 0.5) * 0.08;
    float microZ = (brush_noise(current * float2(2.3, 2.7) + 9.1) - 0.5) * 0.08;
    dx += microX + contact.x + (sample_resolved_wave(p + float2(0.12, 0.0), f, waveField, linSamp) - sample_resolved_wave(p - float2(0.12, 0.0), f, waveField, linSamp)) / 0.24 + rings.x;
    dz += microZ + contact.y + (sample_resolved_wave(p + float2(0.0, 0.12), f, waveField, linSamp) - sample_resolved_wave(p - float2(0.0, 0.12), f, waveField, linSamp)) / 0.24 + rings.y;
    float3 n = normalize(float3(-dx, 1.0, -dz));

    float broken = brush_noise(current * float2(2.8, 5.3));
    float shore = (1.0 - smoothstep(0.015, 0.062, abs(depth - 0.054 - 0.066 * broken))) * smoothstep(0.18, 0.54, broken);
    float lace = (1.0 - smoothstep(0.014, 0.050, abs(depth - 0.18 - 0.10 * broken))) * smoothstep(0.49, 0.76, ribbons);
    float foam = max(max(shore, 0.68 * lace), stone_foam(in.surfaceWorld.xz, drift, broken, f));

    if (inspectLayers) {
        return float4(shoal, foam, min(depth, 1.0), 1.0);
    }
    if (inspectRain) {
        return float4(rings.z, clamp(0.5 + sample_resolved_wave(p, f, waveField, linSamp) * 20.0, 0.0, 1.0), f.rainParams.x, 1.0);
    }

    float3 eye = normalize(f.cameraPos.xyz - in.surfaceWorld);
    float fresnel = pow(1.0 - max(dot(eye, n), 0.0), 2.5);
    float3 into = refract(-eye, n, 1.0 / 1.333);
    float2 bottom = bed + into.xz * depth / max(0.24, -into.y);
    float2 cobbles = bottom * float2(2.8, 4.4);
    float2 centre = fract(cobbles) - 0.5 + 0.31 * float2(brush_hash(floor(cobbles)) - 0.5, brush_hash(floor(cobbles) + 4.2) - 0.5);
    float pebble_mask = 1.0 - smoothstep(0.13, 0.37, length(centre * float2(0.80, 1.23)));
    float3 bottom_color = mix(float3(0.32, 0.42, 0.27), float3(0.44, 0.48, 0.36), brush_noise(bottom * 2.1))
        * (1.0 + pebble_mask * (0.34 * brush_hash(floor(cobbles) + 2.3) - 0.18));

    // Sunlit Venus water caustics dancing on shallow pebbles!
    bool overcast = f.fogRange.w > 0.5;
    float cloudSh = cloud_shadow_factor(in.surfaceWorld.xz, f);
    float caust = water_caustics(bottom, f.creekParams.x + f.cameraPos.w * 0.4) * (overcast ? 0.16 : 0.48) * cloudSh * (1.0 - f.yFogParams.w * 0.7);
    bottom_color += f.sunColorShadow.rgb * caust * (0.45 + 0.55 * shoal);

    float3 transmission = exp(-float3(3.2, 1.9, 1.6) * depth / max(0.38, -into.y));
    paint = mix(paint, bottom_color, 0.62 * transmission);

    // Reflect authentic Rayleigh/Mie atmospheric sky!
    float3 reflRay = reflect(-eye, n);
    reflRay.y = abs(reflRay.y) * 0.85 + 0.05;
    float3 reflected = eval_venus_sky_base(normalize(reflRay), f);

    float crest = smoothstep(0.36, 0.84, phase / max(f.creekParams.z, 0.0001))
        * smoothstep(0.59, 0.81, ribbons) * smoothstep(0.0, 0.055, f.creekParams.z);
    float flecks = flow_marks(current) * min(abs(f.creekParams.y), 1.0);
    paint = mix(paint, reflected, 0.10 + 0.30 * fresnel);
    paint = mix(paint, float3(0.80, 0.94, 0.90), clamp(0.86 * foam + (0.54 * flecks + 0.22 * crest) * (1.0 - 0.52 * f.rainParams.x), 0.0, 0.94));
    paint = mix(paint, reflected * 0.55 + float3(0.24, 0.34, 0.36), min(0.82, 1.25 * rings.z));
    paint = mix(paint, float3(0.84, 0.96, 0.92), min(0.94, 1.4 * contact.z));

    float3 L = normalize(f.sunDirEnergy.xyz);
    float3 sunCol = f.sunColorShadow.rgb * f.sunDirEnergy.w;
    float diffuse = (0.38 + 0.62 * max(dot(n, L), 0.0)) * cloudSh;
    float rough = clamp(d.materialParams.x * 0.68, 0.06, 0.94);
    float glintNoise = brush_noise(current * float2(3.7, 6.2));
    float sparkle = smoothstep(0.986, 0.9985, max(dot(n, normalize(L + eye)), 0.0)) * smoothstep(0.32, 0.78, glintNoise);
    float dayGlintMask = smoothstep(0.10, 0.36, L.y) * (1.0 - 0.85 * f.yFogParams.w);
    // HDR sunlit glints subtly trigger Venus Bloom in daylight, silky smooth water at night!
    float3 spec = sunCol * sparkle * (overcast ? 0.05 : 1.05) * dayGlintMask * (1.0 - 0.65 * rough) * cloudSh;
    float3 emit = reflected * (0.045 + 0.16 * fresnel) + float3(0.085, 0.095, 0.088) * (foam + contact.z);
    float3 col = paint * (f.ambientColor.rgb * f.ambientColor.w + sunCol * diffuse) + spec + emit;
    col = apply_venus_fog(col, in.surfaceWorld, f);
    return float4(col, 1.0);
}

// ============================================================================
// 5. Post-Processing Pipeline (Fullscreen Triangle + SSAO + 4-Mip Venus Bloom
//    + Radial Sun Shafts + Filmic Tone Mapping + Venus Color Grading)
// ============================================================================

struct PostOut {
    float4 position [[position]];
    float2 uv;
};

vertex PostOut post_vertex(uint vid [[vertex_id]]) {
    float2 pos[3] = { float2(-1.0, -1.0), float2(3.0, -1.0), float2(-1.0, 3.0) };
    PostOut out;
    out.position = float4(pos[vid], 0.0, 1.0);
    out.uv = float2(pos[vid].x * 0.5 + 0.5, 0.5 - pos[vid].y * 0.5);
    return out;
}

inline float3 reconstruct_world_pos(float2 uv, float depth, constant FrameUniforms &f) {
    float2 ndc = float2(uv.x * 2.0 - 1.0, 1.0 - uv.y * 2.0);
    float4 wp = f.invViewProj * float4(ndc, depth, 1.0);
    return wp.xyz / max(abs(wp.w), 1e-6);
}

// Pass 3a: Half-Res Screen-Space Ambient Occlusion (Contact Crevice Grounding)
fragment float4 ssao_fragment(
    PostOut in [[stage_in]],
    constant FrameUniforms &f [[buffer(0)]],
    depth2d<float> depthTex [[texture(0)]],
    sampler clampSamp [[sampler(0)]]
) {
    float d0 = depthTex.sample(clampSamp, in.uv);
    if (d0 >= 0.9995 || f.postParams2.x <= 0.001) {
        return float4(1.0);
    }
    float3 p0 = reconstruct_world_pos(in.uv, d0, f);
    float distCam = length(p0 - f.cameraPos.xyz);
    if (distCam > 85.0) return float4(1.0);

    float2 texel = 1.0 / float2(max(1u, depthTex.get_width()), max(1u, depthTex.get_height()));
    float dR = depthTex.sample(clampSamp, in.uv + float2(texel.x, 0.0));
    float dU = depthTex.sample(clampSamp, in.uv + float2(0.0, texel.y));
    float3 pR = reconstruct_world_pos(in.uv + float2(texel.x, 0.0), dR, f);
    float3 pU = reconstruct_world_pos(in.uv + float2(0.0, texel.y), dU, f);
    float3 n0 = normalize(cross(pU - p0, pR - p0) + float3(0.0, 1e-5, 0.0));

    // Screen-space radius scaled gently by distance
    float radiusPx = clamp(24.0 / max(distCam * 0.25, 0.7), 4.0, 26.0);
    float2 radUV = texel * radiusPx;
    float rot = brush_hash(floor(in.position.xy)) * TAU_F;
    float worldRadius = clamp(0.45 + distCam * 0.045, 0.45, 2.4);

    float occ = 0.0;
    const int TAPS = 10;
    for (int i = 0; i < TAPS; i++) {
        float fi = (float(i) + 0.5) / float(TAPS);
        float ang = rot + float(i) * 2.39996323; // Golden angle
        float2 ofs = float2(cos(ang), sin(ang)) * (fi * radUV);
        float2 suv = clamp(in.uv + ofs, float2(0.001), float2(0.999));
        float ds = depthTex.sample(clampSamp, suv);
        if (ds >= 0.9995) continue;
        float3 ps = reconstruct_world_pos(suv, ds, f);
        float3 v = ps - p0;
        float len = length(v);
        if (len > 0.02 && len < worldRadius) {
            float ndot = dot(n0, v / len);
            float rangeW = 1.0 - smoothstep(worldRadius * 0.45, worldRadius, len);
            occ += smoothstep(0.12, 0.65, ndot) * rangeW;
        }
    }
    float distFade = 1.0 - smoothstep(45.0, 85.0, distCam);
    float ao = 1.0 - clamp((occ / float(TAPS)) * 1.85 * f.postParams2.x * distFade, 0.0, 0.72);
    return float4(ao, ao, ao, 1.0);
}

// Pass 3b: Depth-Aware Bilateral SSAO Blur
fragment float4 ssao_blur_fragment(
    PostOut in [[stage_in]],
    constant PostUniforms &p [[buffer(0)]],
    texture2d<float> aoTex [[texture(0)]],
    depth2d<float> depthTex [[texture(1)]],
    sampler clampSamp [[sampler(0)]]
) {
    float centerD = depthTex.sample(clampSamp, in.uv);
    float centerAO = aoTex.sample(clampSamp, in.uv).r;
    if (centerD >= 0.9995) return float4(1.0);
    float2 stepUV = p.texelSize.xy * p.texelSize.zw;
    const float wts[5] = { 0.27, 0.22, 0.14, 0.07, 0.03 };
    float sum = centerAO * wts[0];
    float wsum = wts[0];
    for (int i = 1; i <= 4; i++) {
        for (int s = -1; s <= 1; s += 2) {
            float2 suv = clamp(in.uv + stepUV * float(i * s), float2(0.001), float2(0.999));
            float sd = depthTex.sample(clampSamp, suv);
            float sao = aoTex.sample(clampSamp, suv).r;
            float dw = exp(-abs(sd - centerD) * 420.0);
            float w = wts[i] * dw;
            sum += sao * w;
            wsum += w;
        }
    }
    float res = sum / max(wsum, 0.001);
    return float4(res, res, res, 1.0);
}

// Pass 4a: HDR Bloom Soft-Knee Bright Extract (Venus BloomThreshold + BloomClampedLuminance=30)
fragment float4 bloom_extract_fragment(
    PostOut in [[stage_in]],
    constant PostUniforms &p [[buffer(0)]],
    texture2d<float> hdrTex [[texture(0)]],
    sampler clampSamp [[sampler(0)]]
) {
    float2 tx = p.texelSize.xy;
    // 4-tap box downsample prevents flickering sub-pixel specular sparkles
    float3 c = 0.25 * (
        hdrTex.sample(clampSamp, in.uv + float2(-0.5, -0.5) * tx).rgb +
        hdrTex.sample(clampSamp, in.uv + float2( 0.5, -0.5) * tx).rgb +
        hdrTex.sample(clampSamp, in.uv + float2(-0.5,  0.5) * tx).rgb +
        hdrTex.sample(clampSamp, in.uv + float2( 0.5,  0.5) * tx).rgb
    );
    float lum = dot(c, float3(0.2126, 0.7152, 0.0722));
    float threshold = max(p.params.x, 0.15);
    float knee = threshold * 0.45;
    float soft = clamp(lum - threshold + knee, 0.0, 2.0 * knee);
    soft = (soft * soft) / max(4.0 * knee, 1e-4);
    float contrib = max(soft, lum - threshold) / max(lum, 1e-4);
    float3 outCol = min(c * contrib, float3(p.params.y));
    return float4(max(outCol, float3(0.0)), 1.0);
}

// Pass 4b: Smooth 9-Tap Kawase / Gaussian Separable Bloom Blur
fragment float4 bloom_blur_fragment(
    PostOut in [[stage_in]],
    constant PostUniforms &p [[buffer(0)]],
    texture2d<float> srcTex [[texture(0)]],
    sampler clampSamp [[sampler(0)]]
) {
    float2 dir = p.texelSize.xy * p.texelSize.zw * p.params.z;
    float3 sum = srcTex.sample(clampSamp, in.uv).rgb * 0.227027;
    const float w[4] = { 0.1945946, 0.1216216, 0.054054, 0.016216 };
    for (int i = 1; i <= 4; i++) {
        float2 ofs = dir * float(i);
        sum += srcTex.sample(clampSamp, clamp(in.uv + ofs, float2(0.001), float2(0.999))).rgb * w[i - 1];
        sum += srcTex.sample(clampSamp, clamp(in.uv - ofs, float2(0.001), float2(0.999))).rgb * w[i - 1];
    }
    return float4(sum, 1.0);
}

// Authentic Venus Soft-Shoulder Filmic Tone Map (lifted painterly blacks + creamy highlight rolloff!)
inline float3 venus_tonemap(float3 x) {
    // Adapted filmic curve preserving turquoise sky & sunlit golden warmth without harsh ACES desaturation
    x = max(x, float3(0.0));
    float3 num = x * (2.35 * x + 0.045);
    float3 den = x * (2.20 * x + 0.62) + 0.065;
    float3 mapped = clamp(num / den, 0.0, 1.0);
    // Gentle matte black-floor lift so deep shadows retain painterly airiness (no crushed blacks)
    return mix(float3(0.012, 0.016, 0.022), float3(1.0), mapped);
}

// Pass 5: Final Venus Composite (HDR + Sky-Tinted SSAO + 3-Mip Warm-Apricot Bloom + Radial Sun Shafts + ToneMap + Color Grade)
fragment float4 composite_fragment(
    PostOut in [[stage_in]],
    constant FrameUniforms &f [[buffer(0)]],
    texture2d<float> hdrTex    [[texture(0)]],
    texture2d<float> aoTex     [[texture(1)]],
    texture2d<float> bloom1Tex [[texture(2)]],
    texture2d<float> bloom2Tex [[texture(3)]],
    texture2d<float> bloom3Tex [[texture(4)]],
    depth2d<float>   depthTex  [[texture(5)]],
    sampler clampSamp          [[sampler(0)]]
) {
    float3 hdr = hdrTex.sample(clampSamp, in.uv).rgb;
    float depth = depthTex.sample(clampSamp, in.uv);

    // 1. Sky-Tinted SSAO Grounding (masked off sky pixels!)
    if (depth < 0.9995 && f.postParams2.x > 0.001) {
        float ao = aoTex.sample(clampSamp, in.uv).r;
        // Tint occluded crevices toward sky shadow color instead of dirty black!
        float3 aoTint = mix(f.shadowTint.rgb * 0.45 + float3(0.18), float3(1.0), ao);
        hdr *= aoTint;
    }

    // 2. Screen-Space Volumetric Sun Shafts / Atmospheric Halo (when facing sun)
    float shaftStr = f.atmoParams.w * f.sunScreen.z;
    if (shaftStr > 0.004) {
        float2 sunUV = f.sunScreen.xy;
        float2 delta = (in.uv - sunUV) * (0.72 / 12.0);
        float2 cur = in.uv;
        float skyAccum = 0.0;
        float weight = 1.0;
        for (int i = 0; i < 12; i++) {
            cur -= delta;
            if (cur.x >= 0.0 && cur.x <= 1.0 && cur.y >= 0.0 && cur.y <= 1.0) {
                float d = depthTex.sample(clampSamp, cur);
                skyAccum += (d >= 0.9992 ? 1.0 : 0.0) * weight;
            }
            weight *= 0.88;
        }
        skyAccum /= 7.2;
        float radial = exp(-length((in.uv - sunUV) * float2(1.4, 1.0)) * 2.1);
        hdr += f.sunColorShadow.rgb * skyAccum * radial * shaftStr * 0.55;
    }

    // 3. Authentic Venus 3-Mip Stylized Warm-Apricot Bloom (from postfx/master_field.baglblm!)
    //    color1 = [1.0, 1.0, 1.0] * 0.50 (tight core)
    //    color2 = [1.0, 1.0, 1.0] * 1.00 (mid soft halo)
    //    color3 = [1.0, 0.48, 0.30] * 1.00 (warm peach-apricot outer dream glow!)
    //    composeTint = [1.0, 0.935, 0.833]
    float bloomI = f.postParams.w;
    if (bloomI > 0.001) {
        float3 b1 = bloom1Tex.sample(clampSamp, in.uv).rgb * float3(1.0, 1.0, 1.0) * 0.50;
        float3 b2 = bloom2Tex.sample(clampSamp, in.uv).rgb * float3(1.0, 1.0, 1.0) * 0.95;
        float3 b3 = bloom3Tex.sample(clampSamp, in.uv).rgb * float3(1.0, 0.48, 0.30) * 0.85;
        float3 bloomSum = (b1 + b2 + b3) * float3(1.0, 0.935, 0.833);
        hdr += bloomSum * bloomI;
    }

    // 4. Exposure + Venus Filmic Soft-Shoulder Tone Mapping
    float exposure = f.postParams.x;
    float3 col = venus_tonemap(hdr * exposure);

    // 5. Authentic Venus Color Grading (master_field.baglccr: vibrance-protected saturation + warm/cool harmony)
    float sat = f.postParams.y;
    float lum = dot(col, float3(0.2126, 0.7152, 0.0722));
    float maxC = max(col.r, max(col.g, col.b));
    float minC = min(col.r, min(col.g, col.b));
    float curSat = (maxC - minC) / max(maxC, 0.001);
    // Smart vibrance protects vivid meadow greens from clipping neon while lifting skies & stonework!
    float effSat = 1.0 + (sat - 1.0) * (1.0 - 0.48 * curSat);
    col = mix(float3(lum), col, effSat);
    // Subtle Venus split-tone: warm creamy sunlight in highlights, airy cool-teal in shadows
    float hiMask = smoothstep(0.45, 0.95, lum);
    float shMask = 1.0 - smoothstep(0.0, 0.45, lum);
    if (f.sunScreen.w < 0.5) {
        col *= mix(float3(1.0), float3(1.025, 1.008, 0.975), hiMask);
        col = mix(col, col * float3(0.96, 1.00, 1.045), shMask * 0.35);
    }

    // 6. Gentle Painterly Frame Vignette
    float vig = f.postParams2.w;
    if (vig > 0.001) {
        float2 d2 = (in.uv - 0.5) * float2(1.15, 1.0);
        float vMask = 1.0 - smoothstep(0.42, 0.98, length(d2)) * vig;
        col *= vMask;
    }

    return float4(clamp(col, 0.0, 1.0), 1.0);
}

// ============================================================================
// 6. Single-Pass MRT Diagnostic Shader (12-bit Pick Code + 16-bit Linear Depth)
// ============================================================================

struct DiagOut {
    uint pick [[flat]];
    float4 position [[position]];
    float2 uv;
    float eyeDepth;
    float alpha;
};

struct DiagMRT {
    uint idColor     [[color(0)]];
    float depthColor [[color(1)]];
};

vertex DiagOut diag_vertex(
    const device uint *pickIDs [[buffer(4)]],
    VertexIn in [[stage_in]],
    constant FrameUniforms &f [[buffer(0)]],
    constant DrawUniforms &d [[buffer(1)]],
    const device float4x4 *instances [[buffer(2)]],
    texture2d<float> waveField [[texture(0)]],
    sampler linSamp [[sampler(0)]],
    uint iid [[instance_id]]
) {
    float4x4 M = (d.pickInfo.y != 0) ? (d.model * instances[iid]) : d.model;
    int mtype = int(d.customParams.y + 0.5);
    float3 local = in.position;
    if (mtype == 3) {
        float2 worldXZ = (M * float4(local, 1.0)).xz;
        local.y += creek_wave(in.uv2, f.creekParams) + sample_resolved_wave(worldXZ, f, waveField, linSamp);
    } else {
        local = apply_wind_vertex(local, in.uv, M, f.windParams, mtype);
    }
    float4 wp = M * float4(local, 1.0);
    float4 vp = f.view * wp;
    DiagOut out;
    out.position = f.viewProj * wp;
    out.uv = (d.pickInfo.w & 1u) ? in.uv2 : (in.uv * d.uvTransform.xy + d.uvTransform.zw);
    out.alpha = in.color.a * d.baseColor.a;
    out.eyeDepth = -vp.z;
    out.pick = d.pickInfo.y == 2 ? pickIDs[iid] : d.pickInfo.x;
    return out;
}

fragment DiagMRT diag_fragment(
    DiagOut in [[stage_in]],
    constant DrawUniforms &d [[buffer(1)]],
    texture2d<float> albedoTex [[texture(0)]],
    sampler texSampler [[sampler(0)]]
) {
    uint flags = uint(d.materialParams.w + 0.5);
    bool hasAlbedo = (flags & 1u) != 0;
    bool alphaScissor = (flags & 64u) != 0;
    if (alphaScissor || (flags & 2048u)) {
        float a = (hasAlbedo ? albedoTex.sample(texSampler, in.uv).a : 1.0) * in.alpha;
        if (a < (alphaScissor ? d.materialParams.z : 0.001)) {
            discard_fragment();
        }
    }
    DiagMRT out;
    out.idColor = in.pick;
    out.depthColor = in.eyeDepth;
    return out;
}

// ============================================================================
// 7. 2D HUD / Overlay Quad Shader (Drawn crisp after Tone Mapping!)
// ============================================================================

struct QuadOut {
    float4 position [[position]];
    float2 uv;
};

vertex QuadOut hud_vertex(uint vid [[vertex_id]]) {
    float2 pos[6] = {
        float2(-1.0, -1.0), float2(1.0, -1.0), float2(-1.0, 1.0),
        float2(1.0, -1.0),  float2(1.0, 1.0),  float2(-1.0, 1.0)
    };
    float2 uv[6] = {
        float2(0.0, 1.0), float2(1.0, 1.0), float2(0.0, 0.0),
        float2(1.0, 1.0), float2(1.0, 0.0), float2(0.0, 0.0)
    };
    QuadOut out;
    out.position = float4(pos[vid], 0.0, 1.0);
    out.uv = uv[vid];
    return out;
}

fragment float4 hud_fragment(
    QuadOut in [[stage_in]],
    texture2d<float> hudTex [[texture(0)]],
    sampler linSamp [[sampler(0)]]
) {
    return hudTex.sample(linSamp, in.uv);
}
