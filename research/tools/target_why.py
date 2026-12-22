"""Why does one enemy province get so few divisions? For a recorded beat, with the rules as they are now: the divisions near the
target, how many hours they are away, and what keeps each from being sent. Reads captures and logs only.
Usage (cwd = project): target_why.py <stamp of the beat or later> <province> [<rules|hybrid> [all]]
Set CODE to another copy of the project to try changed rules."""
import glob
import json
import os
import sys
from collections import Counter
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path[:0] = [os.path.join(os.environ.get("CODE", "."), "calling"), "scripts"]
import decide_v0  # noqa: E402
import focus  # noqa: E402
import home  # noqa: E402
import map_geometry as mg  # noqa: E402

stamp, target, kind = sys.argv[1], int(sys.argv[2]), (sys.argv[3:] or ["rules"])[0]
cap = next(f for f in sorted(glob.glob("research/claude_live/tick_*_capture.json")) if Path(f).name[5:20] >= stamp)
logs = sorted(glob.glob(f"research/claude_live/{kind}/{kind}_*.json"))
k = next(i for i, f in enumerate(logs) if Path(f).stem[-15:] >= Path(cap).name[5:20])
L = json.loads(Path(logs[k]).read_text(encoding="utf-8"))
before = json.loads(Path(logs[k - 1]).read_text(encoding="utf-8")) if k else {}  # what the rules knew when the beat began
d = decide_v0.load_input(Path(cap), None, True)
w, g = d["world"], d["meta"]["game_time"]
land = {t: set(json.loads(Path("research/rules_fixtures/start_0814_land.json").read_text())[t]) for t in ("POL",)}


class World:
    """The live reader as far as the records can stand in for it."""
    seen = L.get("front_seen") or {}
    ctrl = {p["province_id"]: {1: "GER", 10: "POL"}.get((p.get("controller") or {}).get("index")) for p in w["provinces"]}
    ctrl.update({e["province_id"]: (e.get("controller") or {}).get("tag") for e in d["_ext"]["enemy_border"]})

    def divisions_in(self, tag, provs):
        return {p: self.seen[tag][str(p)] for p in provs if (self.seen.get(tag) or {}).get(str(p))}

    def stacks_in(self, tag, provs):
        org = (L.get("front_org") or {}).get(tag) or {}
        return {p: [org[str(p)]] for p in provs if org.get(str(p)) is not None}

    def controller_tag(self, p):
        return self.ctrl.get(p) or ("POL" if p in land["POL"] else "GER")


state = {k: v for k, v in (before.get("state") or {}).items() if k in ("sent", "cuts", "operation", "rail", "supply_lines", "battles", "start")}
barred = set((L.get("state") or {}).get("defense_units") or [])
f = focus._Field(d, dict(state), set(), World(), barred)
b = f.battles.get(target)
print(f"{g['month']}/{g['day']} {g['hour']}h 目标 {target}：", "不与我方相邻" if b is None else
      f"价值 {b.value:.1f} 守军 {b.d} 组织度 {b.org:.0f} 正在打 {b.count()} 预计 {b.days():.1f} 天 上限 {b.limit} 相邻省 {b.wet}（True 隔河）")
if b is None:
    sys.exit()
gain, chosen, walkers, days = f.reinforce(b, focus.MAX_MOVES)
print(f"规则现在会：原地加 {len(chosen)} 个，调来 {len(walkers)} 个，收益 {gain:.2f}，天数 {days:.1f}")
picked = {r["id"] for r in chosen} | {r["id"] for r, _ in walkers}
call = f.callable(b)
rows = {r["id"]: r for rs in f.rows_at.values() for r in rs}
why = Counter()
for u in sorted(w["own_units"], key=lambda u: mg.dist(u["province_id"], target) or 1e9):
    far = mg.dist(u["province_id"], target) or 1e9
    if far > 60:
        break
    i, q = u["unit_id"], u["province_id"]
    route = (u.get("order") or {}).get("path_province_ids") or []
    if i in picked:
        t = "派出"
    elif i in f.attacking:
        t = "正在打它" if f.attacking[i] == target else f"在打别处"
    elif i in barred:
        t = "防守集团军"
    elif i not in rows:
        t = f"不可用（组织度低）" if (u.get("organization") or 0) < focus.MIN_ORG_WALK else "行军中不动它" if route else "不可用"
    elif rows[i]["tired"] and b.d > 0:
        t = "疲惫（15～45）"
    elif i not in call:
        t = "太远"
    elif q in b.wet and f.must_stay(q, target) >= f.present.get(q, 0):
        t = "要留守"
    elif q in b.wet:
        t = "在旁边但加了没用" if b.step(q) < focus.MIN_STEP else "在旁边没派"
    else:
        t = "够得着没派"
    why[t] += 1
    if len(sys.argv) > 4 or far <= 32:
        s = (u.get("supply") or {}).get("ratio")
        hrs = min(call[i][1].values()) if i in call else far / home.march_speed(u)
        print(f"   师{i} 在{q} 距{far:.0f} 约{hrs:.0f}小时 组织{u.get('organization') or 0:.0f} 补给{s if s is None else round(s, 2)} 路线{route[-1:] or '-'} {t}")
print(dict(why))
