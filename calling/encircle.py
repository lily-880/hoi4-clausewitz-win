"""Where to cut the enemy's front so that as many of his divisions as possible are trapped
(2026-12-22, records/claude_c16 section 十).

Our runs pushed the enemy back without destroying him: 61 divisions on 1939-08-28, still 53 on
09-10; a beaten division walks away, recovers and stands in the way again a week later. A division
that is cut off cannot retreat, gets no supply and is gone when it is beaten. The player's own
advice says the same: break in where he is weak, widen the breach, encircle.

A cut is a chain of enemy provinces from our ground to our ground (or to the sea or a border the
enemy cannot cross). Taking the chain separates the pocket behind it from the rest of his country.
For every pair of places where a chain may start and end the cheapest chain is looked up: a
province costs the days to walk into it and, when it is held, the days to beat the defenders; so
the chain runs through the empty ground behind his front. Both ends attack at the same time, each
as soon as enough of our divisions are there.
The cut that traps most divisions per day it takes is the operation; it is kept from beat to beat
as long as it still makes sense, because a breach is worth nothing half finished.

Generic: works on the enemy's land, our contact with it and the defenders a player can see
(provinces next to our ground); what stands deeper is unknown and counted with a small guess."""
from __future__ import annotations

import heapq

import map_geometry as mg

WALK = 1.3            # days to march into a province nobody holds
TAKEN = {1: 34.0, 2: 28.0}  # organisation an attack in earnest (6 divisions in front) takes a day from so many defenders ...
TAKEN_MORE = 18.0     # ... from more than two: what his front line parries they share (focus.massed; front lines of two runs
                      # read from the game, 2026-12-25; one number for all, 17, made every single defender a matter of days)
FRESH = 47.0          # organisation of a defender we cannot read
UNSEEN = 0.3          # divisions guessed in a province we cannot see into, when the total is unknown
MAX_COST = 16.0       # days along the whole chain
MAX_DAYS = 9.0        # days until the chain is closed (from both ends)
MIN_TRAPPED = 3.0     # divisions a pocket must hold to be worth an operation
MAX_POCKET = 60       # provinces; more is not a pocket but the country itself
SURE = 0.85           # chance that a province of the chain is taken and held in time
KEEP = 0.6            # the running operation is kept while it scores this share of the best one


def enemy_land(controller_tag, start, tags, limit: int = 4000) -> set[int]:
    """The land the enemies hold, as far as it hangs together with `start` (provinces of theirs
    next to our ground). `controller_tag(pid)`: who controls a province."""
    seen, stack = set(), [p for p in start if controller_tag(p) in tags]
    while stack and len(seen) < limit:
        p = stack.pop()
        if p in seen:
            continue
        seen.add(p)
        stack += [n for n in mg.land_neighbours(p) if n not in seen and controller_tag(n) in tags]
    return seen


def cost(p: int, seen: dict[int, int], visible: set[int], guess: float = UNSEEN, org: dict[int, float] | None = None) -> float:
    """Days to take p. `org`: organisation of the stacks a player sees; a stack that was just beaten is
    in the way for hours, a fresh one for days."""
    n = seen.get(p, 0) if p in visible else guess
    has = org[p] if org and p in visible and p in org else FRESH * n
    return WALK + has / (TAKEN.get(max(1, round(n)), TAKEN_MORE))


def _chains(a: int, land: set[int], nb: dict[int, list[int]], price: dict[int, float]) -> dict[int, tuple[float, int | None]]:
    """Cheapest chains from a through the enemy's land: province -> (cost with it, previous)."""
    best = {a: (price[a], None)}
    heap = [(price[a], a)]
    while heap:
        c, p = heapq.heappop(heap)
        if c > best[p][0]:
            continue
        for n in nb[p]:
            d = c + price[n]
            if d <= MAX_COST and (n not in best or d < best[n][0]):
                best[n] = (d, p)
                heapq.heappush(heap, (d, n))
    return best


def _pocket(cut: frozenset, land: set[int], nb: dict[int, list[int]]) -> set[int]:
    """The provinces the cut separates from the main body (pieces of at most MAX_POCKET provinces;
    the largest piece is the main body when all are small)."""
    pieces, done = [], set(cut)
    for s in {n for p in cut for n in nb[p]} - cut:
        if s in done:
            continue
        piece, stack, whole = {s}, [s], True
        while stack:
            x = stack.pop()
            for n in nb[x]:
                if n not in piece and n not in cut:
                    piece.add(n)
                    stack.append(n)
            if len(piece) > MAX_POCKET:
                whole = False
                break
        done |= piece
        pieces.append((piece, whole))
    if len(pieces) < 2:
        return set()
    closed = [p for p, whole in pieces if whole]
    if len(closed) == len(pieces):
        closed.remove(max(closed, key=len))
    return set().union(*closed) if closed else set()


