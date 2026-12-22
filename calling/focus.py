"""Concentrated attacks: per-division orders the rule commander adds to its battle plans
(2026-12-22, records/claude_c16 section 九).

The battle plan spreads its attacks (defines: PLAN_SPREAD_ATTACK_WEIGHT): on an average day of our
runs 8 to 10 battles were fought against a single defender with 2 to 3 of our divisions, while
25 to 60 fit divisions stood idle along the front. What an added division is worth was measured on
5182 battle days of our own records (mock exams and rule runs, 2026-11-24 .. 12-18; enemy
organisation lost per day against what stood in the battle):

  * every division inside the combat width takes about 2.5 points of organisation a day;
  * half of that when it attacks across a river;
  * divisions beyond the width add nothing. The width grows with every direction attacked from
    (game file common/terrain: 70 + 35 on plains, 60 + 30 in forest, ...), so three or four
    divisions per direction are enough and a new direction is worth more than a fifth division.

So every battle has a number of days left: enemy organisation / what we take per day. Each beat
this module looks at the enemy provinces next to us and sends idle divisions where they shorten
the way to victory most, weighted by what the province is worth: its victory points, those of the
cities behind it, a pocket to clear. New directions without a river come first, the width is
filled and not more, and an attack that would still take too long is not reinforced. Divisions
beyond the width of a battle, or in a hopeless one, may be taken for a better target. Divisions
one province further back move up when a valuable target has room for more than stand next to it.

Forts, supply, air support and the like show in what a battle really took since the last beat:
the measured pace corrects the estimate for that province.

Near the end only a few points are missing and not every city is needed: the cities that make them
up soonest count more (hybrid run 1 stood at 94.9 % for a week next to a city worth 4.3 points and
two worth 0.9). The commander may name a main effort (state["main_effort"]): that city counts more.

This is the player's own advice in numbers: "attack where the enemy has no divisions or few of
them, with everything near, and make the breach wider".

Generic: only enemies our offensive sections face; divisions of defensive armies and on home
defence borders are never used; a province with an enemy stack next to it keeps one division.
Enemy divisions are counted as a player sees them (doctrine.front_seen)."""
from __future__ import annotations

import math
from datetime import datetime

import commander_view as cv
import doctrine
import grab
import map_geometry as mg
import staff

PACE = 2.5                    # enemy organisation taken per day by one division inside the width
RIVER = 0.5                   # share of it left across a river
# (width of the first direction, width each further one adds): common/terrain/00_terrain.txt
WIDTH = {"plains": (70, 35), "desert": (70, 35), "forest": (60, 30), "jungle": (60, 30), "hills": (70, 35),
         "mountain": (50, 25), "marsh": (50, 25), "urban": (80, 40)}
WIDTH_DEFAULT = (70, 35)
DIVISION_WIDTH = 18.0         # when a division's template is unknown
DEFENDER_ORG = 40.0           # organisation of a defender we cannot read (not in battle with us)
EMPTY_WANT = 2                # divisions sent into a province without defenders ...
EMPTY_VALUE = 0.8             # ... when it is worth this much (the plan walks into the others)
MIN_ORG = 45                  # battles fought with less organisation went half as fast
MAX_DAYS = 4.0                # an attack is worth reinforcing when it then takes at most this long ...
MAX_DAYS_CITY = 10.0          # ... or this long, for a province worth CITY_VALUE or more
CITY_VALUE = 3.0              # surrender points (own ones and those in reach, see value_of)
HOPELESS_DAYS = 15.0          # divisions in a battle with this long to go may be taken away
BASE_VALUE = 0.4              # any province: it opens the line
POCKET_VALUE = 1.0            # a province of an encircled pocket: clearing it frees our divisions
REACH = 15.0                  # map units over which a city's worth spreads to the provinces before it
MIN_GAIN = 0.03               # surrender points per day an added division must be worth
MIN_STEP = 0.4                # divisions' worth of pace the next division must add (else: width full)
NEW_DIRECTION = 0.3           # a new direction also makes room for the next divisions
MAX_ORDERS = 36               # orders per beat, all targets together
MAX_MOVES = 10                # of these at most this many moves from the second row
LONG_MARCH = 4                # a division with this many provinces still to go is left to its march
PACE_LIMITS = (0.3, 2.0)      # how far the measured pace may correct the estimate
ENDGAME_PCT = 15.0            # this close to surrender, the cities that complete it soonest ...
FINISH = 3.0                  # ... count this much more
MAIN_EFFORT = 2.0             # so does the city the commander chose as main effort
DAYS_PER_HOP = 3.0            # our advance: days per province on the way to a city not next to us
DAYS_CITY = 5.0               # a city whose defence we cannot judge yet


