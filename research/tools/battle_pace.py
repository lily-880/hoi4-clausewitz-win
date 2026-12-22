"""How fast a battle goes against how many attack how many: enemy organisation taken per day by one of
our divisions inside the combat width, for every pair (attackers, defenders), from the recorded
captures of all runs. A battle that is over before the next capture counts with the organisation the
defenders had left and the whole time between the captures, so quick battles are slower here than in
the game: the figures for many attackers on few defenders are lower bounds.
Usage: python -I research/tools/battle_pace.py [since 20261123] [until]"""
import json, math, sys
from collections import defaultdict
from datetime import datetime, timedelta
from pathlib import Path
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "calling"), str(ROOT / "scripts")]
import decide_v0, focus, map_geometry as mg, staff

since = sys.argv[1] if len(sys.argv) > 1 else "20261123"
until = sys.argv[2] if len(sys.argv) > 2 else "99999999"


def read(f):
    d = decide_v0.load_input(f, None, True)
    g = d["meta"]["game_time"]
    t = datetime(g["year"], g["month"], g["day"]) + timedelta(hours=g["hour"])
    w = d["world"]
    units = {u["unit_id"]: u for u in w["own_units"]}
    foes = {u["unit_id"]: u for u in w["visible_units"]}
    river = {p["province_id"]: p.get("has_river_crossing") or {} for p in w["provinces"]}
    out = {}
    for c in w.get("combats") or []:
        p = c["province_id"]
        a = [units[u] for u in c.get("attacker_unit_ids") or [] if u in units]
        dfn = [foes[u] for u in c.get("defender_unit_ids") or [] if u in foes]
        x = (c.get("casualties") or {}).get("enemy_org_loss")
        if not a or not dfn or x is None or p in out:
            continue
        at = defaultdict(int)
        for u in a:
            at[u["province_id"]] += 1
        wet = sum(n for q, n in at.items() if (river.get(q) or {}).get(str(p)))
        width = sum((u.get("template") or {}).get("combat_width") or 18 for u in a) / len(a)
        first, more = focus.WIDTH.get(mg.terrain(p) or "", focus.WIDTH_DEFAULT)
        room = (first + more * (len(at) - 1)) / max(1.0, width)
        dry = len(a) - wet
        inside = min(dry, room) + min(wet, max(0.0, room - dry))
        out[p] = {"loss": float(x), "ours": float(c["casualties"].get("our_org_loss") or 0), "ids": {u["unit_id"] for u in a},
                  "n": len(a), "inside": inside, "wet": wet, "d": len(dfn), "dirs": len(at),
                  "org": sum(u.get("organization") or 0 for u in dfn), "foe_ids": {u["unit_id"] for u in dfn},
                  "armour": sum(staff.is_armor(u) for u in a) / len(a), "terrain": mg.terrain(p),
                  "supply": sum(((u.get("supply") or {}).get("ratio") or 0) for u in a) / len(a),
                  "our_org": sum(u.get("organization") or 0 for u in a) / len(a)}
    held = {e["province_id"] for e in (d.get("_ext") or {}).get("enemy_border") or []}
    return t, out, held


rows, last = [], None
for f in sorted((ROOT / "research/claude_live").glob("tick_*_capture.json")):
    if not since <= f.name[5:20] <= until:
        continue
    try:
        t, now, held = read(f)
    except Exception:  # noqa: BLE001 - an old format
        last = None
        continue
    if last and timedelta(hours=3) <= t - last[0] <= timedelta(hours=36):
        days = (t - last[0]).total_seconds() / 86400
        for p, b in last[1].items():
            c = now.get(p)
            if c and c["loss"] >= b["loss"] and c["foe_ids"] & b["foe_ids"]:
                rows.append(dict(b, days=days, took=c["loss"] - b["loss"], inside=(b["inside"] + c["inside"]) / 2, over=False,
                                 d=(b["d"] + c["d"]) / 2))
            elif c is None and p not in held:
                rows.append(dict(b, days=days, took=b["org"], over=True))
    last = (t, now, held)


def pace(rs):
    md = sum(r["days"] * r["inside"] for r in rs)
    return (sum(r["took"] for r in rs) / md if md else 0.0), sum(r["days"] for r in rs)


print(f"样本 {len(rows)} 段，{sum(r['days'] for r in rows):.0f} 个战斗日；其中下一次读数前已打完 {sum(r['over'] for r in rows)} 段")
dry = [r for r in rows if r["wet"] == 0]
for title, rs in (("全部", rows), ("不隔河", dry), ("不隔河、步兵为主、补给好（≥0.5）、我方组织度≥55", [r for r in dry if r["armour"] < .25 and r["supply"] >= .5 and r["our_org"] >= 55])):
    print(f"\n{title}：每个师每天打掉的组织度（括号里是战斗日）；行 = 宽度内进攻师数，列 = 守军师数")
    cols = [(0.5, 1.5, "1"), (1.5, 2.5, "2"), (2.5, 3.5, "3"), (3.5, 5.5, "4-5"), (5.5, 99, "6+")]
    print("        " + "".join(f"{c[2]:>16}" for c in cols))
    for lo, hi in ((0.5, 1.5), (1.5, 2.5), (2.5, 3.5), (3.5, 4.5), (4.5, 6.5), (6.5, 99)):
        line = []
        for a, b, _ in cols:
            v, n = pace([r for r in rs if lo <= r["inside"] < hi and a <= r["d"] < b])
            line.append(f"{v:.2f} ({n:.0f})" if n >= 5 else "-")
        print(f"{lo + .5:>4.0f}~{hi - .5:<3.0f}" + "".join(f"{x:>16}" for x in line))
print("\n按 进攻师数÷守军师数（宽度内）：")
for lo, hi in ((0, .75), (.75, 1.25), (1.25, 1.75), (1.75, 2.5), (2.5, 3.5), (3.5, 4.5), (4.5, 6), (6, 99)):
    rs = [r for r in dry if lo <= r["inside"] / r["d"] < hi]
    v, n = pace(rs)
    u = [r for r in rs if not r["over"]]
    print(f"  {lo:>4}~{hi:<4}  {v:.2f}（{n:.0f} 战斗日，打完的占 {sum(r['over'] for r in rs) / max(1, len(rs)):.0%}）  只看没打完的 {pace(u)[0]:.2f}  整场每天 {sum(r['took'] for r in rs) / max(1e-9, sum(r['days'] for r in rs)):.1f}")
