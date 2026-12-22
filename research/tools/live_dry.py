"""Read-only: what the rule commander would order now (nothing is posted, no state is saved)."""
import sys, time, json
from pathlib import Path
from collections import Counter
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path[:0] = ["calling", "scripts"]
t0 = time.time()
def tick(name):
    global t0; print(f"[{name} {time.time()-t0:.1f}s]"); t0 = time.time()
import live_input, decide_v0, live_trial as lt, plan_orders as po, world_live, doctrine, focus, grab, decide_rules, staff
cap = live_input.capture(); tick("读数")
f = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("dry_capture.json")
f.write_text(json.dumps(cap, ensure_ascii=False, default=str), encoding="utf-8")
doc = decide_v0.load_input(f, None, True); doc["meta"]["allow_write"] = True; tick("载入")
s = lt.Session(check_sha=False); pview = po.view(doc, s); world = world_live.LiveWorld(s); paths = decide_rules.plan_paths(s); tick("编制与计划")
st = doctrine.load_state(doc) if "--state" in sys.argv else {"start": doctrine.game_time(doc).isoformat(), "by_leader": {}, "targets": {}, "events": [], "last": doctrine.game_time(doc).isoformat()}
res = doctrine.decide(doc, pview, world, paths, state=st); tick("作战计划")
busy = set(); g = grab.grab_orders(doc, st, busy, world); tick("抢占")
rows, rep = focus.focus_orders(doc, st, busy, world, exclude=doctrine.defensive_units(doc, pview, st)); tick("集中突破")
print("计划命令", dict(Counter(o["type"] for o in res["plan_orders"])))
for o in res["plan_orders"]:
    if o["type"] in ("create_army", "create_army_group", "offensive_line", "promote"): print("  ", o["type"], o.get("ref"), "将领", o.get("leader_id"), len(o.get("unit_ids") or o.get("army_ids") or []), o.get("path") or "", o["reason"][:60])
print("抢占", [(r["type"], r["unit_id"], r["target"]) for r in g])
seen = Counter(doc["_front_seen"].get("POL", {}).values())
print("边境敌师分布(师数:省数)", dict(seen), "接壤敌省", len([e for e in doc["_ext"]["enemy_border"]]))
print("集中突破命令", dict(Counter(r["type"] for r in rows)))
for r in rep: print("  ", r)
