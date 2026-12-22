"""For one beat: every enemy border province (value, defenders, attackers, days now / with everything near) and what the idle divisions next to it do."""
import json, sys, glob
from pathlib import Path
from collections import Counter, defaultdict
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path[:0] = ["calling", "scripts"]
import decide_v0, focus, doctrine, grab, map_geometry as mg, staff, commander_view as cv
stamp = sys.argv[1]; kind = sys.argv[2] if len(sys.argv) > 2 else "rules"
cap = [f for f in sorted(glob.glob("research/claude_live/tick_*_capture.json")) if Path(f).name[5:20] >= stamp][0]
st = Path(cap).name[5:20]
log = next(f for f in sorted(glob.glob(f"research/claude_live/{kind}/{kind}_*.json")) if Path(f).stem.split("_", 1)[1] >= st)
L = json.load(open(log, encoding="utf-8"))
doc = decide_v0.load_input(Path(cap), None, True); w = doc["world"]; g = doc["meta"]["game_time"]
seen = {}
for tag, m in (L.get("front_seen") or {}).items():
    for p, n in m.items(): seen[int(p)] = seen.get(int(p), 0) + n
class W:
    def divisions_in(self, tag, provs): return {p: seen[p] for p in provs if seen.get(p)}
units = {u["unit_id"]: u for u in w["own_units"]}
held = {e["province_id"]: (e.get("controller") or {}).get("tag") for e in doc["_ext"]["enemy_border"]}
en = grab.offensive_enemies(doc)
fight = set()
for c in w["combats"]:
    fight |= set(c.get("attacker_unit_ids") or []) | set(c.get("defender_unit_ids") or [])
dfn_units = set((L.get("state") or {}).get("defense_units") or [])
foreign = {b["province_id"]: b["friendly_controller"] for b in doc["_ext"]["own_border"] if b.get("friendly_controller")}
idle = defaultdict(list); cls = Counter()
for uid, u in units.items():
    q = u["province_id"]; r = (u.get("order") or {}).get("path_province_ids") or []
    if uid in dfn_units: cls["防守集团军"] += 1; continue
    front = any(held.get(n) in en for n in mg.land_neighbours(q))
    if uid in fight: cls["在战斗"] += 1; continue
    if r: cls["在行军" + ("(前线)" if front else "(后方)")] += 1; continue
    if (u.get("organization") or 0) < focus.MIN_ORG: cls["组织度低"] += 1; continue
    if q in foreign: cls["闲·站在中立地"] += 1
    else: cls["闲·前线" if front else "闲·后方"] += 1
    idle[q].append(uid)
print(f"{g['month']}-{g['day']} {g['hour']}h 我军 {len(units)}：{dict(cls)}")
cities = [(k["province_id"], float(k.get("surrender_gain_pct") or 0)) for t in en for k in staff.key_targets(doc, t)]
ct = {}
for c in w["combats"]: ct.setdefault(c["province_id"], set()).update(x for x in c.get("attacker_unit_ids") or [] if x in units)
foes = {u["unit_id"]: u for u in w["visible_units"]}
for p in sorted((p for p, t in held.items() if t in en), key=lambda p: -focus.value_of(p, cities, set())):
    ring = [q for q in mg.land_neighbours(p) if idle.get(q)]
    allring = [q for q in mg.land_neighbours(p) if any(u["province_id"] == q for u in units.values())]
    print(f"  {p:>6} 价值{focus.value_of(p, cities, set()):6.2f} 守{seen.get(p, 0)} {str(mg.terrain(p)):8} 正攻{len(ct.get(p, ()))} 我方邻省{allring} 其中闲师{ {q: len(idle[q]) for q in ring} }")
