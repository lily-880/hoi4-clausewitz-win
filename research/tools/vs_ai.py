"""Provinces and points we still hold, day by day, next to the game's own AI in the same country (watch_war.py).

  python -I research/tools/vs_ai.py <first stamp> <last stamp> <recording.jsonl> <TAG> [days per row]
"""
import json
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
a, b, rec, tag = sys.argv[1:5]
every = int(sys.argv[5]) if len(sys.argv) > 5 else 5
ai, ctl = {}, {}
for r in map(json.loads, open(rec, encoding="utf-8")):
    ctl.update({int(p): t for p, t in r["ctl"].items()})
    ai[r["clock"][:10]] = (sum(t == tag for t in ctl.values()), (r.get("points") or {}).get(tag, [None])[0])
us = {}
for f in sorted((Path(__file__).resolve().parents[1] / "claude_live").glob("tick_*_capture.json")):
    if a <= f.name[5:20] <= b:
        c = json.loads(f.read_text(encoding="utf-8")); g, x = c["observation"]["meta"]["game_time"], c["commander_ext"]
        us[f"{g['year']}-{g['month']:02d}-{g['day']:02d}"] = (x.get("own_controlled_provinces"), (x.get("own_surrender") or {}).get("held_units"))
days = sorted(set(us) & set(ai)); print("日期：我们的省/点数，自带 AI 的省/点数")
print("；".join(f"{d[5:]} {us[d][0]}/{us[d][1]} 对 {ai[d][0]}/{ai[d][1]}" for k, d in enumerate(days) if k % every == 0 or k == len(days) - 1))
