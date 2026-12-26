"""The weaker side holds its line: every division has a post and stays there.

Two games as Poland (rules, 1939-12-25, 28 days) held less ground than the game's own AI. More than half of our
provinces next to the enemy stood empty, 48 and 73 % of what we lost he simply walked into, and six of ten divisions
were on the march at any time: guards (12 % of the divisions at most), relief for provinces under attack from five
days away, and the plan's own line. The game's own Poland hardly moved a division in the first days.

So, while all of ours are clearly weaker than all of them (state["weaker"], staff.outnumbered), nobody draws fronts
(doctrine.py) and this module gives each division its post:
  1. every province of ours he could walk into has one division, and one stands behind a province about to fall; a town
     near the line has one before he stands next to it (tanks cross three provinces between two beats: a city of 10
     points was entered empty in the third, the fourth and the sixth game);
  2. the core has a garrison before he comes (not while he is far away: China had 20 divisions in cities deep in the
     country and 22 empty provinces on its line): our most valuable cities, together so much that we cannot surrender
     while we hold them (a province counts 1, a victory point 10; third game: 64 provinces left, the most of all three,
     and yet beaten after 49 days, the game's own Poland after 55: Warsaw and the second city had nobody in them until
     beaten divisions fell back on them);
  3. the rest goes where he is strongest for what it is worth, a tired division counting for less than one;
  4. nobody sits in the reserve of a battle for nothing. There a division neither fights nor rests: in the fifth game
     organisation 12 was still 12 two weeks later, a quarter of all division-days went by like that, and Warsaw had 25
     divisions while the towns around it stood empty. Out of the battle a tired division regains 6 a day. So the tired
     leave the reserve for a quiet province, and the fresh ones beyond what the place needs go where one is missing.
     (Out of a battle the game takes no order for more than one province: 18 of 18 refused, 6 of 6 single steps taken.
     So such a march goes to the next province first and on from there.)
  5. whoever is left strengthens the posts he threatens most, before he attacks: who stands there when a battle begins
     is in its front line at once. Help sent to battles that had begun (fifth to seventh game as China: 40 to 60
     divisions each) cost a quarter more organisation and held no more: half of them came too late, and 181 to 185
     provinces were left after six weeks instead of 191;
  6. what he took from us and left empty is taken back by a neighbour that can be spared (the game's own China lost 47
     provinces in six weeks and took 21 back; ours lost 54 and took one). The way there takes some days: who is on it
     goes on while nobody comes to meet him (called off at every second beat, 129 such orders took no province at all).
     A city he left empty is worth more than the post next to it (fourth game as China: one of 10 points stood empty for
     two weeks next to a single division of ours, the game's own China took it), and if nobody is there, one is sent.
  7. a march that runs into him is no attack: where the province ahead fell, or somebody came into the empty one, the
     game turns the march into an attack. It is called off (eighth game as China: five divisions on their way to other
     posts attacked one of his for three weeks, lost 181 points of organisation and took 12; one in six of all lost).
  8. nobody rests where he may be cut off tomorrow. The heart of our ground is what stays together even if he takes every
     province he stands next to. Beyond it a post has one division, and who has none there leaves while there is a way
     (seventh game as Poland: twelve beaten divisions fell back into the same province, eight of them had nothing to do
     for three days while its neighbours fell one by one; eleven were destroyed on one day, a sixth of the army).
Marches lead over the ground of our allies as well (China: 11 rested divisions stood on it and were never used).
Who stands on a post stays, and who was sent to one gets there (the third city was lost without a single division: the
one on its way was called off for another at every beat). Whoever has no post is free for the other modules.
"""
from __future__ import annotations

import home
import map_geometry as mg

