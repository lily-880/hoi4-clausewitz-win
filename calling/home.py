"""The home country: no province of ours may be the enemy's (the player's hard rule).

Rules run 5 (1939-08-14 .. 09-07) made the enemy surrender two days before the player's own demo and still
broke that rule: the five divisions of an exclave all marched out with the offensive, two enemy divisions
walked into the empty border four days later, and one of them wandered about there for two weeks and
took a city of 10 victory points. The loss was never noticed (the list of home provinces came from
a stale file), only divisions standing next to a lost province would have been sent, and nothing kept
anybody at home.

  survey()   what the enemy holds of our country, read live: owner against controller. Cities of ours in enemy
             hands bring no surrender points when they are taken back: they leave the list of targets.
  orders()   * guards: a home province an enemy division could walk into gets one division of its own, the
               nearest that is missed least elsewhere. The guards form an army without a battle plan (a division
               in an army with a plan is taken along by it within the day; one in an army without stays
               where it was sent: tried in the game, 2026-12-22). A guard need not be idle: an attack is fought
               from the province it stands in, holds the enemy where he is, and the walk into the province won
               takes a day, time enough to call it back. focus_orders uses them that way, sorties() the rest.
             * lost ground is attacked by those next to it; when they are too few, others are called, from
               days away if need be. So are they to a guard that is attacked by more than it can hold.
             A march gets its whole way over our own ground (`way`): the route the game finds by itself takes
             no notice of enemies, and a division sent one province at a time waits for a beat in each.
             Ground we took next to an enemy stack, with nobody of ours in the home province behind it, is a gate:
             one division stays there (rules run 10, 1939-08-26: three stood in such a province, the battle plan
             called all three away, an enemy division from next door walked through it into a city of ours and held
             it for five days; the province was ours, so nothing had looked dangerous before the last step).
             Cities taken from the enemy are guarded like home ground, after it: in the war against China
             (1939-09-05) a detached army marched on from the port it lived on, a city of 10 victory points, and
             left nobody there; an enemy division walked in, his surrender went back from 72.6 to 67.2 %.

Generic: any country, any enemy we are at war with; borders that armies of ours defend (staff.sections,
role home_defense) are left to these armies. Enemy divisions are counted as a player sees them."""
from __future__ import annotations

import heapq
import math
from collections import Counter
from datetime import datetime

import commander_view as cv
import doctrine
import map_geometry as mg
import staff

GUARD_SHARE = 0.12    # at most this share of our divisions stands guard ...
GUARD_MIN = 4         # ... but so many may in any case
CITY = 3              # victory points of a city taken from the enemy that gets a guard; attacked, it is relieved ...
CITY_RELIEF = 5       # ... from this many on
GAIN_POINTS = 1.9     # victory points that one per cent of an enemy's surrender counts for: in China a city of 10 points is
                      # 5.4 %, in a small country a town with a single one is as much (Guangxi, Japan run 6, 1939-09-03: two
                      # such towns stood empty, an enemy division walked in, his surrender went back from 45 to 34 %)
GUARD_H = 72.0        # hours' march a guard is called from
KEEP_H = 24.0         # a guard stays this long after the danger is over
RELIEF_H = 120.0      # hours' march divisions are called from to lost or attacked home ground
RELIEF_MAX = 6        # divisions sent against one lost province at most: 2 for each defender and one more
RELIEF_BEAT = 8       # divisions called per beat for it, all provinces together
ODDS_WEAKER = 3.0     # from an enemy much stronger than we are (staff.outnumbered) lost ground is taken back with so many
ODDS_LEAST = 2.0             # ... and they stop below this
                      # divisions for each of his, from next to it, or not at all: the army is what keeps the country
HOLD = 1.5            # divisions a home province under attack needs for every attacker
ARRIVE_H = 20.0       # a division this close to a province holds it: nobody can walk in faster
SORTIE_MAX = 2        # a guard attacks a stack of so many divisions at most, or one that others attack too
MIN_ORG = 45          # organisation of a division called to attack
MIN_ORG_NEXT = 30     # ... of one that stands next to it already; into an empty province: 15
MIN_ORG_WALK = 15
GROUND_MAX = 2000     # enemy provinces looked at
WALK = {True: 0.75, False: 0.59}  # map units an hour, fast / on foot (886 marches of our runs at full supply)
# what a division costs elsewhere, in hours of march, when a guard is chosen
COST_FAST, COST_FRESH, COST_FIGHTS, COST_MEMBER = 18.0, 6.0, 12.0, -12.0


