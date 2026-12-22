"""How soon our divisions reach the enemy: per beat how many stand next to him, attack, are on the
way by strategic redeployment (organisation held at a tenth), how far the rest is.
  python -I research/tools/front_arrival.py <since> <until>"""
import glob, json, sys
from collections import Counter, deque
from pathlib import Path
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path[:0] = ["calling", "scripts"]
import decide_v0, map_geometry as mg, commander_view as cv, staff
since, until = sys.argv[1:3]
for f in sorted(glob.glob("research/claude_live/tick_*_capture.json")):
    st = Path(f).name[5:20]
    if not since <= st <= until: continue
    d = decide_v0.load_input(Path(f), None, True); g = d["meta"]["game_time"]; w = d["world"]
    held = {e["province_id"] for e in d["_ext"]["enemy_border"] if (e.get("controller") or {}).get("tag") in staff.__dict__.get("PRIMARY", {"POL"})}
    guard = {p["prov"] for s in cv.border_sections(d) if s["role"] == "home_defense" for p in s["provinces"]}
    far = {p: 0 for p in held}; dq = deque(held)
    while dq:
        p = dq.popleft()
        if far[p] >= 12: continue
        for n in mg.land_neighbours(p):
            if n not in far: far[n] = far[p] + 1; dq.append(n)
    att = {u for c in w["combats"] for u in c.get("attacker_unit_ids") or []}
    dfn = {u for c in w["combats"] for u in c.get("defender_unit_ids") or []}
    hops = Counter(); orgs = Counter(); moving = Counter(); n = Counter()
    for u in w["own_units"]:
        q = u["province_id"]; o = u.get("organization") or 0; h = far.get(q, 13)
        path = (u.get("order") or {}).get("path_province_ids") or []
        if q in guard: n["西线"] += 1; continue
        n["一线" if h == 1 else "二线" if h <= 3 else "4-6省" if h <= 6 else "更远"] += 1
        if u["unit_id"] in att: n["进攻"] += 1
        if u["unit_id"] in dfn: n["防守"] += 1
        if h == 1 and u["unit_id"] not in att and u["unit_id"] not in dfn: n["一线闲" if o >= 45 else "一线疲惫"] += 1
        if h > 1: n["后方在走" if path else "后方不动"] += 1
        if o < 12: n["低组织(铁路)"] += 1
    keys = ["一线", "二线", "4-6省", "更远", "西线", "进攻", "防守", "一线闲", "一线疲惫", "后方在走", "后方不动", "低组织(铁路)"]
    print(f"{g['month']}-{g['day']:>2} {g['hour']:>2}h 敌边境省 {len(held):>2} | " + " ".join(f"{k}{n[k]}" for k in keys))
