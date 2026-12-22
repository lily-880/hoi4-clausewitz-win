"""What became of every division order of a run: did a moved division arrive, did an attacking one attack."""
import sys, glob, json, math
from pathlib import Path
from collections import Counter
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
root = Path.cwd(); since, until = sys.argv[1:3]
sys.path[:0] = [str(root / "calling"), str(root / "scripts")]
import decide_v0, map_geometry as mg, commander_view as cv
from datetime import datetime, timedelta
beats = []
for f in sorted(glob.glob("research/claude_live/tick_*_capture.json")):
    st = Path(f).name[5:20]
    if not since <= st <= until: continue
    d = decide_v0.load_input(Path(f), None, True); g = d["meta"]["game_time"]; w = d["world"]
    at = datetime(g["year"], g["month"], g["day"]) + timedelta(hours=g["hour"])
    units = {u["unit_id"]: (u.get("province_id"), ((u.get("order") or {}).get("path_province_ids") or []), cv.unit_kind(u) in ("armor", "motorized"), u.get("organization")) for u in w["own_units"]}
    att = {}
    for c in w["combats"]:
        for x in c.get("attacker_unit_ids") or []: att.setdefault(x, set()).add(c["province_id"])
    try: dec = json.load(open(f.replace("_capture", "_decide"), encoding="utf-8"))
    except OSError: dec = {"tick": {}}
    beats.append((at, units, att, (dec["tick"].get("executed") or [])))
res = {"move": Counter(), "attack": Counter()}; ex = []
for i, (at, units, att, done) in enumerate(beats[:-1]):
    nxt = beats[i+1]; nx2 = beats[i+2] if i + 2 < len(beats) else None
    for e in done:
        if e.get("type") not in res or not e.get("ok"): continue
        u, dest = e["unit"], e["dest"]; fast = units.get(u, (None, [], None, 0))[2]
        a = nxt[1].get(u); b = nx2[1].get(u) if nx2 else None
        if a is None: res[e["type"]][(fast, "没了")] += 1; continue
        k = ("到了" if a[0] == dest else "攻击中" if dest in nxt[2].get(u, ()) else "还在路上" if a[1] and a[1][-1] == dest else
             "第二拍到" if b and b[0] == dest else "改去别处" if a[1] else "停在原地" if a[0] == units[u][0] else "停在别处")
        res[e["type"]][(fast, k)] += 1
        if k in ("改去别处", "停在原地", "停在别处"): ex.append((at.strftime("%m-%d"), e["type"], u, "快" if fast else "步", units[u][0], "→", dest, "实在", a[0], "路线末", (a[1] or [None])[-1], "在攻", sorted(nxt[2].get(u, ()))))
for t, c in res.items():
    for fast in (True, False):
        print({"move": "调动", "attack": "进攻"}[t], "快速师" if fast else "步兵", {k[1]: v for k, v in sorted(c.items(), key=lambda x: -x[1]) if k[0] == fast})
if len(sys.argv) > 3:
    for x in ex: print("  ", *x)