STACK = 5           # divisions a province gets at most: more do not fit into the front line of a battle
SHARE = 0.75        # fresh divisions a province should have for each of his it has to expect ...
CITY_POINTS = 20.0  # ... twice as many in a city with so many victory points
GARRISON = 3.0      # fresh divisions in a city of the core before he stands next to it; in the first of them, if it is a big one, STACK
TOWN, AHEAD = 5.0, 3  # victory points of a town that has a division before he comes, and how many provinces ahead
CORE = 1.25         # what the core is worth, in terms of what we must not lose
CORE_AHEAD = 8      # provinces between him and a city of the core from which on it has its garrison
CORE_PART = 0.125   # of our divisions at most stand in the core while he is away from it (8 of 64 in Poland)
FRESH = 50.0        # organisation of a division that counts in full
LACK = 0.4          # a province that lacks less than this gets nobody
READY = 35          # organisation from which on a division behind the line is sent to strengthen a post; before it rests
SWAP_H = 12.0       # a division that stands on a post worth less goes to an empty one if it is so much nearer than others
CLOSE_H = 48.0      # hours' march from which those on posts worth nothing come to a city of the core he stands next to
SPARE_H = 144.0     # hours' march from which one of several who stand together comes to an empty post that nobody else can fill
NEAR_H = 72.0       # hours' march a division comes from to an empty post ...
FAR_H = 480.0       # ... and to strengthen one, or to one that nobody nearer can fill: only who has nothing else to do, so
                    # no way is too long (China: 64 provinces on the line, the free divisions 150 to 200 hours behind it)
REST_ORG, TIRED_H = 25, 24.0  # a division with less organisation goes to an empty post as if it were so much farther away
LEAVE_H = 120.0     # hours' march to the heart of our ground, for one who has nothing to do and may be cut off
REST_H = 36.0       # hours' march to a quiet province, for a tired division in the reserve of a battle ...
CAMP = 3            # ... where at most so many rest
RING = 2            # neighbours left to a province under attack at which its reserve leaves, however crowded they are
FALLING = 25        # organisation a defender has left in a battle that will soon be lost ...
FALLING_ODDS = 2.0  # ... or so many attackers for each defender


