"""How often could taking 1-3 enemy provinces cut off enemy divisions? Recorded captures of a run; the enemy's land = its land now (read live) + what we took."""
import json, sys, glob, itertools, time
from pathlib import Path
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path[:0] = ["calling", "scripts"]
import decide_v0, map_geometry as mg, live_trial as lt, world_live
since, until, kind = sys.argv[1], sys.argv[2], sys.argv[3]
cache = Path(sys.argv[4])
caps = [f for f in sorted(glob.glob("research/claude_live/tick_*_capture.json")) if since <= Path(f).name[5:20] <= until]
logs = {Path(f).stem.split("_", 1)[1]: f for f in glob.glob(f"research/claude_live/{kind}/{kind}_*.json")}
def ours(doc):
    me = doc["meta"]["player_country"]["index"]
    return {p["province_id"] for p in doc["world"]["provinces"] if (p.get("controller") or {}).get("index") == me}
docs = [decide_v0.load_input(Path(f), None, True) for f in caps]
if cache.exists(): start = set(json.loads(cache.read_text()))
else:
    L = world_live.LiveWorld(lt.Session(check_sha=False)); land = [p for p in range(1, 13500) if mg.is_land(p)]
    now = {p for p in land if L.controller_tag(p) == "POL"}
    first = decide_v0.load_input(Path(sys.argv[5]), None, True)
    start = now | set().union(*(ours(d) for d in docs)) - ours(first)
    cache.write_text(json.dumps(sorted(start)))
print("开局敌方省份", len(start))
CAP = 3544
for f, doc in zip(caps, docs):
    st = Path(f).name[5:20]; g = doc["meta"]["game_time"]
    lg = next((logs[k] for k in sorted(logs) if k >= st), None)
    fs = json.load(open(lg, encoding="utf-8")).get("front_seen") or {}
    seen = {int(p): n for p, n in (fs.get("POL") or {}).items()}
    land = start - ours(doc); border = {p for p in land if any(n not in land for n in mg.land_neighbours(p))}
    front = {e["province_id"] for e in doc["_ext"]["enemy_border"] if (e.get("controller") or {}).get("tag") == "POL"}
    nb = {p: [n for n in mg.land_neighbours(p) if n in land] for p in land}
    t0 = time.time()
    def pockets(cut):
        left, comps = land - cut, []
        while left:
            comp, stack = set(), [next(iter(left))]
            while stack:
                x = stack.pop()
                if x in comp: continue
                comp.add(x); stack += [n for n in nb[x] if n in left and n not in comp]
            left -= comp; comps.append(comp)
        main = max(comps, key=len)
        return [c for c in comps if c is not main]
    base = {frozenset(c) for c in pockets(set())}; already = set().union(*base) if base else set()
    best = []
    paths = {frozenset([p]) for p in front}
    level = set(paths)
    for _ in range(2):
        level = {s | {n} for s in level for x in s for n in nb[x] if n not in s}
        paths |= level
    for s in paths:
        got = [c - already for c in pockets(set(s))]; got = [c for c in got if c]
        if not got: continue
        divs = sum(seen.get(p, 0) for c in got for p in c); dfn = sum(seen.get(p, 0) for p in s)
        if divs >= 2: best.append((divs / (1.0 + dfn + 0.7 * len(s)), divs, len(s), dfn, sorted(s), sorted(p for c in got for p in c)))
    best.sort(key=lambda x: -x[0])
    pick, used = [], set()
    for b in best:
        if not set(b[5]) & used: pick.append(b); used |= set(b[5])
        if len(pick) == 3: break
    print(f"{g['month']}-{g['day']} 敌省{len(land)} 已有口袋{sorted(already)[:6]} 组合{len(paths)} 用时{time.time()-t0:.1f}s")
    for b in pick: print(f"     拿下 {b[4]}（守军共{b[3]}）→ 切断 {b[1]} 个师，{len(b[5])} 个省 {b[5][:8]}")