def value_of(pid: int, cities: list[tuple[int, float]], pocket: set[int]) -> float:
    """Surrender points in reach of this province: its own and, fading with distance, those of
    the enemy cities behind it."""
    v = BASE_VALUE + (POCKET_VALUE if pid in pocket else 0.0)
    a = mg.xy(pid)
    for city, gain in cities:
        if city == pid:
            v += gain
            continue
        b = mg.xy(city)
        if a and b:
            v += gain * math.exp(-math.hypot(a[0] - b[0], a[1] - b[1]) / REACH)
    return v


def front_strength(dry: int, wet: int, directions: int, terrain: str | None, width: float = DIVISION_WIDTH) -> float:
    """Divisions' worth of attack a battle really has: those inside the combat width, the ones not
    crossing a river first, river crossers at their share."""
    if directions <= 0 or dry + wet <= 0:
        return 0.0
    first, more = WIDTH.get(terrain or "", WIDTH_DEFAULT)
    room = (first + more * (directions - 1)) / max(1.0, width)
    d = min(float(dry), room)
    return d + RIVER * min(float(wet), room - d)


def finishing_cities(need: float, cities: list[tuple[int, float, float]]) -> set[int]:
    """Of the remaining cities (province, surrender points, days to take it), those that complete
    `need` points soonest; empty when all of them together do not."""
    chosen: list[tuple[int, float, float]] = []
    total = 0.0
    for c in sorted(cities, key=lambda c: (c[2], -c[1])):
        if total >= need:
            break
        chosen.append(c)
        total += c[1]
    if total < need:
        return set()
    for c in sorted(chosen, key=lambda c: -c[2]):  # the rest may do without it: the slowest first
        if total - c[1] >= need:
            chosen.remove(c)
            total -= c[1]
    return {c[0] for c in chosen}


def main_effort(state: dict, now: datetime | None) -> int | None:
    """The city the commander named as main effort, while it lasts."""
    e = state.get("main_effort") or {}
    try:
        over = now is not None and e.get("until") is not None and datetime.fromisoformat(e["until"]) <= now
    except (TypeError, ValueError):
        over = True
    return None if over else e.get("target")


class _Battle:
    """One enemy province next to us: who defends, who attacks from where, days to go."""

    def __init__(self, pid: int, value: float, defenders: int, org: float, terrain: str | None, width: float):
        self.pid, self.value, self.d, self.org = pid, value, defenders, org
        self.terrain, self.width = terrain, width
        self.at: dict[int, int] = {}      # our province -> divisions attacking from there
        self.wet: dict[int, bool] = {}    # our province next to it -> a river to cross
        self.pace = 1.0                   # measured / estimated
        self.added: list[int] = []
        self.moves: list[int] = []
        self.before = 0.0

    def strength(self, extra: int | None = None) -> float:
        at = dict(self.at)
        if extra is not None:
            at[extra] = at.get(extra, 0) + 1
        dry = sum(n for q, n in at.items() if not self.wet.get(q))
        wet = sum(n for q, n in at.items() if self.wet.get(q))
        return front_strength(dry, wet, sum(1 for n in at.values() if n), self.terrain, self.width)

    def step(self, q: int) -> float:
        """What one more division from q adds."""
        return self.strength(q) - self.strength() + (0.0 if self.at.get(q) else NEW_DIRECTION)

    def days(self, strength: float | None = None) -> float:
        s = self.strength() if strength is None else strength
        return self.org / (PACE * self.pace * s) if s > 0 else 1e9

    @property
    def limit(self) -> float:
        return MAX_DAYS_CITY if self.value >= CITY_VALUE else MAX_DAYS

    def count(self) -> int:
        return sum(self.at.values())

    def surplus(self) -> int:
        """Attackers beyond the width, one kept in reserve."""
        first, more = WIDTH.get(self.terrain or "", WIDTH_DEFAULT)
        dirs = sum(1 for n in self.at.values() if n)
        room = (first + more * max(0, dirs - 1)) / max(1.0, self.width)
        return max(0, self.count() - math.ceil(room) - 1)


