# stalled_ratio.py <kind> <first> <last> <out.json>: every 2 days of each battle of ours from day 4 on: org fall in 4 days, org of both sides, divisions; taken within 8 days? cost of these 8 days
import sys, json
from pathlib import Path
sys.stdout.reconfigure(encoding="utf-8"); sys.path[:0] = ["calling"]
import decide_v0
kind, a, b, out = sys.argv[1:5]
R = Path("research/claude_live")
caps = [f for f in sorted(R.glob("tick_*_capture.json")) if a <= f.name[5:20] <= b]
logs = [(f.stem.split("_", 1)[1], f) for f in sorted((R / kind).glob(f"{kind}_*.json")) if a <= f.stem.split("_", 1)[1] <= b + "z"]
hour = lambda g: (g["month"] * 31 + g["day"]) * 24 + g["hour"]
fights, done = {}, []
for f in caps:
    d = decide_v0.load_input(f, None, True); t = hour(d["meta"]["game_time"])
    ground = {e["province_id"] for e in d["_ext"]["enemy_border"]}
    L = next((json.loads(g.read_text(encoding="utf-8")) for s, g in logs if s >= f.name[5:20]), None) or {}
    org = {int(p): o for m in (L.get("front_org") or {}).values() for p, o in m.items()}
    foes = {u["unit_id"]: u.get("organization") or 0 for u in d["world"]["visible_units"]}
    mine = {u["unit_id"]: u.get("organization") or 0 for u in d["world"]["own_units"]}
    now = {c["province_id"]: c for c in d["world"]["combats"] if c["province_id"] in ground and c.get("attacker_unit_ids")}
    for p, x in list(fights.items()):
        if p not in now and t - x["t"][-1] > 12: x["won"] = p not in ground; x["end"] = t; done.append(fights.pop(p))
    for p, c in now.items():
        x = fights.setdefault(p, {"p": p, "t": [], "org": [], "n": [], "us": []})
        x["t"].append(t); x["org"].append(max(org.get(p, 0), sum(foes.get(u, 0) for u in c.get("defender_unit_ids") or [])))
        x["n"].append(len(c["attacker_unit_ids"])); x["us"].append(sum(mine.get(u, 0) for u in c["attacker_unit_ids"]))
    last = t
rows = []
for x in done + [dict(x, won=None, end=last) for x in fights.values()]:
    for day in range(4, 60, 2):
        t1 = x["t"][0] + 24 * day
        if t1 > x["t"][-1]: break
        i = max(k for k, t in enumerate(x["t"]) if t <= t1); j = max(k for k, t in enumerate(x["t"]) if t <= t1 - 96)
        if x["won"] is None and last - t1 < 192: continue
        fall = (x["org"][j] - x["org"][i]) / 4
        cost = sum(min(24, x["t"][k + 1] - x["t"][k]) / 24 * x["n"][k] for k in range(i, len(x["t"]) - 1) if x["t"][k] <= t1 + 192)
        first = sum(min(24, x["t"][k + 1] - x["t"][k]) / 24 * x["n"][k] for k in range(i, len(x["t"]) - 1) if x["t"][k] <= t1 + 48)
        rows.append({"p": x["p"], "n": x["n"][i], "foe": round(x["org"][i], 1), "us": round(x["us"][i], 1), "fall": round(fall, 2),
                     "taken": bool(x["won"]) and x["end"] - t1 <= 192, "cost": round(cost, 1), "two": round(first, 1)})
Path(out).write_text(json.dumps(rows), encoding="utf-8"); print(out[-12:], len(rows))
