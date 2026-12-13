import Foundation
import simd

// Decode repeated terrain operations once per tile. Complex brush stacks with
// implicit targets retain the recursive evaluator (including its exact order).
struct TerrainProgram30 {
    private enum Op {
        case hill(Vec2,Float,Float,String)
        case pad(Vec2,Float,Float,Float)
        case road([[Float]],Float,Float,Float)
    }
    private let base:Float
    private var ops=[Op]()
    private var fallback:[String:Any]?

    init(_ spec:[String:Any]) {
        base=jsonFloat(spec["base_y_m"])
        for s in spec["stamps"] as? [[String:Any]] ?? [] {
            let type=jsonStr(s["type"])
            switch type {
            case "hill","basin":
                let h=type=="hill" ? jsonFloat(s["height_m"],3) : -jsonFloat(s["depth_m"],jsonFloat(s["height_m"],2))
                ops.append(.hill(jsonVec2(s["center_xz"]),jsonFloat(s["radius_m"],8),h,jsonStr(s["falloff"],"smooth")))
            case "flatten","flatten_path":
                guard let y=s["target_y_m"],!(y is NSNull) else {fallback=spec;return}
                let blend=max(0.01,jsonFloat(s["blend_m"],type=="flatten" ? 3 : 2.5))
                if type=="flatten" {
                    ops.append(.pad(jsonVec2(s["center_xz"]),jsonFloat(s["radius_m"],6),blend,jsonFloat(y)))
                } else {
                    let points=(s["points_xz"] as? [Any] ?? []).compactMap { p -> [Float]? in
                        guard let a=p as? [Any],a.count>=2 else {return nil}
                        return [jsonFloat(a[0]),jsonFloat(a[1])]
                    }
                    if points.count>=2 {ops.append(.road(points,jsonFloat(s["width_m"],3)*0.5,blend,jsonFloat(y)))}
                }
            default:fallback=spec;return
            }
        }
    }

    func sample(_ x:Float,_ z:Float) -> Float {
        if let spec=fallback {return TerrainMath.heightAt(spec,x,z)}
        var height=base
        func flatten(_ d:Float,_ radius:Float,_ blend:Float,_ y:Float) {
            if d<radius+blend {
                let w:Float=d<=radius ? 1 : TerrainMath.falloffWeight(d-radius,blend,"smooth")
                height=lerpf(height,y,w)
            }
        }
        for op in ops {
            switch op {
            case let .hill(c,r,h,shape):
                if abs(x-c.x)<r && abs(z-c.y)<r {
                    height += h*TerrainMath.falloffWeight(hypotf(x-c.x,z-c.y),r,shape)
                }
            case let .pad(c,r,b,y):flatten(hypotf(x-c.x,z-c.y),r,b,y)
            case let .road(points,r,b,y):flatten(TerrainMath.closestOnPolyline(x,z,points).0,r,b,y)
            }
        }
        return height
    }
}
