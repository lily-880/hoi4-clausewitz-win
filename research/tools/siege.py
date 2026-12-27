"""A siege day by day: python -I research/tools/siege.py <first stamp> <last stamp> <every> <province> ...
for each province: divisions in it (organisation, strength, supply), his attackers, our front line and reserve, neighbours still ours"""
import json, sys
from pathlib import Path
sys.stdout.reconfigure(encoding="utf-8")
sys.path[:0] = [str(Path(__file__).resolve().parents[2] / "calling")]
import map_geometry as mg  # noqa: E402
a, b, n = sys.argv[1:4]
P = [int(x) for x in sys.argv[4:]]
L, k, prev = Path("research/claude_live"), 0, {}
avg = lambda v: round(sum(v) / len(v)) if v else 0
for p in P: print(p, mg.terrain(p), "邻省", {x: (mg.terrain(x), mg.river(p, x)) for x in mg.land_neighbours(p)})
for f in sorted(L.glob("tick_*_capture.json")):
    if not a <= f.name[5:20] <= b: continue
    k += 1
    c = json.loads(f.read_text(encoding="utf-8")); w, x, t = c["observation"]["world"], c["commander_ext"], c["observation"]["meta"]["game_time"]
    U = {u["unit_id"]: u for u in w["own_units"]}; gone = {u: q for u, q in prev.items() if u not in U}; prev = {u: r["province_id"] for u, r in U.items()}
    lost = {p: sum(q == p for q in gone.values()) for p in P}
    if k % int(n) and not any(lost.values()): continue
    his = {e["province_id"] for e in x["enemy_border"]}; out = [f"{t['month']}-{t['day']:02d} {t['hour']:02d}时"]
    for p in P:
        us = [u for u in U.values() if u["province_id"] == p]; bt = [q for q in w["combats"] if q["province_id"] == p]
        org = lambda ids: avg([U[i].get("organization") or 0 for i in ids if i in U])
        s = f"{p}: {len(us)}师 组织{avg([u.get('organization') or 0 for u in us])} 体量{avg([(u.get('strength') or {}).get('current') or 0 for u in us])} 装备{avg([100 * ((u.get('strength') or {}).get('equipment_ratio') or 0) for u in us])} 补给{avg([100 * ((u.get('supply') or {}).get('ratio') or 0) for u in us])}"
        for q in bt:
            res = set((x.get("combat_reserves") or {}).get(str(q["combat_id"]), (x.get("combat_reserves") or {}).get(q["combat_id"], {})).get("defender") or []); fr = [i for i in q["defender_unit_ids"] if i not in res]
            s += f" 敌{len(q['attacker_unit_ids'])} 前{len(fr)}({org(fr)}) 后{len(res)}({org(res)})"
        s += f" 邻省失{sum(y in his for y in mg.land_neighbours(p))}/{len(mg.land_neighbours(p))}" + (f" 没了{lost[p]}" if lost[p] else "")
        out.append(s)
    print(" | ".join(out))
