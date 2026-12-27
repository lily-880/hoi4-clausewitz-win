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
cities behind it, the divisions trapped by taking it (encircle.py), a pocket to clear. New
directions without a river come first, the width is filled and not more, and an attack that would
still take too long is not reinforced.

Divisions further back are called up when a valuable target has room for more than stand next to
it, the fast ones from as far as two days' march, province by province. In rules run 4 a province
behind the enemy's front stood empty from 1939-08-22 to 08-23, the one division of ours next to it
had to hold its own ground, and eight fast divisions within a day's march got no order: over the
whole run the 18 fast divisions got 23 orders, the infantry 286. A division on its way is left
alone until it is there.

A division may be taken out of the battle it is in: when it stands beyond the width, when the
battle is hopeless, and when it is worth SWAP times as much elsewhere - an attack on a strong stack
is left for a weakly held or empty province next to it. Nor does a defence hold everybody: in rules
run 4 (1939-09-07 .. 09-09) one enemy division attacked a province next to the capital, the 13 to
21 divisions of ours in it counted as defenders and none of them attacked the capital, which had
one tired defender and would have ended the war. The defence keeps HOLD divisions per attacker.

Forts count with the game's own formula. Supply, air support and the like show in what a battle
really took since the last beat: the measured pace corrects the estimate for that province. What all
battles of the campaign took so far, by terrain, is the estimate for the next one (usual_pace).

Near the end only some points are missing and not every city is needed: the cities that make them
up soonest count more, the slowest of them most, because it decides the day of surrender (hybrid run
1 stood at 94.9 % for a week next to a city worth 4.3 points and two worth 0.9; in rules run 4 a city
with one defender and another without any had one division of ours next to them for five days and
nobody was sent). The commander may name a main effort (state["main_effort"]): that city counts more.

Before that, the railways that will supply the sieges of the big cities count (supply_lines.py): the
provinces still missing on the line of the hub next to such a city share what the open line is worth.

This is the player's own advice in numbers: "attack where the enemy has no divisions or few of
them, with everything near, and make the breach wider".

