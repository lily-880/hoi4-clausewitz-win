"""Seize empty victory points: per-division orders the rule commander adds to its battle plans.

An enemy province worth victory points, next to our divisions, where no enemy unit is seen and
no battle is going on, is entered by one fresh division standing next to it. The battle plan can
leave such a city alone for days (rules run 2, 2026-12-17: a 10-point city next to two idle
divisions for a week, while the user's demo had taken it on the first evening).

Generic: only the enemies our offensive sections face, only provinces with victory points, one
division per city, never the last division of a home province, and a city that is still not ours
GIVE_UP_H after the first try is left to the battle plan (it was not empty after all) until a
week after that try."""
from __future__ import annotations

from datetime import datetime

import doctrine
import map_geometry as mg
import staff

MIN_ORG = 30          # same organisation floor as retaking home provinces
GIVE_UP_H = 72        # a city not taken this long after the first try is left to the battle plan
RETRY_H = 168         # ... until a week after the first try: then it may be tried again
PER_BEAT = 6          # cities tried per beat


def offensive_enemies(doc: dict) -> set[str]:
    """Enemies faced by a section the doctrine attacks from."""
    try:
        return {s["enemy"] for s in staff.sections(doc) if s.get("role") == "offensive"}
    except Exception:
        return set()


def grab_orders(doc: dict, state: dict, busy: set) -> list[dict]:
    """Rows in decide_llm's per-division format ({"type": "attack", "unit_id", "target", "reason"}).
    `state["grabs"]` keeps the first try per city; `busy` (division ids) is shared with the other
    per-division orders of the beat and updated."""
    world = doc.get("world") or {}
    me = ((doc.get("meta") or {}).get("player_country") or {}).get("index")
    now = doctrine.game_time(doc)
    enemies = offensive_enemies(doc)
    if not enemies:
        return []
    vp: dict[int, int] = {}
    for tag in enemies:
        for k in staff.key_targets(doc, tag):
            vp[k["province_id"]] = int(k.get("victory_points") or 0)
    held = {e["province_id"]: (e.get("controller") or {}).get("tag")
            for e in (doc.get("_ext") or {}).get("enemy_border") or []}
    seen = {v.get("province_id") for v in world.get("visible_units") or []}
    battle_at = {c.get("province_id") for c in world.get("combats") or []}
    fighting: set = set()
    for c in world.get("combats") or []:
        fighting.update(c.get("attacker_unit_ids") or [])
        fighting.update(c.get("defender_unit_ids") or [])
    home = {p["province_id"] for p in world.get("provinces") or []
            if (p.get("owner") or {}).get("index") == me}
    by_prov: dict[int, list[dict]] = {}
    for u in world.get("own_units") or []:
        by_prov.setdefault(u.get("province_id"), []).append(u)
    tries = state.setdefault("grabs", {})
    for key in list(tries):  # taken, or no longer next to us: forget
        if held.get(int(key)) not in enemies:
            tries.pop(key)
    out: list[dict] = []
    for p in sorted((p for p, tag in held.items() if tag in enemies and vp.get(p, 0) > 0), key=lambda p: -vp[p]):
        if p in seen or p in battle_at:
            continue
        first = tries.get(str(p))
        if first and now:
            waited = (now - datetime.fromisoformat(first)).total_seconds() / 3600
            if waited > RETRY_H:
                first = None  # a week on and it looks empty again: one more try
            elif waited > GIVE_UP_H:
                continue
        pick = None
        for q in mg.land_neighbours(p):
            here = by_prov.get(q) or []
            if len(here) < 2 and q in home:
                continue  # never leave a home province empty
            for u in here:
                uid = u["unit_id"]
                if uid in busy or uid in fighting or (u.get("organization") or 0) < MIN_ORG:
                    continue
                key = (len(here), u.get("organization") or 0)
                if pick is None or key > pick[0]:
                    pick = (key, uid)
        if pick is None:
            continue
        out.append({"type": "attack", "unit_id": pick[1], "target": p,
                    "reason": f"规则：胜利点省份 {p}（{vp[p]} 分）没看到守军，派旁边的师占领"})
        busy.add(pick[1])
        if not first and now:
            tries[str(p)] = now.isoformat()
        if len(out) >= PER_BEAT:
            break
    return out
