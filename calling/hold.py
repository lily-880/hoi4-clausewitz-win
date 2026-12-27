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
     Once no way leads out that he does not attack, the defenders leave as well, except the most worn-out one (eighth game:
     14 of 17 divisions lost in seven weeks were destroyed in three cities that had been cut off, eight in the second city
     alone), but not a city without which we would surrender. Nor sooner: a city left while two ways were still open gave
     him the whole flank two weeks earlier (twelfth game).
  9. a side far weaker holds a few cities to the last, from the first day and with big divisions: those that are cheapest to
     hold and together keep it alive (core). The capital, which costs most, is filled up while its neighbours fall.
 10. the command power of our generals goes into the ability to hold to the last (stand): from the first attacks on for those in
     the line who are hit hardest and can bear it for a week, and for the garrisons of these cities once they are tired. Poland
     held 67 to 86 days without it (ten games), 95 with it in the cities only, 82 and 120 in the line as well. Used for too few
     cities with too many divisions in them (48 days), or where five of his stood against one of ours (80), it did not help.
Marches lead over the ground of our allies as well (China: 11 rested divisions stood on it and were never used).
Who stands on a post stays, and who was sent to one gets there (the third city was lost without a single division: the
one on its way was called off for another at every beat). Whoever has no post is free for the other modules.
"""
from __future__ import annotations

from collections import Counter, defaultdict

import home
import map_geometry as mg

STACK = 5           # divisions a province gets at most: more do not fit into the front line of a battle
SHARE = 0.75        # fresh divisions a province should have for each of his it has to expect ...
CITY_POINTS = 20.0  # ... twice as many in a city with so many victory points
GARRISON = 3.0      # fresh divisions in a city of the core before he stands next to it; in the first of them, if it is a big one, STACK
TOWN, AHEAD = 5.0, 3  # victory points of a town that has a division before he comes, and how many provinces ahead
CORE = 1.25         # what the core is worth, in terms of what we must not lose
VITAL = 1.15        # ... and that of a side far weaker, which holds these cities to the last (the provinces around them come on top)
CORE_WORTH = 10.0   # victory points a city of that core counts for at least: with it we lose the war
CORE_LEAST, CORE_MANY = 3.0, 12  # victory points of the cities to choose it from, and how many: those that cost least for what they are worth
SMALL_H = 240.0     # hours' march a big division may be farther away than one of no size, to be the one that goes there ...
WORN_H = 2.0        # ... and a fresh one, for each point of organisation it has more
FORT, FIRST = 4.0, 4.0  # divisions such a city needs for what its siege costs (siege), the capital and the others: 5 for a port
                    # with three neighbours, 12 for the capital. The ability of their general (stand) makes few enough: with eight
                    # in the second city and as many in a spare one, 29 of 64 stood in the cities on September 4, he was in front
                    # of the capital twelve days earlier, and it fell after 48 days (20th game as Poland)
SMALL = 0.5         # ... who is smaller than this part of our usual division does not go there: in a town he loses twice as much
                    # organisation as a big one and costs the attacker nothing
FORT_PART = 0.125   # ... but not more than this share of all our divisions, if FIRST times the cost is not more. The capital
                    # needs 12 when he comes near, and the second city as well: there he attacks with all he has once the rest is
                    # gone. They have STACK until he is one province away
EDGE, EACH = 2.0, 1.5  # what a city costs more, when we choose, that he is so near already: he besieges it at once; and what
                    # each costs besides: two small towns have both to be held, one that is worth as much is better
FEED, FILL = 18.0, 0.5  # divisions the capital can feed once it is cut off (25 got a fifth of their supply, 18 all of it), and the
                    # share of its neighbours he has taken from which on it is filled up, FEED times that share
# Once nobody can rest out there any more (CAMP), all go into these cities. In the last weeks of three games 40 to 60 of the 60 to
# 76 points of organisation lost a day went on open ground around the capital, for a third as many of his; the capital lost 4 to 20
# with 14 to 50 divisions in it and took 15 to 37 from him, and he needs days to walk into what is empty
# A general can order his army to hold to the last: 0.22 command power for each battalion, and for a week it loses no organisation at
# all (but 60 % more men and equipment). Poland had 54 points and China 42 that nobody used; a division of nine battalions costs two
ABILITY, ABILITY_COST = "last_stand", 0.22
STAND_ORG = 45.0    # organisation of the front line of the garrison below which he does
LOSS, SOON = 1.5, 21.0  # ... and days the city lasts below which he does: a division that attacks a city costs us so much a day
KEEP_POINTS = 60.0  # command power left for the cities we need when another one gets it (80 is the most one can have)
LINES = ("line", "line2", "line3")  # so many armies of those in the line who use it, each for a week, whenever it is over
LINE_POINTS, LINE_KEEP = 22.0, 15.0  # at most so much at a time for each of them, and so much is left for the cities
LINE_ODDS, LINE_LEAST = 0.6, 4.0  # his divisions for each point it costs, at least (4 on 3 of ours); not for less than so many points
LINE_WEEK, LINE_PART = 21.0, 0.35  # strength each of his divisions costs a post in a week, and the part of his own that each of ours there may
                    # lose of it: one of 225 bears three. With 1 or 2 against each of ours it lost 1 % a day, with 2 or 3 4 %, with 3
                    # to 5 14 %, with more 36 %: used where he was strongest, it cost 11 divisions in four weeks (22nd game as Poland)
LINE_END, LINE_WORN, WEEK = 4.0, 0.5, 14  # ... and who has more than so many against him or less than so much of his strength left gets out; beats
LOAD_N = 10         # ... which are chosen by the divisions that attack each of them, averaged over so many beats
HALF_POINTS = 40.0  # ... and how much there has to be for SOON
CUT_OFF = 0.7       # what the garrison of a city counts for that nobody can be sent to any more, when we choose who takes them
STICK = 1.25        # ... another choice than before has to be so much better
UNEVEN, SHIFT = 1.5, 3  # a city so much stronger than another, for what their sieges cost, sends so many divisions there each beat
DETOUR_H = 48.0     # hours' march more than to the nearest of these cities that one goes to the weaker one
CORE_AHEAD = 8      # provinces between him and a city of the core from which on it has its garrison
CORE_PART = 0.125   # of our divisions at most stand in the core while he is away from it (8 of 64 in Poland) ...
LAST, LAST_PART = 2.5, 0.4  # ... and so many when it is about the last stand: we are far weaker, and all we hold is worth less
                    # than so many times what we must not lose
PRESS, PRESS_ON, PRESS_OFF = 0.5, 0.4, 0.25  # his divisions that attack for each one we have, on average over a week: as long as we
                    # do not know better, and from where to where we prepare the last stand. Poland had 0.37 to 0.70 all the time,
                    # China 0.19 to 0.30: with half of the enemy's strength it lost three provinces a week, and when it was called
                    # far weaker (12th game) 22 divisions left the line for towns he was nowhere near
PRESS_N = 14        # beats of that week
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
DOOR_DAYS = 2.0     # days the last way out of a province, through a battle, will be open when its defenders leave, for each of
                    # them: a march takes one or two, the estimate is rough, and the more there are the more is lost
WEAR = 3.0          # organisation a day one of his takes from the front line of a post on open ground (each beyond two for one
                    # of ours counts three times: more attacks than it can parry)
GROUND = {"plains": 1.0, "hills": 0.95, "forest": 0.85, "marsh": 0.7, "jungle": 0.7, "desert": 0.6, "urban": 0.55, "mountain": 0.45}
RIVER = (1.0, 0.65, 0.35)  # ... and what is left of that behind no river, a small, a large one
FALLING = 25        # organisation a defender has left in a battle that will soon be lost ...
FALLING_ODDS = 2.0  # ... or so many attackers for each defender


def orders(doc: dict, state: dict, busy: set, world=None) -> tuple[list[dict], dict]:
    """(orders in decide_llm's format, a report). `busy` gets every division with a post. state["hold"]: division ->
    [where it is on its way to, the province its last order took it to]."""
    hd = doc.get("_home") or home.survey(doc, world)
    g = home._Ground(doc, world, hd)
    # who marches into a battle next door is in it before he gets there, and shows no route any more: sent there again, the game
    # does nothing (thirteenth game as Poland: three such orders in one beat ended the campaign)
    busy |= {u for u, q in g.defending.items() if g.units[u]["province_id"] != q}
    rows = (doc.get("_ext") or {}).get("own_border") or []
    g.allies = ({b["friendly_controller"] for b in rows if b.get("friendly_controller")}
                | {g.control(p) for p in g.at if g.control and p not in hd["ground"]}) - {g.me, None}
    ours = [b["province_id"] for b in rows if not b.get("friendly_controller")]
    danger = {q: d for q in dict.fromkeys([*hd["border"], *ours]) if not mg.is_lake(q) for d in [g.danger(q)] if any(d)}
    load = _load(g, danger)
    prize = getattr(world, "victory_points", None) or (lambda p: hd["worth"].get(p, 0))
    land = _land(g, hd)
    points = {p: v for p in land for v in [prize(p) or 0] if v and _own(g, world, p)}
    near = _around(g, danger, AHEAD)
    reach = _around(g, danger, CORE_AHEAD)
    org = lambda u: g.units[u].get("organization") or 0  # noqa: E731
    must, held, far = _must(doc), _held(doc), _pressed(g, state)
    late = far and held < LAST * must
    heart = _heart(g, danger, points)
    ways = _open(g, heart)  # all we can reach from there without passing a province under attack
    # a city nobody gets to any more counts for the last stand only with a garrison in it
    holds = lambda q: any(n in ways for n in (q, *mg.land_neighbours(q))) or len(g.at.get(q, [])) >= GARRISON  # noqa: E731
    known = {q: v for q, v in points.items() if not far or v >= CORE_LEAST and holds(q)}
    # they stay the ones we chose, once their garrison is in or on its way: with another choice for every battle on the way
    # there, who had got into the city was sent on to the next one (14th game)
    chosen = []
    for q in state.get("forts") or [] if far else []:
        there, way = len(g.at.get(q, [])), sum(1 for p, _ in (state.get("hold") or {}).values() if p == q)
        reached = any(n in ways for n in (q, *mg.land_neighbours(q)))
        if q in points and (there and not reached or there + way >= GARRISON and (there or reached)):
            chosen.append(q)
    edge = _around(g, danger, 1)
    keep = [q for q in core(doc, {**known, **{q: points[q] for q in chosen}}, far, chosen, edge) if q in reach]
    keep = keep[:max(1, int((LAST_PART if far else CORE_PART) * len(g.units) / GARRISON))]
    forts = keep if far else []
    state["must"], state["worth"] = must, {str(q): 10 * points[q] + 1 for q in forts}
    state["forts"] = list(forts)
    size = lambda u: (g.units[u].get("strength") or {}).get("current") or 0  # noqa: E731
    usual = sorted(map(size, g.units))[len(g.units) // 2] if g.units else 0
    # In a city a brigade of cavalry or of the border guard loses two and a half times as much as a division of infantry, and
    # does him no harm at all (1/13 as much): there it counts for its size. On open ground it holds two thirds as long
    big = lambda u, q: min(1.0, size(u) / usual) if far and usual and q in keep else 1.0  # noqa: E731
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
    worth.update({q: max(points[q], CORE_WORTH * far) for q in keep})
    for q in keep:  # who holds the provinces around a city keeps him from attacking it from all sides
        for n in mg.land_neighbours(q):
            if n in worth:
                worth[n] = max(worth[n], worth[q] / 3)
    first = sorted(danger, key=lambda q: (danger[q][0] == 0, -worth[q], -load[q], q))
    second = sorted(set(behind) - set(towns), key=lambda q: (-worth[q], -behind[q], q))
    touch = [q for q in first if danger[q][0]]
    line = [*touch, *sorted(towns, key=lambda q: (-worth[q], q)), *first[len(touch):], *second]
    urgent = {q: k for k, q in enumerate(line)}
    want = {q: 1.0 for q in [*second, *towns]}
    want.update({q: min(STACK, max(1.0, SHARE * load[q] * (1 + (worth[q] if q in keep else points.get(q, 0)) / CITY_POINTS))) for q in danger})
    want.update({q: 1.0 for q in falling if not points.get(q)})  # who comes now waits in the reserve until it is lost
    apart = lambda p: bool(heart) and p not in heart and not any(n in heart for n in mg.land_neighbours(p))  # noqa: E731
    want.update({q: min(v, 1.0) for q, v in want.items() if points.get(q, 0) < TOWN and apart(q)})
    want.update({q: max(want.get(q, 0.0), STACK if not k and points[q] >= CITY_POINTS else GARRISON) for k, q in enumerate(keep)})
    # What the whole country loses in a day (90 points of organisation) lasts four days and more in these cities
    for k, q in enumerate(forts):
        full = max(min(FORT_PART * len(g.units), FORT * siege(q)), min(FEED, FIRST * siege(q)))
        # the spare one is part of the line until another falls: with eight divisions in it from the first day (18th game) 30 of 64
        # stood in three cities, fresh and idle, 13 to 18 provinces of the line were empty, and 35 more were lost by September 4
        spare = k > 0 and sum(10 * points[p] + 1 for p in forts[:k]) >= VITAL * must
        want[q] = GARRISON if spare else max(GARRISON, full if q in edge else min(STACK, full))
    # The last battle is the one for the capital: who is not in it when it is cut off is lost for it, and who comes late waits
    # in its reserve (15th game: ten divisions were destroyed there on day 68, seven of them never got into the front line;
    # thirty others were still scattered over the country)
    siege_near = forts[:1] if forts and _lost(g, forts[0]) >= FILL else []
    want.update({q: max(want[q], FEED * _lost(g, q)) for q in siege_near})
    # what is cut off, or will be soon: no way leads from it to the heart that he does not attack, and the last one through a
    # battle will not be open for long
    fronts = defaultdict(list)
    for u, q in g.defending.items():
        if u not in wait:
            fronts[q].append(u)
    door = lambda q: max((_lasts(g, n, fronts[n]) for n in mg.land_neighbours(q) if n in g.attackers and g.mine(n)  # noqa: E731
                          and any(m in ways for m in mg.land_neighbours(n))), default=0.0)
    cut = {q for q in {*g.at} if apart(q) and not any(n in ways for n in mg.land_neighbours(q)) and door(q) < DOOR_DAYS * len(g.at[q])
           and not (far and q in keep) and held - 10 * points.get(q, 0) > VITAL * must}
    want.update({q: 1.0 for q in cut if q in want})
    quiet = sum(1 for p in ways if g.mine(p) and p not in danger and p not in g.attackers and p not in keep)
    state["rear"] = sorted(p for p in ways if g.mine(p) and p not in hd["border"] and p not in g.attackers)  # ground behind the line (stand)
    state["ways"] = sorted(ways)
    outside = sum(1 for x in g.units.values() if x["province_id"] not in keep)
    over = bool(late and forts and CAMP * quiet < (2 * outside if state.get("over") else outside / 2))
    state["over"] = over
    if over:
        line, touch, towns, second = ([q for q in qs if q in keep] for qs in (line, touch, towns, second))
        want, cut = {q: v for q, v in want.items() if q in keep}, set()

    # who has a post: those in the front line of a battle, those on their way to a post (or to rest), and the freshest of
    # those who stand on one, as many as it needs; the tired in the reserve of a battle are not among them
    sent = state.setdefault("hold", {})
    ran = {u for u, x in g.attacking.items() if u not in busy and (
        len(route(u)) > 1 or str(u) in sent or (state.get("hold_back") or {}).get(str(u)) == x)}
    post: dict[int, int] = {u: q for u, q in g.defending.items() if u not in wait}
    out_of: set[int] = set()  # they leave it, out of its battle as well: the most worn-out one of its defenders stays
    for q in cut:
        us = sorted((u for u in g.at[q] if u not in busy and u not in g.attacking), key=lambda u: (post.get(u) != q, org(u), u))
        out_of |= set(us[1:])
    post = {u: q for u, q in post.items() if u not in out_of}
    count = lambda q: sum(1 for p in post.values() if p == q)  # noqa: E731
    fresh = lambda q: sum(big(u, q) for u, p in post.items() if p == q and org(u) >= REST_ORG)  # noqa: E731
    power = lambda q: sum(min(1.0, org(u) / FRESH) * big(u, q) for u, p in post.items() if p == q)  # noqa: E731
    for q in forts:  # who stands there already stays, whoever is on the way
        for u in sorted(g.at.get(q, []), key=lambda u: (-org(u) * big(u, q), u)):
            if u not in post and u not in busy and power(q) < want[q]:
                post[u] = q
    for k, (q, n) in list(sent.items()):
        u = int(k)
        way = route(u) if u in g.units else []
        if (u in g.units and u not in post and u not in busy
                and (way[-1:] == [n] and all(g.passable(p) for p in way)
                     or not way and n != q and g.units[u]["province_id"] == n and g.way(n, q))):
            post[u] = q
        else:
            sent.pop(k)
    for q in want:
        use = FEED if q in siege_near else min(2.0 * STACK, SHARE * load.get(q, 0.0) * (1 + worth[q] / CITY_POINTS)) if q in keep and q not in cut else 0.0
        for u in sorted(g.at.get(q, []), key=lambda u: (-org(u), u)):
            if u not in post and u not in busy and u not in out_of and power(q) < max(want[q], use) and not (u in wait and org(u) < REST_ORG):
                post[u] = q
    back: dict[int, int] = {}  # empty provinces of ours in his hands -> who steps in
    free = lambda: [u for u in g.units if u not in post and u not in busy and u not in g.attacking and u not in back.values()]  # noqa: E731
    idle = lambda: [u for u in free() if not route(u) and u not in out_of]  # noqa: E731  (one on the march has to be stopped first)
    stands = lambda u: u not in g.defending and str(u) not in sent and not route(u) and g.units[u]["province_id"] == post.get(u)  # noqa: E731

    def call(q: int, hours: float, pool: list[int], more=()) -> bool:
        """The nearest of `pool`, or of `more` (they stand on other posts) if that one is SWAP_H nearer."""
        rows = []
        for p, (d, _, n) in g.around([q], hours).items():
            for u in g.at.get(p, []):
                h = d / home.march_speed(g.units[u])
                if h <= hours and (u in pool or u in more) and not (u in g.defending and n != q and n in g.attackers):
                    rows.append((h + TIRED_H * (org(u) < REST_ORG) + SWAP_H * (u not in pool) + SMALL_H * (1 - big(u, q)) + WORN_H * max(0.0, FRESH - org(u)) * (q in forts), u))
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
    if over:
        _gather(g, forts, busy, wait, post, power, org, points, must, state)
    # first of all the cities we hold to the last, with big divisions from near by, also from posts worth nothing: others go there
    able = REST_ORG if late else READY
    for q in forts:
        while fresh(q) <= want[q] - LACK and call(q, FAR_H, [u for u in idle() if org(u) >= able and big(u, q) >= SMALL], [
                u for u, p in post.items() if stands(u) and org(u) >= able and big(u, q) >= SMALL and p not in keep and points.get(p, 0) < 1]) or (
                q in siege_near and fresh(q) <= want[q] - LACK and call(q, CLOSE_H, [
                u for u, p in post.items() if u in g.defending and org(u) >= able and p not in keep and points.get(p, 0) < 1 and count(p) > 1])):
            pass
    front = len(touch) + len(towns)
    for k, q in enumerate(line):
        fill(k, q)
    for q in touch:  # before any post gets a second one: whoever is free, from however far
        if not count(q) and not call(q, FAR_H, [u for u in idle() if org(u) >= READY]):
            call(q, SPARE_H, [u for u, p in post.items() if stands(u) and p not in keep and count(p) > 1])
    faced = lambda q: danger.get(q, (0,))[0] > 0  # noqa: E731  (a division of his stands next to it)
    bare = {x: prize(x) or 0 for x in hd["ground"] if not over and not g.seen.get(x) and not g.further.get(x) and g.owner and g.owner(x) == g.me
            and x not in g.attacking.values() and any(g.mine(q) for q in mg.land_neighbours(x))}

    def step_in(x: int) -> bool:
        """Who goes into this empty province: one with nothing to do, one of several on his post, one next to whom nobody of
        the enemy stands; into a city also the only one, from a post that is worth less."""
        def spare(u: int, q: int) -> bool:
            if (u in busy or u in g.defending or u in g.attacking or str(u) in sent or route(u) not in ([], [x])
                    or u in back.values() or org(u) < READY):
                return False
            left = count(q) - sum(1 for y in back.values() if post.get(y) == q)
            return u not in post or post[u] == q and not (q in keep and left <= (STACK if q in forts else GARRISON)) and (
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
        # in a city of the last stand the tired rest as well as anywhere else, as long as he does not stand next to it
        ready = [u for u in idle() if org(u) >= READY or late and q in keep and not faced(q)]
        if not call(q, FAR_H, ready) and not (q in keep and (q in danger or late) and call(
                q, NEAR_H if late else CLOSE_H,
                [u for u, p in post.items() if stands(u) and org(u) >= (REST_ORG if late else READY) and p not in keep and points.get(p, 0) < 1])):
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

    def leave(x: int, most: int = CAMP) -> int | None:
        """The nearest province in the heart of our ground that one in x can still walk to, with fewer than so many in it, by a
        way he does not attack if there is one."""
        rows = sorted((d, p) for p, (d, _, _) in g.around([x], LEAVE_H).items() if p in heart and _own(g, world, p)
                      and len(g.at.get(p, [])) + camp.get(p, 0) < most)
        return next((p for bad in ((g.attackers, ()) if x in cut else (g.attackers,)) for _, p in rows if (g.way(x, p) or [x])[0] not in {x, *bad}), None)

    for u in sorted(free(), key=org):
        x = g.units[u]["province_id"]
        if u in out_of:
            busy.add(u)
            if (goal := leave(x, STACK)) is not None:
                camp[goal] = camp.get(goal, 0) + 1
                march(u, goal, f"{x} 快被切断了，留一个师断后，其余撤到 {goal}")
        elif u in wait:
            room = CAMP if sum(g.mine(n) and n not in g.attackers for n in mg.land_neighbours(x)) > RING else len(g.units)
            # the nearest quiet province; surrounded, one that he does not attack yet
            rows = sorted((apart(p), p in danger, p in behind, d, p) for p, (d, _, _) in g.around([x], REST_H).items()
                          if p != x and p not in g.attackers and _own(g, world, p) and len(g.at.get(p, [])) + camp.get(p, 0) < room)
            p = next((p for *_, p in rows if (g.way(x, p) or [x])[0] not in {x, *g.attackers}), None)
            if p is not None:
                camp[p] = camp.get(p, 0) + 1
                march(u, p, f"在 {x} 的预备队里干等，撤到 {p} 休整")
            busy.add(u)
        elif apart(x) and (goal := leave(x)) is not None:
            camp[goal] = camp.get(goal, 0) + 1
            busy.add(u)
            march(u, goal, f"{x} 快被包围了，撤到 {goal} 休整")
        elif route(u):  # on its way to where nobody is needed any more
            busy.add(u)
            out.append({"type": "cancel", "unit_id": u, "reason": "规则：守线，原来要去的地方不缺人，停下休整"})
    empty = [q for q in first if danger[q][0] and not count(q)]
    return out, {"line": len(danger), "empty": empty, "second": second, "core": {q: count(q) for q in keep},
                 "towns": {q: count(q) for q in towns},
                 "posts": dict(post), "free": len(free()), "waited": len(wait), "rest": sum(camp.values()),
                 "back": back}


def _gather(g, forts: list, busy: set, wait: set, post: dict, power, org, points: dict, must: float, state: dict) -> None:
    """Everybody who can still get into one of these cities goes there, to the one that has least for what its siege costs."""
    roads = {q: g.around([q], FAR_H) for q in forts}
    reached = [q for q in forts if any(p != q and p in roads[q] for p in g.at)]

    def hours(u: int, q: int) -> float | None:
        p = g.units[u]["province_id"]
        d, _, n = (0.0, q, q) if p == q else roads[q].get(p) or (None, q, q)
        if d is None or n != q and n in g.attackers:
            return None
        return d / home.march_speed(g.units[u])
    way = {u: {q: h for q in reached for h in [hours(u, q)] if h is not None} for u in g.units if u not in busy and u not in g.attacking}
    way = {u: hs for u, hs in way.items() if hs}
    stand = _shelters(forts, reached, power, sum(min(1.0, org(u) / FRESH) for u in way), points, must, state.get("shelters") or [])
    state["shelters"] = stand
    for u in sorted(way, key=lambda u: (min(way[u].values()), u)):
        p, hs = g.units[u]["province_id"], {q: h for q, h in way[u].items() if q in stand}
        if post.get(u) in stand or not hs:
            continue
        near = min(hs.values())
        post[u] = p if p in stand else min((power(q) / siege(q), h, q) for q, h in hs.items() if h <= near + DETOUR_H)[2]
    ratio = lambda q: power(q) / siege(q)  # noqa: E731
    for _ in range(SHIFT if len(stand) > 1 else 0):
        low, high = min(stand, key=ratio), max(stand, key=ratio)
        us = [u for u in g.at.get(high, []) if post.get(u) == high and low in way.get(u, {}) and (u not in g.defending or u in wait)]
        if not us or ratio(high) < UNEVEN * ratio(low):
            break
        post[max(us, key=lambda u: (org(u), -u))] = low


def _shelters(forts: list, reached: list, power, total: float, points: dict, must: float, before=()) -> list[int]:
    """Which of the cities we can still reach take all who are left: those that keep us alive longest, everybody shared out in
    proportion to what a siege of each costs."""
    worth = lambda q: 10 * points[q] + 1  # noqa: E731

    def lasts(some: list) -> float:
        time = {q: CUT_OFF * power(q) / siege(q) for q in forts if q not in reached}
        time.update({q: total / sum(map(siege, some)) for q in some})
        return next(x for x in sorted({0.0, *time.values()}) if sum(worth(q) for q, y in time.items() if y > x) < must)
    sets = [[q for k, q in enumerate(reached) if bits >> k & 1] for bits in range(1, 1 << len(reached))]
    if not sets or not total:
        return []
    best = max(sets, key=lambda some: (round(lasts(some), 3), -len(some)))
    old = [q for q in before if q in reached]
    return old if old and len(old) == len(before) and STICK * lasts(old) >= lasts(best) else best


def stand(doc: dict, state: dict, pview: dict, planned=()) -> list[dict]:
    """Plan orders for those who are to hold to the last: they get a general of their own (state["stands"]: city or one of LINES -> leader), and
    he uses ABILITY, for a week each time. It is paid for every battalion under him, so he has no others. First come the cities
    of the last stand that last longest and together are enough to go on, once those in the front line are tired, and of these
    the one that falls first; another city only gets what would be lost at the limit; then those who are hit hardest."""
    import staff
    ext, world = doc.get("_ext") or {}, doc.get("world") or {}
    have, forts, must = ext.get("command_power"), state.get("forts") or [], state.get("must") or 0
    units = {u["unit_id"]: u for u in world.get("own_units") or []}
    forts = forts if state.get("stand") else []
    if have is None:
        return []
    fronts, his, power = {}, Counter(), defaultdict(float)
    for c in world.get("combats") or []:
        row = (ext.get("combat_reserves") or {}).get(str(c["combat_id"])) or (ext.get("combat_reserves") or {}).get(c["combat_id"]) or {}
        spare = set(row.get("defender") or [])
        us = [u for u in c.get("defender_unit_ids") or [] if u in units and u not in spare and units[u]["province_id"] == c["province_id"]]
        if us:
            fronts.setdefault(c["province_id"], set()).update(us)
            his[c["province_id"]] += max(1, len(c.get("attacker_unit_ids") or []))
    for x in units.values():
        power[x["province_id"]] += x.get("organization") or 0.0
    load = state["load"] = {str(q): old + (his[q] - old) / LOAD_N for q in forts for old in [(state.get("load") or {}).get(str(q), 0.0)]}
    days = {q: power[q] / (LOSS * max(his[q], 0.1)) for q in forts}
    long = {q: power[q] / (LOSS * max(load[str(q)], 0.1)) for q in forts}  # as he has attacked it lately, not at this moment
    needed, sum_ = [], 0
    for q in sorted(forts, key=lambda q: (q != forts[0], -round(long[q]), forts.index(q))):  # the capital in any case
        if sum_ < must:
            needed.append(q)
            sum_ += (state.get("worth") or {}).get(str(q), 0)
    mean = lambda us: sum(units[u].get("organization") or 0.0 for u in us) / len(us)  # noqa: E731
    cost = lambda us: 1.1 * ABILITY_COST * sum(b.get("count") or 0 for u in us for b in (units[u].get("template") or {}).get("battalions") or [])  # noqa: E731
    armies = {a["leader_id"]: a["army_id"] for a in pview.get("armies") or [] if a.get("leader_id") is not None}
    running = {a.get("leader_id") for a in ext.get("abilities") or [] if a.get("ability") == ABILITY}
    army_of = {u: (x.get("formation") or {}).get("army_id") for u, x in units.items()}
    bosses = state["stands"] = {q: i for q, i in (state.get("stands") or {}).items() if i in armies}
    size = Counter(a for a in army_of.values() if a is not None)
    scores, taken = staff.leader_scores(doc), {o.get("leader_id") for o in planned} | set(bosses.values())
    free = sorted((x["leader_id"] for x in pview.get("unassigned_leaders") or [] if x.get("rank") == "general" and x["leader_id"] in scores
                   and x["leader_id"] not in taken | running), key=lambda i: (-scores[i]["defense"], i))
    groups = [x["army_group_id"] for x in pview.get("army_groups") or [] if len(x.get("army_ids") or []) < staff.GROUP_MAX]
    out: list[dict] = []
    of = lambda boss: [u for u, a in army_of.items() if boss in armies and a == armies[boss]]  # noqa: E731

    def leave(us: list[int], why: str) -> None:
        """To the smallest of the other armies."""
        for a, n in sorted(((a, n) for a, n in size.items() if a not in {armies.get(i) for i in bosses.values()}), key=lambda x: (x[1], x[0])):
            some, us = us[:max(0, staff.ARMY_MAX - n)], us[max(0, staff.ARMY_MAX - n):]
            if some:
                size[a] += len(some)
                out.append({"type": "transfer", "unit_ids": some, "army_id": a, "plan_id": 0, "reason": why})

    def use(key: str, front: list[int], text: str, left: float) -> float:
        """These get a general of their own, if they have none yet, and he uses the ability; what it costs."""
        nonlocal free
        boss = bosses.get(key)
        if boss is not None and cost(of(boss)) <= left and (set(of(boss)) == set(front) if key in LINES
                                                             else 3 * len(set(front) & set(of(boss))) >= 2 * len(front)):
            out.append({"type": "ability", "leader_id": boss, "ability": ABILITY, "reason": f"{text}，用“背水一战”：一周不掉组织度"})
            return cost(of(boss))
        if boss is None:  # the general of a city that is lost or left alone, else a free one
            boss = next((bosses.pop(p) for p in list(bosses) if p not in LINES and int(p) not in fronts and bosses[p] not in running), None)
            boss = boss if boss is not None else next(iter(free), None)
            if boss is None:
                return 0.0
            free = [i for i in free if i != boss]
            bosses[key] = boss
        mine = of(boss)
        # first the new ones join: an army that has no divisions left is gone
        new = sorted(u for u in front if u not in mine)
        if new:
            out.append({"type": "transfer", "unit_ids": new, "reason": f"{text}，单独编成一个集团军",
                        **({"army_id": armies[boss]} if boss in armies else {"leader_id": boss, **({"army_group_id": groups[0]} if groups else {})})})
        # those who do not fight there cost as much as the others
        leave(sorted(u for u in mine if u not in front), "规则：没在挨打的师离开这个集团军")
        out.append({"type": "ability", "leader_id": boss, "ability": ABILITY, "reason": f"{text}，用“背水一战”：一周不掉组织度"})
        return cost(front)
    for q in sorted((q for q in forts if q in fronts), key=lambda q: (q not in needed, days[q], q)):
        left = have - (0 if q in needed else KEEP_POINTS)
        if bosses.get(str(q)) in running or mean(fronts[q]) > STAND_ORG or days[q] > SOON * have / HALF_POINTS:
            continue
        front: list[int] = []
        for u in sorted(fronts[q], key=lambda u: (-((units[u].get("strength") or {}).get("current") or 0), u)):
            if cost(front + [u]) <= left:
                front.append(u)
        if front:
            have -= use(str(q), front, f"规则：守 {q} 的 {len(front)} 个师已疲惫", left)
    # what is left does most now, for those who are hit hardest: from his first attacks on. For a point of command power it saved 15 to
    # 24 of organisation in August, 8 to 15 in September and 3 to 9 in October, when only the cities were left (six games as Poland).
    # They cannot leave for a week: of 942 such posts without ground of ours behind them that he does not touch, 49 % were cut off
    # within that time, of 765 others 9 %
    rear = set(state.get("rear") or [])
    under = {u for i in running for u in of(i)} | {u for r in out if r["type"] == "transfer" for u in r["unit_ids"]}
    ways, strong = set(state.get("ways") or []), lambda u: (units[u].get("strength") or {}).get("current") or 0.0  # noqa: E731
    # division -> [its strength when it began, beats until the week is over]
    stood = state["stood"] = {u: [s, n - 1] for u, (s, n) in (state.get("stood") or {}).items() if n > 1 and int(u) in units}

    def firm(q: int, us) -> list[int]:
        """Those of a post who can bear it for a week: each loses his share of strength, the more the fewer they are."""
        us = sorted(us, key=lambda u: (-strong(u), u))
        while us and LINE_WEEK * his[q] / len(us) > LINE_PART * strong(us[-1]):
            us.pop()
        return us
    # The organisation stays, the strength does not, and nobody can retreat: who is worn down or about to be cut off, or has too many
    # against him by now, leaves the army while there is a way out, and with it the ability
    for boss in {bosses[key] for key in LINES if bosses.get(key) in running}:
        gone = []
        for q in sorted(fronts):
            us, near = sorted(fronts[q] & set(of(boss))), mg.land_neighbours(q)
            if us and any(n in ways for n in near):
                late = his[q] > LINE_END * len(us) or not any(n in rear for n in near)
                gone += [u for u in us if late or strong(u) < LINE_WORN * (stood.get(str(u)) or [0.0])[0]]
        if gone:
            leave(gone, "规则：兵力撑不住或退路快断的师离开这个集团军，好让它能后退")
    for key in LINES:
        left = min(LINE_POINTS, have - (LINE_KEEP if forts else 0.0))
        if left < LINE_LEAST or bosses.get(key) in running:
            continue
        rows = []
        for q in fronts:
            us = firm(q, {u for u in fronts[q] if u not in under and str(u) not in stood})
            if us and his[q] >= LINE_ODDS * cost(us) > 0 and any(n in rear for n in mg.land_neighbours(q)):
                rows.append((-his[q] / cost(us), q, us))
        front, foes = [], 0
        for _, q, us in sorted(rows):
            if cost(front + us) <= left:
                front, foes = front + us, foes + his[q]
        if cost(front) < LINE_LEAST:
            break
        under |= set(front)
        paid = use(key, front, f"规则：挨打最狠又撑得住的 {len(front)} 个师（敌 {foes} 个师）", left)
        if paid:
            stood.update({str(u): [round(strong(u), 1), WEEK] for u in front})
        have -= paid
    state.setdefault("guards", {})["members"] = sorted(u for u, a in army_of.items() if a in {armies.get(i) for i in bosses.values()} - {None})
    return out


def _pressed(g, state: dict) -> bool:
    """Is it about the last stand? We are far weaker, and he attacks with much of what we have ourselves."""
    press = state.get("press", PRESS)
    press += (sum(g.attackers.values()) / max(1, len(g.units)) - press) / PRESS_N
    state["press"] = round(press, 3)
    state["stand"] = bool(state.get("far_weaker")) and press >= (PRESS_OFF if state.get("stand", True) else PRESS_ON)
    return state["stand"]


def _must(doc: dict) -> float:
    """What we have to keep not to surrender (a province 1, a victory point 10)."""
    s = (doc.get("_ext") or {}).get("own_surrender") or {}
    return (s.get("total_units") or 0) * (1 - (s.get("surrender_limit_pct") or 100) / 100)


def _held(doc: dict) -> float:
    """All we hold, in the same points; as much as you like if it is not known."""
    return ((doc.get("_ext") or {}).get("own_surrender") or {}).get("held_units") or 1e9


def core(doc: dict, points: dict[int, float], far: bool = False, chosen: list | tuple = (), edge: set | tuple = ()) -> list[int]:
    """The cities that keep us from surrendering, the most valuable first: those that together are worth CORE times what we must
    not lose. A side far weaker loses all the rest sooner or later, so it takes those that cost least to hold (siege), and
    holds them to the last: enough of them that any one but the first may fall. Two were all it had in the games 16 and 17: the
    port fell to eleven divisions in September already in one of them, and both ended with the second city, while 44 and 14
    divisions stood in the capital.
    Poland: the capital, behind a large river, lost 255 points of organisation in 23 days to 4 to 19 attackers and took 572
    from them; a port with three neighbours was held by one division against three for ten days at a point a day, and that was
    all it ever had. The two alone are enough. Three games ended with the capital still in our hands: one more city was
    missing. A town on open ground had 15 divisions and fell in three weeks (twelfth game). `chosen`: those we hold already;
    `edge`: where he is or will be next (EDGE)."""
    must = _must(doc)
    if not points or must <= 0:
        return []
    if far:
        worth = lambda qs: sum(10 * points[q] + 1 for q in qs)  # noqa: E731
        rest = lambda: {q: v for q, v in points.items() if q not in out}  # noqa: E731
        out = list(chosen)
        if worth(out) < VITAL * must:
            out += _cheapest(rest(), VITAL * must - worth(out), edge)
        first = max(out, key=lambda q: (points[q], -q))
        out = [first, *(q for q in out if q != first)]  # the capital first, the others as they were chosen
        gap = must - worth(out) + max((worth([q]) for q in out[1:]), default=-1e9)  # one alone is enough
        return out + (_cheapest(rest(), gap, edge) if 0 < gap <= worth(rest()) else [])
    left, out = CORE * must, []
    for q in sorted(points, key=lambda q: (-points[q], q)):
        if left <= 0:
            break
        out.append(q)
        left -= 10 * points[q] + 1
    return out


def siege(q: int) -> float:
    """What a day of siege costs those who hold q, in terms of an attack from one side over open ground (measured in three games
    as Poland: what we lose depends on the ground, the rivers and how many attack, not on how many we are)."""
    return GROUND.get(mg.terrain(q) or "", 1.0) * sum(RIVER[mg.river(q, n)] for n in mg.land_neighbours(q))


def _cheapest(points: dict[int, float], need: float, edge: set | tuple = ()) -> list[int]:
    """The cities that together are worth so much and cost least to hold, the most valuable first; as many as we may choose
    from if all of these are not enough."""
    worth, price = {q: 10 * v + 1 for q, v in points.items()}, {q: siege(q) * (EDGE if q in edge else 1) + EACH for q in points}
    some = sorted(points, key=lambda q: (price[q] / worth[q], q))[:CORE_MANY]
    sets = ([q for k, q in enumerate(some) if bits >> k & 1] for bits in range(1, 1 << len(some)))
    best = min(((sum(price[q] for q in s), -sum(worth[q] for q in s), s) for s in sets if sum(worth[q] for q in s) >= need), default=(0, 0, some))[2]
    return sorted(best, key=lambda q: (-points[q], q))


def _lasts(g, q: int, front: list[int]) -> float:
    """Days until the front line of the battle at q is worn down."""
    n, cost = g.attackers.get(q, 0), [RIVER[mg.river(q, p)] * GROUND.get(mg.terrain(q) or "", 1.0) for p in g.stacks(q)] or [1.0]
    return sum(g.units[u].get("organization") or 0 for u in front) / max(0.1, WEAR * (n + 2 * max(0, n - 2 * len(front))) * sum(cost) / len(cost))


def _lost(g, q: int) -> float:
    """The share of the provinces around q that are ours by right and in his hands."""
    ns = mg.land_neighbours(q)
    return sum(1 for n in ns if g.owner and g.owner(n) == g.me and not g.mine(n)) / max(1, len(ns))


def _open(g, heart: set[int]) -> set[int]:
    """The heart of our ground, and all that one reaches from there without passing a province under attack."""
    out, todo = set(heart), list(heart)
    while todo and len(out) < home.GROUND_MAX:
        for n in mg.land_neighbours(todo.pop()):
            if n not in out and n not in g.attackers and g.passable(n):
                out.add(n)
                todo.append(n)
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


def _land(g, hd: dict) -> set[int]:
    """Our provinces our divisions can walk to."""
    seen = {p for p in [*g.at, *hd["border"]] if g.mine(p)}
    todo = list(seen)
    while todo and len(seen) < home.GROUND_MAX:
        for n in mg.land_neighbours(todo.pop()):
            if n not in seen and g.mine(n):
                seen.add(n)
                todo.append(n)
    return seen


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
