"""The weaker side holds its line: every division has a post and stays there.

Two games as Poland (rules, 1939-12-25, 28 days) held less ground than the game's own AI. More than half of our
provinces next to the enemy stood empty, 48 and 73 % of what we lost he simply walked into, and six of ten divisions
were on the march at any time: guards (12 % of the divisions at most), relief for provinces under attack from five
days away, and the plan's own line. The game's own Poland hardly moved a division in the first days.

So, while all of ours are clearly weaker than all of them (state["weaker"], staff.outnumbered), nobody draws fronts
(doctrine.py) and this module gives each division its post:
  1. every province of ours he could walk into has one division, and one stands behind a province about to fall;
  2. the core has a garrison before he comes: our most valuable cities, together so much that we cannot surrender
     while we hold them (a province counts 1, a victory point 10; third game: 64 provinces left, the most of all three,
     and yet beaten after 49 days, the game's own Poland after 55: Warsaw and the second city had nobody in them until
     beaten divisions fell back on them);
  3. the rest goes where he is strongest for what it is worth, a tired division counting for less than one.
Who stands on a post stays, and who was sent to one gets there (the third city was lost without a single division: the
one on its way was called off for another at every beat). Whoever has no post is free for the other modules.
"""
from __future__ import annotations

import home
import map_geometry as mg

STACK = 5           # divisions a province gets at most: more do not fit into the front line of a battle
SHARE = 0.5         # fresh divisions a province should have for each of his it has to expect ...
CITY_POINTS = 20.0  # ... twice as many in a city with so many victory points
GARRISON = 3.0      # fresh divisions in a city of the core before he stands next to it; in the first of them STACK
CORE = 1.25         # what the core is worth, in terms of what we must not lose
CORE_PART = 0.25    # of our divisions at most stand in the core while he is away from it
FRESH = 50.0        # organisation of a division that counts in full
LACK = 0.4          # a province that lacks less than this gets nobody
READY = 35          # organisation from which on a division behind the line is sent to strengthen a post; before it rests
SWAP_H = 12.0       # a division that stands on a post worth less goes to an empty one if it is so much nearer than others
CLOSE_H = 48.0      # hours' march from which those on posts worth nothing come to a city of the core he stands next to
NEAR_H = 72.0       # hours' march a division comes from to an empty post ...
FAR_H = 144.0       # ... and to strengthen one (from behind the line only)
REST_ORG, TIRED_H = 25, 24.0  # a division with less organisation goes to an empty post as if it were so much farther away
FALLING = 25        # organisation a defender has left in a battle that will soon be lost ...
FALLING_ODDS = 2.0  # ... or so many attackers for each defender


