# lines_log.py <out.jsonl> <minutes>: read only: while the game runs, every second the front line and the reserve of all land battles of our country, with the organisation of each division
import json, struct, sys, time
from pathlib import Path
sys.path[:0] = ["calling", "scripts", "research/tools"]; sys.stdout.reconfigure(encoding="utf-8")
import live_trial as lt
out = open(sys.argv[1], "a", encoding="utf-8"); end = time.time() + 60 * float(sys.argv[2]); s = None; last = None; ours = set(); seen_cap = None; n = 0
def rows(s, at):
    data, _, k = struct.unpack("<QII", s.p.read(at, 16))
    if not k or k > 256 or data < 0x10000: return []
    r = []
    for ptr in struct.unpack(f"<{k}Q", s.p.read(data, 8 * k)):
        uid = s.i32(ptr + 0x1c); a, b = struct.unpack("<qq", s.p.read(ptr + 0x420, 16)); r.append((uid, round(b / 1e5, 2), round(a / 1e5, 2)))
    return r
def ids(s, at):
    data, _, k = struct.unpack("<QII", s.p.read(at, 16))
    return [s.i32(ptr + 0x1c) for ptr in struct.unpack(f"<{k}Q", s.p.read(data, 8 * k))] if k and k <= 256 and data >= 0x10000 else []
while time.time() < end:
    try:
        if s is None: s = lt.Session(check_sha=False); last = None
        c = s.clock(); key = json.dumps(c, sort_keys=True, default=str)
        caps = sorted(Path("research/claude_live").glob("tick_2026*_capture.json"))[-1:]
        if caps and caps[0] != seen_cap:
            try: ours = {u["unit_id"] for u in json.loads(caps[0].read_text(encoding="utf-8"))["observation"]["world"]["own_units"]}; seen_cap = caps[0]
            except Exception: pass
        if key == last: time.sleep(.5); continue
        last = key; row = {"at": time.strftime("%H:%M:%S"), "clock": c, "cap": seen_cap.name if seen_cap else None, "b": []}
        data, _, k = struct.unpack("<QII", s.p.read(s.gs + 0x268, 16))
        for cp in struct.unpack(f"<{k}Q", s.p.read(data, 8 * k)) if k else ():
            sp = cp + 0x10
            try:
                if s.i32(sp + 8) != 62: continue
                A, D = s.q(sp + 0x18), s.q(sp + 0x20); a, d = rows(s, A + 0x20), rows(s, D + 0x20)
                if not ours & {x[0] for x in a + d}: continue
                row["b"].append({"id": s.i32(sp + 0xc), "p": s.i32(s.q(sp + 0x28) + 0xa4), "a": a, "af": ids(s, A + 0xe8), "ar": ids(s, A + 0x100), "ax": ids(s, A + 0x118), "d": d, "df": ids(s, D + 0xe8), "dr": ids(s, D + 0x100), "dx": ids(s, D + 0x118), "al": struct.unpack("<q", s.p.read(A + 0x180, 8))[0] / 1e5, "dl": struct.unpack("<q", s.p.read(D + 0x180, 8))[0] / 1e5})
            except Exception: continue
        out.write(json.dumps(row, ensure_ascii=False, default=str) + "\n"); out.flush(); n += 1
    except (Exception, SystemExit) as e:
        s = None; time.sleep(5)
    time.sleep(.5)
print("记录", n, "行")
