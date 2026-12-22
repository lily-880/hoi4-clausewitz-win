"""Was home ground ever taken? For each run (first and last stamp of its captures): the provinces the country owned at the
start of the campaign that the enemy held at some beat, with the first and last date. Reads captures only.
What was owned comes from OPENING, a capture of the first day: the owner in the captures of a game loaded in the middle of
the war is wrong (it gives us the enemy's whole country). Since rules run 6 the logs hold what the home guard read
from the game itself (`home`: every lost province, also behind the border): they are used where they exist.
Usage (cwd = project): home_check.py [<since> <until>] ...  (default: the recorded full runs)"""
import glob
import json
import sys
from datetime import datetime, timedelta
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "calling"), str(ROOT / "scripts")]
import decide_v0  # noqa: E402

RUNS = {"规则三": [("20261218_021150", "20261218_031200")], "混合一": [("20261218_031248", "20261218_035959")],
        "规则四": [("20261222_034114", "20261222_041626")],
        "规则四续(甲)": [("20261222_071258", "20261222_071900")], "规则四续(乙)": [("20261222_072439", "20261222_073500")],
        "规则五": [("20261222_073800", "20261222_083200"), ("20261222_113500", "20261222_114400")]}
OPENING = "20261222_073802"


def ident(x):
    return x.get("tag") or x.get("index") if isinstance(x, dict) else x


def read(files):
    for f in files:
        try:
            d = decide_v0.load_input(Path(f), None, True)
        except Exception:
            continue
        g = d["meta"]["game_time"]
        yield datetime(g["year"], g["month"], g["day"]) + timedelta(hours=g["hour"]), d


def owned():
    """Our provinces near the fronts on the first day, with their victory points."""
    _, d = next(read([str(ROOT / f"research/claude_live/tick_{OPENING}_capture.json")]))
    at = {u["province_id"] for u in d["world"]["own_units"]}
    rows = [(p["province_id"], ident(p.get("owner") or p.get("controller"))) for p in d["world"]["provinces"]]
    mine = {}
    for p, o in rows:
        if p in at and o is not None:
            mine[o] = mine.get(o, 0) + 1
    us = max(mine, key=mine.get)
    points = {p["province_id"]: (p.get("victory_points") or {}).get("value") or 0 for p in d["world"]["provinces"]}
    return {p: points.get(p, 0) for p, o in rows if o == us}


def check(spans, home):
    files = [f for a, b in spans for f in sorted(glob.glob(str(ROOT / "research/claude_live/tick_*_capture.json")))
             if a <= Path(f).name[5:20] <= b]
    lost, beats, t = {}, 0, None
    logs = [f for a, b in spans for kind in ("rules", "hybrid")
            for f in sorted(glob.glob(str(ROOT / f"research/claude_live/{kind}/{kind}_*.json"))) if a <= Path(f).stem[-15:] <= b]
    for f in logs:
        log = json.loads(Path(f).read_text(encoding="utf-8"))
        if "home" not in log:
            break
        beats, g = beats + 1, log["game"]
        t = datetime(g["year"], g["month"], g["day"]) + timedelta(hours=g["hour"])
        for p in log["home"]["lost"]:
            lost.setdefault(p, []).append(t)
    else:
        if logs:
            return beats, lost, t
    lost, beats, t = {}, 0, None
    for t, d in read(files):
        beats += 1
        for e in d["_ext"]["enemy_border"]:
            if e["province_id"] in home:
                lost.setdefault(e["province_id"], []).append(t)
    return beats, lost, t


args = sys.argv[1:]
home = owned()
for name, spans in ({"所给时段": list(zip(args[::2], args[1::2]))} if args else RUNS).items():
    beats, lost, end = check(spans, home)
    print(f"== {name}：{beats} 拍，到 {end:%m-%d %Hh}，核对本土省 {len(home)} 个，失守 {len(lost)} 个")
    for p, ts in sorted(lost.items(), key=lambda x: x[1][0]):
        print(f"   {p}（胜利点 {home.get(p, 0)}）{ts[0]:%m-%d %Hh} 起，最后一次 {ts[-1]:%m-%d %Hh}，共 {len(ts)} 拍")
