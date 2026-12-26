"""The weaker side holds its line: every division has a post and stays there.

Two games as Poland (rules, 1939-12-25, 28 days) held less ground than the game's own AI. More than half of our
provinces next to the enemy stood empty, 48 and 73 % of what we lost he simply walked into, and six of ten divisions
were on the march at any time: guards (12 % of the divisions at most), relief for provinces under attack from five
days away, and the plan's own line. The game's own Poland hardly moved a division in the first days.

So, while all of ours are clearly weaker than all of them (state["weaker"], staff.outnumbered), nobody draws fronts
(doctrine.py) and this module gives each division its post:
  1. every province of ours he could walk into has one division,
  2. then the provinces he would stand next to if one under heavy attack fell,
  3. then the provinces that face most of his divisions get more, up to STACK.
Who stands on a post stays; gaps are filled from behind the line, or from a province that has more than it needs.
Whoever has no post is free for the other modules (focus.py attacks only at good odds then).
"""
from __future__ import annotations

import home
import map_geometry as mg

STACK = 3          # divisions a province gets at most
NEAR_H = 72.0      # hours' march a division comes from to an empty post ...
FAR_H = 144.0      # ... and to strengthen one (from behind the line only)
REST_ORG = 25      # behind the line a division with less organisation rests; an empty post is worth TIRED_H more hours
TIRED_H = 24.0
FALLING = 25       # organisation a defender has left in a battle that will soon be lost ...
FALLING_ODDS = 2.0 # ... or so many attackers for each defender


def orders(doc: dict, state: dict, busy: set, world=None) -> tuple[list[dict], dict]:
    """(orders in decide_llm's format, a report). `busy` gets every division with a post."""
    hd = doc.get("_home") or home.survey(doc, world)
    g = home._Ground(doc, world, hd)
    ours = [b["province_id"] for b in (doc.get("_ext") or {}).get("own_border") or [] if not b.get("friendly_controller")]
    danger = {q: d for q in dict.fromkeys([*hd["border"], *ours]) for d in [g.danger(q)] if any(d)}
    load = _load(g, danger)
    org = lambda u: g.units[u].get("organization") or 0  # noqa: E731
    next_to = lambda q: [n for n in mg.land_neighbours(q) if g.mine(n) and n not in danger]  # noqa: E731

    behind: dict[int, float] = {}  # provinces he would stand next to if the one in front of them fell
    for q, n in g.attackers.items():
        us = [u for u, p in g.defending.items() if p == q]
        if q in danger and us and (n >= FALLING_ODDS * len(us) or sum(map(org, us)) / len(us) < FALLING):
            for p in next_to(q):
                behind[p] = max(behind.get(p, 0.0), load[q])
    worth = hd["worth"]
    first = sorted(danger, key=lambda q: (danger[q][0] == 0, -worth.get(q, 0), -load[q], q))
    second = sorted(behind, key=lambda q: (-behind[q], q))
    need = {q: 1 for q in [*first, *second][:len(g.units)]}
    for _ in range(len(g.units) - len(need)):
        q = max((q for q in need if need[q] < STACK and load.get(q, 0) > need[q]), key=lambda q: (load[q] / need[q], q), default=None)
        if q is None:
            break
        need[q] += 1

    # who stays: those in a battle, those who stand where they are needed, those on their way to where they are needed
    post: dict[int, int] = {}
    count = lambda q: sum(1 for p in post.values() if p == q)  # noqa: E731
    for u, q in g.defending.items():
        post[u] = q
    route = lambda u: home._route(g.units[u])  # noqa: E731
    for q in need:
        for u in sorted((u for u in g.at.get(q, []) if u not in post and u not in busy), key=lambda u: (bool(route(u)), -org(u), u)):
            if count(q) < need[q]:
                post[u] = q
    marching = [(home._hours(g.units[u], route(u)), u) for u in g.units if u not in post and u not in busy and route(u)]
    for _, u in sorted(marching):
        q = route(u)[-1]
        if q in need and count(q) < need[q] and all(g.mine(p) for p in route(u)):
            post[u] = q

    def call(q: int, hours: float, pool: list[int], extra) -> None:
        rows = []
        for p, (d, _, _) in g.around([q], hours).items():
            for u in g.at.get(p, []):
                h = d / home.march_speed(g.units[u])
                if u in pool and h <= hours:
                    rows.append((h + extra(u), u))
        if rows:
            post[min(rows)[1]] = q

    free = lambda: [u for u in g.units if u not in post and u not in busy and u not in g.attacking]  # noqa: E731
    tired = lambda u: TIRED_H * (org(u) < REST_ORG)  # noqa: E731
    for q in [*first, *second]:
        if q in need and not count(q):
            call(q, NEAR_H, free(), tired)
            if not count(q) and danger.get(q, (0,))[0]:  # nobody free: one of several who stand together elsewhere
                call(q, NEAR_H, [u for u, p in post.items() if u not in g.defending and g.units[u]["province_id"] == p and count(p) > 1], tired)
    for k in range(2, STACK + 1):
        for q in sorted((q for q in need if need[q] >= k), key=lambda q: (-load.get(q, 0), q)):
            if count(q) < k:
                call(q, FAR_H, [u for u in free() if org(u) >= REST_ORG and g.units[u]["province_id"] not in danger], tired)

    out = []
    for u, q in post.items():
        if u in busy:
            continue
        x, way = g.units[u], route(u)
        busy.add(u)
        if u in g.defending or (way and way[-1] == q):
            continue
        if x["province_id"] == q:
            if way:
                out.append({"type": "cancel", "unit_id": u, "reason": f"规则：守线，留在 {q}"})
        elif g.way(x["province_id"], q):
            out.append({"type": "move", "unit_id": u, "target": q, "way": g.way(x["province_id"], q), "reason": f"规则：守线，去补 {q}"})
    for u in free():
        if route(u):  # on its way to where nobody is needed any more
            busy.add(u)
            out.append({"type": "cancel", "unit_id": u, "reason": "规则：守线，原来要去的地方不缺人，停下休整"})
    empty = [q for q in first if q in danger and danger[q][0] and not any(p == q for p in post.values())]
    report = {"line": len(danger), "empty": empty, "second": second, "posts": {u: q for u, q in post.items()}, "free": len(free())}
    return out, report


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