def march_speed(u: dict) -> float:
    """Map units an hour. Short of supply a division marches at half that, without any at a seventh
    (measured; the defines NON_CORE_SUPPLY_SPEED and OUT_OF_SUPPLY_SPEED)."""
    s = (u.get("supply") or {}).get("ratio")
    return WALK[cv.unit_kind(u) in ("armor", "motorized")] * (1.0 if s is None or s >= 0.9 else 0.5 if s >= 0.2 else 0.15)


def _route(u: dict) -> list[int]:
    return (u.get("order") or {}).get("path_province_ids") or []


def _hours(u: dict, way: list[int]) -> float:
    """Hours a division needs for this way."""
    steps = zip([u["province_id"], *way], way)
    return sum(mg.dist(a, b) or 15.0 for a, b in steps) / march_speed(u)


# ------------------------------------------------------------------ what is lost, what is in danger
def survey(doc: dict, world=None) -> dict:
    """doc["_home"]: `lost` (home province in enemy hands -> {"enemy", "victory_points"}), `border` (our home
    provinces next to enemy ground), `cities` (those we took from the enemy, next to his ground), `ground` (enemy
    province -> country, all that hangs together with the border). Cities among the lost ones are taken off
    topology.key_targets."""
    ext, w = doc.get("_ext") or {}, doc.get("world") or {}
    me = (doc.get("meta") or {}).get("player_country") or {}
    rows = {p["province_id"]: p for p in w.get("provinces") or []}
    owner, control = getattr(world, "owner_tag", None), getattr(world, "controller_tag", None)

    def ours(p: int) -> bool:
        tag = owner(p) if owner and me.get("tag") else None
        if tag is not None:
            return tag == me["tag"]
        x = (rows.get(p) or {}).get("owner") or {}
        return x.get("index") is not None and x.get("index") == me.get("index")

    ground = {e["province_id"]: (e.get("controller") or {}).get("tag") for e in ext.get("enemy_border") or []}
    foes, todo = set(ground.values()) - {None}, list(ground)
    while todo and control and len(ground) < GROUND_MAX:
        for n in mg.land_neighbours(todo.pop()):
            if n not in ground:
                tag = control(n)
                if tag in foes:
                    ground[n] = tag
                    todo.append(n)
    top = ext.get("topology") or {}
    worth = {p: (r.get("victory_points") or {}).get("value") or 0 for p, r in rows.items()}
    worth.update({k["province_id"]: k.get("victory_points") or 0 for k in top.get("key_targets") or []})
    lost = {p: {"enemy": tag, "victory_points": worth.get(p, 0)} for p, tag in ground.items() if ours(p)}
    if top.get("key_targets"):
        top["key_targets"] = [k for k in top["key_targets"] if k["province_id"] not in lost]
    held = [b["province_id"] for b in ext.get("own_border") or [] if not b.get("friendly_controller")]
    border = [p for p in held if ours(p)]
    points = getattr(world, "victory_points", None)
    if points:  # the capture has no row for a province far from our divisions, such as a city we took and left
        worth.update({p: points(p) for p in held if p not in worth})
    surrender = ext.get("surrender") or {}

    def value(p: int) -> float:
        """What we took from an enemy: its victory points, or what he would get back with it if that is more."""
        r = (surrender.get(owner(p)) if owner else None) or {}
        back = 0.0 if r.get("capitulated") else (r.get("per_province_gain_pct") or 0.0) * (10 * worth.get(p, 0) + 1)
        return max(worth.get(p, 0), round(GAIN_POINTS * back, 1))

    worth.update({p: value(p) for p in held if p not in border})
    cities = [p for p in held if p not in border and worth.get(p, 0) >= CITY]
    stand = {u.get("province_id") for u in w.get("own_units") or []}
    gates = [p for p in held if p not in border and any(ours(n) and n not in stand and n not in ground for n in mg.land_neighbours(p))]
    doc["_home"] = {"lost": lost, "border": border, "cities": cities, "gates": gates, "ground": ground,
                    "worth": {p: worth.get(p, 0) for p in border + cities + gates}}
    return doc["_home"]


