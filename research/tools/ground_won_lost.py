# Every enemy province that became ours: by a per-division order of ours or by the plan, after a battle or empty. ground_won_lost.py <kind> <first> <last>
import json, sys
from collections import Counter, defaultdict
from pathlib import Path
sys.stdout.reconfigure(encoding="utf-8")
kind, a, b = sys.argv[1:4]; R = Path("research/claude_live")
caps = [f for f in sorted(R.glob("tick_*_capture.json")) if a <= f.name[5:20] <= b]
logs = [(f.stem.split("_", 1)[1], f) for f in sorted((R / kind).glob(f"{kind}_*.json")) if a <= f.stem.split("_", 1)[1] <= b + "z"]
prev, ordered, fought, out, by_day, lost = None, {}, {}, Counter(), defaultdict(Counter), Counter()
for k, f in enumerate(caps):
    c = json.loads(f.read_text(encoding="utf-8")); E = c["commander_ext"]; w = c["observation"]["world"]; g = c["observation"]["meta"]["game_time"]
    foe = {e["province_id"]: e["controller"]["tag"] for e in E["enemy_border"]}; own = {o["province_id"] for o in E["own_border"]}
    here = Counter(u.get("province_id") for u in w["own_units"]); mine = {u["unit_id"] for u in w["own_units"]}
    if prev is not None:
        for p, tag in prev["foe"].items():
            if p not in foe and (p in own or here.get(p)):
                how = ("我们的命令" if k - ordered.get(p, -99) <= 8 else "作战计划") + ("，打下来的" if k - fought.get(p, -99) <= 2 else "，走进空省")
                out[tag, how] += 1; by_day[tag][how] += 1
        for p in prev["own"]:
            if p in foe: lost[foe[p]] += 1
    for cb in w["combats"]:
        if set(cb.get("attacker_unit_ids") or []) & mine: fought[cb["province_id"]] = k
    L = next((json.loads(x.read_text(encoding="utf-8")) for s, x in logs if s >= f.name[5:20]), None)
    for o in (L or {}).get("unit_orders") or []:
        if o.get("type") == "attack":
            for p in o.get("target_province_ids") or []: ordered[p] = k
    prev = {"foe": foe, "own": own}
print(len(caps), "拍；拿下", sum(out.values()), "省，丢掉（紧邻敌军的）", dict(lost))
for how in ("我们的命令，走进空省", "我们的命令，打下来的", "作战计划，走进空省", "作战计划，打下来的"):
    print(" ", how, {t: n for (t, h), n in sorted(out.items(), key=lambda x: -x[1]) if h == how})
