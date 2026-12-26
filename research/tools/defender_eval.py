"""How a defender (we) held his country, from our captures: provinces and points left, empty provinces on the line, how
provinces were lost (walked into, or after a battle) and taken back, organisation lost and taken, idle divisions.

  python -I research/tools/defender_eval.py <first stamp> <last stamp> [beats per row]
"""
import bisect
import json
import sys
from collections import Counter
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
L = Path(__file__).resolve().parents[1] / "claude_live"
a, b, every = sys.argv[1], sys.argv[2], int(sys.argv[3]) if len(sys.argv) > 3 else 12
caps = [f for f in sorted(L.glob("tick_*_capture.json")) if a <= f.name[5:20] <= b]
logs = [f for k in ("rules", "hybrid") for f in sorted((L / k).glob(k + "_*.json")) if a <= f.stem[-15:]]
logs.sort(key=lambda f: f.stem[-15:]); keys = [f.stem[-15:] for f in logs]
A, how, battles, line, stood, count = Counter(), Counter(), {}, set(), {}, []
for n, f in enumerate(caps):
    c = json.loads(f.read_text(encoding="utf-8")); w, x, g = c["observation"]["world"], c["commander_ext"], c["observation"]["meta"]["game_time"]
    own = {u["unit_id"]: u for u in w["own_units"]}; at = Counter(u["province_id"] for u in own.values()); foe = {e["province_id"] for e in x["enemy_border"]}
    now = {r["province_id"] for r in x["own_border"] if r.get("enemy_neighbors") and not r.get("friendly_controller")}; seen = {}
    for q in w["combats"]:
        k = "攻" if set(q["attacker_unit_ids"]) & set(own) else "守"
        o, e = ((q.get("casualties") or {}).get(z) or 0 for z in ("our_org_loss", "enemy_org_loss")); seen[q["combat_id"]] = (o, e, q["province_id"], k)
        po, pe = battles.get(q["combat_id"], (0, 0))[:2]; A[k + "自损"] += max(0, o - po); A[k + "打掉"] += max(0, e - pe)
    fought = {v[2] for v in battles.values() if v[3] == "守"}
    for p in line & foe:
        how["打仗丢的" if p in fought else "空着被走进来" if not stood.get(p) else "有师但没在打"] += 1
    battles, line, stood = seen, now, at; count.append(x.get("own_controlled_provinces") or 0)
    if n % every == 0 or n == len(caps) - 1:
        s = x.get("own_surrender") or {}; i = bisect.bisect_left(keys, f.name[5:20]); h = ((json.loads(logs[i].read_text(encoding="utf-8")).get("home") or {}).get("hold") or {}) if i < len(keys) else {}
        print(g["month"], g["day"], "省", x.get("own_controlled_provinces"), "点数", s.get("held_units"), "师", len(own), "组织度", round(sum(u["organization"] for u in own.values()) / max(1, len(own))), "前线", len(now), "空", sum(p not in at for p in now),
              "进攻", sum(v[3] == "攻" for v in seen.values()), "防守", sum(v[3] == "守" for v in seen.values()), "机动", h.get("free"), "核心驻军", sum((h.get("core") or {}).values()), "派不到人", len(h.get("empty") or []))
print({k: round(v) for k, v in A.items()}, "丢省", dict(how), "夺回或占领", count[-1] - count[0] + sum(how.values()))
