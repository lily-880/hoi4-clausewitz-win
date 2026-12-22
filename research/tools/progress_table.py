"""Surrender progress of every recorded run on the same scale (100 = capitulation), one row per day,
next to the player's demonstrations. The demo recorder stored the occupied share; the game divides
that by the surrender limit (80 % here), so the two must not be compared directly. It also read the
clock first and the figures last, while the game ran on: they belong to the time of the next record
(the date drawn in its screenshots proves it: the one named 08-16 23h shows 08-20 13h).
Usage: python -I research/tools/progress_table.py [since 20261217]"""
import json, sys, glob
from datetime import datetime, timedelta
from pathlib import Path
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "calling"), str(ROOT / "scripts")]
import decide_v0
since = sys.argv[1] if len(sys.argv) > 1 else "20261217"
runs, cur, last = [], [], None
for f in sorted(glob.glob(str(ROOT / "research/claude_live/tick_*_capture.json"))):
    st = Path(f).name[5:20]
    if st < since:
        continue
    d = decide_v0.load_input(Path(f), None, True); ext = d.get("_ext") or {}
    g = d["meta"]["game_time"]
    t = datetime(g["year"], g["month"], g["day"]) + timedelta(hours=g["hour"])
    s = (ext.get("surrender") or {}).get("POL") or {}
    if last and t < last - timedelta(hours=1):
        runs.append(cur); cur = []
    cur.append((t, s.get("progress_pct"), s.get("surrender_limit_pct"), (ext.get("enemy_controlled_provinces") or {}).get("POL"), st)); last = t
runs.append(cur)
runs = [r for r in runs if len(r) >= 8]
names = [f"{r[0][4][4:13]}" for r in runs]
demos = []
for name in ("20261127_005423", "demo2"):
    rows = [json.loads(l) for l in (ROOT / f"research/claude_live/demo/{name}/record.jsonl").read_text(encoding="utf-8").splitlines()]
    out = []
    def when(d):
        day, h = d["game"].split(" "); return datetime.fromisoformat(day) + timedelta(hours=int(h[:-1]))
    rows = [d for d in rows if when(d) < datetime(1939, 9, 20)]
    for d, later in zip(rows, rows[1:] + rows[-1:]):
        x = (d.get("surrender_fast") or {}).get("POL")
        if x: out.append((max(when(d), when(later)), round(min(100.0, x["occupied_pct"] / 0.8), 1), 80.0, x["provinces"], name))
    demos.append(sorted(out))
print("门槛", sorted({x[2] for r in runs for x in r if x[2]}))
cols = [("演示1", demos[0]), ("演示2", demos[1])] + list(zip(names, runs))
print("日期    " + "".join(f"{n:>16}" for n, _ in cols))
for i in range(40):
    day = datetime(1939, 8, 14) + timedelta(days=i); row = []
    for n, r in cols:
        # latest reading of that day
        c = [x for x in r if day <= x[0] < day + timedelta(days=1)]
        row.append(f"{c[-1][1]:.1f}/{c[-1][3]}@{c[-1][0].hour}h" if c and c[-1][1] is not None else "-")
    print(day.strftime("%m-%d") + "  " + "".join(f"{x:>17}" for x in row))
