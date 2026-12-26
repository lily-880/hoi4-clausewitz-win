"""How a side holds its line, day by day, from our captures (we are that side) or from watch_war.py's record.

  python -I research/tools/line_view.py ours <first stamp> <last stamp> [days per row]
  python -I research/tools/line_view.py <record.jsonl> <TAG> <ENEMY TAG> [days per row]

Per row: provinces left; its provinces next to the enemy and how many of them stand empty; divisions on that line and
behind it; organisation on the line and behind it. At the end: how the provinces were lost.
"""
import json
import sys
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "calling")]
sys.stdout.reconfigure(encoding="utf-8")
import map_geometry as mg  # noqa: E402

LAND = set(json.loads((ROOT / "research/rules_fixtures/start_0814_land.json").read_text(encoding="utf-8"))["POL"])


def frames_ours(a: str, b: str):
    """(time, ground still ours, [(id, province, organisation, hit points)], provinces we defend, provinces we attack)"""
    for f in sorted(f for f in (ROOT / "research/claude_live").glob("tick_*_capture.json") if a <= f.name[5:20] <= b):
        c = json.loads(f.read_text(encoding="utf-8")); w, x = c["observation"]["world"], c["commander_ext"]; g = c["observation"]["meta"]["game_time"]
        own = [(u["unit_id"], u["province_id"], u["organization"], (u.get("strength") or {}).get("current") or 0) for u in w["own_units"]]
        ids = {u[0] for u in own}; gone = {e["province_id"] for e in x["enemy_border"]}
        ctl = {p["province_id"]: (p.get("controller") or {}).get("index") for p in w["provinces"]}
        me = Counter(ctl.get(u[1]) for u in own if ctl.get(u[1]) is not None).most_common(1)[0][0]
        yield (datetime(g["year"], g["month"], g["day"], min(23, g["hour"])), {p for p in LAND if p not in gone and ctl.get(p, me) == me}, own,
               {q["province_id"] for q in w["combats"] if ids & set(q.get("defender_unit_ids") or [])},
               {q["province_id"] for q in w["combats"] if ids & set(q.get("attacker_unit_ids") or [])}, x.get("own_controlled_provinces"))


def frames_ai(path: str, tag: str):
    held: dict = {}
    for line in open(path, encoding="utf-8"):
        r = json.loads(line); held.update({int(p): t for p, t in r["ctl"].items()}); own = [tuple(u) for u in r["units"][tag]]; ids = {u[0] for u in own}; c = r["clock"]
        yield (when(c), {p for p in LAND if held.get(p) == tag}, own, {b["p"] for b in r["b"] if ids & set(b["d"])}, {b["p"] for b in r["b"] if ids & set(b["a"])}, None)


def when(c) -> datetime:
    import re
    n = [int(x) for x in re.findall(r"\d+", str(c))]
    return datetime(n[0], n[1], n[2], min(23, n[3] if len(n) > 3 else 0))


def main() -> None:
    a = sys.argv[1:]; days = float(a[3]) if len(a) > 3 else 2.0
    frames = frames_ours(a[1], a[2]) if a[0] == "ours" else frames_ai(a[0], a[1])
    last, prev, how, stack = None, None, Counter(), Counter()
    for t, land, own, defended, attacked, count in frames:
        at = defaultdict(list)
        for u in own:
            at[u[1]].append(u)
        front = {p for p in land if any(q in LAND and q not in land or q not in LAND and mg.terrain(q) and FOE(q) for q in mg.land_neighbours(p))}
        if prev:
            for p in prev[1] - land:
                n = len(prev[2].get(p, [])); how["打仗时丢的" if p in prev[3] else "有师但没在打" if n else "空着被走进来"] += 1
        for p in front:
            stack[min(5, len(at.get(p, [])))] += 1
        prev = (t, land, at, defended)
        if last is None or (t - last).total_seconds() >= days * 86400 - 3600:
            last = t; on = [u for p in front for u in at.get(p, [])]; off = [u for u in own if u not in on]; org = lambda r: round(sum(u[2] for u in r) / max(1, len(r)))
            print(f"{t:%m-%d %Hh} 省 {len(land)}{'/' + str(count) if count else ''} 前线省 {len(front)} 空 {sum(1 for p in front if not at.get(p))} 师 前线 {len(on)} 后方 {len(off)} 组织度 前线 {org(on)} 后方 {org(off)} 挨打 {len(defended)} 进攻 {len(attacked)}")
    print("丢省的方式", dict(how)); n = sum(stack.values()) or 1; print("前线省里的师数（5 = 5 个以上）", {k: f"{100 * v / n:.0f}%" for k, v in sorted(stack.items())})


def FOE(q: int) -> bool:
    return q in GERMAN


GERMAN = {e["province_id"] for f in sorted((ROOT / "research/claude_live").glob("tick_20261225_124714_capture.json")) for e in json.loads(f.read_text(encoding="utf-8"))["commander_ext"]["enemy_border"]}
if __name__ == "__main__":
    main()
