"""Rule commander as a decider for `live_trial tick` (2026-12-17): the whole war with built-in
rules, no language model (records/claude_c13). The hybrid commander adds the model on events.

  python -I scripts/commander_loop.py --decider decide_rules --hours 24 --event-hours 24

Per beat: read the order of battle and plans (plan_orders.view), the staff's numbers (staff.py)
and the doctrine (doctrine.py) produce plan orders; per-division orders only to retake home
provinces held by the enemy (the player's hard rule). Every beat is logged to
research/claude_live/rules/rules_<time>.json.
"""
from __future__ import annotations

import json
import os
import sys
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
if str(HERE.parent / "scripts") not in sys.path:
    sys.path.insert(0, str(HERE.parent / "scripts"))

import commander_view as cv  # noqa: E402
import doctrine  # noqa: E402
import focus  # noqa: E402
import generalissimo_output as contract  # noqa: E402
import grab  # noqa: E402
import plan_orders as po  # noqa: E402

LOG_DIR = HERE.parent / "research" / "claude_live" / "rules"
RETAKE_DIVISIONS = 6
RETAKE_MIN_ORG = 30
# tables that describe one run; a new run (an earlier save loaded) starts them empty
RUN_TABLES = {"army_fronts.json": {"armies": {}}, "line_progress.json": {}, "last_assaults.json": [],
              "campaign_plan.json": {}}


def _reset_run_tables() -> list[str]:
    done = []
    for name, empty in RUN_TABLES.items():
        p = HERE / "tables" / name
        try:
            p.write_text(json.dumps(empty, ensure_ascii=False), encoding="utf-8")
            done.append(name)
        except OSError:
            pass
    return done


def plan_paths(session) -> dict[int, dict[int, list[int]]]:
    """Front plan paths (our provinces along each front segment) per army / army group:
    {formation id: {front plan id: [province ids]}}."""
    import orbat
    out = {}
    for th in orbat.snapshot(session)["theatres"]:
        for g in th["armies"] + th["army_groups"]:
            out[g["id"]] = {p["plan_id"]: p["path"] for p in g["plans"] if p.get("path")}
    return out


def enemy_divisions(doc: dict, world) -> dict[str, int | None]:
    """Divisions left of every enemy we attack: whether its army is being destroyed or only pushed."""
    try:
        return {t: world.division_count(t) for t in sorted(grab.offensive_enemies(doc))}
    except Exception:  # noqa: BLE001 - a figure for the log only
        return {}


def fronts_summary(pview: dict) -> list[dict]:
    """Each formation's fronts as the beat began: plan, executing, size, arrow targets (for the log)."""
    out = []
    for row in list(pview.get("army_groups") or []) + list(pview.get("armies") or []):
        out.append({"id": row.get("army_id"), "name": row.get("name"),
                    "fronts": [{"plan": x.get("plan_id"), "exec": x.get("executing"),
                                "provinces": x.get("front_provinces"), "divisions": x.get("divisions_on_plan"),
                                "lines": [(l.get("path") or [None])[-1] for l in x.get("offensive_lines") or []]}
                               for x in row.get("fronts") or []]})
    return out


def retake_orders(doc: dict, lost: list[int], busy: set, per_target: int = RETAKE_DIVISIONS) -> list[dict]:
    """Divisions standing next to a lost home province attack it (any of ours, home defense
    included: they are the ones there)."""
    world = doc.get("world") or {}
    me = ((doc.get("meta") or {}).get("player_country") or {}).get("index")
    nbs = {p["province_id"]: set(p.get("neighbors") or []) for p in world.get("provinces", [])}
    ours = {p["province_id"] for p in world.get("provinces", []) if (p.get("controller") or {}).get("index") == me}
    fight = {}
    for c in world.get("combats", []):
        for u in c.get("attacker_unit_ids") or []:
            fight[u] = (c.get("province_id"), True)
        for u in c.get("defender_unit_ids") or []:
            fight[u] = (c.get("province_id"), False)
    out = []
    for tgt in lost:
        ring = {q for q in ours if tgt in nbs.get(q, set())}
        cands = []
        for u in world.get("own_units", []):
            uid = u["unit_id"]
            if uid in busy or u.get("province_id") not in ring or (u.get("organization") or 0) < RETAKE_MIN_ORG:
                continue
            fa = fight.get(uid)
            if fa and fa != (tgt, True):
                continue
            if fa == (tgt, True):
                busy.add(uid)  # already attacking it
                continue
            cands.append((-(u.get("organization") or 0), uid))
        for _, uid in sorted(cands)[:per_target]:
            out.append({"type": "attack", "unit_id": uid, "target": tgt, "reason": f"规则：夺回本土省份 {tgt}"})
            busy.add(uid)
    return out


