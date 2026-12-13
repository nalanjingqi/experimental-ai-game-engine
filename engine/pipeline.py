"""Author several dependent edits against a single in-memory scene and inspect the result."""
from .i18n import tr
from collections import Counter

from . import compose, frames, logic, models, state
from .state import Fault


def inspect_scene(doc, limits, *, spatial=False, dependencies=False):
    """Collect structured findings. AABB overlap thresholds are strictly opt-in."""
    counts = Counter(ent["kind"] for ent in doc["entities"])
    metrics = {"entities": len(doc["entities"]), "lights": counts["light"],
               "model_triangles": 0, "model_bytes": 0, "model_instances": 0}
    audit = logic.validate_scene_logic(doc)
    errors, warnings = audit["errors"][:], audit["warnings"][:]
    missing = sorted(set(limits.get("required_ids", [])) - {e["id"] for e in doc["entities"]})
    if missing:
        errors.append({"code": "required_entities_missing", "ids": missing})
    if limits.get("require_player") and not audit["summary"]["has_player"]:
        errors.append({"code": "player_required"})
    seen = {}
    for e in doc["entities"]:
        asset = e.get("asset", {})
        if asset.get("category") != "model":
            continue
        key = asset["id"]
        metrics["model_instances"] += 1
        if key not in seen:
            try:
                row = models.get(key)
                metrics["model_bytes"] += row["bytes"]
                seen[key] = row["details"]["triangles"]
            except Fault as err:
                seen[key] = 0
                errors.append({**err.info, "entity": e["id"]})
        metrics["model_triangles"] += seen[key]
    metrics["unique_models"] = len(seen)
    if dependencies:
        from .distribution import resolve_assets
        try:
            files = resolve_assets(doc)
            metrics["dependency_count"] = len(files)
            metrics["dependency_bytes"] = sum(p.stat().st_size for p in files.values())
        except Fault as err:
            if not any(e["code"] == err.info["code"] for e in errors):
                errors.append(err.info)
    samples = {}
    if spatial or limits.get("height_exceptions") or any("max_" + name in limits for name in ("intersections", "floating", "sunk")):
        if not errors:
            result = frames.spatial({"mode": "overlaps", "sample_limit": 16}, doc)
            exemptions = {}
            accepted = []
            for rule in limits.get("height_exceptions",[]):
                if rule["min_m"]>rule["max_m"] or not rule["reason"].strip() or rule["id"] in exemptions:
                    raise Fault("invalid_params",tr("Provide one valid elevation interval and reason per entity"),id=rule["id"])
                exemptions[rule["id"]] = rule
            for name in ("floating","sunk"):
                unmatched = []
                for hit in result[name]:
                    rule=exemptions.get(hit["id"])
                    height = hit["height_above_ground_m"] if name=="floating" else -hit["depth_below_ground_m"]
                    if rule and rule["min_m"]<=height<=rule["max_m"]:
                        accepted.append({**rule,"measured_m":height})
                    else:
                        unmatched.append(hit)
                result[name] = unmatched
                result[name+"_count"] = len(unmatched)
            samples["intentional_heights"] = accepted
            for name in ("intersections", "floating", "sunk"):
                metrics[name] = result.get(name + "_count", len(result[name]))
                samples[name] = result[name][:16]
    for key, value in metrics.items():
        maximum = limits.get("max_" + key)
        if maximum is not None and value > maximum:
            errors.append({"code": "budget_exceeded", "metric": key, "limit": maximum, "actual": value})
    return {"ok": not errors, "metrics": metrics, "by_kind": dict(counts), "gameplay": audit["summary"],
            "errors": errors, "warnings": warnings, "spatial_samples": samples}


def history(params):
    doc = state.load()
    last = min(params.get("before_revision", doc["revision"] + 1) - 1, doc["revision"])
    first = max(1, last - params.get("limit", 20) + 1)
    rows = []
    for i in range(last, first - 1, -1):
        receipt = doc["history"][i - 1]["receipt"]
        changes = receipt["changes"]
        row = {k: receipt[k] for k in ("revision", "method", "request_id", "content_sha256", "restores_revision") if k in receipt}
        ids = sorted({d["id"] for d in changes})
        row.update(revision=i, change_count=len(changes), affected_ids=ids[:32], affected_count=len(ids))
        if params.get("include_changes"):
            row["changes"] = changes
        rows.append(row)
    return {"revision": doc["revision"], "items": rows, "has_more": first > 1}


def transaction(doc, params):
    """Caller owns the scene lock. No step may read a stale copy or commit independently."""
    changes, steps = [], []
    if "preview" in params and not params.get("dry_run"):
        raise Fault("invalid_params", tr("Remove preview before committing. Preview requires dry_run."))
    for index, step in enumerate(params["steps"]):
        op = step["op"]
        args = {k: v for k, v in step.items() if k != "op"}
        summary = {"index": index, "op": op}
        try:
            if op == "scene.apply":
                delta = state.apply_changes(doc, args["operations"])
            elif op == "scene.compose":
                delta, extra = compose.execute(doc, args)
                summary["compose"] = extra
                if params.get("require_full_placement") and extra.get("unsatisfied_constraints"):
                    raise Fault("placement_incomplete", tr("Too few scattered instances"), compose=extra)
            elif op in ("asset.place", "asset.remove"):
                args["request_id"] = params["request_id"] + "/" + str(index)
                delta = state.edit_asset(doc, op, args)
            else:
                raise Fault("invalid_params", tr("Operation unavailable in scene transactions"), op=op)
            if len(delta) + len(changes) > 2048:
                raise Fault("transaction_too_large", tr("Transaction limit is 2048 changes"))
            state.validate_scene(doc)
        except Fault as error:
            error.info.update(step_index=index, step_op=op)
            raise
        changes.extend(delta)
        summary["changes"] = len(delta)
        steps.append(summary)
    result = {"steps": steps}
    if "checks" in params:
        result["checks"] = inspect_scene(doc, params["checks"], dependencies=True)
        if not result["checks"]["ok"]:
            raise Fault("scene_check_failed", tr("Candidate failed checks. No changes committed."), report=result["checks"])
    return changes, result
