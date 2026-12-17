"""Per-beat review of a commander run from the saved tick captures (2026-12-17): who holds the
target country's victory-point provinces, our divisions' organisation, battles, enemy divisions
seen. Read-only.

  python -I research/run_report.py --since 20261217_0553 [--tag POL] [--min-vp 5]
"""
from __future__ import annotations

import argparse
import glob
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "calling"), str(ROOT / "scripts")]
sys.stdout.reconfigure(encoding="utf-8")

import decide_v0  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--since", required=True, help="first tick stamp, e.g. 20261217_0553")
    ap.add_argument("--until", default="99999999_999999")
    ap.add_argument("--tag", default="POL")
    ap.add_argument("--min-vp", type=float, default=5)
    a = ap.parse_args()
    files = sorted(f for f in glob.glob(str(ROOT / "research/claude_live/tick_*_capture.json"))
                   if a.since <= Path(f).name[5:20] <= a.until)
    prev = {}
    for f in files:
        doc = decide_v0.load_input(Path(f), None, True)
        w = doc.get("world") or {}
        gt = (doc.get("meta") or {}).get("game_time") or {}
        tags = {}
        for wr in w.get("wars", []):
            for side in ("a", "b"):
                tags[wr[side]["index"]] = wr[side]["tag"]
        for u in w.get("own_units", []) + w.get("visible_units", []):
            o = u.get("owner") or {}
            if o.get("tag"):
                tags[o["index"]] = o["tag"]
        me = next((i for i, t in tags.items() if t == a.tag), None)
        vps = {}
        for p in w.get("provinces", []):
            vp = (p.get("victory_points") or {}).get("value") or 0
            if vp >= a.min_vp and (p.get("owner") or {}).get("index") == me:
                ci = (p.get("controller") or {}).get("index")
                vps[p["province_id"]] = (vp, tags.get(ci, ci))
        own = w.get("own_units", [])
        orgs = [u.get("organization") or 0 for u in own]
        seen = [u for u in w.get("visible_units", []) if (u.get("owner") or {}).get("tag") == a.tag]
        sur = ((doc.get("_ext") or {}).get("surrender") or {}).get(a.tag) or {}
        changes = [f"{pid}(VP{vp}) {prev[pid]}->{c}" for pid, (vp, c) in vps.items() if pid in prev and prev[pid] != c]
        held = sum(vp for vp, c in vps.values() if c == a.tag)
        print(f"{gt.get('year')}-{gt.get('month'):02d}-{gt.get('day'):02d} {gt.get('hour'):>2}h "
              f"surrender {sur.get('progress_pct')} | our {len(own)} div org avg {sum(orgs) / max(1, len(orgs)):.1f}"
              f" low(<20) {sum(1 for o in orgs if o < 20)} | battles {len(w.get('combats', []))}"
              f" | {a.tag} seen {len(seen)} | {a.tag} holds VP {held}"
              + (f" | changes {changes}" if changes else ""))
        prev = {pid: c for pid, (vp, c) in vps.items()}


if __name__ == "__main__":
    main()
