"""Record a war between two countries that the game's own AI plays (we only let the time run and read).

  python -I research/tools/watch_war.py <save> <out.jsonl> <TAG,TAG> <hours per step> <steps>

The save must name a third country as its player, or that side stands idle (scripts/make_start_save.py makes one).
One line per step: every division of both (id, province, organisation, hit points), who controls the ground that
changed hands, what each still holds of the points it surrenders by (held, total, provinces), and all battles
between them: front line and reserve of both sides, organisation lost so far.
"""
import json
import struct
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "calling"), str(ROOT / "scripts"), str(ROOT / "research/tools")]
sys.stdout.reconfigure(encoding="utf-8")
import live_trial as lt  # noqa: E402
import map_geometry as mg  # noqa: E402
import play_runs  # noqa: E402
from world_live import LiveWorld  # noqa: E402

save, out, tags, step, steps = sys.argv[1], Path(sys.argv[2]), sys.argv[3].split(","), int(sys.argv[4]), int(sys.argv[5])
LAND = json.loads((ROOT / "research/rules_fixtures/start_0814_land.json").read_text(encoding="utf-8"))
WATCH = sorted({p for v in LAND.values() if isinstance(v, list) for p in v}) if set(tags) & set(LAND) else []


def ids(s, at):
    data, _, k = struct.unpack("<QII", s.p.read(at, 16))
    return [s.i32(ptr + 0x1c) for ptr in struct.unpack(f"<{k}Q", s.p.read(data, 8 * k))] if 0 < k <= 256 and data >= 0x10000 else []


def snapshot(before: dict) -> dict:
    s = lt.Session(check_sha=False); w = LiveWorld(s); c = s.clock()
    row = {"at": time.strftime("%H:%M:%S"), "clock": c.get("ui_date") or c, "hour": c.get("ui_hour"), "units": {}, "ctl": {}, "points": {}, "b": []}
    where = {s.tag(i): co for i, co in enumerate(s.countries()) if co}
    for t in tags:
        held, _, total, _ = struct.unpack("<4i", s.p.read(where[t] + 0x1338, 16))
        row["points"][t] = [held, total, s.i32(where[t] + 0x434)]
        rows = row["units"][t] = []
        for a in w._division_ptrs(t):
            hp, org = struct.unpack("<qq", s.p.read(a + 0x420, 16))
            rows.append([s.i32(a + 0x1c), struct.unpack("<I", s.p.read(a + 0x28, 4))[0], round(org / 1e5, 1), round(hp / 1e5)])
    mine = {r[0] for v in row["units"].values() for r in v}
    if not WATCH:  # the ground of these countries as it is at the start
        WATCH.extend(p for p in range(1, 20000) if mg.is_land(p) and w.controller_tag(p) in tags)
    now = {p: w.controller_tag(p) for p in WATCH}
    row["ctl"] = {p: t for p, t in now.items() if before.get(p) != t}
    before.update(now)
    data, _, k = struct.unpack("<QII", s.p.read(s.gs + 0x268, 16))
    for cp in struct.unpack(f"<{k}Q", s.p.read(data, 8 * k)) if k else ():
        sp = cp + 0x10
        try:
            if s.i32(sp + 8) != 62:
                continue
            A, D = s.q(sp + 0x18), s.q(sp + 0x20)
            a, d = ids(s, A + 0x20), ids(s, D + 0x20)
            if mine & {*a, *d}:
                row["b"].append({"id": s.i32(sp + 0xc), "p": s.i32(s.q(sp + 0x28) + 0xa4), "a": a, "af": ids(s, A + 0xe8), "d": d,
                                 "df": ids(s, D + 0xe8), "al": round(struct.unpack("<q", s.p.read(A + 0x180, 8))[0] / 1e5, 1),
                                 "dl": round(struct.unpack("<q", s.p.read(D + 0x180, 8))[0] / 1e5, 1)})
        except Exception:  # noqa: BLE001
            continue
    return row


subprocess.Popen([sys.executable, "-I", str(ROOT / "scripts/game_ui.py"), "launch-bg", "--save", save], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
time.sleep(20)
if not play_runs.until(play_runs.loaded, 300):
    sys.exit("读档失败")
print(time.strftime("%H:%M:%S"), "已载入", save, flush=True)
held: dict = {}
with out.open("w", encoding="utf-8") as f:
    for n in range(steps + 1):
        f.write(json.dumps(snapshot(held), ensure_ascii=False, default=str) + "\n")
        f.flush()
        if n == steps or (ROOT / "research/claude_live/STOP").exists():
            break
        r = lt.run_hours(step)
        if r.get("pause") not in ("OK", "ALREADY"):
            print("走时间出错", r, flush=True)
            break
print(time.strftime("%H:%M:%S"), "录完", n + 1, "行", flush=True)