def lost(doc: dict) -> list[int]:
    """Home provinces in enemy hands, the most valuable first."""
    rows = (doc.get("_home") or survey(doc))["lost"]
    return sorted(rows, key=lambda p: (-rows[p]["victory_points"], p))


class _Ground:
    """Where our divisions stand and how far they have to walk."""

    def __init__(self, doc: dict, world, home: dict):
        w = doc.get("world") or {}
        me = (doc.get("meta") or {}).get("player_country") or {}
        self.home, self.now = home, doctrine.game_time(doc)
        self.units = {u["unit_id"]: u for u in w.get("own_units") or []}
        self.at: dict[int, list[int]] = {}
        for uid, u in self.units.items():
            self.at.setdefault(u.get("province_id"), []).append(uid)
        self.attacking: dict[int, int] = {}
        self.defending: dict[int, int] = {}   # division -> our province it defends
        self.attackers: dict[int, int] = {}   # our province -> enemy divisions attacking it
        for c in w.get("combats") or []:
            p = c.get("province_id")
            if p in home["ground"]:
                self.attacking.update({u: p for u in c.get("attacker_unit_ids") or [] if u in self.units})
            else:
                ours = [u for u in c.get("defender_unit_ids") or [] if u in self.units]
                self.defending.update({u: p for u in ours})
                if ours:
                    self.attackers[p] = self.attackers.get(p, 0) + len(c.get("attacker_unit_ids") or [])
        self.seen = doctrine.all_seen(doc, world)
        self.further: dict[int, int] = {}     # divisions seen on enemy ground that does not touch ours
        for v in w.get("visible_units") or []:
            p = v.get("province_id")
            if p in home["ground"] and p not in self.seen:
                self.further[p] = self.further.get(p, 0) + 1
        own = {p["province_id"] for p in w.get("provinces") or []
               if (p.get("controller") or {}).get("index") == me.get("index") and me.get("index") is not None}
        self.ours = own | set(home["border"]) | {p for p in self.at if p not in home["ground"]}
        self.foreign = {b["province_id"] for b in (doc.get("_ext") or {}).get("own_border") or [] if b.get("friendly_controller")}
        self.me, self.control = me.get("tag"), getattr(world, "controller_tag", None)
        self.maps: dict[int, dict] = {}

    def mine(self, p: int) -> bool:
        if p in self.home["ground"] or p in self.foreign:
            return False
        if p not in self.ours and self.control and self.me and self.control(p) == self.me:
            self.ours.add(p)
        return p in self.ours

    def around(self, goals: list[int], hours: float) -> dict[int, tuple[float, int, int]]:
        """Our provinces from which one of the goals can be reached in so many hours by a fast division:
        province -> (map units to walk, that goal, the next province on the way there)."""
        best = {p: (0.0, p, p) for p in goals}
        heap = [(0.0, p) for p in goals]
        while heap:
            d, q = heapq.heappop(heap)
            if d > best[q][0]:
                continue
            for n in mg.land_neighbours(q):
                e = d + (mg.dist(q, n) or 15.0)
                if e <= hours * WALK[True] and (n not in best or e < best[n][0]) and self.mine(n):
                    best[n] = (e, best[q][1], q)
                    heapq.heappush(heap, (e, n))
        return best

    def way(self, p: int, goal: int) -> list[int]:
        """The provinces a division in p passes on the shortest way over our own ground to the goal (ours or
        an enemy's), the goal last; [] when there is none."""
        if goal not in self.maps:
            self.maps[goal] = self.around([goal], 2 * RELIEF_H)
        out, best = [], self.maps[goal]
        while p != goal and p in best:
            p = best[p][2]
            out.append(p)
        return out

    def stacks(self, p: int) -> set[int]:
        """Enemy provinces next to p with divisions in them."""
        return {x for x in mg.land_neighbours(p) if x in self.home["ground"] and self.seen.get(x)}

    def danger(self, p: int) -> tuple[int, int]:
        """Enemy divisions that could walk into our province p: next to it, one province further."""
        near = [x for x in mg.land_neighbours(p) if x in self.home["ground"]]
        n = sum(self.seen.get(x, 0) for x in near)
        far = {y for x in near if not self.seen.get(x) for y in mg.land_neighbours(x) if y in self.home["ground"] and y not in near}
        return n, sum(self.seen.get(y, 0) + self.further.get(y, 0) for y in far)


