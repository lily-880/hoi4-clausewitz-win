"""Several runs side by side, by day of the campaign: surrender progress and provinces left of the given countries.

    python -I research/tools/runs_table.py POL 2 "rules 7=750:811" "rules 8=1039:1084"
    python -I research/tools/runs_table.py CHI,PRC,GXC 4 "run 5=812:883" "run 6=1085:1156"

The numbers after "=" are the first and last line of research/claude_live/loop_progress.jsonl (every beat adds one),
or the name of a file with such lines. The provinces are those of all targets of the run."""
import json
import sys
from datetime import datetime
from pathlib import Path

ALL = Path("research/claude_live/loop_progress.jsonl")


def rows(where: str) -> list[dict]:
    lines = [x for x in (Path(where) if Path(where).is_file() else ALL).read_text(encoding="utf-8").splitlines() if x.strip()]
    if not Path(where).is_file():
        first, last = (int(x) for x in where.split(":"))
        lines = lines[first - 1:last]
    return [json.loads(x) for x in lines]


def when(text: str) -> datetime:
    day, hour = text.split(" ")
    y, m, d = (int(x) for x in day.split("-"))
    return datetime(y, m, d, min(23, int(hour[:-1])))


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    tags, step = sys.argv[1].split(","), int(sys.argv[2])
    runs = {}
    for a in sys.argv[3:]:
        name, where = a.split("=")
        rs = [r for r in rows(where) if r.get("measured_at")]
        start = when(rs[0]["measured_at"])
        runs[name] = [((when(r["measured_at"]) - start).total_seconds() / 86400, r) for r in rs]
    print("| 天 | " + " | ".join(f"{n}：{' / '.join(tags)}，剩余省" for n in runs) + " |")
    print("|---|" + "---|" * len(runs))
    last = max(t[-1][0] for t in runs.values())
    for d in range(0, int(last) + step + 1, step):
        cells = []
        for t in runs.values():
            now = [r for day, r in t if d - max(1.2, step / 2) <= day <= d + 0.3]
            if not now:
                cells.append("")
                continue
            r = now[-1]
            pct = r.get("target_surrender_pct") or {}
            left = sum(v or 0 for v in (r.get("target_provinces") or {}).values())
            cells.append(" / ".join(str(pct.get(x, "—")) for x in tags) + f"，{left}")
        if any(cells):
            print(f"| {d} | " + " | ".join(cells) + " |")
    print("本土失守的拍数：" + "；".join(f"{n} {sum(1 for _, r in t if r.get('home_lost'))}" for n, t in runs.items()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
