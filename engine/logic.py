"""Declarative gameplay validation, static graph audit, and sandboxed GDScript verification."""
from .i18n import tr
import copy
import re
import subprocess
import tempfile
from pathlib import Path

from . import frames, library, state, workspace
from .state import Fault

COMPONENT_TYPES = (
    "interactable",
    "trigger_zone",
    "collectible",
    "mover",
    "rotator",
    "patrol_npc",
    "audio_emitter",
    "vfx_emitter",
    "water_volume",
    "wind_zone",
    "aerofoil",
    "hydrofoil",
    "thruster",
    "joint",
    "fire_source",
    "buoyancy",
    "combatant",
    "damageable",
)
EVENT_TYPES = (
    "on_start",
    "on_interact",
    "on_enter",
    "on_exit",
    "on_collect",
    "on_var_changed",
    "on_timer",
    "on_spot_player",
    "on_catch_player",
    "on_water_enter",
    "on_water_exit",
    "on_water_submerge",
    "on_water_surface",
    "on_player_action",
    "on_player_attack",
    "on_player_damage",
    "on_hit",
    "on_defeat",
    "on_parry",
    "on_flurry_rush",
    "on_custom",
)
CONDITION_OPS = ("==", "!=", ">", ">=", "<", "<=")
ACTION_TYPES = (
    "set_var",
    "add_var",
    "toggle_var",
    "set_visible",
    "set_collision",
    "move_entity",
    "teleport_player",
    "set_mover",
    "set_light",
    "set_material",
    "play_sfx",
    "spawn_vfx",
    "show_banner",
    "set_objective",
    "emit_event",
    "win_game",
    "lose_game",
    "apply_impulse",
    "set_thruster",
    "set_rudder",
    "play_animation",
    "damage_entity",
    "heal_player",
    "set_stamina",
)
FORBIDDEN_SCRIPT_PATTERNS = (
    (r"\b(eval|Function|importScripts)\s*\(", tr("Dynamic evaluation unavailable in game scripts")),
    (r"\b(require|process|child_process)\b", tr("Host processes and modules unavailable")),
    (r"\b(fetch|XMLHttpRequest|WebSocket)\b", tr("Network calls unavailable")),
    (r"\bOS\s*\.\s*(execute|create_process|kill|shell_open|crash|set_environment)\b", tr("System execution unavailable")),
    (r"\b(FileAccess|DirAccess|fs\s*\.)\b", tr("Direct filesystem access unavailable")),
)


def default_gameplay():
    return {
        "variables": {},
        "hud": {"objective": "", "counters": []},
        "rules": [],
        "scripts": [],
    }


def gameplay_of(doc):
    raw = doc.get("gameplay")
    if not isinstance(raw, dict):
        return default_gameplay()
    base = default_gameplay()
    base["variables"] = copy.deepcopy(raw.get("variables", {}))
    hud = raw.get("hud", {})
    if isinstance(hud, dict):
        base["hud"] = {
            "objective": str(hud.get("objective", "")),
            "counters": copy.deepcopy(hud.get("counters", [])),
        }
    base["rules"] = copy.deepcopy(raw.get("rules", []))
    base["scripts"] = copy.deepcopy(raw.get("scripts", []))
    return base


def validate_script_source(code, script_name="custom.js"):
    """Statically lint and JavaScriptCore-parse a custom gameplay JS script natively (zero Godot)."""
    if not isinstance(code, str) or not code.strip():
        raise Fault("script_invalid", tr("Script is empty"), script=script_name)
    if len(code) > 65536:
        raise Fault("script_invalid", tr("Script exceeds 64 KB"), script=script_name)
    for pattern, reason in FORBIDDEN_SCRIPT_PATTERNS:
        m = re.search(pattern, code)
        if m:
            line_no = code[: m.start()].count("\n") + 1
            raise Fault(
                "script_sandbox_violation",
                reason,
                script=script_name,
                line=line_no,
                match=m.group(0),
                hint=tr("Use the supplied world, gameplay and entity JavaScript APIs."),
            )
    with tempfile.TemporaryDirectory(prefix="venus-script-check-") as tmp:
        path = Path(tmp) / (Path(script_name).stem + ".js")
        path.write_text(code, encoding="utf-8")
        proc = subprocess.run(
            [frames.native_binary(), "--check-js", str(path)],
            cwd=workspace.HOME,
            env=workspace.runtime_env(),
            capture_output=True,
            text=True,
            timeout=15,
        )
        out = (proc.stdout + "\n" + proc.stderr).strip()
        if proc.returncode != 0:
            raise Fault(
                "script_compile_error",
                tr("JavaScript validation failed"),
                script=script_name,
                compiler_output=out[-2000:],
                hint=tr("Fix errors listed in compiler_output and retry."),
            )