# ------------------------------------------------------------------ orders
def orders(doc: dict, state: dict, busy: set, world=None, exclude=(), pview: dict | None = None, planned: list | None = None,
           most: int = 0) -> tuple[list[dict], list[dict], dict]:
    """(per-division orders in decide_llm's format, plan orders, a report). `busy` (division ids) is shared
    with the other per-division orders of the beat and updated; `exclude`: the divisions of armies that
    defend a border: they retake what lies next to them and are not called away; `planned`: the plan
    orders already given this beat; `most`: the commander wants up to so many divisions for every lost
    province. state["guards"]: `army`, `members`, `at` (division -> [province, last in danger]),
    `relief` (division -> [to, for])."""
    home = doc.get("_home") or survey(doc, world)
    g = _Ground(doc, world, home)
    st, weaker = state.setdefault("guards", {}), set(state.get("weaker") or [])
    far = set(state.get("far_weaker") or [])
    at, relief, members = st.setdefault("at", {}), st.setdefault("relief", {}), set(st.get("members") or [])
    exclude = set(exclude) - members
    army_of = {uid: (u.get("formation") or {}).get("army_id") for uid, u in g.units.items()}
    out: list[dict] = []
    leaving: set[int] = set()  # ordered out of their province this beat
    defended = {p["prov"] for s in cv.border_sections(doc) if s["role"] == "home_defense" for p in s["provinces"]}

    def org(uid: int) -> float:
        return g.units[uid].get("organization") or 0

    def fights_from_here(u: dict) -> bool:
        """Its next step is into a province with enemy divisions: it stands where it is until they are beaten."""
        return bool(g.seen.get((_route(u) or [None])[0]))

    def stays(uid: int) -> bool:
        """Will it still be where it is tomorrow?"""
        u = g.units[uid]
        return uid not in leaving and (not _route(u) or uid in g.defending or fights_from_here(u))

    def send(uid: int, to: int, why: str) -> bool:
        """Let it be in `to` (our province or a lost one). False: no way leads there."""
        u = g.units[uid]
        way = g.way(u["province_id"], to)
        if u["province_id"] != to and not way:
            return False
        busy.add(uid)
        if u["province_id"] == to:
            if _route(u) and not (fights_from_here(u) and org(uid) >= MIN_ORG_NEXT):
                out.append({"type": "cancel", "unit_id": uid, "reason": why})
        else:
            leaving.add(uid)
            if _route(u)[-1:] != [to]:
                out.append({"type": "attack" if to in home["ground"] else "move", "unit_id": uid, "target": to, "way": way, "reason": why})
        return True

    # ---- lost ground: those next to it attack, the others that are needed are called
    still = {p for p in home["lost"]}
    for uid in [u for u, (_, x) in relief.items() if int(u) not in g.units or (x not in still and not g.attackers.get(x))]:
        relief.pop(uid)
    calls: list[tuple[int, list[int], int, float]] = []  # what for, where to, how many are missing, organisation
    straight = {x for x in still if not g.seen.get(x) or x in g.attacking.values()}  # nobody has to wait there for others
    for x in lost(doc):
        ring = [q for q in mg.land_neighbours(x) if g.mine(q)]
        if not ring:
            continue
        n = g.seen.get(x, 0)
        want = max(most, min(RELIEF_MAX, 2 * n + 1)) if n else 1
        there = [u for u, p in g.attacking.items() if p == x]
        there += [u for q in ring for u in g.at.get(q, []) if _route(g.units[u])[-1:] == [x] and u not in there]
        tag = home["ground"].get(x)
        if n and tag in weaker and (tag in far or len(there) < ODDS_LEAST * n):
            # sent when it stood empty, or by the plan: they stop, and those on their way as well (Poland, 28 days: 219
            # attack orders for lost provinces the enemy had filled by then)
            for uid in sorted({*there, *(int(u) for u, (_, y) in relief.items() if y == x)}):
                relief.pop(str(uid), None)
                if uid not in busy and uid in g.units and _route(g.units[uid])[-1:] == [x]:
                    out.append({"type": "cancel", "unit_id": uid, "reason": f"规则：我方处于弱势，不硬攻有守军的 {x}，停下防守"})
                    busy.add(uid)
            there = []
        busy.update(there)
        floor = MIN_ORG_NEXT if n else MIN_ORG_WALK
        next_to = [u for q in ring for u in g.at.get(q, []) if u not in busy and u not in g.defending and org(u) >= floor
                   and str(u) not in at and u not in g.attacking]
        if n and tag in weaker:  # ground is not worth the army: only where we are many against few
            want = max(want, math.ceil(ODDS_WEAKER * n))
            if tag in far or len(there) + len(next_to) < want:
                continue
        for uid in sorted(next_to, key=lambda u: -org(u))[:max(0, want - len(there))]:
            out.append({"type": "attack", "unit_id": uid, "target": x, "reason": f"规则：夺回本土省份 {x}"})
            busy.add(uid)
            if not n:
                leaving.add(uid)
            there.append(uid)
        coming = [int(u) for u, (to, y) in relief.items() if y == x and int(u) not in there]
        if not all(q in defended for q in ring):
            calls.append((x, [x] if x in straight else ring, want - len(there) - len(coming), MIN_ORG if n else MIN_ORG_WALK))
    cities = [p for p in home.get("cities") or [] if p not in defended]
    dear = set(home["border"]) | {p for p in cities if home["worth"].get(p, 0) >= CITY_RELIEF}
    for q, n in g.attackers.items():  # home ground under attack by more than those in it can hold
        if q in dear and q not in defended:
            coming = sum(1 for to, y in relief.values() if y == q)
            calls.append((q, [q], math.ceil(HOLD * n) - len(g.at.get(q, [])) - coming, MIN_ORG_NEXT))
    for uid, (to, x) in list(relief.items()):  # on their way: let them go on
        if int(uid) not in busy and not send(int(uid), to, f"规则：增援本土省份 {x}"):
            relief.pop(uid)
    called: list[int] = []
    for x, goals, missing, floor in calls:
        if missing <= 0 or len(called) >= RELIEF_BEAT:
            continue
        rows, next_to_it = [], set(mg.land_neighbours(x))
        for p, (d, to, _) in g.around(goals, RELIEF_H).items():
            for uid in g.at.get(p, []):
                hours = d / march_speed(g.units[uid])
                if p in next_to_it and x in still:
                    continue  # it stands there already and has no order: tired or busy
                if hours <= RELIEF_H and uid not in busy and uid not in exclude and str(uid) not in at and org(uid) >= floor \
                        and uid not in g.defending and (uid not in g.attacking or org(uid) < MIN_ORG):
                    rows.append((hours + (COST_FIGHTS if uid in g.attacking else 0.0), uid, to))
        for _, uid, to in sorted(rows)[:min(missing, RELIEF_BEAT - len(called))]:
            if send(uid, to, f"规则：增援本土省份 {x}"):
                relief[str(uid)] = [to, x]
                called.append(uid)

    # ---- guards: who stays, which provinces stand open, who goes there
    danger = {q: g.danger(q) for q in home["border"] + cities if q not in defended}
    gates = {q for q in home.get("gates") or [] if q not in defended and q not in cities}
    danger.update({q: d for q in gates for d in [g.danger(q)] if d[0]})  # two steps before it nothing is in danger yet
    stamp = g.now.isoformat() if g.now else None
    for uid, (q, needed) in list(at.items()):
        if int(uid) not in g.units or not g.mine(q):
            at.pop(uid)
        elif any(stays(u) and org(u) >= MIN_ORG_WALK for u in g.at.get(q, []) if str(u) not in at) and int(uid) not in g.defending:
            at.pop(uid)  # others stand there
        elif any(danger.get(q, ())):
            at[uid] = [q, stamp]
        elif doctrine._hours_between(needed, g.now) > KEEP_H and int(uid) not in g.defending:
            at.pop(uid)

    near = [(u, _route(x)) for u, x in g.units.items() if _route(x) and u not in leaving]
    arriving = {w[-1] for u, w in near if all(g.mine(p) for p in w) and _hours(g.units[u], w) <= ARRIVE_H}

    def stands(q: int) -> bool:
        return q in arriving or any(row[0] == q for row in at.values()) or any(stays(u) for u in g.at.get(q, []))

    open_ = [q for q, d in danger.items() if any(d) and not stands(q)]
    open_.sort(key=lambda q: (2 if q in cities else 1 if q in gates else 0, danger[q][0] == 0, -home["worth"].get(q, 0), -danger[q][0], -danger[q][1], q))
    limit = max(GUARD_MIN, round(GUARD_SHARE * len(g.units))) - len(at)
    pairs = []
    for k, q in enumerate(open_[:max(0, limit)]):
        for p, (d, _, _) in g.around([q], GUARD_H).items():
            idle = [u for u in g.at.get(p, []) if not _route(g.units[u])]
            for uid in g.at.get(p, []):
                fights = uid in g.attacking
                hours = d / march_speed(g.units[uid])
                if hours > GUARD_H or uid in busy or uid in exclude or str(uid) in at or str(uid) in relief \
                        or org(uid) < MIN_ORG_WALK or uid in g.defending or (fights and p != q and org(uid) >= MIN_ORG):
                    continue
                if p != q and any(danger.get(p, ())) and idle == [uid]:
                    continue  # the last one in a province that is in danger itself
                pairs.append((hours + COST_FAST * (cv.unit_kind(g.units[uid]) in ("armor", "motorized")) + COST_FRESH * (org(uid) >= 60)
                              + COST_FIGHTS * fights + COST_MEMBER * (uid in members), k, uid, q))
    found = set()
    for _, _, uid, q in sorted(pairs):  # those standing there first, then the nearest
        if q not in found and str(uid) not in at:
            found.add(q)
            at[str(uid)] = [q, stamp]
            busy.add(uid)
    without = [q for q in open_ if q not in found]
    for uid, (q, _) in list(at.items()):
        if not send(int(uid), q, f"规则：守备{'城市' if q in cities else '本土门户' if q in gates else '本土省份'} {q}（旁边有敌军）"):
            at.pop(uid)  # cut off from there

    told = {r["unit_id"] for r in out}
    # guards on their posts without an order: they may attack from there (focus.py, sorties)
    st["free"] = [int(u) for u, (q, _) in at.items() if g.units[int(u)]["province_id"] == q and int(u) not in told
                  and not _route(g.units[int(u)]) and int(u) not in g.defending and org(int(u)) >= MIN_ORG]

    plan = _army(doc, state, members, army_of, pview or {}, planned or [])
    report = {"lost": lost(doc), "danger": {q: list(d) for q, d in danger.items() if any(d)}, "open": open_, "without": without,
              "guards": {int(u): q for u, (q, _) in at.items()}, "relief": {int(u): r for u, r in relief.items()}, "army": st.get("army")}
    return out, plan, report


