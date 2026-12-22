"""What every division does, beat by beat: attacking, pinned in a defence, marching, idle at the
front, idle behind it, too little organisation; and how well they are supplied.
Usage: python -I research/tools/division_states.py <since stamp> <until stamp> [rules|hybrid]"""
import glob, json, sys
from pathlib import Path
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "calling"), str(ROOT / "scripts")]
import decide_v0, map_geometry as mg
since, until = sys.argv[1], sys.argv[2]
KEYS = ["进攻", "被钉住", "行军·去打", "行军·挪动", "闲·前线", "闲·后方", "组织低", "守备军"]
print("日期          " + " ".join(f"{k:>5}" for k in KEYS) + " | 进攻师组织 | 补给<0.3的师 全军/前线 | 前线省数")
for f in sorted(glob.glob(str(ROOT / "research/claude_live/tick_*_capture.json"))):
    st = Path(f).name[5:20]
    if not since <= st <= until: continue
    d = decide_v0.load_input(Path(f), None, True); g = d["meta"]["game_time"]; w = d["world"]
    U = {u["unit_id"]: u for u in w["own_units"]}
    att = {u for c in w["combats"] for u in c.get("attacker_unit_ids") or [] if u in U}
    dfn = {u for c in w["combats"] for u in c.get("defender_unit_ids") or [] if u in U} - att
    enemy = {e["province_id"] for e in d["_ext"]["enemy_border"] if (e.get("controller") or {}).get("tag") == "POL"}
    front = {n for p in enemy for n in mg.land_neighbours(p)} - enemy
    west = {e["province_id"] for e in d["_ext"]["enemy_border"] if (e.get("controller") or {}).get("tag") != "POL"}
    wring = {n for p in west for n in mg.land_neighbours(p)}
    c = dict.fromkeys(KEYS, 0); low = lowf = 0
    for uid, u in U.items():
        q = u["province_id"]; path = (u.get("order") or {}).get("path_province_ids") or []; s = (u.get("supply") or {}).get("ratio")
        if s is not None and s < 0.3: low += 1; lowf += q in front
        if uid in att: k = "进攻"
        elif uid in dfn: k = "被钉住"
        elif q in wring and q not in front: k = "守备军"
        elif path: k = "行军·去打" if path[-1] in enemy else "行军·挪动"
        elif (u.get("organization") or 0) < 45: k = "组织低"
        elif q in front: k = "闲·前线"
        else: k = "闲·后方"
        c[k] += 1
    ao = [U[u]["organization"] for u in att]
    print(f"{g['month']}-{g['day']:<2} {g['hour']:>2}h    " + " ".join(f"{c[k]:>7}" for k in KEYS) + f" | {sum(ao)/len(ao) if ao else 0:>6.0f}     | {low:>3}/{lowf:<3}   | {len(front & {u['province_id'] for u in U.values()})}")