def _measured(doc: dict, state: dict, battles: dict[int, _Battle], now: datetime | None) -> None:
    """Correct each battle's pace by what it took since the last beat; leave this beat's figures
    in the state for the next one."""
    old = state.get("battles") or {}
    new = {}
    loss: dict[int, float] = {}
    for c in (doc.get("world") or {}).get("combats") or []:
        x = (c.get("casualties") or {}).get("enemy_org_loss")
        if c.get("province_id") in battles and x is not None:
            loss[c["province_id"]] = loss.get(c["province_id"], 0.0) + float(x)
    for pid, b in battles.items():
        if pid not in loss:
            continue
        prev = old.get(str(pid)) or {}
        pace = prev.get("pace") or 1.0
        try:
            days = (now - datetime.fromisoformat(prev["at"])).total_seconds() / 86400 if now else 0
        except (KeyError, TypeError, ValueError):
            days = 0
        if days >= 0.25 and loss[pid] >= prev.get("loss", 0) and (prev.get("strength") or 0) > 0:
            seen = (loss[pid] - prev["loss"]) / days / (PACE * prev["strength"])
            pace = 0.5 * pace + 0.5 * min(PACE_LIMITS[1], max(PACE_LIMITS[0], seen))
        b.pace = min(PACE_LIMITS[1], max(PACE_LIMITS[0], pace))
        new[str(pid)] = {"loss": round(loss[pid], 2), "at": now.isoformat() if now else None,
                         "strength": round(b.strength(), 2), "pace": round(b.pace, 2)}
    state["battles"] = new


