# defence.py <log.jsonl> [first cap] [last cap]: battles where our divisions defend: his front line against ours, what we lose a day, how they end
import json, sys
from collections import defaultdict
from pathlib import Path
sys.stdout.reconfigure(encoding="utf-8"); lo, hi = sys.argv[2:4] if len(sys.argv) > 3 else ("", "~"); caps = {}
def own(name):
    if name not in caps:
        try:
            d = json.loads((Path("research/claude_live") / name).read_text(encoding="utf-8")); caps[name] = ({u["unit_id"] for u in d["observation"]["world"]["own_units"]}, {e["province_id"] for e in d["commander_ext"]["enemy_border"]})
        except Exception: caps[name] = (set(), set())
    return caps[name]
t = defaultdict(lambda: [0.0] * 5); prev = {}; fights = {}
for x in open(sys.argv[1], encoding="utf-8"):
    r = json.loads(x); cap = (r.get("cap") or "")[5:20]
    if not lo <= cap <= hi: prev = {}; continue
    h = r["clock"]["hour_tick"]; mine, foe = own(r["cap"])
    for b in r["b"]:
        o = prev.get(b["id"]); prev[b["id"]] = (h, b)
        if not set(b["df"] + b["dr"]) & mine: continue
        f = fights.setdefault(b["id"], {"p": b["p"], "from": h, "org": sum(u[1] for u in b["d"]), "n": []}); f["to"] = h; f["n"].append((len(b["af"]), len(b["ar"]), len(b["df"]), len(b["dr"]))); f["left"] = sum(u[1] for u in b["d"])
        if o and 0 < h - o[0] <= 13 and o[1]["df"] and o[1]["af"]:
            q = o[1]; dt = (h - o[0]) / 24; k = len(q["af"]) / len(q["df"]); c = ("<1", "1-2", "2-3", "≥3")[(k >= 1) + (k >= 2) + (k >= 3)]
            t[c][0] += len(q["af"]) * dt; t[c][1] += max(0, b["dl"] - q["dl"]); t[c][2] += max(0, b["al"] - q["al"]); t[c][3] += len(q["df"]) * dt
lost = {p for c in caps.values() for p in c[1]}
end = max(caps) if caps else None
for k in ("<1", "1-2", "2-3", "≥3"):
    v = t[k]
    if v[0]: print(f"敌我前排比 {k}: 敌 {v[0]:.0f} 师·天、我 {v[3]:.0f} 师·天；敌每师每天打掉我 {v[1] / v[0]:.1f}，我每师每天打掉敌 {v[2] / v[3]:.1f}")
won = [f for f in fights.values()]; print("防守战", len(won), "场")
by = defaultdict(lambda: [0, 0, 0.0])
for f in won:
    k = max(n[0] for n in f["n"]) / max(1, max(n[2] for n in f["n"])); c = ("<1", "1-2", "2-3", "≥3")[(k >= 1) + (k >= 2) + (k >= 3)]; gone = f["left"] <= 3 * max(1, f["n"][-1][2]) or f["left"] < .12 * f["org"]; by[c][0] += 1; by[c][1] += gone; by[c][2] += (f["to"] - f["from"]) / 24
for c, v in sorted(by.items()): print("最多时敌我比", c, v[0], "场，被打垮", v[1], "平均", round(v[2] / v[0], 1), "天")
