"""When a defender (we) lost his cities and who stood in them, from our captures.

  python -I research/tools/city_view.py <first stamp> <last stamp> <province,province,...> [beats per row]
"""
import json
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
a, b, city = sys.argv[1], sys.argv[2], [int(x) for x in sys.argv[3].split(",")]
every = int(sys.argv[4]) if len(sys.argv) > 4 else 10
caps = [f for f in sorted((Path(__file__).resolve().parents[1] / "claude_live").glob("tick_*_capture.json")) if a <= f.name[5:20] <= b]
lost: dict = {}
for n, f in enumerate(caps):
    c = json.loads(f.read_text(encoding="utf-8")); w, x = c["observation"]["world"], c["commander_ext"]; g = c["observation"]["meta"]["game_time"]
    me = c["observation"]["meta"]["player_country"]["index"]; own = w["own_units"]; gone = {e["province_id"] for e in x["enemy_border"]}
    ctl = {p["province_id"]: (p.get("controller") or {}).get("index") for p in w["provinces"]}
    for q in city:
        # a province far from all of our divisions has no row: then nothing is known, and what was lost stays lost
        if q in gone or ctl.get(q, me) != me:
            lost.setdefault(q, f"{g['month']}-{g['day']}")
        elif q in ctl:
            lost.pop(q, None)
    if n % every == 0:
        hit = {q["province_id"]: len(q.get("attacker_unit_ids") or []) for q in w["combats"]}
        print(g["month"], g["day"], "师", len(own), "平均组织度", round(sum(u["organization"] for u in own) / max(1, len(own))), "省", x.get("own_controlled_provinces"),
              {q: ([round(u["organization"]) for u in own if u["province_id"] == q], hit.get(q, 0)) for q in city if q not in lost})
print(len(caps), "拍；丢失（最后一次）", lost)
