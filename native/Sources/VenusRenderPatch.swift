import Foundation
import simd

extension NativeGameSim {
    // Only static, unbound visuals qualify. Validate the entire delta before changing
    // anything: a later rejected row must not leave an earlier move applied.
    func patchStaticVisuals(_ doc: [String:Any], camera: Vec3) -> Bool {
        let old = world.doc
        guard old["world_id"] != nil, world.modelsCurrent,
              let before = old["entities"] as? [[String:Any]], let after = doc["entities"] as? [[String:Any]],
              before.count == after.count else { return false }
        let ignored: Set<String> = ["entities","history","revision"]
        guard (old.filter{!ignored.contains($0.key)} as NSDictionary)
            .isEqual(to:doc.filter{!ignored.contains($0.key)}) else { return false }
        let mutable:Set<String> = ["at","at_y","visible","rotation_deg","yaw","offset_m","scale",
                                   "cell_revision","cell_id","name","world_order","decorations"]
        let parents = Set(before.compactMap{ $0["parent"] as? String })
        var affected: [(SceneEntity,[String:Any])] = []
        var metadata: [(SceneEntity,[String:Any])] = []
        for (i,row) in after.enumerated() {
            let id = jsonStr(row["id"]), previous = before[i]
            guard id == jsonStr(previous["id"]), let entity = world.entities[id] else { return false }
            if row["cell_revision"] != nil, jsonInt(previous["cell_revision"],-1)==jsonInt(row["cell_revision"]),
               jsonStr(previous["cell_id"])==jsonStr(row["cell_id"]) { continue }
            let stable = previous.filter{$0.key != "cell_revision"}
            if (stable as NSDictionary).isEqual(to:row.filter{$0.key != "cell_revision"}) {
                metadata.append((entity,row))
                continue
            }
            guard ["primitive","library"].contains(entity.kind), entity.colliders.isEmpty, !entity.isRigid,
                  entity.parentId == nil, !parents.contains(id), previous["components"] == nil,
                  initialPositions[id] == entity.position,
                  (previous.filter{!mutable.contains($0.key)} as NSDictionary).isEqual(to:row.filter{!mutable.contains($0.key)})
            else { return false }
            affected.append((entity,row))
        }
        for (e,row) in metadata { e.raw = row }
        for (e,row) in affected {
            e.raw = row
            let at = jsonVec2(row["at"])
            e.authoredPosition = Vec3(at.x,jsonFloat(row["at_y"],world.surfaceHeight(at.x,at.y)),at.y)
            e.position = e.authoredPosition + jsonVec3(row["offset_m"])
            e.rotationRad = jsonVec3(row["rotation_deg"],Vec3(0,jsonFloat(row["yaw"]),0)) * deg2rad(1)
            e.scale = jsonVec3(row["scale"],Vec3(repeating:1))
            e.name = jsonStr(row["name"],e.id)
            e.visible = jsonBool(row["visible"],true)
            initialPositions[e.id] = e.position
            initialVisible[e.id] = e.visible
            e.worldTransform = e.localTransform
            for di in e.drawItems + e.distantItems {
                di.worldTransform = e.worldTransform * di.localTransform
                di.decorationGroups = nil
                di.decorationCluster = nil
                di.decorationCount = 0
            }
        }
        world.doc = doc
        if !affected.isEmpty {
            let indexed = world.stream.indexed
            if !world.stream.all.isEmpty { world.entityList = world.stream.all }
            world.activeIndex = nil
            world.cachedIndex = nil
            world.stream = RegionStream()
            if indexed { world.updateStreaming(at:player?.position ?? camera) }
        }
        return true
    }
}
