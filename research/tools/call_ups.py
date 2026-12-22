"""Whom the new focus.py calls up on recorded beats: division, kind, from, first hop, goal, what it was doing."""
import sys, glob, json, copy
from pathlib import Path
from collections import defaultdict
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
    units = {u["unit_id"]: u for u in w["own_units"]}
    att = {u: c["province_id"] for c in w["combats"] for u in c.get("attacker_unit_ids") or []}
    rows, rep = focus.focus_orders(copy.deepcopy(d), state, set(), w_)
    val = {r["target"]: r for r in rep}
    print(f"== {g['month']}-{g['day']} {g['hour']}h 合围 {(state.get('operation') or {}).get('cut')}")
    by = defaultdict(list)
    for r in rows:
        if r["type"] != "move": continue
        goal = int(r["reason"].split("突破点 ")[1].split(" ")[0]); u = units[r["unit_id"]]
        by[goal].append(f"{r['unit_id']}{'快' if cv.unit_kind(u) in ('armor','motorized') else '步'} {u['province_id']}→{r['target']}" + (f"(原攻{att[r['unit_id']]})" if r["unit_id"] in att else ""))
    for goal, xs in by.items():
        v = val[goal]; print(f"   {goal} 价{v['value']} 守{v['defenders']}: " + "；".join(xs))
