"""What became of the provinces the focus module attacked: days until ours, against its own estimate; and the day's attackers in battle."""
import json, sys, glob
from pathlib import Path
from datetime import datetime
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path[:0] = ["calling", "scripts"]
import decide_v0
since = sys.argv[1]; until = sys.argv[2] if len(sys.argv) > 2 else "99999999"
kind = sys.argv[3] if len(sys.argv) > 3 else "rules"
caps = [f for f in sorted(glob.glob("research/claude_live/tick_*_capture.json")) if since <= Path(f).name[5:20] <= until]
logs = [f for f in sorted(glob.glob(f"research/claude_live/{kind}/{kind}_*.json")) if since <= Path(f).stem.split("_", 1)[1] <= until]
def gt(g): return datetime(g["year"], g["month"], g["day"], g["hour"])
beats = []
for f in caps:
    d = decide_v0.load_input(Path(f), None, True); w = d["world"]; me = d["meta"]["player_country"]["index"]
    ours = {p["province_id"] for p in w["provinces"] if (p.get("controller") or {}).get("index") == me}
    att = {}
    for c in w["combats"]:
        att.setdefault(c["province_id"], set()).update(c.get("attacker_unit_ids") or [])
    mine = {u["unit_id"]: u for u in w["own_units"]}
    beats.append({"t": gt(d["meta"]["game_time"]), "ours": ours, "att": {p: len([x for x in a if x in mine]) for p, a in att.items()},
                  "at": {u["unit_id"]: u["province_id"] for u in mine.values()}, "battles": sum(1 for p in att if p not in ours)})
first = {}; hist = {}
for f in logs:
    d = json.load(open(f, encoding="utf-8")); t = gt(d["game"])
    for r in d.get("focus") or []:
        first.setdefault(r["target"], (t, r)); hist.setdefault(r["target"], []).append((t, r))
print("目标 首次下令 价值 守军 预计天数 → 实际（天）｜每拍参战师数")
done = est = 0
for p, (t, r) in sorted(first.items(), key=lambda x: x[1][0]):
    took = next((b["t"] for b in beats if b["t"] > t and p in b["ours"]), None)
    line = [b["att"].get(p, 0) for b in beats if b["t"] >= t and (took is None or b["t"] <= took)][:14]
    real = f"{(took - t).total_seconds()/86400:.1f}" if took else "未拿下"
    print(f"{p:>6} {t:%m-%d} {r['value']:>6} 守{r['defenders']} 预计{r['days'][1]:>5} → {real:>6}｜{line}")
print("目标数", len(first), "已拿下", sum(1 for p, (t, r) in first.items() if any(b["t"] > t and p in b["ours"] for b in beats)))
