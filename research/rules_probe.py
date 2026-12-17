"""Read-only probe of the rule commander on the running game (2026-12-17): live reads the staff
needs and the doctrine's orders for this moment, nothing is posted.

  python -I research/rules_probe.py
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "calling"), str(ROOT / "scripts")]
sys.stdout.reconfigure(encoding="utf-8")

import live_trial as lt  # noqa: E402
import world_live  # noqa: E402


def main():
    s = lt.Session(check_sha=False)
    print("clock", s.clock())
    w = world_live.LiveWorld(s)
    t = time.time()
    counts = {tag: w.division_count(tag) for tag in ("GER", "POL", "FRA", "ENG", "SOV")}
    print("division counts", counts, f"{time.time() - t:.2f}s")
    t = time.time()
    print("controllers", {p: w.controller_tag(p) for p in (3544, 560, 9304, 3758, 9427, 362)}, f"{time.time() - t:.2f}s")
    import live_input
    import decide_v0
    t = time.time()
    cap = live_input.capture()
    out = ROOT / "research" / "rules_fixtures" / "probe_capture.json"
    out.write_text(json.dumps(cap, ensure_ascii=False, default=str), encoding="utf-8")
    print("capture", f"{time.time() - t:.1f}s")
    doc = decide_v0.load_input(out, None, True)
    import plan_orders as po
    t = time.time()
    pview = po.view(doc, s)
    print("view", f"{time.time() - t:.1f}s", "armies", len(pview.get("armies", [])), "free",
          len(pview.get("divisions_not_in_any_army") or []), "wings", len(pview.get("air_wings") or []))
    import decide_rules
    import doctrine
    doctrine.STATE_FILE = ROOT / "research" / "rules_fixtures" / "rules_state_probe.json"
    if doctrine.STATE_FILE.exists():
        doctrine.STATE_FILE.unlink()
    paths = decide_rules.plan_paths(s)
    res = doctrine.decide(doc, pview, w, paths)
    for o in res["plan_orders"]:
        o2 = dict(o)
        if "unit_ids" in o2:
            o2["unit_ids"] = f"{len(o2['unit_ids'])} divisions"
        if "wing_ids" in o2:
            o2["wing_ids"] = f"{len(o2['wing_ids'])} wings"
        print(json.dumps(o2, ensure_ascii=False))
    print("notes", json.dumps(res["notes"], ensure_ascii=False))


if __name__ == "__main__":
    main()