def orders(doc: dict, state: dict, busy: set, world=None) -> tuple[list[dict], dict]:
    """(orders in decide_llm's format, a report). `busy` gets every division with a post. state["hold"]: division ->
    [where it is on its way to, the province its last order took it to]."""
    hd = doc.get("_home") or home.survey(doc, world)
    g = home._Ground(doc, world, hd)
    rows = (doc.get("_ext") or {}).get("own_border") or []
    g.allies = ({b["friendly_controller"] for b in rows if b.get("friendly_controller")}
                | {g.control(p) for p in g.at if g.control and p not in hd["ground"]}) - {g.me, None}
    ours = [b["province_id"] for b in rows if not b.get("friendly_controller")]
    danger = {q: d for q in dict.fromkeys([*hd["border"], *ours]) if not mg.is_lake(q) for d in [g.danger(q)] if any(d)}
    load = _load(g, danger)
    points = _cities(g, world, hd)
    near = _around(g, danger, AHEAD)
    reach = _around(g, danger, CORE_AHEAD)
    keep = [q for q in core(doc, points) if q in reach][:max(1, int(CORE_PART * len(g.units) / GARRISON))]
    org = lambda u: g.units[u].get("organization") or 0  # noqa: E731
    route = lambda u: home._route(g.units[u])  # noqa: E731

    reserves = ((doc.get("_ext") or {}).get("combat_reserves") or {}).values()
    wait = {u for r in reserves for u in r.get("defender") or [] if u in g.defending}
    behind: dict[int, float] = {}  # provinces he would stand next to if the one in front of them fell
    falling = set()
    for q, n in g.attackers.items():
        us = [u for u, p in g.defending.items() if p == q]
        if q in danger and us and (n >= FALLING_ODDS * len(us) or sum(map(org, us)) / len(us) < FALLING):
            falling.add(q)
            for p in mg.land_neighbours(q):
                if g.mine(p) and p not in danger:
                    behind[p] = max(behind.get(p, 0.0), load[q])
    towns = [q for q, v in points.items() if v >= TOWN and q in near and q not in danger and q not in keep]
    worth = {q: points.get(q, 0) for q in {*danger, *behind, *keep, *towns}}
    for q in keep:  # who holds the provinces around a city keeps him from attacking it from all sides
        for n in mg.land_neighbours(q):
            if n in worth:
                worth[n] = max(worth[n], points[q] / 3)
    first = sorted(danger, key=lambda q: (danger[q][0] == 0, -worth[q], -load[q], q))
    second = sorted(set(behind) - set(towns), key=lambda q: (-worth[q], -behind[q], q))
    touch = [q for q in first if danger[q][0]]
    line = [*touch, *sorted(towns, key=lambda q: (-worth[q], q)), *first[len(touch):], *second]
    urgent = {q: k for k, q in enumerate(line)}
    want = {q: 1.0 for q in [*second, *towns]}
    want.update({q: min(STACK, max(1.0, SHARE * load[q] * (1 + points.get(q, 0) / CITY_POINTS))) for q in danger})
    want.update({q: 1.0 for q in falling if not points.get(q)})  # who comes now waits in the reserve until it is lost
    heart = _heart(g, danger, points)
    apart = lambda p: bool(heart) and p not in heart and not any(n in heart for n in mg.land_neighbours(p))  # noqa: E731
    want.update({q: min(v, 1.0) for q, v in want.items() if points.get(q, 0) < TOWN and apart(q)})
    want.update({q: max(want.get(q, 0.0), STACK if not k and points[q] >= CITY_POINTS else GARRISON) for k, q in enumerate(keep)})

    # who has a post: those in the front line of a battle, those on their way to a post (or to rest), and the freshest of
    # those who stand on one, as many as it needs; the tired in the reserve of a battle are not among them
    sent = state.setdefault("hold", {})
    ran = {u for u, x in g.attacking.items() if u not in busy and (
        len(route(u)) > 1 or str(u) in sent or (state.get("hold_back") or {}).get(str(u)) == x)}
    post: dict[int, int] = {u: q for u, q in g.defending.items() if u not in wait}
    for k, (q, n) in list(sent.items()):
        u = int(k)
        way = route(u) if u in g.units else []
        if (u in g.units and u not in post and u not in busy
                and (way[-1:] == [n] and all(g.passable(p) for p in way)
                     or not way and n != q and g.units[u]["province_id"] == n and g.way(n, q))):
            post[u] = q
        else:
            sent.pop(k)
    count = lambda q: sum(1 for p in post.values() if p == q)  # noqa: E731
    fresh = lambda q: sum(1 for u, p in post.items() if p == q and org(u) >= REST_ORG)  # noqa: E731
    power = lambda q: sum(min(1.0, org(u) / FRESH) for u, p in post.items() if p == q)  # noqa: E731
    for q in want:
        use = min(2.0 * STACK, SHARE * load.get(q, 0.0) * (1 + points.get(q, 0) / CITY_POINTS)) if q in keep else 0.0
        for u in sorted(g.at.get(q, []), key=lambda u: (-org(u), u)):
            if u not in post and u not in busy and power(q) < max(want[q], use) and not (u in wait and org(u) < REST_ORG):
                post[u] = q
    back: dict[int, int] = {}  # empty provinces of ours in his hands -> who steps in
    free = lambda: [u for u in g.units if u not in post and u not in busy and u not in g.attacking and u not in back.values()]  # noqa: E731
    idle = lambda: [u for u in free() if not route(u)]  # noqa: E731  (one on the march has to be stopped first)
    stands = lambda u: u not in g.defending and str(u) not in sent and not route(u) and g.units[u]["province_id"] == post.get(u)  # noqa: E731

    def call(q: int, hours: float, pool: list[int], more=()) -> bool:
        """The nearest of `pool`, or of `more` (they stand on other posts) if that one is SWAP_H nearer."""
        rows = []
        for p, (d, _, n) in g.around([q], hours).items():
            for u in g.at.get(p, []):
                h = d / home.march_speed(g.units[u])
                if h <= hours and (u in pool or u in more) and not (u in wait and n != q and n in g.attackers):
                    rows.append((h + TIRED_H * (org(u) < REST_ORG) + SWAP_H * (u not in pool), u))
        if rows:
            post[min(rows)[1]] = q
        return bool(rows)

    def fill(k: int, q: int) -> None:
        if not count(q):
            # one of several who stand together elsewhere, or he from the post next door that is worth less: that one is
            # filled in its turn. The garrisons of the core stay (fourth game: Warsaw's went to the front one by one)
            more = [u for u, p in post.items() if stands(u) and p not in keep
                    and (count(p) > 1 or worth[p] < worth[q] and urgent.get(p, -1) > k)]
            call(q, NEAR_H, idle(), more if k < len(touch) + len(towns) else ())
    front = len(touch) + len(towns)
    for k, q in enumerate(line):
        fill(k, q)
    for q in touch:  # before any post gets a second one: whoever is free, from however far
        if not count(q) and not call(q, FAR_H, [u for u in idle() if org(u) >= READY]):
            call(q, SPARE_H, [u for u, p in post.items() if stands(u) and p not in keep and count(p) > 1])
    faced = lambda q: danger.get(q, (0,))[0] > 0  # noqa: E731  (a division of his stands next to it)
    prize = getattr(world, "victory_points", None) or (lambda p: hd["worth"].get(p, 0))
    bare = {x: prize(x) or 0 for x in hd["ground"] if not g.seen.get(x) and not g.further.get(x) and g.owner and g.owner(x) == g.me
            and x not in g.attacking.values() and any(g.mine(q) for q in mg.land_neighbours(x))}

    def step_in(x: int) -> bool:
        """Who goes into this empty province: one with nothing to do, one of several on his post, one next to whom nobody of
        the enemy stands; into a city also the only one, from a post that is worth less."""
        def spare(u: int, q: int) -> bool:
            if (u in busy or u in g.defending or u in g.attacking or str(u) in sent or route(u) not in ([], [x])
                    or u in back.values() or org(u) < READY):
                return False
            left = count(q) - sum(1 for y in back.values() if post.get(y) == q)
            return u not in post or post[u] == q and not (q in keep and left <= GARRISON) and (
                left > faced(q) or bare[x] >= TOWN and worth.get(q, 0) < bare[x])
        rows = [(route(u) != [x], u in post, faced(q), -org(u), u)
                for q in mg.land_neighbours(x) for u in g.at.get(q, []) if spare(u, q)]
        if rows:
            back[x] = min(rows)[-1]
        return bool(rows)

    for x in sorted((x for x, v in bare.items() if v >= TOWN), key=lambda x: (-bare[x], x)):
        beside = [q for q in mg.land_neighbours(x) if g.mine(q)]
        if not step_in(x) and not any(p in beside and g.units[u]["province_id"] != p for u, p in post.items()):
            any(call(q, FAR_H, [u for u in idle() if org(u) >= READY]) for q in sorted(beside, key=lambda q: (faced(q), q)))
    value = lambda q: (1 + worth[q] / 5) * (want[q] - power(q))  # noqa: E731
    closed: set[int] = set()
    while True:
        rows = [(value(q), q) for q in want
                if q not in closed and fresh(q) < STACK and want[q] - power(q) > LACK]
        if not rows:
            break
        q = max(rows)[1]
        ready = [u for u in idle() if org(u) >= READY]
        if not call(q, FAR_H, ready) and not (q in keep and q in danger and call(
                q, CLOSE_H, [u for u, p in post.items() if stands(u) and org(u) >= READY and p not in keep and points.get(p, 0) < 1])):
            closed.add(q)

    out = []
    for x in sorted(bare, key=lambda x: (-bare[x], x)):
        if x not in back:
            step_in(x)
    for u in sorted(ran):
        busy.add(u)
        out.append({"type": "cancel", "unit_id": u, "reason": f"规则：守线，{g.attacking[u]} 已经有敌军，行军变成了进攻，停下"})
    state["hold_back"] = {str(u): x for x, u in back.items()}
    for x, u in back.items():
        busy.add(u)
        if route(u) != [x]:
            out.append({"type": "attack", "unit_id": u, "target": x, "reason": f"规则：守线，{x} 是空的，夺回来"})

    def march(u: int, q: int, why: str) -> None:
        way = g.way(g.units[u]["province_id"], q)
        if u in g.defending:
            way = way[:1]
        if way:
            sent[str(u)] = [q, way[-1]]
            out.append({"type": "move", "unit_id": u, "target": way[-1], "way": way, "reason": f"规则：守线，{why}"})

    for u, q in post.items():
        if u in busy or u in g.attacking:  # an attack somebody ordered is his (focus.py)
            continue
        x, way = g.units[u], route(u)
        busy.add(u)
        if g.defending.get(u) == q or way and way[-1] in (q, sent.get(str(u), [q, q])[1]):
            continue
        if x["province_id"] != q:
            march(u, q, f"去{'守大城市' if q in keep else '加强' if q in want and g.at.get(q) else '补' if q in want else '休整'} {q}")
        elif way:
            out.append({"type": "cancel", "unit_id": u, "reason": f"规则：守线，留在 {q}"})
    camp: dict[int, int] = {}

    def leave(x: int) -> int | None:
        """The nearest province in the heart of our ground that one in x can still walk to."""
        rows = sorted((d, p) for p, (d, _, _) in g.around([x], LEAVE_H).items() if p in heart and _own(g, world, p)
                      and len(g.at.get(p, [])) + camp.get(p, 0) < CAMP)
        return next((p for _, p in rows if (g.way(x, p) or [x])[0] not in {x, *g.attackers}), None)

    for u in sorted(free(), key=org):
        x = g.units[u]["province_id"]
        if u in wait:
            room = CAMP if sum(g.mine(n) and n not in g.attackers for n in mg.land_neighbours(x)) > RING else len(g.units)
            # the nearest quiet province; surrounded, one that he does not attack yet
            rows = sorted((apart(p), p in danger, p in behind, d, p) for p, (d, _, _) in g.around([x], REST_H).items()
                          if p != x and p not in g.attackers and _own(g, world, p) and len(g.at.get(p, [])) + camp.get(p, 0) < room)
            p = next((p for *_, p in rows if (g.way(x, p) or [x])[0] not in {x, *g.attackers}), None)
            if p is not None:
                camp[p] = camp.get(p, 0) + 1
                march(u, p, f"在 {x} 的预备队里干等，撤到 {p} 休整")
            busy.add(u)
        elif apart(x) and (out_of := leave(x)) is not None:
            camp[out_of] = camp.get(out_of, 0) + 1
            busy.add(u)
            march(u, out_of, f"{x} 快被包围了，撤到 {out_of} 休整")
        elif route(u):  # on its way to where nobody is needed any more
            busy.add(u)
            out.append({"type": "cancel", "unit_id": u, "reason": "规则：守线，原来要去的地方不缺人，停下休整"})
    empty = [q for q in first if danger[q][0] and not count(q)]
    return out, {"line": len(danger), "empty": empty, "second": second, "core": {q: count(q) for q in keep},
                 "towns": {q: count(q) for q in towns},
                 "posts": dict(post), "free": len(free()), "waited": len(wait), "rest": sum(camp.values()),
                 "back": back}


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


