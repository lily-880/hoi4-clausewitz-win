"""Our divisions that were destroyed: when, where, how long they had been cut off from the rest, and what brought them there.

  python -I research/tools/lost_units.py <first stamp> <last stamp>
"""
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "calling"))
sys.stdout.reconfigure(encoding="utf-8")
import map_geometry as mg  # noqa: E402

L = Path(__file__).resolve().parents[1] / "claude_live"
a, b = sys.argv[1], sys.argv[2]
at, day, held, why, foe = [], [], set(), defaultdict(list), []
for f in sorted(L.glob("tick_*_capture.json")):
    if not a <= f.name[5:20] <= b:
        continue
    c = json.loads(f.read_text(encoding="utf-8")); w, x, g = c["observation"]["world"], c["commander_ext"], c["observation"]["meta"]["game_time"]
    at.append({u["unit_id"]: u["province_id"] for u in w["own_units"]}); day.append(f"{g['month']}-{g['day']:02d}"); foe.append({e["province_id"] for e in x["enemy_border"]})
    d = Path(str(f).replace("_capture", "_decide"))
    if d.exists():
        for o in json.loads(d.read_text(encoding="utf-8"))["output"].get("orders", []):
            if o["type"] in ("move", "attack") and o["subject"]["unit_ids"]:
                why[o["subject"]["unit_ids"][0]].append((len(at) - 1, (o.get("reason") or "")[3:30]))
known: set[int] = set()  # what the enemy took by then, as far as it touched ours
bad = []
for f in foe:
    known |= f; bad.append(set(known))


def cut_off(k: int, p: int) -> bool:
    """Fewer than a third of ours can be reached from p over ground he has not been seen on."""
    seen, todo, no = {p}, [p], bad[k] - set(at[k].values())
    while todo and len(seen) < 4000:
        for n in mg.land_neighbours(todo.pop()):
            if n not in seen and n not in no:
                seen.add(n); todo.append(n)
    return sum(q in seen for q in at[k].values()) < len(at[k]) / 3


rows = defaultdict(list)
for k in range(1, len(at)):
    for u in set(at[k - 1]) - set(at[k]):
        p, n = at[k - 1][u], k - 1
        while n > 0 and u in at[n] and cut_off(n, at[n][u]):
            n -= 1
        last = [r for r in why[u] if r[0] <= k]
        rows[(day[k], p)].append((u, day[n], last[-1][1] if last else "-", day[last[-1][0]] if last else "-"))
print("消灭：日期, 省, 几个师；被切断的日子；最后一道命令（种类: 个数）")
for (d, p), v in rows.items():
    print(" ", d, p, mg.terrain(p), len(v), "切断于", sorted(Counter(x[1] for x in v).items()), {k: n for k, n in Counter("".join(ch for ch in x[2] if not ch.isdigit()).strip() + " " + x[3] for x in v).most_common(4)})
