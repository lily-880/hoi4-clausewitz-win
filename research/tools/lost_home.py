# lost_home.py <kind> <first> <last> <pid>: beat by beat around a home province that was lost: who stood there and next to it, the enemy stacks, what the home rules said and ordered
import bisect, json, sys
from pathlib import Path
sys.stdout.reconfigure(encoding="utf-8"); sys.path[:0] = ["calling"]
import map_geometry as mg
L = Path("research/claude_live"); kind, a, b, p = sys.argv[1], sys.argv[2], sys.argv[3], int(sys.argv[4]); logs = {f.stem.split("_", 1)[1]: f for f in (L / kind).glob(f"{kind}_*.json")}; keys = sorted(logs); ring = mg.land_neighbours(p)
print("邻省", {q: (mg.terrain(q), round(mg.dist(p, q) or 0)) for q in ring}, "地形", mg.terrain(p))
for f in sorted(f for f in L.glob("tick_*_capture.json") if a <= f.name[5:20] <= b):
    c = json.loads(f.read_text(encoding="utf-8")); g = c["observation"]["meta"]["game_time"]; w = c["observation"]["world"]; i = bisect.bisect_left(keys, f.name[5:20]); d = json.loads(logs[keys[i]].read_text(encoding="utf-8")) if i < len(keys) else {}
    at = {}; foe = {}
    for u in w["own_units"]:
        if u["province_id"] in [p, *ring]: at.setdefault(u["province_id"], []).append(f"{u['unit_id']}·{u['organization']:.0f}" + (f"→{u['order']['path_province_ids'][-1]}" if (u.get("order") or {}).get("path_province_ids") else ""))
    for u in w["visible_units"]:
        if u["province_id"] in [p, *ring]: foe[u["province_id"]] = foe.get(u["province_id"], 0) + 1
    fights = [(q["province_id"], len(q.get("attacker_unit_ids") or []), len(q.get("defender_unit_ids") or [])) for q in w["combats"] if q["province_id"] in [p, *ring]]; h = d.get("home") or {}
    print(g["month"], g["day"], g["hour"], "失守" if p in (h.get("lost") or []) else "", "我", at, "敌", foe, "战斗", fights, "危险", {k: v for k, v in (h.get("danger") or {}).items() if int(k) in [p, *ring]}, "空", p in (h.get("open") or []), "无人可派", p in (h.get("without") or []), "守备", {u: q for u, q in (h.get("guards") or {}).items() if q in [p, *ring]}, "增援", {u: q for u, q in (h.get("relief") or {}).items() if q[1] == p}, "命令", [(o["type"], o["subject"]["unit_ids"], o.get("target_province_ids"), o["reason"][3:12]) for o in d.get("unit_orders") or [] if p in (o.get("target_province_ids") or []) or set(o["subject"]["unit_ids"]) & {u["unit_id"] for u in w["own_units"] if u["province_id"] == p}])
