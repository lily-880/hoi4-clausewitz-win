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
import generalissimo_output as contract  # noqa: E402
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


def retake_orders(doc: dict, lost: list[int], busy: set) -> list[dict]:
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
        for _, uid in sorted(cands)[:RETAKE_DIVISIONS]:
            out.append({"type": "attack", "unit_id": uid, "target": tgt, "reason": f"规则：夺回本土省份 {tgt}"})
            busy.add(uid)
    return out


def decide(input_doc: dict) -> dict:
    meta = input_doc.get("meta") or {}
    out = {"orders": [], "alerts": [], "intents": []}
    if meta.get("allow_write") is not True:
        return out
    import live_trial as lt
    import world_live
    s = lt.Session(check_sha=False)
    state_new = doctrine.load_state(input_doc).get("new_run")
    reset = _reset_run_tables() if state_new else []
    pview = po.view(input_doc, s)
    world = world_live.LiveWorld(s)
    paths = plan_paths(s)
    res = doctrine.decide(input_doc, pview, world, paths)
    doctrine.save_state(res["state"])
    input_doc["_plan_orders"] = {"orders": res["plan_orders"], "view": pview}
    # per-division orders: only to retake home provinces the enemy holds
    import decide_llm as dl
    lost = dl.home_lost(input_doc)
    raw = retake_orders(input_doc, lost[:4], set()) if lost else []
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
        out["intents"].append({"intent_id": "retake-home", "kind": "custom",
                               "subject": {"unit_ids": sorted({o["subject"]["unit_ids"][0] for o in out["orders"]})},
                               "expands_to_order_seqs": [o["order_seq"] for o in out["orders"]],
                               "notes": f"规则：夺回被占的本土省份 {lost[:4]}"})
    kinds = {}
    for o in res["plan_orders"]:
        kinds[o["type"]] = kinds.get(o["type"], 0) + 1
    out["brief"] = {"summary": f"【规则】计划命令 {len(res['plan_orders'])} 条 {kinds}；夺回本土逐师命令 {len(out['orders'])} 条",
                    "risks": [str(n)[:200] for n in res["notes"] if isinstance(n, dict) and ("warning" in n or "hold" in n)]}
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    rec = {"at": datetime.now().isoformat(timespec="seconds"), "game": meta.get("game_time"),
           "reset_tables": reset, "plan_orders": res["plan_orders"], "notes": res["notes"],
           "unit_orders": out["orders"], "dropped": dropped, "lost_home": lost,
           "state": {k: v for k, v in res["state"].items() if k != "events"},
           "recent_events": res["state"].get("events", [])[-6:]}
    (LOG_DIR / f"rules_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json").write_text(
        json.dumps(rec, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    return out
