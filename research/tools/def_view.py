# def_view.py <first> <last> [step days] : a campaign on the weaker side, from the captures: own provinces, how near to surrender, divisions, organisation, battles; the attack orders of the rules by the odds
import json, sys, bisect
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
sys.stdout.reconfigure(encoding="utf-8"); L = Path("research/claude_live"); a, b = sys.argv[1:3]; step = float(sys.argv[3]) if len(sys.argv) > 3 else 3
logs = {f.stem[6:]: f for f in (L / "rules").glob("rules_*.json")}; keys = sorted(logs); last = None; odds = Counter(); kinds = Counter(); eff = defaultdict(float); prev = None
for f in sorted(f for f in L.glob("tick_*_capture.json") if a <= f.name[5:20] <= b):
    c = json.loads(f.read_text(encoding="utf-8")); g = c["observation"]["meta"]["game_time"]; t = datetime(g["year"], g["month"], g["day"], min(23, g["hour"])); w = c["observation"]["world"]; x = c["commander_ext"]; own = {u["unit_id"]: u for u in w["own_units"]}; res = x.get("combat_reserves") or {}
    att = deff = 0; ka = []
    for q in w["combats"]:
        r = res.get(str(q["combat_id"])) or {}; A, D = q.get("attacker_unit_ids") or [], q.get("defender_unit_ids") or []; fa = [u for u in A if u not in set(r.get("attacker") or [])]; fd = [u for u in D if u not in set(r.get("defender") or [])]
        if any(u in own for u in A): att += 1; k = len(fa) / max(1, len(fd)); ka.append(k); eff["<1.5" if k < 1.5 else "1.5-3" if k < 3 else "≥3"] += len([u for u in A if u in own]) * ((t - prev).total_seconds() / 86400 if prev else 0)
        if any(u in own for u in D): deff += 1
    i = bisect.bisect_left(keys, f.name[5:20])
    if i < len(keys):
        for o in json.loads(logs[keys[i]].read_text(encoding="utf-8")).get("unit_orders") or []: kinds[(o["type"], o["reason"][3:7])] += 1
    prev = t
    if last is None or (t - last).total_seconds() >= step * 86400 - 3600:
        last = t; s = x.get("own_surrender") or {}; orgs = [u["organization"] for u in own.values()]
        print(t.strftime("%m-%d %Hh"), "本国省", x.get("own_controlled_provinces"), "本国投降进度", s.get("progress_pct"), "师", len(own), "平均组织度", round(sum(orgs) / max(1, len(orgs))), "低于30的", sum(o < 30 for o in orgs), "进攻", att, "防守", deff, "敌方省", x.get("enemy_controlled_provinces"))
print("进攻师·天（按前排比）", {k: round(v) for k, v in eff.items()}); print("命令", kinds.most_common(12))