class _Field:
    """What a beat's choice is made from: the enemy provinces next to us as battles, the divisions
    that may be sent, what stands where. `known`: the enemy stacks next to us could be read."""

    def __init__(self, doc: dict, state: dict, busy: set, world=None, exclude=()):
        w = doc.get("world") or {}
        self.busy = busy
        self.now = doctrine.game_time(doc)
        self.enemies = grab.offensive_enemies(doc)
        self.battles: dict[int, _Battle] = {}
        self.rows_at: dict[int, list[dict]] = {}
        self.finish: set[int] = set()
        if not self.enemies:
            return
        self.held = held = {e["province_id"]: (e.get("controller") or {}).get("tag")
                            for e in (doc.get("_ext") or {}).get("enemy_border") or []}
        units = {u["unit_id"]: u for u in w.get("own_units") or []}
        foes = {u["unit_id"]: u for u in w.get("visible_units") or []}
        river = {p["province_id"]: p.get("has_river_crossing") or {} for p in w.get("provinces") or []}

        # who fights where
        att: dict[int, set] = {}
        dfn: dict[int, set] = {}
        defending: set = set()
        for c in w.get("combats") or []:
            p = c.get("province_id")
            if p in held:
                att.setdefault(p, set()).update(u for u in c.get("attacker_unit_ids") or [] if u in units)
                dfn.setdefault(p, set()).update(c.get("defender_unit_ids") or [])
            else:
                defending.update(c.get("defender_unit_ids") or [])
        self.attacking = {u: p for p, us in att.items() for u in us}
        self.seen: dict[int, int] = {}
        for tag in set(held.values()) - {None}:
            for pid, n in doctrine.front_seen(doc, world, tag).items():
                self.seen[pid] = self.seen.get(pid, 0) + n
        for pid, us in dfn.items():
            self.seen[pid] = max(self.seen.get(pid, 0), len(us))
        known = hasattr(world, "divisions_in")  # else only battles tell how many defenders there are

        self.present: dict[int, int] = {}
        heading: dict[int, set] = {}  # divisions on the march into an enemy province, no battle yet
        for uid, u in units.items():
            q = u.get("province_id")
            if q is None or q in held:
                continue
            self.present[q] = self.present.get(q, 0) + 1
            route = (u.get("order") or {}).get("path_province_ids") or []
            if route and route[-1] in held and uid not in self.attacking:
                heading.setdefault(route[-1], set()).add(uid)

        own_border = (doc.get("_ext") or {}).get("own_border") or []
        self.foreign = {b["province_id"] for b in own_border if b.get("friendly_controller")}
        neutral = {tag: doctrine.no_attack_from(doc, world, tag) for tag in self.enemies}
        for p, tag in held.items():
            if tag not in self.enemies or not (known or p in att):
                continue
            ring = [q for q in mg.land_neighbours(p) if q in self.present and q not in neutral[tag]]
            if not ring:
                continue
            d = self.seen.get(p, 0)
            fighting = [foes[u].get("organization") or 0.0 for u in dfn.get(p) or () if u in foes]
            org = sum(fighting) + DEFENDER_ORG * max(0, d - len(fighting))
            there = (att.get(p) or set()) | (heading.get(p) or set())
            widths = [((units[u].get("template") or {}).get("combat_width") or DIVISION_WIDTH) for u in there]
            b = _Battle(p, 0.0, d, max(org, 5.0) if d else 0.0, mg.terrain(p),
                        sum(widths) / len(widths) if widths else DIVISION_WIDTH)
            b.wet = {q: bool((river.get(q) or {}).get(str(p))) for q in ring}
            for u in there:
                q = units[u].get("province_id")
                b.at[q] = b.at.get(q, 0) + 1
            self.battles[p] = b
        _measured(doc, state, self.battles, self.now)
        for b in self.battles.values():
            b.before = b.strength()

        # who may be sent: idle ones; then the surplus of overcrowded battles, those in hopeless ones
        guarded = {p["prov"] for s in cv.border_sections(doc) if s["role"] == "home_defense" for p in s["provinces"]}
        barred = set(exclude) | defending | {u for us in heading.values() for u in us}
        for r in (doc.get("feedback") or {}).get("last_orders") or []:
            if not r.get("accepted"):  # the game would not take its last order: leave it for a beat
                barred.update(r.get("subject_ids") or [])
        for uid, u in units.items():
            q = u.get("province_id")
            if q is None or q in held or q in guarded or uid in busy or uid in barred:
                continue
            org = u.get("organization") or 0
            if org < MIN_ORG or len((u.get("order") or {}).get("path_province_ids") or []) >= LONG_MARCH:
                continue
            self.rows_at.setdefault(q, []).append({"id": uid, "q": q, "from": self.attacking.get(uid), "org": org})
        for rows in self.rows_at.values():
            rows.sort(key=lambda r: (r["from"] is not None, -r["org"]))

        # what each enemy province next to us is worth
        self.cities = [(k["province_id"], float(k.get("surrender_gain_pct") or k.get("victory_points") or 0),
                        k.get("hops_from_our_land") or 1, tag)
                       for tag in self.enemies for k in staff.key_targets(doc, tag)]
        top = (doc.get("_ext") or {}).get("topology") or {}
        self.pocket = {p for pk in top.get("enemy_pockets") or [] if pk.get("owner") in self.enemies
                       for p in (pk.get("province_ids") or pk.get("sample") or [])}
        self.spare_of: dict[int, int] = {}
        self._values({})
        surrender = (doc.get("_ext") or {}).get("surrender") or {}
        weight = {}
        for tag in self.enemies:
            need = 100.0 - float((surrender.get(tag) or {}).get("progress_pct") or 0.0)
            if 0 < need <= ENDGAME_PCT:
                self.finish |= finishing_cities(need, [(pid, gain, self.city_days(pid, hops))
                                                       for pid, gain, hops, t in self.cities if t == tag])
        weight.update({pid: FINISH for pid in self.finish})
        effort = main_effort(state, self.now)
        if effort is not None:
            weight[effort] = max(MAIN_EFFORT, weight.get(effort, 1.0))
        if weight:
            self._values(weight)

    def _values(self, weight: dict[int, float]) -> None:
        cities = [(pid, gain * weight.get(pid, 1.0)) for pid, gain, _, _ in self.cities]
        for p, b in self.battles.items():
            b.value = value_of(p, cities, self.pocket)
        # whatever the province is worth: with this long to go the divisions do more elsewhere (rules
        # run 4, 1939-08-24: two empty provinces on the way to the capital, and the divisions next to
        # them in an attack on three defenders that would have taken weeks)
        self.spare_of = {p: (b.count() if b.d and b.days() > HOPELESS_DAYS else b.surplus())
                         for p, b in self.battles.items()}

    def threatened(self, q: int, target: int) -> bool:
        """An enemy stack other than the target's stands next to q."""
        return any(n != target and self.seen.get(n) for n in mg.land_neighbours(q) if n in self.held)

    def pick(self, q: int, target: int, taken: set, left: dict) -> dict | None:
        """The next division of q that may go to the target."""
        if left.get(q, 0) <= 1 and self.threatened(q, target):
            return None
        for r in self.rows_at.get(q) or []:
            if r["id"] in self.busy or r["id"] in taken or r["from"] == target:
                continue
            if r["from"] is not None and \
                    self.spare_of.get(r["from"], 0) <= sum(1 for x in taken if self.attacking.get(x) == r["from"]):
                continue
            return r
        return None

    def reinforce(self, b: _Battle) -> tuple[float, list[dict], float]:
        """The divisions to add to this battle now, one at a time where each adds most; the
        surrender points per day they are worth; the days left with them."""
        chosen: list[dict] = []
        taken: set = set()
        left = dict(self.present)
        at = dict(b.at)
        start = b.strength()

        def take(r: dict) -> None:
            chosen.append(r)
            taken.add(r["id"])
            left[r["q"]] -= 1
            b.at[r["q"]] = b.at.get(r["q"], 0) + 1

        if b.d <= 0:
            while b.count() < EMPTY_WANT:
                rows = [r for q in b.wet for r in [self.pick(q, b.pid, taken, left)] if r]
                if not rows:
                    break
                take(min(rows, key=lambda r: (b.wet[r["q"]], -left.get(r["q"], 0), -r["org"])))
            b.at = at
            days = 1.0 if start or chosen else 1e9
            return (b.value * len(chosen) / EMPTY_WANT if not start else 0.0), chosen, days
        while True:
            best = None
            for q, wet in b.wet.items():
                r = self.pick(q, b.pid, taken, left)
                if r is None:
                    continue
                key = (b.step(q), not wet, left.get(q, 0), r["org"])
                if best is None or key > best[0]:
                    best = (key, r)
            if best is None or best[0][0] < MIN_STEP:
                break
            take(best[1])
        end = b.strength()
        b.at = at
        return b.value * PACE * b.pace * (end - start) / b.org, chosen, b.days(end)

    def city_days(self, pid: int, hops: int) -> float:
        """Days to take a city: with everything near when it is next to us, else the way there and
        a siege of ordinary length."""
        b = self.battles.get(pid)
        if b is None:
            return DAYS_PER_HOP * max(0, hops - 1) + DAYS_CITY
        return min(self.reinforce(b)[2], b.days())