def sorties(doc: dict, state: dict, busy: set, world=None, given=()) -> list[dict]:
    """Attacks of the guards nobody else has work for (`given`: the rows of this beat): on the weakest stack
    next to their province, first on one that is not attacked yet. It is held where it is and wears out.
    Across a river only together with others: alone a division lost 6.6 organisation a day there and took
    1.3; without a river 1.3 and 4.8 (one against one), 3.5 and 2 x 2.9 (one against two; 113 battle days)."""
    st = state.get("guards") or {}
    told = {r["unit_id"] for r in given}
    free = [u for u in st.get("free") or [] if u not in told]
    if not free:
        return []
    g = _Ground(doc, world, doc.get("_home") or survey(doc, world))
    weaker = set(state.get("weaker") or [])
    river = {p["province_id"]: p.get("has_river_crossing") or {} for p in (doc.get("world") or {}).get("provinces") or []}
    attacked = Counter(g.attacking.values()) + Counter(r["target"] for r in given if r["type"] == "attack")
    out = []
    for uid in sorted(free, key=lambda u: -(g.units[u].get("organization") or 0)):
        q = g.units[uid]["province_id"]
        wet = {x for x in g.stacks(q) if (river.get(q) or {}).get(str(x))}
        rows = [(attacked[x] > 0, x in wet, g.seen[x], x) for x in g.stacks(q) if g.home["ground"].get(x) not in weaker
                if attacked[x] >= (2 if x in wet else 1) or (g.seen[x] <= SORTIE_MAX and x not in wet)]
        if rows:
            x = min(rows)[-1]
            attacked[x] += 1
            busy.add(uid)
            out.append({"type": "attack", "unit_id": uid, "target": x, "reason": f"规则：守备师就地进攻 {x}，牵制旁边的敌军"})
    return out