def orders(doc: dict, state: dict, busy: set, world=None) -> tuple[list[dict], dict]:
    """(orders in decide_llm's format, a report). `busy` gets every division with a post. state["hold"]: division ->
    the post it is on its way to."""
    hd = doc.get("_home") or home.survey(doc, world)
    g = home._Ground(doc, world, hd)
    ours = [b["province_id"] for b in (doc.get("_ext") or {}).get("own_border") or [] if not b.get("friendly_controller")]
    danger = {q: d for q in dict.fromkeys([*hd["border"], *ours]) for d in [g.danger(q)] if any(d)}
    load = _load(g, danger)
    points = _cities(g, world, hd)
    keep = core(doc, points)[:max(1, int(CORE_PART * len(g.units) / GARRISON))]
    org = lambda u: g.units[u].get("organization") or 0  # noqa: E731
    route = lambda u: home._route(g.units[u])  # noqa: E731

    behind: dict[int, float] = {}  # provinces he would stand next to if the one in front of them fell
    falling = set()
    for q, n in g.attackers.items():
        us = [u for u, p in g.defending.items() if p == q]
        if q in danger and us and (n >= FALLING_ODDS * len(us) or sum(map(org, us)) / len(us) < FALLING):
            falling.add(q)
            for p in mg.land_neighbours(q):
                if g.mine(p) and p not in danger:
                    behind[p] = max(behind.get(p, 0.0), load[q])
    worth = {q: points.get(q, 0) for q in {*danger, *behind, *keep}}
    for q in keep:  # who holds the provinces around a city keeps him from attacking it from all sides
        for n in mg.land_neighbours(q):
            if n in worth:
                worth[n] = max(worth[n], points[q] / 3)
    first = sorted(danger, key=lambda q: (danger[q][0] == 0, -worth[q], -load[q], q))
    second = sorted(behind, key=lambda q: (-worth[q], -behind[q], q))
    want = {q: 1.0 for q in second}
    want.update({q: min(STACK, max(1.0, SHARE * load[q] * (1 + points.get(q, 0) / CITY_POINTS))) for q in danger})
    want.update({q: 1.0 for q in falling if not points.get(q)})  # who comes now waits in the reserve until it is lost
    want.update({q: max(want.get(q, 0.0), GARRISON if k else STACK) for k, q in enumerate(keep)})

    # who has a post: those in a battle, those on their way to one, those who stand on one
    sent = state.setdefault("hold", {})
    post: dict[int, int] = dict(g.defending)
    for k, q in list(sent.items()):
        u = int(k)
        if u in g.units and u not in post and u not in busy and route(u)[-1:] == [q] and all(g.mine(p) for p in route(u)):
            post[u] = q
        else:
            sent.pop(k)
    for q in want:
        for u in g.at.get(q, []):
            if u not in post and u not in busy:
                post[u] = q
    count = lambda q: sum(1 for p in post.values() if p == q)  # noqa: E731
    power = lambda q: sum(min(1.0, org(u) / FRESH) for u, p in post.items() if p == q)  # noqa: E731
    free = lambda: [u for u in g.units if u not in post and u not in busy and u not in g.attacking]  # noqa: E731
    idle = lambda: [u for u in free() if not route(u)]  # noqa: E731  (one on the march has to be stopped first)
    stands = lambda u: u not in g.defending and str(u) not in sent and not route(u) and g.units[u]["province_id"] == post.get(u)  # noqa: E731

    def call(q: int, hours: float, pool: list[int], more=()) -> bool:
        """The nearest of `pool`, or of `more` (they stand on other posts) if that one is SWAP_H nearer."""
        rows = []
        for p, (d, _, _) in g.around([q], hours).items():
            for u in g.at.get(p, []):
                h = d / home.march_speed(g.units[u])
                if h <= hours and (u in pool or u in more):
                    rows.append((h + TIRED_H * (org(u) < REST_ORG) + SWAP_H * (u not in pool), u))
        if rows:
            post[min(rows)[1]] = q
        return bool(rows)

    for q in [*first, *second]:
        if not count(q):
            # one of several who stand together elsewhere, or he from the post next door that is worth less: that one is
            # filled in its turn. The garrisons of the core stay (fourth game: Warsaw's went to the front one by one)
            more = [u for u, p in post.items() if stands(u) and p not in keep and (count(p) > 1 or worth[p] < worth[q])]
            call(q, NEAR_H, idle(), more if danger.get(q, (0,))[0] else ())
    closed: set[int] = set()
    while True:
        rows = [((1 + worth[q] / 5) * (want[q] - power(q)), q) for q in want
                if q not in closed and count(q) < STACK and want[q] - power(q) > LACK]
        if not rows:
            break
        q = max(rows)[1]
        ready = [u for u in idle() if org(u) >= READY]
        if not call(q, FAR_H, ready) and not (q in keep and q in danger and call(
                q, CLOSE_H, [u for u, p in post.items() if stands(u) and org(u) >= READY and p not in keep and points.get(p, 0) < 1])):
            closed.add(q)

    out = []
    for u, q in post.items():
        if u in busy:
            continue
        x, way = g.units[u], route(u)
        busy.add(u)
        if u in g.defending or way[-1:] == [q]:
            continue
        if x["province_id"] == q:
            if way:
                out.append({"type": "cancel", "unit_id": u, "reason": f"规则：守线，留在 {q}"})
        elif g.way(x["province_id"], q):
            sent[str(u)] = q
            out.append({"type": "move", "unit_id": u, "target": q, "way": g.way(x["province_id"], q),
                        "reason": f"规则：守线，去{'守大城市' if q in keep else '补'} {q}"})
    for u in free():
        if route(u):  # on its way to where nobody is needed any more
            busy.add(u)
            out.append({"type": "cancel", "unit_id": u, "reason": "规则：守线，原来要去的地方不缺人，停下休整"})
    empty = [q for q in first if danger[q][0] and not count(q)]
    return out, {"line": len(danger), "empty": empty, "second": second, "core": {q: count(q) for q in keep},
                 "posts": dict(post), "free": len(free())}


def core(doc: dict, points: dict[int, float]) -> list[int]:
    """Our most valuable cities, the first ones that together are worth CORE times what we must keep not to surrender."""
    s = (doc.get("_ext") or {}).get("own_surrender") or {}
    if not s.get("total_units") or not s.get("surrender_limit_pct"):
        return []
    left, out = CORE * s["total_units"] * (1 - s["surrender_limit_pct"] / 100), []
    for q in sorted(points, key=lambda q: (-points[q], q)):
        if left <= 0:
            break
        out.append(q)
        left -= 10 * points[q] + 1
    return out


def _cities(g, world, hd: dict) -> dict[int, float]:
    """Victory points of the cities on the ground our divisions can walk to."""
    read = getattr(world, "victory_points", None) or (lambda p: hd["worth"].get(p, 0))
    seen = {p for p in [*g.at, *hd["border"]] if g.mine(p)}
    todo = list(seen)
    while todo and len(seen) < home.GROUND_MAX:
        for n in mg.land_neighbours(todo.pop()):
            if n not in seen and g.mine(n):
                seen.add(n)
                todo.append(n)
    return {p: v for p in seen for v in [read(p) or 0] if v}


def _load(g, danger: dict) -> dict[int, float]:
    """His divisions each of these provinces has to expect: every stack counts for the provinces it stands next to,
    in equal shares, those attacking already in full."""
    faces: dict[int, list[int]] = {}
    for q in danger:
        for x in g.stacks(q):
            faces.setdefault(x, []).append(q)
    load = {q: float(g.attackers.get(q, 0)) for q in danger}
    for x, qs in faces.items():
        for q in qs:
            load[q] += g.seen[x] / len(qs)
    return load
