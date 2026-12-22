"""One line per beat of the current run: orders, how long each took, focus targets and what became of them."""
import json, sys, glob, os, statistics as st
from pathlib import Path
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
R = Path("research/claude_live"); start = int(sys.argv[1])
rows = [json.loads(x) for x in (R / "loop_progress.jsonl").read_text(encoding="utf-8").splitlines() if x.strip()][start:]
for r in rows:
    print(r["tick"] - start, r.get("measured_at"), "进度", (r.get("target_surrender_pct") or {}).get("POL"), "省", r["target_provinces"], "成功", r["orders_ok"], "拒", r["orders_refused"], "用时", r["seconds"], r.get("error") or "")
led = [json.loads(x) for x in (R / "ledger.jsonl").read_text(encoding="utf-8").splitlines()[-400:] if x.strip()]
from datetime import datetime
def T(e): return datetime.fromisoformat(str(e["at"])[:19])
if rows:
    since = datetime.fromisoformat(rows[0]["at"])
    print("账本字段", list(led[-1])[:14])
