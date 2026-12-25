"""Reserves: divisions go where the enemy has nobody.

An army belongs to the front its divisions stood closest to on the first day, and there it stays. On one front that is
right; with several the forces of the war stay where they happened to be. Japan against China (1939-08, 110 divisions,
rules alone): after two weeks 49 divisions stood on 32 border provinces of the main front against 52 of the enemy's
and 34 on 14 provinces in the mountains, short of supply, while the south, 37 border provinces with 16 undefended enemy
provinces in front of them, had seven. They took one country to 92 % of its surrender and lost two of the cities again.

What a front needs is counted, not judged: one division for each of our provinces an enemy division stands next to,
one for each enemy province next to us that nobody defends. A front short of divisions gets them from those that have
most to spare: idle ones, and at the start of a war those that must travel in any case (on no front's land).

  spread()  at the opening, before armies are formed: moves divisions between the fronts' lists.
  orders()  later on: transfers to an army on the front that is short; its battle plan fetches them, over sea as well.

Generic: any country, any number of enemies; fronts we only defend neither give nor get. On one closed front nothing
happens (Poland 1939: 63 divisions for a need of 27, 13 for one of 9)."""
from __future__ import annotations

import math

import doctrine
import map_geometry as mg
import staff

SHORT = 3            # a front asks for divisions when it misses so many ...
PER_BEAT = 6         # ... and gets at most so many a beat
SPARE = 1.25         # a front gives away what it has beyond so many times its own need
COUNTS_H = 480.0     # a division sent away counts where it is going for so long, and is not sent again
SUPPLY = 0.6         # nobody is sent where the divisions get less than this on average


def _route(u: dict) -> list[int]:
    return (u.get("order") or {}).get("path_province_ids") or []


def fronts(doc: dict, world=None) -> list[dict]:
    """The border sections we attack from: `key`, `region`, `enemy`, `open` (enemy provinces next to it without a
    division), `watched` (our provinces with an enemy division next to them), `need`, `units` (empty)."""
    ext = doc.get("_ext") or {}
    beside = {b["province_id"]: b.get("enemy_neighbors") or [] for b in ext.get("own_border") or []}
    foe = {e["province_id"]: (e.get("controller") or {}).get("tag") for e in ext.get("enemy_border") or []}
    seen: dict[int, int] = {}
    for tag in set(foe.values()) - {None}:
        for p, n in doctrine.front_seen(doc, world, tag).items():
            seen[p] = seen.get(p, 0) + n
    targets, rows = set(doctrine.attack_targets(doc)), []
    for s in staff.fronts(doc):
        if s["role"] != "offensive" or s["enemy"] not in targets:
            continue
        near = {x for p in s["provinces"] for x in beside.get(p) or [] if foe.get(x) == s["enemy"]}
        open_ = sorted(x for x in near if not seen.get(x))
        watched = [p for p in s["provinces"] if any(seen.get(x) for x in beside.get(p) or [])]
        rows.append({"key": s["key"], "region": s["region"], "enemy": s["enemy"], "section": s, "open": open_, "watched": watched,
                     "need": len(open_) + len(watched), "units": []})
    return rows


def _closest(rows: list[dict], pid) -> dict | None:
    return min(rows, key=lambda r: staff.distance_to(r["section"], pid), default=None) if pid is not None else None


def _missing(r: dict) -> int:
    return r["need"] - len(r["units"])


def _spare(r: dict) -> int:
    return len(r["units"]) - math.ceil(SPARE * r["need"])


def _share_out(rows: list[dict], movable: dict[str, list[int]], most: int, short: int) -> list[tuple[int, dict, dict]]:
    """(division, from, to): the front that misses most gets the next division of the one with most to spare, until
    nobody misses `short` or more any more. `movable`: front -> its divisions that may go, the first to go first."""
    left, moved = {k: list(v) for k, v in movable.items()}, []
    asked = {r["key"] for r in rows if _missing(r) >= short and r.get("fed", True)}
    while len(moved) < most:
        to = max((r for r in rows if r["key"] in asked and _missing(r) > 0), key=_missing, default=None)
        giver = max((r for r in rows if left.get(r["key"]) and _spare(r) > 0), key=_spare, default=None)
        if to is None or giver is None:
            break
        uid = left[giver["key"]].pop(0)
        giver["units"].remove(uid)
        to["units"].append(uid)
        moved.append((uid, giver, to))
    return moved


def spread(doc: dict, asg: dict[str, list[int]], world=None) -> list[dict]:
    """At the opening: moves divisions between the lists of staff.assign_to_sections. First those that stand on no
    front's land, then those furthest from the enemy. Returns what was moved, for the record."""
    if not hasattr(world, "divisions_in"):
        return []  # every province would look undefended
    rows, units = fronts(doc, world), staff.own_divisions(doc)
    lands = {r["region"] for r in rows}
    movable = {}
    for r in rows:
        r["units"] = list(asg.get(r["key"]) or [])
        at = {i: (units.get(i) or {}).get("province_id") for i in r["units"]}
        away = {i: staff.own_region(doc, p) not in lands for i, p in at.items()}
        movable[r["key"]] = sorted((i for i in r["units"] if at[i] not in set(r["section"]["provinces"])),
                                   key=lambda i: (not away[i], staff.is_armor(units.get(i) or {}), -staff.distance_to(r["section"], at[i])))
    moved = _share_out(rows, movable, len(units), 1)
    for uid, giver, to in moved:
        asg[giver["key"]].remove(uid)
        asg.setdefault(to["key"], []).append(uid)
    return _record(moved)