def _entity_has_component(entity, comp_type):
    return any(isinstance(c, dict) and c.get("type") == comp_type for c in entity.get("components", []))


def validate_scene_logic(doc):
    """Static audit of gameplay variables, entity components, rules, assets, and scripts."""
    gp = gameplay_of(doc)
    entities = {e["id"]: e for e in doc["entities"]}
    variables = gp["variables"]
    errors = []
    warnings = []

    def add_err(code, message, **ctx):
        errors.append({"code": code, "message": message, **ctx})

    def add_warn(code, message, **ctx):
        warnings.append({"code": code, "message": message, **ctx})

    has_player = any(e["kind"] in ("player", "traveler") for e in doc["entities"])
    component_counts = {}
    player_dependent = False

    # 1. Audit entity components
    for eid, ent in entities.items():
        seen_types = set()
        for comp in ent.get("components", []):
            ctype = comp.get("type")
            if ctype not in COMPONENT_TYPES:
                add_err("unknown_component", tr("Unknown component {0}", f"{ctype}"), entity=eid, type=ctype)
                continue
            component_counts[ctype] = component_counts.get(ctype, 0) + 1
            if ctype in seen_types and ctype != "trigger_zone":
                add_warn("duplicate_component", tr("Duplicate component {1} on {0}", f"{eid}", f"{ctype}"), entity=eid, type=ctype)
            seen_types.add(ctype)
            if ctype in ("interactable", "trigger_zone", "collectible", "patrol_npc"):
                player_dependent = True
            if ctype == "collectible":
                var_name = comp.get("var")
                if var_name and var_name not in variables:
                    add_warn("undeclared_var", tr("Collectible {0} uses undeclared variable {1}. Runtime initializes it to zero.", f"{eid}", f"{var_name}"), entity=eid, var=var_name)
                for slot in ("sfx", "vfx"):
                    if comp.get(slot):
                        try:
                            library.binding(comp[slot])
                        except Fault as err:
                            add_err("missing_asset", tr("Unavailable reference {2} in {0}.{1}", f"{eid}", f"{ctype}", f"{slot}"), entity=eid, asset=comp[slot], detail=err.info)
            if ctype in ("audio_emitter", "vfx_emitter") and comp.get("asset"):
                try:
                    library.binding(comp["asset"])
                except Fault as err:
                    add_err("missing_asset", tr("Asset unavailable for {0}.{1}", f"{eid}", f"{ctype}"), entity=eid, asset=comp["asset"], detail=err.info)
            if ctype == "mover":
                mode = comp.get("mode", "triggered")
                if mode in ("loop", "ping_pong") and len(comp.get("waypoints_m", [])) < 2:
                    add_err("invalid_mover", tr("Mover {0} needs two waypoints_m in {1} mode", f"{eid}", f"{mode}"), entity=eid)
            if ctype == "patrol_npc":
                if len(comp.get("waypoints_xz", [])) < 2:
                    add_err("invalid_patrol", tr("Patrol {0} needs two waypoints_xz", f"{eid}"), entity=eid)
            if ctype == "joint":
                tgt = comp.get("target_entity")
                if not tgt or tgt not in entities:
                    add_err("entity_missing", tr("Joint {0} target {1} missing", f"{eid}", f"{tgt}"), entity=eid, target_entity=tgt)
                elif tgt == eid:
                    add_err("invalid_joint", tr("Joint {0} cannot target itself", f"{eid}"), entity=eid)
                if comp.get("kind", "weld") not in ("weld", "hinge", "spring"):
                    add_err("invalid_joint", tr("Invalid joint kind for {0}", f"{eid}"), entity=eid, kind=comp.get("kind"))
            if ctype == "thruster":
                if comp.get("kind", "fan") not in ("fan", "rocket", "balloon", "wheel"):
                    add_err("invalid_thruster", tr("Invalid thruster kind for {0}", f"{eid}"), entity=eid, kind=comp.get("kind"))
            if ctype == "water_volume":
                if comp.get("fluid", "water") not in ("water", "hotwater", "lava", "bog"):
                    add_err("invalid_water_volume", tr("Invalid fluid for {0}", f"{eid}"), entity=eid, fluid=comp.get("fluid"))
            if ctype == "wind_zone":
                if comp.get("mode", "updraft") not in ("updraft", "directional", "vortex"):
                    add_err("invalid_wind_zone", tr("Invalid wind mode for {0}", f"{eid}"), entity=eid, mode=comp.get("mode"))
            if ctype == "aerofoil":
                if comp.get("preset", "wing") not in ("wing", "sail", "stabilizer"):
                    add_err("invalid_aerofoil", tr("Invalid aerofoil preset for {0}", f"{eid}"), entity=eid, preset=comp.get("preset"))
            if ctype in ("combatant", "damageable"):
                if comp.get("faction", "enemy") not in ("enemy", "striker", "dummy", "ally"):
                    add_err("invalid_combatant", tr("Invalid faction for {0} {1}", f"{ctype}", f"{eid}"), entity=eid, faction=comp.get("faction"))
                if comp.get("max_hp", 100) <= 0:
                    add_err("invalid_combatant", tr("Positive max_hp required for {0} {1}", f"{ctype}", f"{eid}"), entity=eid)

    if player_dependent and not has_player:
        add_warn("player_missing", tr("Player-dependent components require add_player"))

    # 2. Audit HUD counters
    for counter in gp["hud"].get("counters", []):
        vname = counter.get("var")
        if vname and vname not in variables:
            add_warn("hud_undeclared_var", tr("HUD variable {0} undeclared", f"{vname}"), var=vname)

    # 3. Audit rules
    rule_ids = set()
    has_win_action = False
    for rule in gp["rules"]:
        rid = rule.get("id", "")
        if not rid:
            add_err("missing_rule_id", tr("Missing rule ID"))
        elif rid in rule_ids:
            add_err("duplicate_rule_id", tr("Duplicate rule {0}", f"{rid}"), rule=rid)
        rule_ids.add(rid)

        when = rule.get("when", {})
        ev = when.get("event")
        if ev not in EVENT_TYPES:
            add_err("unknown_event", tr("Rule {0} uses unknown event {1}", f"{rid}", f"{ev}"), rule=rid, event=ev)
        ev_ent = when.get("entity")
        if ev_ent:
            if ev_ent not in entities:
                add_err("entity_missing", tr("Rule {0} listens to missing entity {1}", f"{rid}", f"{ev_ent}"), rule=rid, entity=ev_ent, suggestions=state.suggest_ids(ev_ent, list(entities)))
            else:
                req_comp = {
                    "on_interact": "interactable",
                    "on_enter": "trigger_zone",
                    "on_exit": "trigger_zone",
                    "on_collect": "collectible",
                    "on_spot_player": "patrol_npc",
                    "on_catch_player": "patrol_npc",
                }.get(ev)
                if req_comp and not _entity_has_component(entities[ev_ent], req_comp):
                    add_err(
                        "missing_required_component",
                        tr("Rule {0} listens for {1} but {2} lacks {3}", f"{rid}", f"{ev}", f"{ev_ent}", f"{req_comp}"),
                        rule=rid,
                        entity=ev_ent,
                        required_component=req_comp,
                    )
        if ev == "on_var_changed":
            vname = when.get("var")
            if not vname:
                add_err("missing_var", tr("Rule {0} requires var for on_var_changed", f"{rid}"), rule=rid)
            elif vname not in variables:
                add_warn("undeclared_var", tr("Rule {0} listens to undeclared variable {1}", f"{rid}", f"{vname}"), rule=rid, var=vname)

        for cond in rule.get("if", []):
            if "var" in cond:
                if cond.get("op", "==") not in CONDITION_OPS:
                    add_err("invalid_condition", tr("Invalid operator in rule {0}", f"{rid}"), rule=rid, op=cond.get("op"))
                if cond["var"] not in variables:
                    add_warn("undeclared_var", tr("Rule {0} tests undeclared variable {1}", f"{rid}", f"{cond['var']}"), rule=rid, var=cond["var"])
            elif "entity_visible" in cond and cond["entity_visible"] not in entities:
                add_err("entity_missing", tr("Rule {0} tests missing entity {1}", f"{rid}", f"{cond['entity_visible']}"), rule=rid, entity=cond["entity_visible"], suggestions=state.suggest_ids(cond["entity_visible"], list(entities)))
            elif "mover_state" in cond:
                me = cond["mover_state"]
                if me not in entities:
                    add_err("entity_missing", tr("Rule {0} tests missing entity {1}", f"{rid}", f"{me}"), rule=rid, entity=me, suggestions=state.suggest_ids(me, list(entities)))
                elif not _entity_has_component(entities[me], "mover"):
                    add_err("missing_required_component", tr("Rule {0} tests mover_state on {1} without mover", f"{rid}", f"{me}"), rule=rid, entity=me, required_component="mover")
            elif "distance_lt" in cond and cond["distance_lt"] not in entities:
                add_err("entity_missing", tr("Rule {0} tests missing entity {1}", f"{rid}", f"{cond['distance_lt']}"), rule=rid, entity=cond["distance_lt"], suggestions=state.suggest_ids(cond["distance_lt"], list(entities)))
            elif "entity" in cond and cond["entity"] not in entities:
                add_err("entity_missing", tr("Rule {0} references missing entity {1}", f"{rid}", f"{cond['entity']}"), rule=rid, entity=cond["entity"])

        actions = rule.get("do", [])
        if not actions:
            add_warn("empty_rule", tr("Rule {0} has no actions", f"{rid}"), rule=rid)
        for act in actions:
            atype = act.get("action")
            if atype not in ACTION_TYPES:
                add_err("unknown_action", tr("Unknown action {1} in rule {0}", f"{rid}", f"{atype}"), rule=rid, action=atype)
                continue
            if atype == "win_game":
                has_win_action = True
            target_eid = act.get("entity")
            if target_eid:
                if target_eid not in entities:
                    add_err("entity_missing", tr("Rule {0} action {1} targets missing entity {2}", f"{rid}", f"{atype}", f"{target_eid}"), rule=rid, entity=target_eid, suggestions=state.suggest_ids(target_eid, list(entities)))
                elif atype == "set_mover" and not _entity_has_component(entities[target_eid], "mover"):
                    add_err("missing_required_component", tr("Rule {0} calls set_mover on non-mover {1}", f"{rid}", f"{target_eid}"), rule=rid, entity=target_eid, required_component="mover")
                elif atype == "set_light" and entities[target_eid]["kind"] != "light":
                    add_err("invalid_target_kind", tr("Rule {0} calls set_light on non-light {1}", f"{rid}", f"{target_eid}"), rule=rid, entity=target_eid)
            if atype in ("play_sfx", "spawn_vfx") and act.get("asset"):
                try:
                    library.binding(act["asset"])
                except Fault as err:
                    add_err("missing_asset", tr("Rule {0} action {1} uses unavailable asset", f"{rid}", f"{atype}"), rule=rid, asset=act["asset"], detail=err.info)

    # 4. Audit mounted scripts
    for sc in gp["scripts"]:
        rel = sc.get("file", "")
        full = (workspace.ROOT / rel).resolve() if rel else None
        has_file = bool(full and full.is_relative_to(workspace.ROOT) and full.is_file())
        if not has_file and not sc.get("code"):
            add_err("script_missing", tr("Script or code {0} missing", f"{rel}"), script=sc.get("id"))
        if sc.get("entity") and sc["entity"] not in entities:
            add_err("entity_missing", tr("Script {0} bound to missing entity {1}", f"{sc.get('id')}", f"{sc['entity']}"), entity=sc["entity"])

    return {
        "ok": len(errors) == 0,
        "error_count": len(errors),
        "warning_count": len(warnings),
        "errors": errors,
        "warnings": warnings,
        "summary": {
            "has_player": has_player,
            "variable_count": len(variables),
            "rule_count": len(gp["rules"]),
            "script_count": len(gp["scripts"]),
            "component_counts": component_counts,
            "has_win_condition": has_win_action,
        },
    }


def collect_gameplay_assets(doc):
    """Collect library asset relative file paths referenced by gameplay components and rules for build.export."""
    gp = gameplay_of(doc)
    asset_ids = set()
    for ent in doc["entities"]:
        for comp in ent.get("components", []):
            for key in ("sfx", "vfx", "asset"):
                if comp.get(key):
                    asset_ids.add(comp[key])
    for rule in gp["rules"]:
        for act in rule.get("do", []):
            if act.get("action") in ("play_sfx", "spawn_vfx") and act.get("asset"):
                asset_ids.add(act["asset"])
    files = set()
    for aid in asset_ids:
        try:
            files.add(library.binding(aid)["file"])
        except Fault:
            pass
    return files