Generic: only enemies our offensive sections face; divisions of defensive armies and on home
defence borders are never used; a home province or a city we took with an enemy stack next to it
keeps one division (see home.py), other ground only for want of an open province worth having.
Enemy divisions are counted as a player sees them (doctrine.front_seen)."""
from __future__ import annotations

import heapq
import math
from datetime import datetime, timedelta

import commander_view as cv
import doctrine
import encircle
import grab
import home
import map_geometry as mg
import staff
import supply_lines

# enemy organisation taken per day by one division inside the width, and the share of it left when it
# attacks across a river (5957 stretches of battle in our records, 4400 battle days)
PACE = {"plains": 3.0, "desert": 3.0, "forest": 2.8, "jungle": 2.5, "hills": 3.5, "mountain": 3.0, "marsh": 2.5, "urban": 2.6}
PACE_DEFAULT = 2.8
RIVER = {"plains": 0.85, "forest": 0.7, "hills": 0.4, "urban": 0.3}
RIVER_DEFAULT = 0.5
# a fort takes this share of the attack for each of its levels; every direction beyond the first makes up for one level,
# but not for the last one; the game's sum would come to nothing against level 7 and more, so much is left at least
FORT = 0.15
FORT_LEFT = 0.1
# What his divisions in front parry is shared by all who attack them: one attack in ten hits up to there, four in ten
# beyond it (defines: BASE_CHANCE_TO_AVOID_HIT, CHANCE_TO_AVOID_HIT_AT_NO_DEF). The front lines of two runs, read every
# few hours (1282 stretches of battle, 155 days): with fewer than 3 of ours against one a division took 3.0 points of
# organisation a day, with 3 to 6 against one 5.5, with more 6. It did not show before, when those that only waited in
# the reserve were counted as well. These two numbers fit best together with PACE as it was
PARRIES = 2.0                 # divisions' worth of attack one defender in front parries
BEYOND = 3.0                  # what goes beyond counts so many times
# (width of the first direction, width each further one adds): common/terrain/00_terrain.txt
WIDTH = {"plains": (70, 35), "desert": (70, 35), "forest": (60, 30), "jungle": (60, 30), "hills": (70, 35),
         "mountain": (50, 25), "marsh": (50, 25), "urban": (80, 40)}
WIDTH_DEFAULT = (70, 35)
DIVISION_WIDTH = 18.0         # when a division's template is unknown
DEFENDER_ORG = 47.0           # organisation of a defender we cannot read (the average at a front)
EMPTY_WANT = 2                # divisions sent into a province without defenders ...
EMPTY_VALUE = 0.8             # ... when it is worth this much; into any other one that has nothing better to do.
                              # The plan walks into those only along its arrow: on a wide, thinly held front (Japan in
                              # China, 1939-08) 21 of them stood open next to our divisions beat after beat, for days
MIN_ORG = 45                  # a division with less recovers rather than attack one that is as strong; but it hits as hard
MIN_ORG_MASS = 30             # as a fresh one from here on: with 30 to 45 a division took 1.00 of what was expected, with
                              # more 0.99 to 1.16, with less 0.74 (2174 stretches of battle, front lines read from the
                              # game; "half as fast below 45", the rule until 2026-12-25, came from counting those who
                              # waited in the reserve). So it adds its weight where we outweigh what he can parry: there
                              # a division loses 0.2 to 0.7 points a day, in even fights 2
MIN_ORG_WALK = 15             # enough to walk into a province nobody defends
TIRED_ORG = 25                # enough to finish off a stack in a worse state: one that is beaten ...
TIRED_DAYS = 3.0              # ... in so many days (rules run 6, 1939-08-26: the capital had one division left with 5
                              # organisation, two of ours with 36 stood next to it and nobody attacked it)
WORN = 15.0                   # an enemy stack with less organisation per division walks nowhere
MAX_DAYS = 4.0                # an attack is worth reinforcing when it then takes at most this long ...
MAX_DAYS_CITY = 10.0          # ... or this long, for a province worth CITY_VALUE or more
CITY_VALUE = 3.0              # surrender points (own ones and those in reach, see value_of)
HOPELESS_DAYS = 15.0          # divisions in a battle with this long to go may be taken away
SWAP = 2.0                    # so may one that is worth this many times as much in another battle
DAYS_IN = 1.0                 # to walk into a province once its defenders are beaten
WON = 0.5                     # days: a battle this close to its end needs nobody else
MARCH_H = {True: 48.0, False: 36.0}  # hours' march a division is called from, fast / on foot ...
MARCH_H_MAX = 120.0           # ... and at most for a province worth much: in proportion to its value over CITY_VALUE
                              # (rules run 5, 1939-08-27..29: the capital had one tired defender, and nobody came,
                              # because short of supply even the next province but one is more than 36 hours away)
CALL_UP_FROM = 1.0            # value a held target needs to call divisions up; an empty one: CITY_VALUE
FORCE = 3                     # an attack begins in earnest when this many divisions are there ...
LATE = 4.0                    # ... days counted when so many cannot be there within their MARCH_H
MAX_WANT = 6                  # divisions sent through an empty province of the cut at most
STALL_DAYS = 4.0              # a battle of ours that lasts so long already ...
STALL_LEFT = 16.0             # ... and has so many days to go at the rate his organisation really fell in that time: of
                              # 339 such cases with fewer than FORCE divisions of ours, in four runs of two wars, 17 were
                              # won within the next 8 days (with FORCE or more in Poland 22 of 37)
STALL_ORG = 30.0              # with less he is as good as beaten
HOPELESS = 0.75               # ... and so many points of organisation left for each one of the attackers': then FORCE and
                              # more stop as well (four Japanese runs: 0 of 34 such cases were won within 8 days; with
                              # less, these and two Polish runs, 31 of 66)
TOGETHER_SAVES = 0.5          # days a battle must become shorter when all of ours in it stop and begin anew in one hour ...
TOGETHER_SHARE = 0.25         # ... and this part of what it would still take
TOGETHER_COST = 0.3           # days: their way into the province begins anew as well
TOGETHER_MOST = 60            # divisions a beat that begin anew: every one takes two orders
REST_DAYS = 5.0               # where we broke off, nobody attacks again for so long but FORCE divisions together, and
                              # enough of them for what he has left
ODDS_WEAKER = 3.0             # against an enemy much stronger than we are an attack begins with so many divisions' worth in
                              # front for each of his (or when he is about to break), and all of them at once: at such
                              # odds a division loses a fifth of what it does one against one, and takes twice as much
                              # (1282 stretches of battle). A cut that is worth closing is excepted
ODDS_LEAST = 2.0              # ... and it stops when it has fewer
HOLD = 1.5                    # divisions a defence keeps for every attacker ...
HOLD_MIN = 2                  # ... and at least; as many stay in a province that closes a pocket (one while the
                              # chain has gaps: in two Japanese runs one division held 2000 province days without a loss)
BASE_VALUE = 0.4              # any province: it opens the line
POCKET_VALUE = 1.0            # an encircled division: destroyed when beaten, and ours around it are free
TRAP_VALUE = 3.0              # a division trapped by the cut we are working on (encircle.py): a quarter of his
                              # army gone shortens the campaign by days (with SURE and the days: 4 to 14 points)
REACH = 15.0                  # map units over which a city's worth spreads to the provinces before it
MIN_GAIN = 0.03               # surrender points per day an added division must be worth
MIN_STEP = 0.4                # divisions' worth of pace the next division must add (else: width full)
NEW_DIRECTION = 0.3           # a new direction also makes room for the next divisions
MAX_ORDERS = 42               # orders per beat, all targets together
MAX_MOVES = 16                # of these at most this many moves from the second row
LONG_MARCH = 4                # a division the plan sends this many provinces away is called nowhere else; it may attack
                              # what lies next to where it stands
POST_DAYS = 5.0               # a division called up waits next to the target for the others at most this long
PACE_LIMITS = (0.3, 2.0)      # how far the measured pace may correct the estimate
PACE_KNOWN = 60.0             # points of organisation PACE itself counts for next to those the battles of this campaign took
VAIN_FROM, VAIN = 20.0, 0.25  # an attack that cost the weaker side so much organisation and took less than this part of it ...
VAIN_DAYS = 10                # ... is broken off, and nobody attacks there for so long
TOOTHLESS = 0.15              # who is weaker and took less than this part of what PACE said attacks no defended ground any more
PACE_FADE = 0.99              # what they said fades with every beat: the season, supply and equipment change
LAST_PUSH = 12.0              # this close to surrender nobody stays behind to guard ground we took
ENDGAME_PCT = 40.0            # this close to surrender, the cities that complete it soonest ...
FINISH = (2.0, 3.0)           # ... count this much more: the quick ones .. the one that takes longest
FINISH_SURE = 1.5             # near the end so much more than what is missing is worked on: of the cities the rules counted
SURE_FROM = 25.0              # on one in four held out 1.7 times as long as expected (four runs, 267 city beats). Rules run
                              # 10, 1939-09-01..08: 4.1 points missing, just enough towns chosen, one after the other held
                              # out, and the next ones, next to us for a week, had nobody on the way
PUSH_MOST = 10.0              # ... and within LAST_PUSH more and more, up to this: the surrender frees the whole army
                              # (hybrid run 2, 1939-09-08..11: 1.6 points missing, three cities of 0.9 points with one
                              # worn division each next to us, and the divisions there attacked other provinces)
LAST_PROVINCES = 3            # with so few provinces' worth missing any ground of his next to us does it, city or not
MAIN_EFFORT = 2.0             # so does the city the commander chose as main effort
DAYS_PER_HOP = 3.0            # our advance: days per province on the way to a city not next to us
DAYS_CITY = 5.0               # a city whose defence we cannot judge yet
DAYS_THERE = 2.0              # to get divisions next to a city on ground of ours where none stand yet


def power(u: dict) -> float:
    """What this division takes from the enemy compared with an average one (measured against the front lines of two
    runs): armour half as much again, short of supply or worn out less."""
    s = (u.get("supply") or {}).get("ratio")
    return (1.4 if staff.is_armor(u) else 1.0) * (0.7 if s is not None and s < 0.5 else 1.0) * \
        (0.75 if (u.get("organization") or 0) < MIN_ORG_MASS else 1.0)


def value_of(pid: int, cities: list[tuple], pocket: set[int], seen: dict | None = None) -> float:
    """Surrender points in reach of this province: its own and, fading with distance, those of
    the enemy cities behind it; for a pocket the divisions in it. `cities`: (province, points) or
    (province, points, points for a province on the way to it: see _Field._values)."""
    v = BASE_VALUE + (POCKET_VALUE * max(1, (seen or {}).get(pid, 0)) if pid in pocket else 0.0)
    a = mg.xy(pid)
    for city, gain, *way in cities:
        if city == pid:
            v += gain
            continue
        b = mg.xy(city)
        if a and b:
            v += (way[0] if way else gain) * math.exp(-math.hypot(a[0] - b[0], a[1] - b[1]) / REACH)
    return v


def front_strength(dry: int, wet: int, directions: int, terrain: str | None, width: float = DIVISION_WIDTH,
                   fort: int = 0) -> float:
    """Divisions' worth of attack a battle really has: those inside the combat width, the ones not
    crossing a river first, river crossers at their share, and of all that what a fort leaves."""
    if directions <= 0 or dry + wet <= 0:
        return 0.0
    first, more = WIDTH.get(terrain or "", WIDTH_DEFAULT)
    room = (first + more * (directions - 1)) / max(1.0, width)
    d = min(float(dry), room)
    left = max(FORT_LEFT, 1.0 - FORT * max(min(1, fort), fort - (directions - 1)))
    return left * (d + RIVER.get(terrain or "", RIVER_DEFAULT) * min(float(wet), room - d))


def massed(strength: float, defenders: float) -> float:
    """What an attack takes, in divisions that hit as rarely as one alone against one defender does."""
    return strength + (BEYOND - 1.0) * max(0.0, strength - PARRIES * defenders)


def missing(surrender: dict) -> float:
    """Points to go until this enemy surrenders. Counted in provinces where the capture has them: the percentage is
    rounded (Japan against Guangxi, 1939-09-21: 100.0 % for a week, one province short, and nobody hurried)."""
    left, each = surrender.get("units_still_needed"), surrender.get("per_province_gain_pct")
    if left is not None and each:
        return round(left * each, 3)
    return 100.0 - float(surrender.get("progress_pct") or 0.0)


def finishing_cities(need: float, cities: list[tuple[int, float, float]]) -> set[int]:
    """Of the remaining cities (province, surrender points, days to take it), those that complete
    `need` points soonest; empty when all of them together do not."""
    chosen: list[tuple[int, float, float]] = []
    total = 0.0
    for c in sorted(cities, key=lambda c: (c[2], -c[1])):
        if total >= need - 1e-6:
            break
        chosen.append(c)
        total += c[1]
    if total < need - 1e-6:
        return set()
    for c in sorted(chosen, key=lambda c: -c[2]):  # the rest may do without it: the slowest first
        if total - c[1] >= need - 1e-6:
            chosen.remove(c)
            total -= c[1]
    return {c[0] for c in chosen}


def lasts(choice: dict | None, now: datetime | None) -> bool:
    """Is something the commander ordered for a time ({"until": iso date or None}) still in force?"""
    if not choice:
        return False
    try:
        return now is None or choice.get("until") is None or datetime.fromisoformat(choice["until"]) > now
    except (TypeError, ValueError):
        return False


def main_effort(state: dict, now: datetime | None) -> int | None:
    """The city the commander named as main effort, while it lasts."""
    e = state.get("main_effort")
    return e.get("target") if lasts(e, now) else None


class _Battle:
    """One enemy province next to us: who defends, who attacks from where, days to go."""

    def __init__(self, pid: int, value: float, defenders: int, org: float, terrain: str | None, width: float, fort: int = 0):
        self.pid, self.value, self.d, self.org = pid, value, defenders, org
        self.terrain, self.width, self.fort = terrain, width, fort
        self.at: dict[int, int] = {}      # our province -> divisions attacking from there
        self.front: dict[int, int] = {}   # ... of these in the front line, where the game tells: the others only wait
        self.facing: int | None = None    # his divisions in front in the battle that goes on
        self.wet: dict[int, bool] = {}    # our province next to it -> a river to cross
        self.speed = PACE.get(terrain or "", PACE_DEFAULT)
        self.pace = 1.0                   # measured / estimated
        self.added: list[int] = []
        self.moves: list[int] = []
        self.swapped = 0                  # of those added, taken out of another battle
        self.before = 0.0
        self.want = EMPTY_WANT            # divisions to send when nobody defends it
        self.plain = False                # nobody defends it and it is worth little: one division that is free
        self.trap = 0.0                   # what the cut (encircle.py) adds to its value

    def outweighs(self, q: int) -> bool:
        """With one more from q: more than his front line can parry?"""
        at = {**self.at, q: self.at.get(q, 0) + 1}
        return self.strength_of(at) > PARRIES * min(self.d, self.facing or self.d) and sum(at.values()) >= FORCE

    def strength_of(self, at: dict[int, int], facing: int | None = None) -> float:
        """What an attack by these takes (massed); `facing`: his divisions in front, else as many as there is room for."""
        return massed(*self._lines(at, facing))

    def odds(self, at: dict[int, int] | None = None, facing: int | None = None) -> float:
        """Divisions' worth of attack in front for every one of his."""
        ours, his = self._lines(self.at if at is None else at, facing)
        return ours / his if his > 0 else 99.0

    def _lines(self, at: dict[int, int], facing: int | None) -> tuple[float, float]:
        dry = sum(n for q, n in at.items() if not self.wet.get(q))
        wet = sum(n for q, n in at.items() if self.wet.get(q))
        sides = sum(1 for n in at.values() if n > 0)
        first, more = WIDTH.get(self.terrain or "", WIDTH_DEFAULT)
        his = facing if facing is not None else min(self.d, math.ceil((first + more * max(0, sides - 1)) / DIVISION_WIDTH))
        return front_strength(dry, wet, sides, self.terrain, self.width, self.fort), his

    def strength(self, extra: int | None = None) -> float:
        at = dict(self.at)
        if extra is not None:
            at[extra] = at.get(extra, 0) + 1
        return self.strength_of(at)

    def fighting(self) -> float:
        """The strength of those who really fight: without the ones in the battle's reserve."""
        return self.strength_of(self.front, self.facing) if self.front else self.strength()

    def rate(self, strength: float) -> float:
        """Surrender points a day an attack of this strength is worth: the province's value over the
        days to beat the defenders and walk in. More divisions help little once it is nearly won."""
        return self.value / (self.days(strength) + DAYS_IN) if strength > 0 else 0.0

    def nth(self, n: int) -> float:
        """What the n-th division sent into an empty province is worth: the first ones take it, the
        others hold it and go on along the cut."""
        return self.value / EMPTY_WANT if n <= EMPTY_WANT else self.trap / self.want if n <= self.want else 0.0

    def gain_from(self, q: int) -> float:
        """... that one more division from q adds."""
        return self.nth(self.count() + 1) if self.d <= 0 else self.rate(self.strength(q)) - self.rate(self.strength())

    def loss_from(self, q: int, gone: dict[int, int]) -> float:
        """... that are lost when one from q leaves, after `gone` (province -> divisions) left already."""
        if self.d <= 0:
            return self.value / EMPTY_WANT
        at = {p: n - gone.get(p, 0) for p, n in self.at.items()}
        return self.rate(self.strength_of(at)) - self.rate(self.strength_of({**at, q: at.get(q, 0) - 1}))

    def step(self, q: int) -> float:
        """What one more division from q adds."""
        return self.strength(q) - self.strength() + (0.0 if self.at.get(q) else NEW_DIRECTION)

    def days(self, strength: float | None = None) -> float:
        s = self.strength() if strength is None else strength
        return self.org / (self.speed * self.pace * s) if s > 0 else 1e9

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


