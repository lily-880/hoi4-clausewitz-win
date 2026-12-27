"""Every division of ours that vanished: when, where, how big it was, its organisation and strength over its last beats, how many of his
attacked there, how many neighbouring provinces he held, and how many beats it had stood there. Organisation worn away and strength
left: beaten with no way out. Strength gone and organisation left: it could not retreat (the ability last_stand).
Reads captures only. Usage (cwd = project): how_lost.py <first stamp> <last stamp>"""
import json
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
sys.path[:0] = ["calling"]
import map_geometry as mg  # noqa: E402

before, past = {}, {}
for f in sorted(Path("research/claude_live").glob("tick_*_capture.json")):
    if not sys.argv[1] <= f.name[5:20] <= sys.argv[2]:
        continue
    j = json.loads(f.read_text(encoding="utf-8"))
    w, x, t = j["observation"]["world"], j["commander_ext"], j["observation"]["meta"]["game_time"]
    his = {e["province_id"] for e in x["enemy_border"]}
    attack = {c["province_id"]: len(c["attacker_unit_ids"]) for c in w.get("combats") or []}
    now = {u["unit_id"]: u for u in w["own_units"]}
    for i in set(before) - set(now):
        rows, size = past[i], sum(b["count"] for b in before[i]["template"]["battalions"])
        at = rows[-1][0]
        print(f"{t['month']}-{t['day']:02d} {size}营 省{at} | 组织度 {[r[1] for r in rows[-8:]]} 兵力 {[r[2] for r in rows[-8:]]}"
              f" 来攻 {[r[3] for r in rows[-6:]]} 敌占邻省 {rows[-1][4]}/{len(mg.land_neighbours(at))} 在此 {sum(r[0] == at for r in rows)} 拍")
    for i, u in now.items():
        p = u["province_id"]
        past.setdefault(i, []).append((p, round(u["organization"]), round((u.get("strength") or {}).get("current") or 0), attack.get(p, 0),
                                       sum(n in his for n in mg.land_neighbours(p))))
    before = now
