"""Seize empty victory points: per-division orders the rule commander adds to its battle plans.

An enemy province worth victory points, next to our divisions, with no enemy division in it and
no battle going on, is entered by one fresh division standing next to it. The battle plan can
leave such a city alone for days (rules run 2, 2026-12-17: a 10-point city, empty at the start,
next to our divisions for a week), while the user's demo had taken it on the first evening.

Enemy divisions are counted as a player sees them (doctrine.front_seen): the stacks next to ground
we hold are read live, the capture alone shows only those fighting us.

Generic: only the enemies our offensive sections face, only provinces with victory points, one
division per city, a home province's only division goes only if no enemy division stands next to
that province or a division of a neighbouring province holding two or more steps in for it, and a
city still not ours GIVE_UP_H after the first try is left to the battle plan
until a week after that try. When every division next to the city is in battle, one that attacks a
province worth fewer victory points breaks off (rules run 4, 1939-09-06 .. 09-10: the only division
next to an empty city attacked a province worth nothing, the city stayed the enemy's)."""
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


def _step_in(q: int, by_prov: dict, busy: set, fighting: set) -> tuple[int, int] | None:
    """A division to take the place of q's only division: from a neighbouring province that keeps
    at least one after it leaves; the fullest province first, then organisation. (division, its
    province)"""
    best = None
    for r in mg.land_neighbours(q):
        there = by_prov.get(r) or []
        if len(there) < 2:
            continue
        for u in there:
            uid = u["unit_id"]
            if uid in busy or uid in fighting or (u.get("organization") or 0) < MIN_ORG:
                continue
            key = (len(there), u.get("organization") or 0)
            if best is None or key > best[0]:
                best = (key, uid, r)
    return (best[1], best[2]) if best else None


def _leaves(by_prov: dict, prov: int, uid: int) -> None:
    """A division ordered away this beat no longer counts where it stands."""
    by_prov[prov] = [u for u in by_prov.get(prov) or [] if u["unit_id"] != uid]


def grab_orders(doc: dict, state: dict, busy: set, world=None) -> list[dict]:
    """Rows in decide_llm's per-division format ({"type": "attack", "unit_id", "target", "reason"}).
    `state["grabs"]` keeps the first try per city; `busy` (division ids) is shared with the other
    per-division orders of the beat and updated. `world`: the live reader (None offline: only the
    divisions fighting us are known then)."""
    w = doc.get("world") or {}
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
    seen: dict[int, int] = {}
    for tag in set(held.values()) - {None}:  # every enemy next to us, for the home-defender check
        for pid, n in doctrine.front_seen(doc, world, tag).items():
            seen[pid] = seen.get(pid, 0) + n
    battle_at = {c.get("province_id") for c in w.get("combats") or []}
    fighting: set = set()
    attacks: dict[int, int] = {}  # division -> the victory points of the province it attacks
    for c in w.get("combats") or []:
        fighting.update(c.get("attacker_unit_ids") or [])
        fighting.update(c.get("defender_unit_ids") or [])
        attacks.update({u: vp.get(c.get("province_id"), 0) for u in c.get("attacker_unit_ids") or []})
    defending = {u for c in w.get("combats") or [] for u in c.get("defender_unit_ids") or []}
    # provinces of our own country next to the enemy (home.py; the capture's owner is not reliable in a game
    # loaded in the middle of a war)
    home = set(doc["_home"]["border"]) | set(doc["_home"].get("cities") or []) if doc.get("_home") else {
        p["province_id"] for p in w.get("provinces") or [] if (p.get("owner") or {}).get("index") == me}
    by_prov: dict[int, list[dict]] = {}
    for u in w.get("own_units") or []:
        by_prov.setdefault(u.get("province_id"), []).append(u)
    tries = state.setdefault("grabs", {})
    for key in list(tries):  # taken, or no longer next to us: forget
        if held.get(int(key)) not in enemies:
            tries.pop(key)
    out: list[dict] = []
    for p in sorted((p for p, tag in held.items() if tag in enemies and vp.get(p, 0) > 0), key=lambda p: -vp[p]):
        if seen.get(p) or p in battle_at:
            continue
        first = tries.get(str(p))
        if first and now:
            waited = (now - datetime.fromisoformat(first)).total_seconds() / 3600
            if waited > RETRY_H:
                first = None  # a week on and it looks empty again: one more try
            elif waited > GIVE_UP_H:
                continue
        pick = None
        neutral = doctrine.no_attack_from(doc, world, held[p])
        for q in mg.land_neighbours(p):
            if q in neutral:
                continue
            here = by_prov.get(q) or []
            filler = None
            if len(here) < 2 and q in home and any(
                    seen.get(n) for n in mg.land_neighbours(q) if n != p and n in held):
                # its only division, and an enemy division stands next to it: it goes only if a
                # division of a neighbouring province holding two or more takes its place (rules
                # run 3: the lone division of the province next to an empty 10-point city was held
                # back a day, the city was entered later than in the player's demo)
                filler = _step_in(q, by_prov, busy, fighting)
                if filler is None:
                    continue
            for u in here:
                uid = u["unit_id"]
                if uid in busy or (u.get("organization") or 0) < MIN_ORG:
                    continue
                if uid in fighting and (uid in defending or attacks.get(uid, 0) >= vp[p]):
                    continue
                key = (uid not in fighting, len(here), u.get("organization") or 0)
                if pick is None or key > pick[0]:
                    pick = (key, uid, q, filler)
        if pick is None:
            continue
        _, uid, q, filler = pick
        out.append({"type": "attack", "unit_id": uid, "target": p,
                    "reason": f"规则：胜利点省份 {p}（{vp[p]} 分）没有守军，派旁边的师占领"})
        busy.add(uid)
        _leaves(by_prov, q, uid)
        if filler:
            fid, r = filler
            out.append({"type": "move", "unit_id": fid, "target": q,
                        "reason": f"规则：{q} 的唯一守军去占领 {p}，从 {r} 调一个师补位"})
            busy.add(fid)
            _leaves(by_prov, r, fid)
        if not first and now:
            tries[str(p)] = now.isoformat()
        if len(out) >= PER_BEAT:
            break
    return out