def usual_pace(learnt: dict, terrain: str | None) -> float:
    """How fast battles go in this campaign, measured against PACE: `learnt` = terrain -> [organisation taken, what PACE
    said]. Where few were fought yet, what all of them say counts more. PACE comes from German divisions in Poland, where
    0.9 to 1.0 of it was true; for the Japanese in China it was 0.7, in the mountains 0.3 (six runs): the attacks the rules
    began there lasted three times as long as they thought. Of those that this pace foresees to last a week or less
    97 of 152 took their province, of those with twelve days or more 20 of 138, at two fifths of the whole effort."""
    took, said = (sum(row[k] for row in learnt.values()) for k in (0, 1))
    every = (took + PACE_KNOWN) / (said + PACE_KNOWN)
    took, said = learnt.get(terrain or "") or (0.0, 0.0)
    return min(PACE_LIMITS[1], max(PACE_LIMITS[0], (took + PACE_KNOWN * every) / (said + PACE_KNOWN)))


def _measured(doc: dict, state: dict, battles: dict[int, _Battle], now: datetime | None) -> None:
    """Correct each battle's pace by what it took since the last beat, and what is expected of the others by what all
    of them took; leave this beat's figures in the state for the next one."""
    old = state.get("battles") or {}
    learnt = {t: [x * PACE_FADE for x in row] for t, row in (state.get("pace") or {}).items()}
    new, seen = {}, {}
    loss: dict[int, float] = {}
    for c in (doc.get("world") or {}).get("combats") or []:
        x = (c.get("casualties") or {}).get("enemy_org_loss")
        if c.get("province_id") in battles and x is not None:
            loss[c["province_id"]] = loss.get(c["province_id"], 0.0) + float(x)
    for pid in loss:
        b, prev = battles[pid], old.get(str(pid)) or {}
        try:
            days = (now - datetime.fromisoformat(prev["at"])).total_seconds() / 86400 if now else 0
        except (KeyError, TypeError, ValueError):
            days = 0
        if days >= 0.25 and loss[pid] >= prev.get("loss", 0) and (prev.get("strength") or 0) > 0:
            took, said = loss[pid] - prev["loss"], days * b.speed * prev["strength"]
            seen[pid] = took / said
            row = learnt.setdefault(b.terrain or "", [0.0, 0.0])
            row[0] += took
            row[1] += said
    state["pace"] = {t: [round(x, 1) for x in row] for t, row in learnt.items()}
    for pid, b in battles.items():
        b.pace = usual_pace(learnt, b.terrain)
        if pid not in loss:
            continue
        pace = (old.get(str(pid)) or {}).get("pace") or b.pace
        if pid in seen:
            pace = 0.5 * pace + 0.5 * min(PACE_LIMITS[1], max(PACE_LIMITS[0], seen[pid]))
        b.pace = min(PACE_LIMITS[1], max(PACE_LIMITS[0], pace))
        new[str(pid)] = {"loss": round(loss[pid], 2), "at": now.isoformat() if now else None,
                         "strength": round(b.fighting(), 2), "pace": round(b.pace, 2)}
    state["battles"] = new


def _stalled(state: dict, fights: dict[int, float], now: datetime | None) -> set[int]:
    """Of the provinces we attack (province -> the organisation of its defenders), those where it hardly fell in the
    last STALL_DAYS. The losses in the battle (_measured) do not tell: he recovers and brings rested divisions."""
    old, new, out = state.get("worn") or {}, {}, set()
    if now is None:
        return out
    for p, org in fights.items():
        rows = [*(old.get(str(p)) or []), [now.isoformat(), round(org, 1)]]
        age = [(now - datetime.fromisoformat(at)).total_seconds() / 86400 for at, _ in rows]
        while len(rows) > 1 and age[1] >= STALL_DAYS:
            rows.pop(0)
            age.pop(0)
        new[str(p)] = rows
        if age[0] >= STALL_DAYS and org >= STALL_ORG and org > STALL_LEFT * (rows[0][1] - org) / age[0]:
            out.add(p)
    state["worn"] = new
    return out


