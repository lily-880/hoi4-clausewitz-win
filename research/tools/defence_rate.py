"""What a defensive battle costs us a day, by how many fight in the front line on both sides (from our captures).

  python -I research/tools/defence_rate.py <first stamp> <last stamp> <rows.json>     collects the rows of one game
  python -I research/tools/defence_rate.py table <rows.json> [<rows.json> ...]        prints the table over several
"""
import json
import sys
from collections import defaultdict
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
L = Path(__file__).resolve().parents[1] / "claude_live"


def collect(a: str, b: str) -> list:
    rows, prev, when = [], {}, None
    for f in sorted(L.glob("tick_*_capture.json")):
        if not a <= f.name[5:20] <= b:
            continue
        c = json.loads(f.read_text(encoding="utf-8")); w, x, g = c["observation"]["world"], c["commander_ext"], c["observation"]["meta"]["game_time"]
        at = g["month"] * 31 + g["day"] + g.get("hour", 0) / 24; own = {u["unit_id"]: u.get("organization") or 0 for u in w["own_units"]}; now = {}
        for q in w["combats"]:
            if not set(q["defender_unit_ids"]) & set(own):
                continue
            r = (x.get("combat_reserves") or {}).get(str(q["combat_id"])) or {}
            A = [u for u in q["attacker_unit_ids"] if u not in (r.get("attacker") or [])]; D = [u for u in q["defender_unit_ids"] if u not in (r.get("defender") or [])]
            loss = q.get("casualties") or {}
            now[q["combat_id"]] = (len(A), len(D), len(r.get("defender") or []), loss.get("our_org_loss") or 0, loss.get("enemy_org_loss") or 0, sum(own.get(u, 0) for u in D), q["province_id"])
        for i, v in now.items():
            p = prev.get(i)
            if p and when is not None and 0.2 < at - when < 1.1 and p[:2] == v[:2]:  # the same number on both sides all the time
                rows.append([v[0], v[1], v[2], round((v[3] - p[3]) / (at - when), 2), round((v[4] - p[4]) / (at - when), 2), round(p[5], 1), v[6]])
        prev, when = now, at
    return rows


if sys.argv[1] == "table":
    rows = [r for f in sys.argv[2:] for r in json.loads(Path(f).read_text(encoding="utf-8"))]
    T = defaultdict(list)
    for r in rows:
        T[(min(r[0], 5), min(r[1], 4))].append(r)
    print("攻方前排 × 我方前排：样本；我方每天总自损组织度；每师每天；打掉对方；自损/打掉")
    for k in sorted(T):
        v = T[k]; n = len(v); o, e = sum(r[3] for r in v) / n, sum(r[4] for r in v) / n
        if n >= 8:
            print(f"  {k[0]} 攻 {k[1]} 守：{n:4d}  自损 {o:5.1f}  每师 {o / k[1]:5.1f}  打掉 {e:5.1f}")
else:
    out = collect(*sys.argv[1:3]); Path(sys.argv[3]).write_text(json.dumps(out), encoding="utf-8"); print(len(out), "行")
