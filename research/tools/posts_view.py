"""How the posts of the weaker side are filled, beat by beat: who stands where, who is still on the way and how far.

  python -I research/tools/posts_view.py <first stamp> <last stamp> [beats per row]
"""
import bisect
import json
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "calling"))
sys.stdout.reconfigure(encoding="utf-8")
import map_geometry as mg  # noqa: E402

L = Path(__file__).resolve().parents[1] / "claude_live"
a, b, every = sys.argv[1], sys.argv[2], int(sys.argv[3]) if len(sys.argv) > 3 else 8
caps = [f for f in sorted(L.glob("tick_*_capture.json")) if a <= f.name[5:20] <= b]
logs = sorted((f for f in (L / "rules").glob("rules_*.json") if a <= f.stem[-15:]), key=lambda f: f.stem[-15:]); keys = [f.stem[-15:] for f in logs]
print("日期：贴敌省 / 其中没师（路上有人要来的，平均还差几省）；次线省 / 没师；大城市里的师；没岗位（能打的）；在路上")
for f in caps[::every]:
    c = json.loads(f.read_text(encoding="utf-8")); w, x, g = c["observation"]["world"], c["commander_ext"], c["observation"]["meta"]["game_time"]
    own = {u["unit_id"]: u for u in w["own_units"]}; at = Counter(u["province_id"] for u in own.values()); foe = Counter(v["province_id"] for v in w["visible_units"]); ground = {e["province_id"] for e in x["enemy_border"]}
    line = [r["province_id"] for r in x["own_border"] if r.get("enemy_neighbors") and not r.get("friendly_controller") and not mg.is_lake(r["province_id"])]
    i = bisect.bisect_left(keys, f.name[5:20]); h = ((json.loads(logs[i].read_text(encoding="utf-8")).get("home") or {}).get("hold") or {}) if i < len(keys) else {}
    posts = {int(u): q for u, q in (h.get("posts") or {}).items()}; way = {u: (r.get("order") or {}).get("path_province_ids") or [] for u, r in own.items()}
    touch = [p for p in line if any(foe.get(n) and n in ground for n in mg.land_neighbours(p))]; second = [p for p in line if p not in touch]
    bare = [p for p in touch if not at.get(p)]; coming = [len(way[u]) for u, q in posts.items() if q in bare and u in own and own[u]["province_id"] != q]
    free = [u for u in own if u not in posts and not way[u]]
    print(f"{g['month']}-{g['day']:02d}：{len(touch)} / {len(bare)}（{len(coming)}，{sum(coming) / max(1, len(coming)):.1f}）；{len(second)} / {sum(not at.get(p) for p in second)}；{sum((h.get('core') or {}).values())}；{len(free)}（{sum(own[u]['organization'] >= 35 for u in free)}）；{sum(map(bool, way.values()))}")