class _Field:
    """What a beat's choice is made from: the enemy provinces next to us as battles, the divisions
    that may be sent, what stands where. `known`: the enemy stacks next to us could be read."""

    def __init__(self, doc: dict, state: dict, busy: set, world=None, exclude=()):
        w = doc.get("world") or {}
        self.doc, self.world = doc, world
        self.busy = busy
        self.now = doctrine.game_time(doc)
        self.enemies = grab.offensive_enemies(doc)
        surrender = (doc.get("_ext") or {}).get("surrender") or {}
        # surrender points each enemy still has to lose
        self.need = {t: missing(surrender.get(t) or {}) for t in self.enemies}
        self.battles: dict[int, _Battle] = {}
        self.rows_at: dict[int, list[dict]] = {}
        self.calls: dict[tuple, dict] = {}
        self.finish: set[int] = set()
        self.land: set[int] = set()           # what the enemies hold, as far as it hangs together
        self.ready: dict[int, float] = {}     # province next to us -> days until an attack can begin there
        self.guess = encircle.UNSEEN          # divisions per province we cannot see into
        self.bars: dict[int, float] = {}      # organisation of the stacks next to us, where it can be read
        self.op: dict | None = None           # the cut we are working on
        self.rail: dict[int, float] = {}      # railway provinces still missing on a supply line -> their worth
        self.lines: dict[int, dict] = {}      # big city -> its supply line (supply_lines.lines)
        self.closing: dict[int, int] = {}     # our provinces in the chain of a cut -> divisions they keep
        safe = doc.get("_home") or {}
        self.home = set(safe.get("border") or []) | set(safe.get("cities") or [])  # next to the enemy: our own country, cities we took
        self.kept: set[int] = set()           # battles nobody is taken from (reinforced this beat)
        self.far_weaker = set(state.get("far_weaker") or [])
        self.weaker = set(state.get("weaker") or [])  # the enemies much stronger than we are (staff.outnumbered)
        took, said = (sum(row[k] for row in (state.get("pace") or {}).values()) for k in (0, 1))
        if said >= PACE_KNOWN and took < TOOTHLESS * said:
            # what our own attacks show: the Chinese (0.53 of the Japanese) lost 152 points of organisation and took 3
            self.far_weaker |= self.weaker
        self.wait: dict[int, list[dict]] = {}  # province -> those who would begin there at once, but wait for the others
        if not self.enemies:
            return
        rows = (doc.get("_ext") or {}).get("enemy_border") or []
        self.held = held = {e["province_id"]: (e.get("controller") or {}).get("tag") for e in rows}
        # in China four divisions attacked one that was cut off for 35 days: they lost 209 points of organisation and took 11
        vain = state["vain"] = {p: until for p, until in (state.get("vain") or {}).items() if lasts({"until": until}, self.now)}
        ours = {u["unit_id"] for u in w.get("own_units") or []}
        for c in w.get("combats") or []:
            lost = (c.get("casualties") or {}).get("our_org_loss") or 0
            if (held.get(c.get("province_id")) in self.weaker and ours & set(c.get("attacker_unit_ids") or []) and self.now
                    and lost >= VAIN_FROM and ((c.get("casualties") or {}).get("enemy_org_loss") or 0) < VAIN * lost):
                vain[str(c["province_id"])] = (self.now + timedelta(days=VAIN_DAYS)).isoformat()
        self.vain = {int(p) for p in vain}
        forts = {e["province_id"]: e.get("fort_level") or 0 for e in rows}
        units = {u["unit_id"]: u for u in w.get("own_units") or []}
        foes = {u["unit_id"]: u for u in w.get("visible_units") or []}
        river = {p["province_id"]: p.get("has_river_crossing") or {} for p in w.get("provinces") or []}

        # who fights where
        lines = (doc.get("_ext") or {}).get("combat_reserves")
        self.lines_known = lines is not None
        self.waiting = {u for row in (lines or {}).values() for u in row.get("attacker") or () if u in units}
        behind = {u for row in (lines or {}).values() for u in row.get("defender") or ()}  # his that wait
        att: dict[int, set] = {}
        dfn: dict[int, set] = {}
        pinned: set = set()
        self.hold: dict[int, int] = {}        # our province under attack -> divisions its defence keeps
        self.raided: dict[int, set] = {}      # ... -> the enemy provinces it is attacked from
        for c in w.get("combats") or []:
            p = c.get("province_id")
            if p in held:
                att.setdefault(p, set()).update(u for u in c.get("attacker_unit_ids") or [] if u in units)
                dfn.setdefault(p, set()).update(c.get("defender_unit_ids") or [])
            else:
                ours = [u for u in c.get("defender_unit_ids") or [] if u in units]
                if ours:
                    pinned.update(ours)
                    self.raided.setdefault(p, set()).update(foes[u].get("province_id") for u in c.get("attacker_unit_ids") or [] if u in foes)
                    self.hold[p] = self.hold.get(p, 0) + math.ceil(HOLD * len(c.get("attacker_unit_ids") or []))
        self.hold = {p: max(HOLD_MIN, n) for p, n in self.hold.items()}
        self.attacking = {u: p for p, us in att.items() for u in us}
        self.fought = {p for p, us in att.items() if us}  # enemy stacks that defend themselves against us
        self.place = {uid: u.get("province_id") for uid, u in units.items()}
        self.routes = {uid: (u.get("order") or {}).get("path_province_ids") or [] for uid, u in units.items()}
        self.seen = doctrine.all_seen(doc, world)
        for pid, us in dfn.items():
            self.seen[pid] = max(self.seen.get(pid, 0), len(us))
        self.bars = bars = {pid: org for tag in set(held.values()) - {None}
                            for pid, org in doctrine.front_org(doc, world, tag).items()}
        known = hasattr(world, "divisions_in")  # else only battles tell how many defenders there are

        self.present: dict[int, int] = {}
        self.coming: dict[int, int] = {}  # our province -> divisions we called there, still on their way
        walking: set = set()
        sent = state.get("sent") or {}    # division -> [the end of its way, our province next to the target, target]
        self.goal = {int(u): s[2] for u, s in sent.items()}
        # called up and there, waiting for the others: division -> [our province next to the target, target, since]
        self.posts: dict[str, list] = {}
        posts = {u: v for u, v in (state.get("posts") or {}).items()
                 if self.now is None or self.now - datetime.fromisoformat(v[2]) <= timedelta(days=POST_DAYS)}
        heading: dict[int, set] = {}  # divisions on the march into an enemy province, no battle yet
        for uid, u in units.items():
            q = u.get("province_id")
            if q is None or q in held:
                continue
            self.present[q] = self.present.get(q, 0) + 1
            route = (u.get("order") or {}).get("path_province_ids") or []
            end, to, _ = sent.get(str(uid)) or (None, None, None)
            if route and route[-1] == end and (len(route) > 1 or end not in held):  # called up, still on its way
                to = to if end in held else end
                self.coming[to] = self.coming.get(to, 0) + 1
                walking.add(uid)
                continue
            x, goal, since = posts.get(str(uid)) or (to, self.goal.get(uid), self.now.isoformat() if self.now else None)
            if q == x and goal in held and route[-1:] != [goal] and uid not in self.attacking and since:
                self.posts[str(uid)] = [x, goal, since]  # wherever the battle plan wants it now
            elif route and route[-1] in held and uid not in self.attacking:
                heading.setdefault(route[-1], set()).add(uid)
        self.sent = {str(uid): sent[str(uid)] for uid in walking}

        own_border = (doc.get("_ext") or {}).get("own_border") or []
        self.foreign = {b["province_id"] for b in own_border if b.get("friendly_controller")}
        me = (doc.get("meta") or {}).get("player_country") or {}
        self.ours = {p["province_id"] for p in w.get("provinces") or []
                     if (p.get("controller") or {}).get("index") == me.get("index")} | set(self.present)
        self.me, self.tag_of = me.get("tag"), getattr(world, "controller_tag", None)
        self.ways: dict[int, tuple[float, dict[int, tuple[float, int]]]] = {}
        neutral = {tag: doctrine.no_attack_from(doc, world, tag) for tag in self.enemies}
        for p, tag in held.items():
            if tag not in self.enemies or not (known or p in att):
                continue
            # ground of ours next to it, with divisions or not: they can be called there
            ring = [q for q in mg.land_neighbours(p) if q not in neutral[tag] and (q in self.present or self.mine(q))]
            if not ring:
                continue
            d = self.seen.get(p, 0)
            fighting = [foes[u].get("organization") or 0.0 for u in dfn.get(p) or () if u in foes]
            org = bars[p] if p in bars else sum(fighting) + DEFENDER_ORG * max(0, d - len(fighting))
            there = (att.get(p) or set()) | (heading.get(p) or set())
            widths = [((units[u].get("template") or {}).get("combat_width") or DIVISION_WIDTH) for u in there]
            b = _Battle(p, 0.0, d, max(org, 5.0) if d else 0.0, mg.terrain(p),
                        sum(widths) / len(widths) if widths else DIVISION_WIDTH, forts.get(p, 0))
            b.wet = {q: bool((river.get(q) or {}).get(str(p))) for q in ring}
            for u in there:
                q = units[u].get("province_id")
                b.at[q] = b.at.get(q, 0) + 1
                if self.lines_known and u in (att.get(p) or ()) and u not in self.waiting:
                    b.front[q] = b.front.get(q, 0) + 1
            if b.front:
                b.facing = max(1, len(dfn[p] - behind))
            self.battles[p] = b
        _measured(doc, state, self.battles, self.now)
        for b in self.battles.values():
            b.before = b.fighting()
        self.organisation = {uid: u.get("organization") or 0.0 for uid, u in units.items()}
        self.fighters = att
        self.might = {p: sum(units[u].get("organization") or 0.0 for u in us if u in units) for p, us in att.items()}
        self.stalled = _stalled(state, {p: self.battles[p].org for p, us in att.items() if us and p in self.battles}, self.now)
        self.resting = {int(p) for p, until in (state.get("rest") or {}).items() if lasts({"until": until}, self.now)}

        # who may be sent: idle ones; then the surplus of overcrowded battles, those in hopeless ones
        guarded = {p["prov"] for s in cv.border_sections(doc) if s["role"] == "home_defense" for p in s["provinces"]}
        barred = set(exclude) | walking | {u for us in heading.values() for u in us}
        posted = set((state.get("guards") or {}).get("free") or [])  # guards: they may attack from where they stand
        for r in (doc.get("feedback") or {}).get("last_orders") or []:
            if not r.get("accepted"):  # the game would not take its last order: leave it for a beat
                barred.update(r.get("subject_ids") or [])
        for uid, u in units.items():
            q = u.get("province_id")
            if q is None or q in held or q in guarded or (uid in busy and uid not in posted) or uid in barred:
                continue
            org = u.get("organization") or 0
            order = u.get("order") or {}
            passing = str(uid) not in self.posts and len(order.get("path_province_ids") or []) >= LONG_MARCH
            if org < MIN_ORG_WALK or passing and (order.get("type") == "strategic_redeploy" or str(uid) in (state.get("reserve") or {})):
                continue
            self.rows_at.setdefault(q, []).append({
                "id": uid, "q": q, "from": self.attacking.get(uid), "org": org, "pinned": uid in pinned,
                "settled": passing or str(uid) in self.posts,  # on a long march for the plan, or waiting for others: it is
                                                               # called nowhere else
                "passing": passing,
                "tired": org < MIN_ORG,  # only good for walking into empty ground
                "guard": uid in posted,
                "fast": cv.unit_kind(u) in ("armor", "motorized"), "speed": home.march_speed(u), "power": power(u)})
        for rows in self.rows_at.values():
            rows.sort(key=lambda r: (r["from"] is not None, r["passing"], r["pinned"], -r["power"], -r["org"]))

        # what each enemy province next to us is worth
        self.cities = [(k["province_id"], float(k.get("surrender_gain_pct") or k.get("victory_points") or 0),
                        k.get("hops_from_our_land") or 1, tag)
                       for tag in self.enemies for k in staff.key_targets(doc, tag)]
        top = (doc.get("_ext") or {}).get("topology") or {}
        self.pocket = {p for pk in top.get("enemy_pockets") or [] if pk.get("owner") in self.enemies
                       for p in (pk.get("province_ids") or pk.get("sample") or [])}
        self._operation(state, world)
        self._supply_lines(state)
        self.spare_of: dict[int, int] = {}
        self._values({})
        weight = {}
        for tag, need in self.need.items():
            each = float((surrender.get(tag) or {}).get("per_province_gain_pct") or 0.0)
            if 0 < need <= LAST_PROVINCES * each:
                known = {c[0] for c in self.cities}
                self.cities += [(p, each, 1, tag) for p in self.battles if held[p] == tag and p not in known]
            if 0 < need <= ENDGAME_PCT:
                days = {pid: self.city_days(pid, hops) for pid, _, hops, t in self.cities if t == tag}
                rows = [(pid, gain, days[pid]) for pid, gain, _, t in self.cities if t == tag]
                more = min(FINISH_SURE * need, sum(gain for _, gain, _ in rows)) if need <= SURE_FROM else need
                last = finishing_cities(max(need, more), rows)
                slowest = max([days[pid] for pid in last] + [1.0])
                push = min(PUSH_MOST, max(1.0, LAST_PUSH / need))
                weight.update({pid: push * (FINISH[0] + (FINISH[1] - FINISH[0]) * days[pid] / slowest) for pid in last})
                self.finish |= last
        effort = main_effort(state, self.now)
        if effort is not None:
            weight[effort] = max(MAIN_EFFORT, weight.get(effort, 1.0))
        if weight:
            self._values(weight)

    def _operation(self, state: dict, world) -> None:
        """The cut we are working on (encircle.py): its provinces next to us count more; those we
        have taken stay held while the pocket behind them holds out. A cut the commander chose stays as
        long as it can be closed; the commander may also want none for a while (`no_cut`)."""
        if not (self.battles and hasattr(world, "controller_tag") and hasattr(world, "divisions_in")):
            return
        try:
            land = encircle.enemy_land(world.controller_tag, self.battles, set(self.held.values()) - {None})
        except Exception:  # noqa: BLE001 - no operation is better than no orders
            return
        if not land:
            return
        self.land = land
        self.ready = {p: self.delay(b) for p, b in self.battles.items()}
        total = sum(world.division_count(t) or 0 for t in self.enemies) if hasattr(world, "division_count") else 0
        hidden = len(land - set(self.battles))
        if total and hidden:
            self.guess = min(1.0, max(0, total - sum(self.seen.values())) / hidden)
        rows = [dict(r) for r in state.get("cuts") or [] if set(r["pocket"]) & land]
        old = state.get("operation") or {}
        op = None
        if not lasts(state.get("no_cut"), self.now):
            op = encircle.choose(land, self.ready, self.seen, old.get("cut"), self.guess, bool(old.get("by")), self.bars)
            if op and old.get("by") and set(op["cut"]) <= set(old["cut"]):
                op["by"] = old["by"]
        state["operation"] = self.op = op
        if op:
            for r in rows:
                if set(op["cut"]) <= set(r["cut"]):
                    r["pocket"] = op["pocket"]
                    break
            else:
                rows.append({"cut": op["cut"], "pocket": op["pocket"]})
            touching = [self.battles[p] for p in op["cut"] if p in self.battles]
            for b in touching:
                if self.need.get(self.held[b.pid], 100.0) <= LAST_PUSH:
                    continue  # his whole army is gone in a few days (rules run 10: 8 divisions on a cut, 2 on the last town)
                b.trap = TRAP_VALUE * op["trapped"] * encircle.SURE ** len(op["cut"]) / (1.0 + op["days"] / 5.0)
                b.want = min(MAX_WANT, max(EMPTY_WANT, math.ceil(HOLD_MIN * len(op["cut"]) / len(touching))))
        state["cuts"] = rows[-4:]
        self.closing = {}
        for r in rows:
            keep = 1 if set(r["cut"]) & land else HOLD_MIN  # closed: they will try to get out
            self.closing.update({p: max(keep, self.closing.get(p, 0)) for p in r["cut"] if p not in land})

    def _supply_lines(self, state: dict) -> None:
        """The supply lines to the big cities. The railway provinces missing on them count as targets while
        the campaign still lasts longer than a captured railway needs to work."""
        if not self.land:
            return
        taken = supply_lines.note_captures(state, self.land, self.mine, self.now)
        far = {t for t, need in self.need.items() if need > ENDGAME_PCT}
        owner = getattr(self.world, "owner_tag", None)
        home = (lambda p: owner(p) == self.me) if owner and self.me else None
        rows = supply_lines.lines([(pid, gain) for pid, gain, _, _ in self.cities], self.land, taken, self.mine,
                                  self.seen, self.now, home)
        self.lines = {r["city"]: r for r in rows}
        self.rail = supply_lines.worth([self.lines[pid] for pid, _, _, tag in self.cities if tag in far and pid in self.lines])
        state["supply_lines"] = rows  # for the record

    def _values(self, weight: dict[int, float]) -> None:
        # one more way to a city is worth less, the more directions we have it from already: the combat
        # width grows by the same step each time
        cities = [(pid, gain * weight.get(pid, 1.0),
                   gain * weight.get(pid, 1.0) / (1 + (len(self.battles[pid].wet) if pid in self.battles else 0)))
                  for pid, gain, _, _ in self.cities] + list(self.rail.items())
        for p, b in self.battles.items():
            b.value = value_of(p, cities, self.pocket, self.seen) + b.trap
            b.plain = b.d <= 0 and b.value < EMPTY_VALUE and not b.trap
        # whatever the province is worth: with this long to go the divisions do more elsewhere (rules
        # run 4, 1939-08-24: two empty provinces on the way to the capital, and the divisions next to
        # them in an attack on three defenders that would have taken weeks)
        self.spare_of = {p: (b.count() if b.d and b.days() > HOPELESS_DAYS else b.surplus())
                         for p, b in self.battles.items()}

    def mine(self, q: int) -> bool:
        """Our own ground: divisions may be moved there."""
        if q in self.held or q in self.foreign:
            return False
        if q not in self.ours and self.tag_of is not None and self.me and self.tag_of(q) == self.me:
            self.ours.add(q)
        return q in self.ours

    def route(self, q: int, x: int) -> list[int]:
        """The provinces a division in q passes on its way to our province x, x last."""
        out, best = [], self.ways[x][1]
        while q != x:
            q = best[q][1]
            out.append(q)
        return out

    def way(self, x: int, hours: float) -> dict[int, tuple[float, int]]:
        """Where divisions can come from to our province x over our own ground, a fast one in so many
        hours: province -> (map units to walk, the next province on the way)."""
        if x not in self.ways or self.ways[x][0] < hours:
            best, heap = {x: (0.0, x)}, [(0.0, x)]
            while heap:
                c, q = heapq.heappop(heap)
                if c > best[q][0]:
                    continue
                for n in mg.land_neighbours(q):
                    d = c + (mg.dist(q, n) or 15.0)
                    if d <= home.WALK[True] * hours and (n not in best or d < best[n][0]) and self.mine(n):
                        best[n] = (d, q)
                        heapq.heappush(heap, (d, n))
            self.ways[x] = (hours, best)
        return self.ways[x][1]

    def callable(self, b: _Battle) -> dict[int, tuple[dict, dict[int, float]]]:
        """The divisions that can be called up to attack b, those next to it included: id -> (row, {our
        province next to b: hours to walk there})."""
        most = {fast: max(h, min(MARCH_H_MAX, h * b.value / CITY_VALUE)) for fast, h in MARCH_H.items()}
        key = (b.pid, round(most[False]))
        if key in self.calls:
            return self.calls[key]
        out: dict[int, tuple[dict, dict[int, float]]] = {}
        for x in b.wet:
            for q, (d, _) in (self.way(x, max(most.values())) if x not in self.foreign else {x: (0.0, x)}).items():
                for r in self.rows_at.get(q) or []:
                    if d <= r["speed"] * most[r["fast"]] and not (r["tired"] and b.d > 0) and (q == x or not r["settled"]):
                        out.setdefault(r["id"], (r, {}))[1][x] = d / r["speed"]
        self.calls[key] = out
        return out

    def delay(self, b: _Battle) -> float:
        """Days until an attack on b can begin in earnest (FORCE divisions there)."""
        hours = sorted(min(ways.values()) for _, ways in self.callable(b).values())
        return hours[FORCE - 1] / 24.0 if len(hours) >= FORCE else LATE

    def must_stay(self, q: int, target: int) -> int:
        """Divisions that have to stay in our province q: its defence, a pocket it closes, one when an
        enemy stack other than the target's could walk into it. An attack on a defended province leaves
        nobody out of q before it is won (rules run 5, 1939-08-27: the only division next to the capital
        stood idle there for its sake). A home province and a city we took always keep the one (home.py
        calls it back). Any other ground is left for an open province worth having: in the two Japanese
        runs he walked into 1 to 4 in a hundred of our empty provinces a day, while 13 open ones of his
        a beat were not entered because the only division next to them had to stay. Least of all does the
        chain of a cut hold up the cut itself: in Japan run 3 its next province lay open from 08-16 to 09-04
        next to an idle division that had to guard the last one; by then four divisions stood in the one behind
        it, and the pocket (28 divisions by our count) was never closed. Of two divisions one goes on."""
        b = self.battles.get(target)
        link = b is not None and b.trap > 0
        n = self.hold.get(q, 0) if link else max(self.hold.get(q, 0), self.closing.get(q, 0))
        if b is not None and b.d > 0:
            return n
        if q in self.home:
            return max(n, int(any(x != target and self.seen.get(x) for x in mg.land_neighbours(q) if x in self.held)))
        if link:
            return max(n, int(self.present.get(q, 0) > 1))
        if n or (b is not None and not b.plain) or self.need.get(self.held.get(target), 100.0) <= LAST_PUSH:
            return n
        return int(any(x != target and self.threatens(x) for x in mg.land_neighbours(q) if x in self.held))

    def threatens(self, x: int) -> bool:
        """Could the enemy stack in x walk into ground we leave? Not while it defends itself against us, nor
        when it was just beaten (rules run 5, 1939-08-21: a fresh division stood idle next to two single
        tired defenders on the railway to the capital, because each of them counted as a danger)."""
        n = self.seen.get(x, 0)
        return n > 0 and x not in self.fought and self.bars.get(x, DEFENDER_ORG * n) >= WORN * n

    def loss(self, r: dict, taken) -> float:
        """What the battle a division is in loses when it leaves, after those taken before."""
        gone: dict[int, int] = {}
        for x in taken:
            if self.attacking.get(x) == r["from"]:
                gone[self.place[x]] = gone.get(self.place[x], 0) + 1
        return self.battles[r["from"]].loss_from(r["q"], gone)

    def may_leave(self, r: dict, gain: float, taken) -> bool:
        """May this division be sent where it is worth `gain`? Idle ones always."""
        f = r["from"]
        if f is None:
            return True
        if f not in self.battles or f in self.kept:
            return False
        if self.spare_of.get(f, 0) > sum(1 for x in taken if self.attacking.get(x) == f):
            return True
        # nearly won: it is free by the next beat anyway
        return self.battles[f].days() > WON and gain >= SWAP * self.loss(r, taken)

    def finishes(self, r: dict, b: _Battle) -> bool:
        """Can a tired division next to b do this? Walk in where nobody is left, beat what is about to break, or add
        its weight to an attack that outweighs him."""
        return b.d <= 0 or (r["org"] >= TIRED_ORG and b.days(b.strength(r["q"])) <= TIRED_DAYS) or \
            (r["org"] >= MIN_ORG_MASS and b.outweighs(r["q"]))

    def pick(self, q: int, target: int, taken: set, left: dict) -> dict | None:
        """The next division of q that may go to the target."""
        if left.get(q, 0) <= self.must_stay(q, target):
            return None
        b, tried = self.battles[target], set()
        gain = b.gain_from(q) if not b.plain else 0.0  # plain ground is no reason to leave a battle that gets somewhere
        for r in self.rows_at.get(q) or []:
            if (r["id"] in self.busy and not r["guard"]) or r["id"] in taken or r["from"] == target or r["from"] in tried:
                continue
            if (r["tired"] and not self.finishes(r, b)) or (r["guard"] and b.d <= 0):
                continue
            if r["pinned"] and target in self.raided.get(q, ()):
                continue  # the game lets no defender attack those who attack him (5 of 5 orders refused, others 38 of 38 taken)
            if self.may_leave(r, gain, taken):
                return r
            tried.add(r["from"])  # the others in that battle from here are worth as much there
        return None

    def reinforce(self, b: _Battle, moves: int = 0) -> tuple[float, list[dict], list[tuple[dict, int]], float]:
        """The divisions to add to this battle, one at a time where each adds most: surrender points
        a day they are worth, those that attack now, at most `moves` called up (row, our province it
        is needed in), the days left with those that attack now."""
        chosen: list[dict] = []
        taken: set = set()
        left = dict(self.present)
        at = dict(b.at)
        start = b.strength()
        gain = cost = 0.0  # cost: what the battles they leave lose
        self.wait.pop(b.pid, None)

        def take(r: dict, x: int) -> None:
            nonlocal cost
            if r["from"] is not None and r["from"] in self.battles:
                cost += self.loss(r, taken)
            taken.add(r["id"])
            left[r["q"]] -= 1
            b.at[x] = b.at.get(x, 0) + 1

        if b.d <= 0:
            while b.count() < (1 if b.plain else b.want):
                rows = [r for q in b.wet for r in [self.pick(q, b.pid, taken, left)] if r]
                if not rows:
                    break
                gain += b.nth(b.count() + 1)
                chosen.append(min(rows, key=lambda r: (not r["fast"], b.wet[r["q"]], r["from"] is not None,
                                                       -left.get(r["q"], 0), -r["org"])))
                take(chosen[-1], chosen[-1]["q"])
            days = 1.0 if start or chosen else 1e9
        else:
            while True:
                best = None
                for q, wet in b.wet.items():
                    r = self.pick(q, b.pid, taken, left)
                    if r is None or b.step(q) < MIN_STEP:
                        continue
                    key = (b.step(q) * r["power"], r["from"] is None, not wet, left.get(q, 0), r["org"])
                    if best is None or key > best[0]:
                        best = (key, r)
                if best is None:
                    break
                chosen.append(best[1])
                take(best[1], best[1]["q"])
            days = b.days()
            gain = b.rate(b.strength()) - b.rate(start)
        now = b.odds()
        walkers, latest, more = self._call_up(b, moves, taken, left, take)
        might = self.might.get(b.pid, 0.0) + sum(r["org"] for r in chosen) + sum(r["org"] for r, _ in walkers)
        if b.d > 0 and b.pid in self.resting and (b.count() < FORCE or b.org >= HOPELESS * might):
            gain, chosen, walkers = 0.0, [], []  # we broke off there a few days ago
        elif b.d > 0 and days > b.limit:  # too few: they begin when others are on their way, or it is left
            ready = b.days() <= b.limit and walkers
            gain = b.rate(b.strength()) / (1.0 + latest / 24.0) - b.rate(start) - cost if ready else 0.0
            chosen, walkers = (chosen, walkers) if ready else ([], [])
        else:
            gain += more - cost
        if self.spare(b) and b.days() > WON and chosen + walkers:
            if b.odds() < ODDS_WEAKER or self.hopeless(b):
                gain, chosen, walkers = 0.0, [], []
            elif now < ODDS_WEAKER:
                self.wait[b.pid], chosen = chosen, []
        b.at = at
        return gain, chosen, walkers, days

    def spare(self, b: _Battle) -> bool:
        """Is this an attack on an enemy so much stronger that we spare our divisions?"""
        tag = self.held.get(b.pid)
        return b.d > 0 and (not b.trap or tag in self.far_weaker or b.pid in self.vain) and tag in self.weaker

    def hopeless(self, b: _Battle) -> bool:
        """Far weaker than he is we attack defended ground only where his divisions are cut off (staff.FAR_WEAKER_RATIO), and
        not where that has just cost us far more than him."""
        return b.d > 0 and (b.pid in self.vain or self.held.get(b.pid) in self.far_weaker and b.pid not in self.pocket)

    def _call_up(self, b: _Battle, moves: int, taken: set, left: dict, take) -> tuple[list, float, float]:
        """Divisions that walk to a province next to b, the soonest there first (see reinforce);
        the hours the last one needs; what they add."""
        walkers: list[tuple[dict, int]] = []
        latest = more = 0.0
        if moves <= 0 or b.value < (CALL_UP_FROM if b.d > 0 else CITY_VALUE):
            return walkers, latest, more
        for x in b.wet:
            b.at[x] = b.at.get(x, 0) + self.coming.get(x, 0)

        def order(c) -> tuple:
            r, ways = c
            elsewhere = r["from"] is not None or self.goal.get(r["id"], b.pid) != b.pid
            return min(ways.values()) + (12.0 if elsewhere else 0.0), -r["power"], -r["org"]

        for r, ways in sorted(self.callable(b).values(), key=order):
            if len(walkers) >= moves or (b.d <= 0 and b.count() >= b.want):
                break
            if r["q"] in b.wet or r["id"] in self.busy or r["id"] in taken or r["guard"]:
                continue
            if r["pinned"]:
                continue  # nor march away over our own ground (5 of 7 refused, 2026-12-22)
            front = any(n in self.held for n in mg.land_neighbours(r["q"]))  # else nobody has to stay
            if left.get(r["q"], 0) <= max(int(front), self.must_stay(r["q"], b.pid)):
                continue
            step, _, _, to = max((1.0 if b.d <= 0 else b.step(x), not b.wet[x], -h, x) for x, h in ways.items())
            hours = ways[to]
            if hours > max(MARCH_H.values()) and hours / 24.0 >= b.days():
                continue  # it is won before this one gets there
            gain = b.gain_from(to) / (1.0 + hours / 24.0)
            if step < MIN_STEP or gain < MIN_GAIN or not self.may_leave(r, gain, taken):
                continue
            take(r, to)
            walkers.append((r, to))
            latest = max(latest, hours)
            more += gain
        return walkers, latest, more

    def city_days(self, pid: int, hops: int) -> float:
        """Days to take a city: when it is next to us with everything near or with those that can be
        called there, else the way there and a siege of ordinary length."""
        b = self.battles.get(pid)
        if b is None:
            return DAYS_PER_HOP * max(0, hops - 1) + DAYS_CITY
        if not b.d and not any(self.present.get(q) for q in b.wet):
            return DAYS_THERE + DAYS_IN  # it stands open, nobody of ours is there yet
        return min(self.reinforce(b)[3], b.days(),
                   self.delay(b) + (b.org / (b.speed * b.pace * massed(FORCE, min(b.d, FORCE))) if b.d else DAYS_IN))


