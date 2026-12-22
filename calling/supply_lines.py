"""Supply lines (2026-12-22): which railway provinces must be taken so that the siege of a big city is
supplied.

A supply hub works only when a railway joins it to our own network, and a captured railway province
can be used only 10 days after its capture (common/defines, NSupply.RAILWAY_CONVERSION_COOLDOWN; 5 on
core land). Three runs of ours against the same enemy show what that means: the hub two provinces from
the capital began to work 9 days after the last province of its railway was taken, and the supply of
the 45 divisions around the capital rose from a tenth of the need to nearly all of it within two days:
  rules run 3    line complete 08-24   hub works 09-02   capital taken 09-06
  hybrid run 1   line complete 09-03   hub works 09-12   capital taken 09-10
  rules run 4    line complete 09-04   hub works 09-13   capital taken 09-13
In run 4 one railway province was missing for a week after the rest of the line was ours: two enemy
divisions held it when we arrived, seven a day later, and nothing said that it was worth more than
others.

So: for every enemy city worth a siege, the hub within REACH provinces whose line is soonest complete;
the enemy provinces still missing on that line share the worth of the line (each of them is needed, so
the fewer are missing, the more each counts). Only while the campaign still lasts longer than the
railways need: near the end a new line comes too late (focus.ENDGAME_PCT).

Generic: hubs and railways are read from the game's map files (map_geometry), who holds a province from
the live game.
"""
from __future__ import annotations

import heapq
from datetime import datetime, timedelta

import map_geometry as mg

CONVERSION_DAYS = 10.0        # a captured railway province works after this long
REACH = 2                     # provinces around a hub in which divisions are well supplied (hub flow
                              # 2.8, less 0.5 for the first province and 0.7 more for each further one)
MIN_GAIN = 4.0                # surrender points of a city that is worth a line of its own
LINE = 0.75                   # an open line is worth this share of the city's points: with normal supply
                              # its siege takes a third of the time
MAX_LINE = 12                 # provinces of the enemy's on a line at most
GROUND = {"forest": 1.2, "hills": 1.4, "jungle": 1.5, "marsh": 1.5, "urban": 1.8, "mountain": 1.8}
                              # effort to take a province of this terrain; open ground: 1


def near(pid: int, steps: int) -> dict[int, int]:
    """Land provinces within so many steps of this one -> steps."""
    out, ring = {pid: 0}, [pid]
    for n in range(1, steps + 1):
        ring = [q for p in ring for q in mg.land_neighbours(p) if q not in out]
        out.update({q: n for q in ring})
    return out


def note_captures(state: dict, enemy: set[int], mine, now: datetime | None) -> dict[int, datetime]:
    """Keep in the state when each railway province of the enemy became ours; the dates so far.
    `enemy`: the enemy's provinces now; `mine(p)`: do we hold it."""
    rail = state.setdefault("rail", {"theirs": [], "taken": {}})
    theirs = set(rail["theirs"])
    for p in theirs - enemy:
        if now is not None and mine(p):
            rail["taken"][str(p)] = now.isoformat()
    for p in enemy:
        rail["taken"].pop(str(p), None)
    rail["theirs"] = sorted({p for p in enemy if mg.rail_neighbours(p)} | {p for p in theirs - enemy if not mine(p)})
    return {int(p): datetime.fromisoformat(t) for p, t in rail["taken"].items()}


def line_to(hub: int, enemy: set[int], taken: dict[int, datetime], mine, seen: dict[int, int],
            now: datetime | None, home=None) -> tuple[float, list[int]] | None:
    """The railway from a hub to our own network that is soonest complete: (effort, provinces from the
    hub outwards). Effort: 1 for each province still to take, more on bad ground (GROUND) and when it is
    defended; next to nothing for one that only waits for its 10 days. `home(p)`: is this province of ours our own country (None:
    everything of ours that we did not see captured)."""
    home = home or (lambda p: p not in taken)

    def effort(p: int) -> float | None:
        if p in enemy:
            return GROUND.get(mg.terrain(p) or "", 1.0) + 0.25 * seen.get(p, 0)
        if not mine(p):
            return None  # neutral ground, or another enemy's
        left = CONVERSION_DAYS - (now - taken[p]).total_seconds() / 86400 if p in taken and now else 0.0
        return 0.001 + max(0.0, left) * 0.01

    first = effort(hub)
    if first is None:
        return None
    best, heap = {hub: (first, None)}, [(first, hub)]
    while heap:
        c, p = heapq.heappop(heap)
        if c > best[p][0]:
            continue
        if p not in enemy and home(p):  # our own country: the network
            way = [p]
            while best[way[-1]][1] is not None:
                way.append(best[way[-1]][1])
            return c, way[::-1]
        for q in mg.rail_neighbours(p):
            e = effort(q)
            if e is not None and (q not in best or c + e < best[q][0]):
                best[q] = (c + e, p)
                heapq.heappush(heap, (c + e, q))
    return None


def lines(cities: list[tuple[int, float]], enemy: set[int], taken: dict[int, datetime], mine,
          seen: dict[int, int], now: datetime | None, home=None) -> list[dict]:
    """For every city worth MIN_GAIN or more, (province, surrender points): the hub near it that is
    soonest supplied: {city, gain, hub, missing: the enemy's provinces on its line, opens: when the line
    will work if nothing is missing (None: it works), value: what each missing province is worth for it}."""
    out = []
    for city, gain in cities:
        if gain < MIN_GAIN:
            continue
        ways = []
        for hub, steps in near(city, REACH).items():
            if hub != city and hub in mg.supply_hubs():
                w = line_to(hub, enemy, taken, mine, seen, now, home)
                if w:
                    ways.append((w[0] + 0.1 * steps, hub, w[1]))
        if not ways:
            continue
        _, hub, way = min(ways)
        missing = [p for p in way if p in enemy]
        if len(missing) > MAX_LINE:
            continue
        opens = max([taken[p] + timedelta(days=CONVERSION_DAYS) for p in way if p in taken], default=None)
        out.append({"city": city, "gain": gain, "hub": hub, "missing": missing,
                    "opens": opens.isoformat() if opens and not missing and (now is None or opens > now) else None,
                    "value": round(LINE * gain / len(missing), 2) if missing else 0.0})
    return out


def worth(rows: list[dict]) -> dict[int, float]:
    """What the missing provinces are worth: the best of the lines a province is needed for."""
    out: dict[int, float] = {}
    for r in rows:
        for p in r["missing"]:
            out[p] = max(out.get(p, 0.0), r["value"])
    return out
