# What became of divisions called up to a breakthrough point ("向突破点 X 靠拢"), per run: called_up_fate.py <kind> <first> <last>
import json, sys, bisect, re
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
sys.stdout.reconfigure(encoding="utf-8")
kind, a, b = sys.argv[1:4]; L = Path("research/claude_live")
logs = {f.stem.split("_", 1)[1]: f for f in (L / kind).glob(f"{kind}_*.json")}; keys = sorted(logs)
open_, fate, walk, after, lost = {}, Counter(), defaultdict(list), Counter(), []
for f in sorted(f for f in L.glob("tick_*_capture.json") if a <= f.name[5:20] <= b):
    c = json.loads(f.read_text(encoding="utf-8")); g = c["observation"]["meta"]["game_time"]; w = c["observation"]["world"]
    now = datetime(g["year"], g["month"], g["day"], min(g["hour"], 23)); foe = {e["province_id"] for e in c["commander_ext"]["enemy_border"]}
    units = {u["unit_id"]: u for u in w["own_units"]}
    cb = {u: x["province_id"] for x in w["combats"] for u in x.get("attacker_unit_ids") or []}
    i = bisect.bisect_left(keys, f.name[5:20]); d = json.loads(logs[keys[i]].read_text(encoding="utf-8")) if i < len(keys) else {}
    orders = {}
    for r in d.get("unit_orders") or []:
        for uid in (r.get("subject") or {}).get("unit_ids") or []: orders[uid] = r
    for uid, o in list(open_.items()):
        u = units.get(uid)
        if u is None: fate["师没了"] += 1; del open_[uid]; continue
        q = u["province_id"]; path = (u.get("order") or {}).get("path_province_ids") or []; new = orders.get(uid)
        days = (now - o["at"]).total_seconds() / 86400
        if o["there"] is None and (q == o["end"] or cb.get(uid) == o["x"]):
            o["there"] = now; walk["到位天数"].append(days)
        if o["there"]:
            if cb.get(uid) == o["x"] or q == o["x"]: k = "到位后打了目标"
            elif new and (new.get("target_province_ids") or [None])[-1] == o["x"]: k = "到位后打了目标"
            elif o["x"] not in foe: k = "到位时目标已不是敌人的"
            elif new: k = "到位后另派任务"
            elif path and path[-1] != o["x"]: k = f"到位后被作战计划派走（{'4 省以上' if len(path) >= 4 else '不到 4 省'}）"
            elif (now - o["there"]).total_seconds() / 86400 >= 3: k = "到位后等了 3 天以上"
            else: continue
            fate[k] += 1; del open_[uid]
            if "派走" in k: walk["白走天数"].append(days); lost.append((f"{now:%m-%d %H}", uid, o["x"]))
        elif new and (new.get("target_province_ids") or [None])[-1] != o["end"]: fate["路上另派任务"] += 1; del open_[uid]
        elif not path: fate["路上停住"] += 1; del open_[uid]
        elif path[-1] != o["end"]: fate["路上被作战计划改道"] += 1; del open_[uid]; walk["改道天数"].append(days)
    for uid, r in orders.items():
        m = re.search(r"向突破点 (\d+) 靠拢", r.get("reason") or "")
        if m and uid not in open_: open_[uid] = {"x": int(m.group(1)), "end": r["target_province_ids"][-1], "at": now, "there": None}
n = sum(fate.values()); print(kind, a, "调兵", n, "未结", len(open_))
for k, v in fate.most_common(): print(f"  {v:4d} {100 * v / n:4.0f}%  {k}")
for k, v in walk.items(): v.sort(); print("  ", k, "合计", round(sum(v)), "师·天，中位", round(v[len(v) // 2], 1))