def keep_posts(f: _Field, state: dict) -> list[dict]:
    """Divisions called up that are next to their target while others are still on their way: they wait there. The
    battle plan sends whoever stands idle somewhere else (rules run 7, 1939-09-04..09: 18 divisions were called to a
    city three provinces off, they came one by one, each was sent back by the plan before the next was there, and two
    of them attacked). A march that is stopped stays stopped until the next beat (66 of 66 in our records).
    Others count that come to the same province of ours for another target (Japan run 6, 1939-09-05: two were called to
    one province, each for a target of its own; the first was let go a day before the second was there)."""
    out, posts = [], {}
    coming = {p for *_, p in f.sent.values()} | {to for _, to, _ in f.sent.values()}
    for u, (x, p, since) in sorted(f.posts.items()):
        uid = int(u)
        if uid in f.busy or not {x, p} & coming:
            continue  # it has an order; or nobody else comes, then it is as free as any other
        posts[u] = [x, p, since]
        if f.routes.get(uid):
            f.busy.add(uid)
            out.append({"type": "cancel", "unit_id": uid, "reason": f"规则：在 {x} 等其他师到齐，再进攻 {p}"})
    state["posts"] = posts
    return out


def begin_together(f: _Field, state: dict, out: list[dict]) -> list[dict]:
    """Battles all of ours in it leave, to begin anew in one and the same hour: [{"target", "stop": those in it now,
    "attack": those that begin}], for live_trial.begin_together. Whoever comes to a battle that goes on is put into
    its reserve, does nothing there and does not rest; one roll of the dice an hour, about 3 in 100, lets one of all that
    wait into the front line (hybrid run 4: 13 of 3670 division hours). There 7 to 9 divisions fought for a capital for
    days and 19 sat behind them: 24 points of organisation a day; when the battle ended by itself and began anew, 20
    stood in front, and they took 122 a day and lost nearly nothing. Tried on a copy of that game: 1 in front and 5 behind;
    stopped and sent again before the clock ran on, 10 stood in front. The orders of divisions that would only join the
    reserve are taken out of `out`."""
    groups, count = [], 0
    if not f.lines_known:
        return groups
    rows = {r["id"]: r for rs in f.rows_at.values() for r in rs}
    gone = {o["unit_id"] for o in out if o["type"] != "attack"} | {
        o["unit_id"] for o in out if o["type"] == "attack" and f.attacking.get(o["unit_id"]) not in (None, o["target"])}
    running = [p for p, us in f.fighters.items()
               if us and p in f.battles and f.battles[p].d > 0 and str(p) not in (state.get("rest") or {})]
    for p in sorted(running, key=lambda p: -f.battles[p].value):
        b = f.battles[p]
        added = [u for u in b.added]
        stay = [u for u in f.fighters[p] if u not in gone]
        fit = [u for u in stay + added if f.organisation.get(u, 0.0) >= MIN_ORG_WALK
               and not ((rows.get(u) or {}).get("pinned") and p in f.raided.get(f.place[u], ()))]  # the game would refuse
        first, more = WIDTH.get(b.terrain or "", WIDTH_DEFAULT)
        room = first + more * (len({f.place[u] for u in fit}) - 1)
        best, sides, width = [], set(), 0.0
        for u in sorted(fit, key=lambda u: (b.wet.get(f.place[u], False), -(rows.get(u) or {}).get("power", 1.0) * f.organisation[u])):
            q = f.place[u]
            if width < room or q not in sides:  # every direction makes the front line wider
                best.append(u)
                sides.add(q)
                width += b.width
        at: dict[int, int] = {}
        for u in best:
            at[f.place[u]] = at.get(f.place[u], 0) + 1
        now, then = b.days(b.fighting()), b.days(b.strength_of(at)) + TOGETHER_COST
        if best and now - then >= max(TOGETHER_SAVES, TOGETHER_SHARE * min(now, 99.0)) and count + len(best) <= TOGETHER_MOST:
            groups.append({"target": p, "stop": sorted(f.fighters[p]), "attack": best, "front": sum(b.front.values()),
                           "days": [round(min(now, 99.0), 1), round(then, 1)]})
            count += len(best)
            f.busy.update(f.fighters[p], best)
            b.at = at
            (state.get("worn") or {}).pop(str(p), None)  # what the old battle took says nothing of the new one
        elif added:
            f.busy.difference_update(added)
        else:
            continue
        out[:] = [o for o in out if not (o["type"] == "attack" and o["target"] == p and o["unit_id"] in added)]
        b.added = [u for u in added if groups and groups[-1]["target"] == p and u in best]
    return groups


