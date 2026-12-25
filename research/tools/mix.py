# mix.py <log.jsonl> [first cap] [last cap]: how the attack effort is split by the ratio of the front lines, how much organisation each class took, what is lost by not massing
import json, sys
from collections import defaultdict
sys.stdout.reconfigure(encoding="utf-8"); lo, hi = (sys.argv[2:4] + ["", "~"])[:2] if len(sys.argv) > 3 else ("", "~")
t = defaultdict(lambda: [0.0] * 4); prev = {}; ours = None; caps = {}
from pathlib import Path
def own(name):
    if name not in caps:
        try: caps[name] = {u["unit_id"] for u in json.loads((Path("research/claude_live") / name).read_text(encoding="utf-8"))["observation"]["world"]["own_units"]}
        except Exception: caps[name] = set()
    return caps[name]
for x in open(sys.argv[1], encoding="utf-8"):
    r = json.loads(x); cap = (r.get("cap") or "")[5:20]
    if not lo <= cap <= hi: prev = {}; continue
    h = r["clock"]["hour_tick"]; mine = own(r["cap"])
    for b in r["b"]:
        o = prev.get(b["id"]); prev[b["id"]] = (h, b)
        if not (o and 0 < h - o[0] <= 13 and o[1]["df"]) or not set(o[1]["af"] + o[1]["ar"]) & mine: continue
        q = o[1]; dt = (h - o[0]) / 24; k = len(q["af"]) / len(q["df"]); c = "预备" if False else ("<1.5", "1.5-3", "3-6", ">6")[(k >= 1.5) + (k >= 3) + (k >= 6)]
        t[c][0] += len(q["af"]) * dt; t[c][1] += max(0, b["dl"] - q["dl"]); t[c][2] += max(0, b["al"] - q["al"]); t["预备队"][0] += len(q["ar"]) * dt
tot = sum(v[0] for v in t.values()); print("进攻", round(tot), "师·天；打掉", round(sum(v[1] for v in t.values())), "自己掉", round(sum(v[2] for v in t.values())))
for k in ("<1.5", "1.5-3", "3-6", ">6", "预备队"):
    v = t[k]
    if v[0]: print(f"  {k}: {v[0]:.0f} 师·天（{v[0] / tot:.0%}），每师每天打掉 {v[1] / v[0]:.1f}，自己掉 {v[2] / v[0]:.1f}")
