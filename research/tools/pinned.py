"""How many of our divisions stand in a defensive battle against how few attackers, beat by beat.
Usage: python -I research/tools/pinned.py <since stamp> <until stamp>"""
import glob, sys
from pathlib import Path
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "calling"), str(ROOT / "scripts")]
import decide_v0
since, until = sys.argv[1], sys.argv[2]
print("日期        进攻中 防守中 (其中敌军攻方) | 攻守兼有 | 防守最集中的省：我师数/敌攻方数")
tot = []
for f in sorted(glob.glob(str(ROOT / "research/claude_live/tick_*_capture.json"))):
    if not since <= Path(f).name[5:20] <= until: continue
    d = decide_v0.load_input(Path(f), None, True); g = d["meta"]["game_time"]; w = d["world"]
    U = {u["unit_id"]: u for u in w["own_units"]}
    att, dfn, enemy, rows = set(), set(), 0, []
    for c in w["combats"]:
        a = [u for u in c.get("attacker_unit_ids") or [] if u in U]; b = [u for u in c.get("defender_unit_ids") or [] if u in U]
        att |= set(a); dfn |= set(b)
        if b:
            e = len(c.get("attacker_unit_ids") or []); enemy += e; rows.append((len(b), e, c["province_id"]))
    both = att & dfn; rows.sort(reverse=True)
    tot.append((len(att), len(dfn), enemy))
    print(f"{g['month']}-{g['day']:<2} {g['hour']:>2}h   {len(att):>4}   {len(dfn):>4}   ({enemy:>2})        {len(both):>3}      {[(p, f'{n}/{e}') for n, e, p in rows[:6]]}")
n = len(tot) or 1
print("平均 进攻", round(sum(x[0] for x in tot) / n, 1), "防守", round(sum(x[1] for x in tot) / n, 1), "敌攻方", round(sum(x[2] for x in tot) / n, 1))