def break_off(f: _Field, state: dict) -> list[dict]:
    """Attacks that get nowhere with fewer than FORCE divisions, or against far more than they can wear down, and
    nobody to help them: they stop, recover and hold the line. (Japan, hybrid run 1: three divisions attacked ten in the
    mountains for 25 days, he had 440 points of organisation at first and 300 at the end.)
    Not where the plans rush: they would send the divisions in again at once. A careful plan does so here and there as
    well (Japan run 3: 39 orders in 22 beats for one province, the battle went on): one order per rest."""
    out, rest = [], {p: until for p, until in (state.get("rest") or {}).items() if lasts({"until": until}, f.now)}
    for p, us in sorted(f.fighters.items()):
        b = f.battles.get(p)
        if us and b is not None and f.spare(b) and b.front and (f.hopeless(b) or b.odds(b.front, b.facing) < ODDS_LEAST) and b.days() > WON and \
                not b.added and str(p) not in rest:
            rest[str(p)] = (f.now + timedelta(days=1)).isoformat()
            for uid in sorted(us - f.busy):
                f.busy.add(uid)
                out.append({"type": "cancel", "unit_id": uid, "reason": f"规则：我方处于弱势，进攻 {p} 得不偿失，停下防守"})
    for p in sorted(f.stalled):
        b = f.battles[p]
        coming = sum(1 for *_, to in f.sent.values() if to == p)
        if str(p) in rest or (state.get("modes") or {}).get(f.held[p]) in (None, "rush") or b.added or b.moves:
            continue
        few = b.count() + coming < FORCE
        if not few and (coming or b.org < HOPELESS * f.might[p]):
            continue
        why = f"参战不到 {FORCE} 个师" if few else f"守军组织度还有 {b.org:.0f}、我方参战的只有 {f.might[p]:.0f}"
        rest[str(p)] = (f.now + timedelta(days=REST_DAYS)).isoformat()
        for uid in sorted(f.fighters[p] - f.busy):
            f.busy.add(uid)
            out.append({"type": "cancel", "unit_id": uid, "reason": f"规则：进攻 {p} 已 {STALL_DAYS:.0f} 天没有进展、{why}，停下休整"})
    state["rest"] = rest
    return out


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
               "days": round(min(days, 99.0), 1), "finish": pid in f.finish, "line": f.lines.get(pid)}
        if b is not None:
            row.update(defenders=b.d, enemy_org=round(b.org), attacking=b.count(),
                       near=sum(f.present.get(q, 0) for q in b.wet),
                       free=sum(1 for q in b.wet for r in f.rows_at.get(q) or []
                                if r["from"] is None and (not r["tired"] or f.finishes(r, b))))
        out.append(row)
    return sorted(out, key=lambda r: -r["surrender_gain_pct"] / max(r["days"], 1.0))


