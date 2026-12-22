"""How many of our divisions could be at the provinces of the cut in time: march hours over our own ground."""
import sys, glob, json, copy, heapq, math
from pathlib import Path
from collections import Counter
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
root = Path.cwd(); since, until = sys.argv[1:3]; kind = sys.argv[3] if len(sys.argv) > 3 else "rules"; landf = "research/rules_fixtures/start_0814_land.json"
sys.path[:0] = [str(root / "calling"), str(root / "scripts")]
import decide_v0, focus, map_geometry as mg, commander_view as cv
pol = set(json.loads(Path(landf).read_text())["POL"]); logs = {Path(f).stem.split("_", 1)[1]: f for f in glob.glob(f"research/claude_live/{kind}/{kind}_*.json")}
class W:
    def __init__(self, seen, land, total): self.seen, self.land, self.total = seen, land, total
    def divisions_in(self, tag, provs): return {p: self.seen[p] for p in provs if self.seen.get(p)}
    def controller_tag(self, p): return "POL" if p in self.land else "GER"
    def division_count(self, tag): return self.total
    def at_war(self, a, b): return False
def dist(a, b):
    x, y = mg.xy(a), mg.xy(b); return math.hypot(x[0]-y[0], x[1]-y[1]) if x and y else 99
SPEED = {True: 1.0, False: 0.46}
state, taken = {}, set()
for f in sorted(glob.glob("research/claude_live/tick_*_capture.json")):
    st = Path(f).name[5:20]
    if not since <= st <= until: continue
    d = decide_v0.load_input(Path(f), None, True); g = d["meta"]["game_time"]; w = d["world"]; me = d["meta"]["player_country"]["index"]
    held = {e["province_id"] for e in d["_ext"]["enemy_border"] if (e.get("controller") or {}).get("tag") == "POL"}
    mine = {p["province_id"] for p in w["provinces"] if (p.get("controller") or {}).get("index") == me}
    taken = (taken | (mine & pol)) - held; land = pol - taken
    lg = next((logs[k] for k in sorted(logs) if k >= st), None); L = json.load(open(lg, encoding="utf-8")) if lg else {}
    seen = {int(p): c for p, c in ((L.get("front_seen") or {}).get("POL") or {}).items()}
    if not seen: continue
    w_ = W(seen, land, (L.get("enemy_divisions") or {}).get("POL") or 61)
    fld = focus._Field(copy.deepcopy(d), state, set(), w_)
    op = state.get("operation") or {}
    units = {u["unit_id"]: u for u in w["own_units"]}
    # march distance from the ring of the chain over land that is not the enemy's
    ring = {q: 0.0 for p in op.get("cut") or [] if p in fld.battles for q in fld.battles[p].wet}
    best = dict(ring); heap = [(0.0, q) for q in ring]
    while heap:
        c, q = heapq.heappop(heap)
        if c > best[q] or c > 60: continue
        for n in mg.land_neighbours(q):
            if n in land or n not in mine and n not in fld.present: continue
            e = c + dist(q, n)
            if e < best.get(n, 1e9): best[n] = e; heapq.heappush(heap, (e, n))
    fight = Counter(); rows = {True: Counter(), False: Counter()}
    nf = 0
    for uid, u in units.items():
        fast = cv.unit_kind(u) in ("armor", "motorized"); nf += fast
        q = u.get("province_id"); c = best.get(q)
        if c is None: continue
        h = c / SPEED[fast]; b = 0 if h == 0 else 1 if h <= 12 else 2 if h <= 24 else 3 if h <= 48 else 4 if h <= 72 else 5
        if b < 5: rows[fast][(b, "攻" if uid in fld.attacking else "守" if any(uid in (c_.get("defender_unit_ids") or []) for c_ in w["combats"]) else "闲")] += 1
    def show(r): return " ".join(f"{['就位','12h','24h','48h','72h'][b]}:" + "/".join(f"{k}{r[(b,k)]}" for k in "闲攻守" if r[(b,k)]) for b in range(5) if any(r[(b,k)] for k in "闲攻守"))
    print(f"{g['month']}-{g['day']} {g['hour']}h {op.get('cut')} 快速师共{nf} | 快速 {show(rows[True])} | 步兵 {show(rows[False])}")