def closing_days(chain: list[int], price: dict[int, float], ours: dict[int, float]) -> float:
    """Days until the chain is taken: from every province of it that touches our ground at once."""
    n = len(chain)
    if not any(p in ours for p in chain):
        return 1e9
    left = [1e9] * n   # reached going right along the chain / going left
    right = [1e9] * n
    for i in range(n):
        left[i] = price[chain[i]] + min(ours.get(chain[i], 1e9), left[i - 1] if i else 1e9)
    for i in range(n - 1, -1, -1):
        right[i] = price[chain[i]] + min(ours.get(chain[i], 1e9), right[i + 1] if i < n - 1 else 1e9)
    return max(min(x, y) for x, y in zip(left, right))


def _judge(chain: list[int], land: set[int], ours: dict[int, float], seen: dict[int, int], nb: dict, price: dict,
           guess: float) -> dict | None:
    """What this chain is worth: whom it traps, how long it takes; None: not an operation."""
    days = closing_days(chain, price, ours)
    if days > MAX_DAYS:
        return None
    pocket = _pocket(frozenset(chain), land, nb)
    trapped = sum(seen.get(p, 0) if p in ours else guess for p in pocket)
    if trapped < MIN_TRAPPED:
        return None
    return {"cut": chain, "pocket": sorted(pocket), "trapped": round(trapped, 1), "days": round(days, 1),
            "defenders": sum(seen.get(p, 0) for p in chain),
            "score": round(trapped * SURE ** len(chain) / (days + 2.0), 3)}


def _ground(land: set[int], ours: dict[int, float], seen: dict[int, int], guess: float,
            org: dict[int, float] | None = None) -> tuple[dict, dict]:
    return ({p: [n for n in mg.land_neighbours(p) if n in land] for p in land},
            {p: cost(p, seen, ours, guess, org) for p in land})


def running(chain: list[int], land: set[int], ours: dict[int, float], seen: dict[int, int],
            guess: float = UNSEEN, org: dict[int, float] | None = None) -> dict | None:
    """The operation of the last beat as it stands now: what is left of its chain."""
    rest = [p for p in chain if p in land]
    if not rest:
        return None
    ours = {p: d for p, d in ours.items() if p in land}
    nb, price = _ground(land, ours, seen, guess, org)
    return _judge(rest, land, ours, seen, nb, price, guess)


def choose(land: set[int], ours: dict[int, float], seen: dict[int, int], before: list[int] | None,
           guess: float | None = None, firm: bool = False, org: dict[int, float] | None = None) -> dict | None:
    """The operation for this beat: the running one unless another is clearly better. `guess`:
    divisions per province we cannot see into (the enemy's total less those we see). `firm`: the
    commander chose the running one, it is kept as long as it can still be closed."""
    guess = UNSEEN if guess is None else guess
    old = running(before, land, ours, seen, guess, org) if before else None
    if old and firm:
        return old
    best = next(iter(options(land, ours, seen, 1, guess, org)), None)
    return old if old and (best is None or old["score"] >= KEEP * best["score"]) else best


def alike(a: dict, b: dict) -> bool:
    """Do two cuts trap mostly the same divisions?"""
    return len(set(a["pocket"]) & set(b["pocket"])) >= 0.5 * min(len(a["pocket"]), len(b["pocket"]))


def options(land: set[int], ours: dict[int, float], seen: dict[int, int], top: int = 3,
            guess: float = UNSEEN, org: dict[int, float] | None = None) -> list[dict]:
    """The best cuts, each trapping different divisions: `land` the enemy's provinces, `ours` those
    of them next to ground we can attack from -> days until enough of our divisions are there, `seen`
    the defenders in the provinces we can see, `org` their organisation where it can be read."""
    ours = {p: d for p, d in ours.items() if p in land}
    nb, price = _ground(land, ours, seen, guess, org)
    wall = {p for p in land if any(n not in land for n in mg.neighbours(p))}
    found: dict[frozenset, dict] = {}
    for a in ours:
        reach = _chains(a, land, nb, price)
        for b, (c, _) in reach.items():
            if b not in wall or (b in ours and b < a):
                continue
            chain, x = [], b
            while x is not None:
                chain.append(x)
                x = reach[x][1]
            cut = frozenset(chain)
            if cut in found:
                continue
            found[cut] = _judge(chain, land, ours, seen, nb, price, guess)
    out: list[dict] = []
    for o in sorted((o for o in found.values() if o), key=lambda o: (-o["score"], len(o["cut"]))):
        if not any(alike(o, q) for q in out):
            out.append(o)
        if len(out) >= top:
            break
    return out