def _around(g, start, steps: int) -> set[int]:
    """These provinces and all of ours up to so many further on."""
    out = edge = set(start)
    for _ in range(steps):
        edge = {n for q in edge for n in mg.land_neighbours(q) if n not in out and g.mine(n)}
        out = out | edge
    return out


def _heart(g, danger: dict, points: dict[int, float]) -> set[int]:
    """The part of the ground we can walk on that is worth most (a province 1, a victory point 10) among those that stay in
    one piece if he takes every province a division of his stands next to."""
    shut = {q for q, d in danger.items() if d[0]} | set(g.attackers)
    left = {p for p in {*g.at, *points, *(n for q in shut for n in mg.land_neighbours(q))} if p not in shut and g.passable(p)}
    best, most = set(), 0.0
    while left:
        part, todo = set(), [left.pop()]
        while todo:
            p = todo.pop()
            if p not in part:
                part.add(p)
                todo += [n for n in mg.land_neighbours(p) if n not in part and n not in shut and g.passable(n)]
        left -= part
        value = sum(1 + 10 * points.get(p, 0) for p in part if g.mine(p))
        if value > most:
            best, most = part, value
    return best


def _own(g, world, p: int) -> bool:
    """Ours, and not the ground of an ally where a division of ours stands: nobody can be sent there, and losing it does
    not count for our surrender (China took a city of Guangxi for one of its core)."""
    return all(read is None or read(p) == g.me for read in (getattr(world, "controller_tag", None), getattr(world, "owner_tag", None)))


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
    return {p: v for p in seen for v in [read(p) or 0] if v and _own(g, world, p)}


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
