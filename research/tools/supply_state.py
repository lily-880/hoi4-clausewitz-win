"""Supply of our divisions in the enemy's country beat by beat: how many fight with little of it, how
fast the battles go against the supply of the attackers, where they are crowded.
Usage: python -I research/tools/supply_state.py <since> <until>"""
import json, sys
from collections import defaultdict
from datetime import datetime, timedelta
from pathlib import Path
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "calling"), str(ROOT / "scripts")]
import decide_v0
since, until = sys.argv[1:3]
pol = set(json.loads((ROOT / "research/rules_fixtures/start_0814_land.json").read_text())["POL"])
print("日期        境内师数 平均补给 <0.3 0.3~0.6 ≥0.6 | 进攻中的师 平均补给 <0.3 | 最挤的省（师数/补给）")
for f in sorted((ROOT / "research/claude_live").glob("tick_*_capture.json")):
    if not since <= f.name[5:20] <= until:
        continue
    d = decide_v0.load_input(f, None, True); g = d["meta"]["game_time"]; w = d["world"]
    r = lambda u: (u.get("supply") or {}).get("ratio") or 0.0
    mine = [u for u in w["own_units"] if u.get("province_id") in pol]
    att = {x for c in w.get("combats") or [] for x in c.get("attacker_unit_ids") or []}
    a = [r(u) for u in w["own_units"] if u["unit_id"] in att]
    s = [r(u) for u in mine]
    at = defaultdict(list)
    for u in mine:
        at[u["province_id"]].append(r(u))
    top = sorted(at.items(), key=lambda x: -len(x[1]))[:4]
    avg = lambda v: sum(v) / len(v) if v else 0
    print(f"{g['month']}-{g['day']:02d} {g['hour']:02d}h  {len(s):4d}  {avg(s):.2f}  {sum(x < .3 for x in s):3d} {sum(.3 <= x < .6 for x in s):3d} {sum(x >= .6 for x in s):3d}  | {len(a):3d}  {avg(a):.2f}  {sum(x < .3 for x in a):3d} | " + "  ".join(f"{p}:{len(v)}/{avg(v):.2f}" for p, v in top))