def cuts(doc: dict, state: dict, world=None, exclude=(), top: int = 3) -> list[dict]:
    """The encirclements a commander can choose from, as encircle.py rates them: first the one the rules
    would work on, then the best others that trap other divisions. Each with the `cities` it takes or
    cuts off (province -> surrender points) and the number of our divisions that can take part."""
    f = _Field(doc, dict(state), set(), world, exclude)
    rows = [dict(f.op)] if f.op else []
    for o in encircle.options(f.land, f.ready, f.seen, top + 1, f.guess, f.bars) if f.land else []:
        if not any(encircle.alike(o, r) for r in rows):
            rows.append(o)
    gain = {pid: g for pid, g, _, _ in f.cities} if rows else {}
    for o in rows:
        o["cities"] = {p: gain[p] for p in sorted(set(o["pocket"]) | set(o["cut"])) if p in gain}
        o["forces"] = len({u for p in o["cut"] if p in f.battles for u in f.callable(f.battles[p])})
    return rows[:top]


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
    open_ = set(battles)
    moves = 0
    f.sent = {u: to for u, to in f.sent.items() if int(u) not in busy}
    while len(out) < MAX_ORDERS and open_:
        plans = {p: f.reinforce(battles[p], min(MAX_MOVES - moves, MAX_ORDERS - len(out)))
                 for p in open_ if battles[p].d <= 0 or battles[p].days() > WON}
        p = max(plans, key=lambda x: plans[x][0], default=None)
        if p is None or plans[p][0] <= 0:
            break
        gain, chosen, walkers, _ = plans[p]
        open_.discard(p)
        if gain / len(chosen + walkers) < MIN_GAIN:
            continue
        b = battles[p]
        f.kept.add(p)  # reinforced: nobody is taken from it again this beat
        what = "没有守军" if not b.d else f"守军 {b.d} 个师"
        for r in f.wait.get(p) or []:  # they begin when the others are there (keep_posts)
            f.posts.setdefault(str(r["id"]), [r["q"], p, f.now.isoformat() if f.now else None])
        for r, x in ([(r, None) for r in chosen] + walkers)[:MAX_ORDERS - len(out)]:
            busy.add(r["id"])
            r["guard"] = False  # it has its order
            present[r["q"]] -= 1
            if r["from"] is not None and r["from"] in battles:
                battles[r["from"]].at[r["q"]] -= 1
                f.spare_of[r["from"]] -= 1
                b.swapped += 1
            if x is None:
                b.at[r["q"]] = b.at.get(r["q"], 0) + 1
                b.added.append(r["id"])
                out.append({"type": "attack", "unit_id": r["id"], "target": p, "reason": f"规则：集中突破 {p}（{what}）"})
                continue
            f.coming[x] = f.coming.get(x, 0) + 1  # not "present": it holds nothing before it is there
            b.moves.append(r["id"])
            moves += 1
            # straight into the battle when there is one or nobody to fight; else it waits next to the
            # target until there are enough of them to begin
            straight = b.d <= 0 or not f.lines_known and (b.before > 0 or chosen)
            way = f.route(r["q"], x) + ([p] if straight else [])
            f.sent[str(r["id"])] = [way[-1], x, p]
            out.append({"type": "attack" if way[-1] == p else "move", "unit_id": r["id"], "target": way[-1], "way": way,
                        "reason": f"规则：向突破点 {p} 靠拢"})
    state["sent"] = f.sent
    out += break_off(f, state)
    state["together"] = begin_together(f, state, out)
    out += keep_posts(f, state)

    report = []
    for p, b in battles.items():
        if not b.added and not b.moves:
            continue
        report.append({"target": p, "value": round(b.value, 2), "defenders": b.d, "enemy_org": round(b.org),
                       "added": len(b.added), "swapped": b.swapped, "moving_up": len(b.moves),
                       "directions": sum(1 for n in b.at.values() if n > 0),
                       "pace": round(b.pace, 2), "finish": p in f.finish, "trap": round(b.trap, 1),
                       "rail": round(f.rail.get(p, 0.0), 1),
                       "days": [round(min(b.days(b.before), 99.0), 1), round(min(b.days(), 99.0), 1)]})
    report.sort(key=lambda r: -r["value"])
    return out, report
