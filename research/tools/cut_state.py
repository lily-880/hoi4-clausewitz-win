"""What stands at the provinces of the cut on recorded beats: in reach or not, defenders, ours near, worth, days."""
import sys, glob, json, copy
from pathlib import Path
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
root = Path.cwd(); since, until = sys.argv[1:3]; kind = sys.argv[3] if len(sys.argv) > 3 else "rules"; landf = "research/rules_fixtures/start_0814_land.json"
sys.path[:0] = [str(root / "calling"), str(root / "scripts")]
import decide_v0, focus, map_geometry as mg, doctrine
pol = set(json.loads(Path(landf).read_text())["POL"]); logs = {Path(f).stem.split("_", 1)[1]: f for f in glob.glob(f"research/claude_live/{kind}/{kind}_*.json")}
class W:
    def __init__(self, seen, land, total): self.seen, self.land, self.total = seen, land, total
    def divisions_in(self, tag, provs): return {p: self.seen[p] for p in provs if self.seen.get(p)}
    def controller_tag(self, p): return "POL" if p in self.land else "GER"
    def division_count(self, tag): return self.total
    def at_war(self, a, b): return False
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
    rows, rep = focus.focus_orders(copy.deepcopy(d), state, set(), w_)
    print(f"== {g['month']}-{g['day']} {g['hour']}h 合围 {op.get('cut')} 困{op.get('trapped')} {op.get('days')}天 守{op.get('defenders')}")
    for p in op.get("cut") or []:
        b = fld.battles.get(p)
        ring = [q for q in mg.land_neighbours(p) if q not in land]
        near = {q: fld.present.get(q, 0) for q in ring}
        mine_ = sum(1 for r in rows if r["target"] == p and r["type"] == "attack")
        if b is None:
            print(f"     {p}: 不挨着我军 我方邻省{near}")
            continue
        gain, chosen, walkers, days = fld.reinforce(b, focus.MAX_MOVES)
        print(f"     {p}: 守{b.d} 组织{b.org:.0f} 已攻{b.count()} 现{min(99,b.days()):.1f}天 可加{len(chosen)} 可调{len(walkers)}→{min(99,days):.1f}天 上限{b.limit} 价{b.value:.1f} 收益{gain:.2f} 下令{mine_} 邻{near} 留{ {q: fld.must_stay(q,p) for q in b.wet} }")
