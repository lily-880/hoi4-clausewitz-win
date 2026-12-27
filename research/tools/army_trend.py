"""All our divisions every few days, several games side by side: how many, the sum of their organisation and strength, his divisions
that attack, our command power and the generals whose ability runs. Reads captures only.
Usage (cwd = project): army_trend.py <every so many days> <name>=<first stamp>-<last stamp> ..."""
import json
import sys
from datetime import date
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
LIVE = Path("research/claude_live")
every, files, table, names = int(sys.argv[1]), sorted(LIVE.glob("tick_*_capture.json")), {}, []
for spec in sys.argv[2:]:
    name, span = spec.split("=")
    first, last = span.split("-")
    names.append(name)
    start, seen = None, set()
    for f in files:
        if not first <= f.name[5:20] <= last:
            continue
        j = json.loads(f.read_text(encoding="utf-8"))
        t, w, x = j["observation"]["meta"]["game_time"], j["observation"]["world"], j["commander_ext"]
        day = date(t["year"], t["month"], t["day"])
        start = start or day
        k = (day - start).days
        if k % every or k in seen:
            continue
        seen.add(k)
        us, power = w["own_units"], x.get("command_power")
        attack = {u for c in w.get("combats") or [] for u in c["attacker_unit_ids"]} - {u["unit_id"] for u in us}
        table.setdefault((k, f"{day:%m-%d}"), {})[name] = "{}/{:.0f}/{:.0f}/{}/{}/{}".format(
            len(us), sum(u["organization"] for u in us), sum((u.get("strength") or {}).get("current") or 0 for u in us), len(attack),
            "–" if power is None else round(power), len(x.get("abilities") or []))
print("日期 | " + " | ".join(f"{n}：师/组织度/兵力/来攻的敌师/指挥点数/技能生效的将军" for n in names))
for (_, day), row in sorted(table.items()):
    print(day, "|", " | ".join(row.get(n, "–") for n in names))
