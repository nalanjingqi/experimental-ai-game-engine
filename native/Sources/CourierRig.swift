import Foundation
import simd

// A self-contained, articulated low-poly courier. Local +Z is the backpack.
// Limb pivots use bind-space positions; lower limbs inherit the parent bend.
final class CourierRig24 {
    private var groups=[Int:[(DrawItem,Mat4)]]()
    private var phase:Float=0,time:Float=0,blend:Float=0

    init(_ w:VenusWorld,_ actor:SceneEntity) {
        let sphere=MeshBuilder.sphere(radius:1,segments:14,rings:9)
        let cube=MeshBuilder.box(Vec3(repeating:1))
        let leather="#633D38",boot="#382F40",coat="#177B83",teal="#105365"
        let amber="#FFAF38",linen="#FFEDB3",hair="#3A2831",skin="#CE8762",red="#EF542C"
        func part(_ mesh:MeshData,_ xyz:Vec3,_ scale:Vec3,_ color:String,_ joint:Int=0,_ rot:Mat4 = .identity) {
            w.addPiece(actor,mesh,pos:xyz,rot:rot,scale:scale,fixed:color)
            if let piece=actor.drawItems.last {groups[joint,default:[]].append((piece,piece.localTransform))}
        }
        func band(_ y:Float,_ r:Float,_ top:Float,_ h:Float,_ color:String,_ joint:Int=0) {
            part(MeshBuilder.cylinder(bottomRadius:r,topRadius:top,height:h,sides:18),Vec3(0,y,0),Vec3(1,1,0.85),color,joint)
        }
        // Rain cape, belt, satchel and rolled map.
        band(0.72,0.29,0.197,0.28,teal)
        band(0.61,0.287,0.28,0.04,amber)
        band(0.97,0.206,0.255,0.36,coat)
        band(0.85,0.228,0.221,0.08,leather)
        part(cube,Vec3(0,0.85,-0.195),Vec3(0.11,0.08,0.025),amber)
        part(cube,Vec3(0,0.99,0.216),Vec3(0.345,0.33,0.149),leather)
        part(cube,Vec3(0,0.995,0.30),Vec3(0.307,0.15,0.026),"#A8683A")
        part(cube,Vec3(0,0.96,0.317),Vec3(0.067,0.054,0.03),amber)
        part(MeshBuilder.cylinder(bottomRadius:0.068,topRadius:0.068,height:0.465,sides:10),
             Vec3(0,1.145,0.253),Vec3(repeating:1),linen,0,Mat4.rotationZ(1.5708))
        band(1.194,0.247,0.208,0.118,red)
        part(cube,Vec3(-0.244,1.08,0.282),Vec3(0.103,0.37,0.04),red,10,Mat4.rotationX(-0.63))
        // Lacquered straw hat with a contrasting woven brim.
        part(sphere,Vec3(0,1.393,-0.038),Vec3(0.208,0.226,0.204),skin,9)
        part(sphere,Vec3(0,1.446,0.018),Vec3(0.232,0.218,0.215),hair,9)
        band(1.565,0.411,0.404,0.035,teal,9)
        band(1.655,0.414,0.129,0.159,"#E69831",9)
        band(1.643,0.309,0.243,0.038,red,9)
        band(1.742,0.135,0.104,0.035,linen,9)
        for side in [-1,1] {
            let s=Float(side)
            let arm=side<0 ? 1 : 2,upper=side<0 ? 5 : 6
            part(sphere,Vec3(s*0.083,1.394,-0.224),Vec3(0.018,0.033,0.019),hair,9)
            part(sphere,Vec3(s*0.18,1.342,0.026),Vec3(0.071,0.159,0.122),hair,9)
            part(sphere,Vec3(s*0.208,1.26,-0.049),Vec3(0.027,0.048,0.027),amber,9)
            part(sphere,Vec3(s*0.27,1.033,0),Vec3(0.105,0.161,0.121),coat,arm)
            part(sphere,Vec3(s*0.297,0.86,-0.022),Vec3(0.075,0.146,0.084),linen,arm+2)
            part(sphere,Vec3(s*0.307,0.748,-0.049),Vec3(0.078,0.084,0.091),leather,arm+2)
            part(sphere,Vec3(s*0.123,0.566,0),Vec3(0.105,0.193,0.114),boot,upper)
            part(sphere,Vec3(s*0.125,0.295,0),Vec3(0.094,0.19,0.104),leather,upper+2)
            part(cube,Vec3(s*0.123,0.355,0),Vec3(0.185,0.055,0.186),amber,upper+2)
            part(cube,Vec3(s*0.125,0.124,-0.044),Vec3(0.182,0.192,0.279),boot,upper+2)
            part(cube,Vec3(s*0.125,0.037,-0.044),Vec3(0.187,0.061,0.292),leather,upper+2)
        }
    }
    func pose(_ pc:NativePlayerController,speed:Float,dt:Float) {
        func pivot(_ p:Vec3,_ r:Mat4)->Mat4 {Mat4.translation(p)*r*Mat4.translation(-p)}
        func apply(_ id:Int,_ matrix:Mat4) {
            for (item,rest) in groups[id] ?? [] {item.localTransform=matrix*rest}
        }
        time+=dt
        let run=min(1,speed/4.7)
        blend+=(run-blend)*min(1,dt*12)
        phase+=dt*min(15,speed*2.95)
        let step=sinf(phase)*blend
        let lift=0.036*abs(step)+0.008*sinf(time*2.6)
        let crouch:Float=pc.crouching ? 0.16 : 0
        let base=Mat4.translation(Vec3(0,lift-crouch,0))
        let torso=base*pivot(Vec3(0,0.70,0),Mat4.rotationX(-0.13*blend-crouch))
        apply(0,torso)
        apply(9,torso*pivot(Vec3(0,1.22,0),Mat4.rotationY(0.055*sinf(time*1.8))))
        apply(10,torso*pivot(Vec3(-0.24,1.19,0.19),Mat4.rotationX(-0.36*blend+0.14*sinf(time*5))))
        for side in [-1,1] {
            let s=Float(side),swing=s*step
            let arm=side<0 ? 1 : 2,leg=side<0 ? 5 : 6
            let high:Float=pc.climbing ? 2.5+swing*0.46 : pc.gliding ? 2.8 : swing*0.66
            let shoulder=torso*pivot(Vec3(s*0.245,1.13,0),Mat4.rotationZ(s*(pc.gliding ? 0.45 : 0.08))*Mat4.rotationX(high))
            apply(arm,shoulder)
            apply(arm+2,shoulder*pivot(Vec3(s*0.291,0.95,0),Mat4.rotationX(0.16+0.65*blend)))
            let air:Float=pc.onFloor ? 0 : 0.25
            let bend:Float=max(0,-s*cosf(phase))*blend*0.72+air+crouch*5
            let hip=base*pivot(Vec3(s*0.123,0.70,0),Mat4.rotationX(-swing*0.67+bend*0.49))
            apply(leg,hip)
            apply(leg+2,hip*pivot(Vec3(s*0.123,0.41,0),Mat4.rotationX(-bend)))
        }
    }
}