def _army(doc: dict, state: dict, members: set, army_of: dict, pview: dict, planned: list) -> list[dict]:
    """Plan orders that keep the guards in an army of their own, without a battle plan; those no longer
    needed go back to the nearest attacking army and onto its plan (without it they would stand idle)."""
    st = state["guards"]
    armies = {a["army_id"]: a for a in pview.get("armies") or []}
    guards = {int(u) for u in st["at"]}
    size = Counter(a for a in army_of.values() if a is not None)
    army = doctrine.guard_army(doc, state)
    if army is None and st.get("army") in armies and not size[st["army"]]:
        army = st["army"]  # it stands empty since its last guard left
    st["army"] = army
    out = []
    new = sorted(u for u in guards if army is None or army_of.get(u) != army)
    if new:
        row = {"type": "transfer", "unit_ids": new, "reason": f"规则：{len(new)} 个师编入本土守备军（没有进攻计划，留在守备的省份）"}
        if army is not None:
            row["army_id"] = army
        else:
            scores = staff.leader_scores(doc)
            taken = {o.get("leader_id") for o in planned}
            free = [l["leader_id"] for l in pview.get("unassigned_leaders") or []
                    if l.get("rank") == "general" and l["leader_id"] in scores and l["leader_id"] not in taken]
            if free:
                row["leader_id"] = max(free, key=lambda i: scores[i]["defense"])
            # every army belongs to an army group: to one that does not attack, whose plan leaves the guards alone
            role = {k: v.get("role") for k, v in (state.get("by_leader") or {}).items()}
            groups = [(x["army_group_id"], x.get("leader_id"), len(x.get("army_ids") or [])) for x in pview.get("army_groups") or []]
            groups += [("@" + o["ref"], o.get("leader_id"), len(o.get("army_ids") or [])) for o in planned
                       if o.get("type") == "create_army_group" and o.get("ref")]
            quiet = [i for i, l, n in groups if n < staff.GROUP_MAX and role.get(str(l)) not in (None, "offensive")]
            if quiet:
                row["army_group_id"] = quiet[0]
        out.append(row)
    members |= guards
    back = sorted(u for u in members if u not in guards and army is not None and army_of.get(u) == army)
    if back:
        table = doctrine.formation_table(doc, pview, state)
        where = {u["unit_id"]: u.get("province_id") for u in (doc.get("world") or {}).get("own_units") or []}
        room = {f["id"]: staff.ARMY_MAX - len(f["unit_ids"]) for f in table.values()
                if not f["is_group"] and f["role"] == "offensive" and f["unit_ids"]}

        def far(uid: int, aid: int) -> float:
            d = sorted(mg.dist(where[uid], where[v]) or 1e6 for v in table[aid]["unit_ids"])[:3]
            return sum(d) / len(d)
        groups_: dict[int, list[int]] = {}
        for uid in back:
            to = min((a for a, n in room.items() if n > 0), key=lambda a: far(uid, a), default=None)
            if to is not None:
                groups_.setdefault(to, []).append(uid)
                room[to] -= 1
        for to, ids in groups_.items():
            f = table[to]
            fronts = f["fronts"] or (table.get(f["army_group_id"]) or {}).get("fronts") or []
            main = max(fronts, key=lambda x: x.get("divisions_on_plan") or 0, default={})
            out.append({"type": "transfer", "unit_ids": ids, "army_id": to, "plan_id": main.get("plan_id") or 0,
                        "reason": f"规则：{len(ids)} 个守备师的省份已没有危险，回到进攻集团军"})
    st["members"] = sorted(u for u in members if u in guards or (army is not None and army_of.get(u) == army))
    return out