def _record(moved: list[tuple[int, dict, dict]]) -> list[dict]:
    out: dict[tuple, list[int]] = {}
    for uid, giver, to in moved:
        out.setdefault((giver["key"], to["key"]), []).append(uid)
    return [{"from": a, "to": b, "units": ids} for (a, b), ids in out.items()]


def orders(doc: dict, pview: dict, state: dict, busy: set, world=None) -> tuple[list[dict], dict]:
    """(transfers, report). `busy`: divisions with an order of their own this beat; those sent are added to it.
    state["reserve"]: division -> [army, sent at]."""
    if not hasattr(world, "divisions_in"):
        return [], {}
    rows, units, now = fronts(doc, world), staff.own_divisions(doc), doctrine.game_time(doc)
    table = doctrine.formation_table(doc, pview, state)
    armies = {i: f for i, f in table.items() if not f["is_group"] and f["role"] == "offensive" and f["unit_ids"]}
    army_of = {u: i for i, f in armies.items() for u in f["unit_ids"]}
    sent = {u: v for u, v in (state.get("reserve") or {}).items()
            if int(u) in units and v[0] in armies and doctrine._hours_between(v[1], now) <= COUNTS_H}
    state["reserve"] = sent

    def front_at(pid) -> dict | None:
        """The front a province belongs to: the nearest on its land; None on land without a front."""
        region = staff.own_region(doc, pid)
        return _closest([r for r in rows if r["region"] == region], pid) if region is not None else None

    # the front of an army is the one most of its divisions stand at (those on their way to it do not count)
    by_key, at_front = {r["key"]: r for r in rows}, {}
    for i, f in armies.items():
        there = [front_at((units.get(u) or {}).get("province_id")) for u in f["unit_ids"] if str(u) not in sent]
        there = [r["key"] for r in there if r] or \
            [r["key"] for r in (front_at((units.get(u) or {}).get("province_id")) for u in f["unit_ids"]) if r]
        if there:
            at_front[i] = by_key[max(set(there), key=lambda k: (there.count(k), k))]
    fighting = {u for c in (doc.get("world") or {}).get("combats") or []
                for u in (c.get("attacker_unit_ids") or []) + (c.get("defender_unit_ids") or [])}
    present: dict[int, int] = {}
    for u in units.values():
        present[u.get("province_id")] = present.get(u.get("province_id"), 0) + 1
    idle: dict[str, list[int]] = {}
    supply: dict = {}
    for uid, u in units.items():
        p, way = u.get("province_id"), _route(u)
        r = front_at(p)
        if r and (u.get("supply") or {}).get("ratio") is not None:
            supply.setdefault(r["region"], []).append(u["supply"]["ratio"])
        if str(uid) in sent:
            continue
        r = (front_at(way[-1]) if way else None) or r or at_front.get(army_of.get(uid))
        if r is None:
            continue
        r["units"].append(uid)
        if uid in army_of and uid not in busy and uid not in fighting and not way:
            idle.setdefault(r["key"], []).append(uid)
    for uid, (to, _) in sent.items():  # they count where they are needed most on the land of their new army
        if to in at_front:
            max((r for r in rows if r["region"] == at_front[to]["region"]), key=_missing)["units"].append(int(uid))
    manned = {r["region"] for r in at_front.values()}
    for r in rows:
        s = supply.get(r["region"])
        r["fed"] = r["region"] in manned and bool(s) and sum(s) / len(s) >= SUPPLY
        # one stays in every province with an enemy next to it; the fullest provinces give first
        keep: set[int] = set()
        for p in r["watched"]:
            here = [u for u in idle.get(r["key"], []) if units[u].get("province_id") == p]
            if here and len(here) == present[p]:
                keep.add(max(here, key=lambda u: units[u].get("organization") or 0))
        idle[r["key"]] = sorted((u for u in idle.get(r["key"], []) if u not in keep),
                                key=lambda u: (staff.is_armor(units[u]), -present[units[u]["province_id"]], u))
    moved = _share_out(rows, idle, PER_BEAT, SHORT)
    out, stamp = [], now.isoformat() if now else None
    room = {i: staff.ARMY_MAX - len(f["unit_ids"]) for i, f in armies.items()}
    for m in _record(moved):
        r = by_key[m["to"]]
        to = max((i for i, x in at_front.items() if x["region"] == r["region"]),
                 key=lambda i: (room[i] > 0, at_front[i] is r, armies[i]["enemy"] == r["enemy"], room[i]))
        ids = m["units"][:max(0, room[to])]
        if not ids:
            continue
        room[to] -= len(ids)
        f = armies[to]
        plans = f["fronts"] or (table.get(f["army_group_id"]) or {}).get("fronts") or []
        plan = max(plans, key=lambda x: x.get("divisions_on_plan") or 0, default={}).get("plan_id") or 0
        out.append({"type": "transfer", "unit_ids": ids, "army_id": to, "plan_id": plan,
                    "reason": f"规则：{len(ids)} 个闲着的师从兵力富余的战线 {m['from']} 调往缺兵的战线 {m['to']}"
                              f"（那里有 {len(r['open'])} 个敌方省无人防守）"})
        busy.update(ids)
        sent.update({str(u): [to, stamp] for u in ids})
    report = {r["key"]: {"need": r["need"], "have": len(r["units"]), "open": len(r["open"]), "fed": r["fed"]} for r in rows}
    return out, {"fronts": report, "moved": _record(moved)}