def decide(input_doc: dict, hook=None, log_dir: Path = LOG_DIR, tag: str = "规则") -> dict:
    """One beat of the rule commander. `hook(doc, pview, world, paths, state, busy)` -> (division
    orders, record): the hybrid commander's questions to the language model, asked before the
    doctrine runs (its choices go into the rule state)."""
    meta = input_doc.get("meta") or {}
    out = {"orders": [], "alerts": [], "intents": []}
    if meta.get("allow_write") is not True:
        return out
    import live_trial as lt
    import world_live
    s = lt.Session(check_sha=False)
    state = doctrine.load_state(input_doc)
    reset = _reset_run_tables() if state.get("new_run") else []
    pview = po.view(input_doc, s)
    world = world_live.LiveWorld(s)
    paths = plan_paths(s)
    doctrine.track_progress(input_doc, state)
    busy: set = set()
    raw, hook_rec = hook(input_doc, pview, world, paths, state, busy) if hook else ([], None)
    res = doctrine.decide(input_doc, pview, world, paths, state=state)
    state.pop("new_run", None)
    # per-division orders: the commander's assaults, retaking home provinces the enemy holds,
    # walking into empty enemy cities next to us, and concentrated attacks at the weak points
    import decide_llm as dl
    lost = dl.home_lost(input_doc)
    raw = list(raw) + (retake_orders(input_doc, lost[:4], busy) if lost else [])
    raw += grab.grab_orders(input_doc, res["state"], busy, world)
    more, focus_report = focus.focus_orders(input_doc, res["state"], busy, world,
                                            exclude=doctrine.defensive_units(input_doc, pview, res["state"]))
    raw += more
    doctrine.save_state(res["state"])
    input_doc["_plan_orders"] = {"orders": res["plan_orders"], "view": pview}
    seq = 0
    dropped = []
    for r in raw:
        cand = dl._to_contract(r, seq + 1)
        if cand is None:
            continue
        trial = {"orders": out["orders"] + [cand], "alerts": [], "intents": []}
        errs = contract.validate_output(trial, input_doc)
        if errs:
            dropped.append({"order": r, "why": errs[0]["message"]})
            continue
        seq += 1
        out["orders"].append(cand)
    if out["orders"]:
        out["intents"].append({"intent_id": "division-orders", "kind": "custom",
                               "subject": {"unit_ids": sorted({o["subject"]["unit_ids"][0] for o in out["orders"]})},
                               "expands_to_order_seqs": [o["order_seq"] for o in out["orders"]],
                               "notes": f"{tag}：集中进攻、夺回被占的本土省份 {lost[:4]}、占领无人防守的胜利点"})
    kinds = {}
    for o in res["plan_orders"]:
        kinds[o["type"]] = kinds.get(o["type"], 0) + 1
    # game_time and stance_applied are required by the output contract: without them every
    # per-division order of the beat was refused (rules run 3, 2026-12-18)
    out["brief"] = {"game_time": meta.get("game_time"), "stance_applied": "作战计划为主，逐师命令补充",
                    "summary": f"【{tag}】计划命令 {len(res['plan_orders'])} 条 {kinds}；逐师命令 {len(out['orders'])} 条"
                               + (f"；总司令回答了 {len(hook_rec.get('choices') or {})} 个事件" if hook_rec else ""),
                    "risks": [str(n)[:200] for n in res["notes"] if isinstance(n, dict) and ("warning" in n or "hold" in n)]}
    log_dir.mkdir(parents=True, exist_ok=True)
    rec = {"at": datetime.now().isoformat(timespec="seconds"), "game": meta.get("game_time"),
           "fronts": fronts_summary(pview), "commander": hook_rec,
           "reset_tables": reset, "plan_orders": res["plan_orders"], "notes": res["notes"],
           "unit_orders": out["orders"], "dropped": dropped, "lost_home": lost,
           "focus": focus_report, "front_seen": input_doc.get("_front_seen"),
           "enemy_divisions": enemy_divisions(input_doc, world),
           "state": {k: v for k, v in res["state"].items() if k != "events"},
           "recent_events": res["state"].get("events", [])[-6:]}
    (log_dir / f"rules_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json").write_text(
        json.dumps(rec, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    return out
