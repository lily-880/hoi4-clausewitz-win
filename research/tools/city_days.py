# When each city of a country left the list of its remaining cities: city_days.py <TAG> name=<first>:<last>[:kind] ...
import json, sys
from datetime import datetime
from pathlib import Path
sys.stdout.reconfigure(encoding="utf-8")
L = Path("research/claude_live"); tag = sys.argv[1]; runs = {}; pts = {}
for arg in sys.argv[2:]:
    name, r = arg.split("="); a, b = r.split(":")[:2]; got = {}; seen = None
    for f in sorted(L.glob("tick_*_capture.json")):
        if not a <= f.name[5:20] <= b: continue
        c = json.loads(f.read_text(encoding="utf-8")); g = c["observation"]["meta"]["game_time"]
        now = {k["province_id"]: k["victory_points"] for k in c["commander_ext"]["topology"].get("key_targets") or [] if k["owner"] == tag}
        pts.update(now); t = f"{g['month']:02d}-{g['day']:02d} {g['hour']:02d}h"
        if seen is not None:
            for p in seen - set(now): got.setdefault(p, t)
            for p in set(now) - seen: got.pop(p, None)
        seen = set(now)
    runs[name] = got
print("城市（分）| " + " | ".join(runs))
for p, v in sorted(pts.items(), key=lambda x: -x[1])[:14]: print(p, f"({v}) |", " | ".join(runs[n].get(p, "-") for n in runs))
