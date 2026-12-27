"""What the ability last_stand costs: organisation and strength lost a day by a division in the front line of a defence, with it
and without, by how many of his divisions attack each of ours there. Reads captures only.
Usage (cwd = project): ability_cost.py <first stamp>-<last stamp> ...   (one span for each game)"""
import json
import sys
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime
from pathlib import Path

LIVE = Path("research/claude_live")
BANDS = ((1, "≤1"), (2, "1～2"), (3, "2～3"), (5, "3～5"), (1e9, ">5"))


def rows(span: str) -> list[tuple]:
    """(battalions, his divisions for each of ours in front, hours, organisation lost, strength lost, strength before, with the ability);
    organisation None: destroyed. Only who was in the front line of the same province at both beats, or is gone at the second."""
    first, last = span.split("-")
    out, before = [], None
    for f in sorted(LIVE.glob("tick_*_capture.json")):
        if not first <= f.name[5:20] <= last:
            continue
        j = json.loads(f.read_text(encoding="utf-8"))
        w, x, t = j["observation"]["world"], j["commander_ext"], j["observation"]["meta"]["game_time"]
        hour = datetime(t["year"], t["month"], t["day"]).toordinal() * 24 + t["hour"]
        us = {u["unit_id"]: (u["organization"], (u.get("strength") or {}).get("current") or 0.0,
                             sum(b["count"] for b in u["template"]["battalions"]), u["province_id"]) for u in w["own_units"]}
        bosses = {r["leader_id"] for r in x.get("abilities") or [] if r.get("ability") == "last_stand"}
        under = {u for a in w.get("armies") or [] if a.get("leader_id") in bosses for u in a["unit_ids"]}
        front = {}
        for c in w.get("combats") or []:
            spare = set(((x.get("combat_reserves") or {}).get(str(c["combat_id"])) or {}).get("defender") or [])
            d = [u for u in c["defender_unit_ids"] if u in us and u not in spare and us[u][3] == c["province_id"]]
            front.update({u: (len(c["attacker_unit_ids"]) / len(d), c["province_id"]) for u in d})
        if before and 0 < hour - before[0] <= 24:
            for u, (ratio, q) in before[2].items():
                o, s, n, _ = before[1][u]
                if o < 5 or u in us and (u not in front or front[u][1] != q):
                    continue
                gone = u not in us
                # the general may have used it, or she may have left his army, after the capture: what counts is what happened
                held = u in under if not gone else u in before[3]
                if not gone and held != (abs(o - us[u][0]) < 0.06):
                    continue
                out.append((n, ratio, hour - before[0], None if gone else o - us[u][0], s if gone else s - us[u][1], s, held))
        before = (hour, us, front, under)
    return out


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    with ProcessPoolExecutor(4) as pool:
        found = [r for part in pool.map(rows, sys.argv[1:]) for r in part]
    for held in (False, True):
        for big in (True, False):
            print(("用了背水一战" if held else "没用") + ("，8 营以上的师" if big else "，小师") + "：敌我师数比 | 师次 | 每师每天组织度 | 兵力 | 占现有兵力 | 被消灭")
            groups = defaultdict(list)
            for r in found:
                if r[6] == held and (r[0] >= 8) == big:
                    groups[next(k for k, (top, _) in enumerate(BANDS) if r[1] <= top)].append(r)
            for k, v in sorted(groups.items()):
                left = [r for r in v if r[3] is not None]
                days = sum(r[2] for r in v) / 24
                print(f"  {BANDS[k][1]} | {len(v)} | −{sum(r[3] for r in left) / max(1e-9, sum(r[2] for r in left) / 24):.1f} | −{sum(r[4] for r in v) / days:.1f}"
                      f" | {sum(r[4] / max(1, r[5]) for r in v) / days:.0%} | {sum(r[3] is None for r in v)}")


if __name__ == "__main__":
    main()