def outlook(doc: dict, state: dict, world=None, exclude=()) -> list[dict]:
    """The remaining enemy cities as a commander wants to see them: what they are worth, how far,
    who defends, how many of ours stand next to them and are free, days to take them with these.
    Quickest gain first."""
    f = _Field(doc, dict(state), set(), world, exclude)
    if not f.enemies:
        return []
    out = []
    for pid, gain, hops, tag in f.cities:
        b = f.battles.get(pid)
        days = f.city_days(pid, hops)
        row = {"province_id": pid, "enemy": tag, "surrender_gain_pct": gain, "hops": hops, "next_to_us": b is not None,
               "days": round(min(days, 99.0), 1), "finish": pid in f.finish}
        if b is not None:
            row.update(defenders=b.d, enemy_org=round(b.org), attacking=b.count(),
                       near=sum(f.present.get(q, 0) for q in b.wet),
                       free=sum(1 for q in b.wet for r in f.rows_at.get(q) or [] if r["from"] is None))
        out.append(row)
    return sorted(out, key=lambda r: -r["surrender_gain_pct"] / max(r["days"], 1.0))


def focus_orders(doc: dict, state: dict, busy: set, world=None, exclude=()) -> tuple[list[dict], list[dict]]:
    """Rows in decide_llm's per-division format and a report per target. `busy` (division ids)
    is shared with the other per-division orders of the beat and updated; `exclude`: divisions of
    defensive armies. `world`: the live reader (None offline: only provinces with a battle are
    considered then, the others' defenders are unknown)."""
    f = _Field(doc, state, busy, world, exclude)
    if not f.enemies:
        return [], []
    battles, present = f.battles, f.present
    out: list[dict] = []
    # an empty province the plan walks into anyway is left to it unless a city is near
    open_ = {p for p, b in battles.items() if b.d or b.value >= EMPTY_VALUE}
    while len(out) < MAX_ORDERS and open_:
        plans = {}
        for p in open_:
            gain, chosen, days = f.reinforce(battles[p])
            plans[p] = (gain, chosen) if chosen and (not battles[p].d or days <= battles[p].limit) else (0.0, [])
        p = max(plans, key=lambda x: plans[x][0])
        gain, chosen = plans[p]
        if gain <= 0:
            break
        open_.discard(p)
        if gain / len(chosen) < MIN_GAIN:
            continue
        b = battles[p]
        f.spare_of[p] = 0  # reinforced: nobody is taken from it again this beat
        for r in chosen[:MAX_ORDERS - len(out)]:
            busy.add(r["id"])
            present[r["q"]] -= 1
            b.at[r["q"]] = b.at.get(r["q"], 0) + 1
            b.added.append(r["id"])
            if r["from"] is not None and r["from"] in battles:
                battles[r["from"]].at[r["q"]] -= 1
                f.spare_of[r["from"]] -= 1
            what = "没有守军" if not b.d else f"守军 {b.d} 个师"
            out.append({"type": "attack", "unit_id": r["id"], "target": p, "reason": f"规则：集中突破 {p}（{what}）"})

    # the second row moves up where a valuable target has room for more
    moves = 0
    for b in sorted((b for b in battles.values() if b.d and b.value >= 1.0), key=lambda b: -b.value / b.org):
        room = min(MAX_MOVES - moves, MAX_ORDERS - len(out))
        if room <= 0:
            break
        ring = set(b.wet) - f.foreign  # the executor moves divisions only within our own ground
        if not ring:
            continue
        at = dict(b.at)
        planned: list[tuple[dict, int]] = []
        behind = {n for x in ring for n in mg.land_neighbours(x)} - ring
        for r in sorted((r for q in behind for r in f.rows_at.get(q) or [] if r["from"] is None), key=lambda r: -r["org"]):
            if len(planned) >= room:
                break
            if r["id"] in busy or present.get(r["q"], 0) - sum(1 for x, _ in planned if x["q"] == r["q"]) < 2:
                continue
            step, _, to = max((b.step(x), not b.wet[x], x) for x in ring if r["q"] in mg.land_neighbours(x))
            if step < MIN_STEP:
                continue
            planned.append((r, to))
            b.at[to] = b.at.get(to, 0) + 1
        in_time = b.days() <= b.limit
        b.at = at
        if not planned or not in_time:
            continue
        for r, to in planned:
            busy.add(r["id"])
            present[r["q"]] -= 1
            present[to] = present.get(to, 0) + 1
            b.moves.append(r["id"])
            moves += 1
            out.append({"type": "move", "unit_id": r["id"], "target": to, "reason": f"规则：向突破点 {b.pid} 靠拢"})

    report = []
    for p, b in battles.items():
        if not b.added and not b.moves:
            continue
        report.append({"target": p, "value": round(b.value, 2), "defenders": b.d, "enemy_org": round(b.org),
                       "added": len(b.added), "moving_up": len(b.moves), "directions": sum(1 for n in b.at.values() if n),
                       "pace": round(b.pace, 2), "finish": p in f.finish,
                       "days": [round(min(b.days(b.before), 99.0), 1), round(min(b.days(), 99.0), 1)]})
    report.sort(key=lambda r: -r["value"])
    return out, report
