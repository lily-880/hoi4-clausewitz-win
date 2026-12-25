"""One line every few beats of the running loop, and at once: ground of our own lost, an error, a target that gave up,
the end, a stall. watch_run.py <root> <beats per line>"""
import json, sys, time
from pathlib import Path
sys.stdout.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
root = Path(sys.argv[1]); every = int(sys.argv[2]); out = root / "research/claude_live"
prog, stat = out / "loop_progress.jsonl", out / "loop_status.json"
rows = lambda: [json.loads(x) for x in prog.read_text(encoding="utf-8").splitlines() if x.strip()]
n0 = seen = len(rows()); last = time.time(); done_t = {}; lost = set()
def short(r):
    s = r.get("target_surrender_pct") or {}; c = r.get("target_provinces") or {}
    return f"{r.get('game')} 进度 " + " ".join(f"{k}:{v}" for k, v in s.items() if v) + (" 省 " + " ".join(f"{k}:{v}" for k, v in c.items()) if isinstance(c, dict) else "") + f" 命令 {r.get('orders_ok')}/{r.get('orders_refused')} {round(r.get('seconds') or 0)}秒"
while True:
    time.sleep(4)
    try: rs = rows()
    except Exception: continue
    for k, r in enumerate(rs[seen:], seen - n0 + 1):
        last = time.time()
        if r.get("error") or r.get("halted"): print("出错或停下", k, str(r.get("error") or r.get("halted"))[:300])
        new = set(r.get("home_lost") or {}) - lost
        if new: print("本土失守", k, r.get("game"), sorted(new)); lost |= new
        if k == 1 or k % every == 0: print(f"第{k}拍", short(r))
    seen = len(rs)
    try: s = json.loads(stat.read_text(encoding="utf-8"))
    except Exception: s = {}
    for t, v in (s.get("scores") or {}).items():
        if t not in done_t and seen > n0: done_t[t] = v; print("停止抵抗", t, v)
    if seen > n0 and s.get("done"): print("循环结束", json.dumps(s.get("score"), ensure_ascii=False)); break
    if time.time() - last > 420: print("七分钟没有新的一拍"); break
