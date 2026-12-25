"""Where the attacking division-days of a run went: battles that took the province, those that did not, those still running at the end; by length.
attack_effort.py <since> <until>"""
import sys
from collections import defaultdict
from datetime import datetime
from pathlib import Path
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
root = Path.cwd(); sys.path[:0] = [str(root / "calling")]
import decide_v0
since, until = sys.argv[1:3]
fs = [f for f in sorted((root / "research/claude_live").glob("tick_*_capture.json")) if since <= f.name[5:20] <= until]
ep, done, last = {}, [], None; tot = 0.0; held = []
for f in fs:
    d = decide_v0.load_input(f, None, True); w, e, g = d["world"], d["_ext"], d["meta"]["game_time"]
    t = datetime(g["year"], g["month"], g["day"], min(23, g["hour"])); dt = (t - last).total_seconds() / 86400 if last else 0; last = t
    mine = {u["unit_id"]: u for u in w["own_units"]}; foe = {b["province_id"] for b in e["enemy_border"]}; tot += len(mine) * dt
    vis = {u["unit_id"]: u for u in w["visible_units"]}; now = {}
    for c in w["combats"]:
        a = [i for i in c.get("attacker_unit_ids") or [] if i in mine]
        if a: now.setdefault(c["province_id"], [set(), set()]); now[c["province_id"]][0].update(a); now[c["province_id"]][1].update(c.get("defender_unit_ids") or [])
    for p in [p for p in ep if p not in now]:
        x = ep.pop(p); x["won"] = False; x["end"] = t; done.append(x)
    held.append((t, foe))
    for p, (a, df) in now.items():
        x = ep.setdefault(p, {"p": p, "t0": t, "effort": 0.0, "org": [], "n": []}); x["effort"] += len(a) * dt; x["n"].append(len(a)); x["last"] = t
        x["org"].append(round(sum(vis[i].get("organization") or 0 for i in df if i in vis)))
for x in ep.values(): x["won"] = None; x["end"] = last; done.append(x)
for x in done:
    if x["won"] is False: x["won"] = any(x["p"] not in fo for t_, fo in held if 0 <= (t_ - x["end"]).total_seconds() <= 3 * 86400)
E = sum(x["effort"] for x in done); print(f"全部师·天 {tot:.0f}，其中进攻 {E:.0f}（{E / tot:.0%}），战斗 {len(done)} 场")
for name, w_ in (("拿下", True), ("没打下", False), ("到最后还在打", None)):
    r = [x for x in done if x["won"] is w_]
    if not r: continue
    print(f"{name:<7} {len(r):>3} 场  师·天 {sum(x['effort'] for x in r):>5.0f}（{sum(x['effort'] for x in r) / E:.0%}）", end="  ")
    for lo, hi in ((0, 2), (2, 4), (4, 7), (7, 12), (12, 99)):
        q = [x for x in r if lo <= (x["end"] - x["t0"]).total_seconds() / 86400 < hi]; print(f"{lo}-{hi}天: {len(q)}场/{sum(x['effort'] for x in q):.0f}", end="  ")
    print()
big = sorted((x for x in done if x["won"] is not True), key=lambda x: -x["effort"])[:12]
for x in big: print(f"  {x['p']} {x['t0']:%m-%d}～{x['end']:%m-%d} 师·天 {x['effort']:.0f} 参战 {x['n'][0]}→{x['n'][-1]} 最多{max(x['n'])} 敌组织度 {x['org'][0]}→{x['org'][len(x['org'])//2]}→{x['org'][-1]} {'没打下' if x['won'] is False else '还在打'}")
