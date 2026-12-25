"""One line a beat of any recorded war, several enemies included: what our divisions do, their supply, and for every
enemy next to us or with losses the surrender progress (100 = it gives up) and the provinces it still holds.
Usage: python -I research/tools/war_view.py <stamp of the first beat> [every n-th beat, default 5] [stamp of the last beat]
The stamps are those in the file names of research/claude_live/tick_<stamp>_capture.json."""
import json
import sys
from collections import Counter
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "calling")]
import decide_v0  # noqa: E402

TIRED = 30.0  # organisation below which a division is no use in an attack


def line(doc: dict) -> str:
    w, ext, g = doc["world"], doc.get("_ext") or {}, doc["meta"]["game_time"]
    units = w["own_units"]
    mine = {u["unit_id"] for u in units}
    attack = {u for c in w["combats"] for u in c.get("attacker_unit_ids") or []}
    defend = {u for c in w["combats"] for u in c.get("defender_unit_ids") or []}
    does = Counter("进攻" if u["unit_id"] in attack else "防守" if u["unit_id"] in defend
                   else "行军" if (u.get("order") or {}).get("path_province_ids")
                   else "疲惫" if (u.get("organization") or 0) < TIRED else "空闲" for u in units)
    supply = [((u.get("supply") or {}).get("ratio") or 0) for u in units]
    battles = sum(1 for c in w["combats"] if set(c.get("attacker_unit_ids") or []) & mine)
    lost = {t: r.get("progress_pct") for t, r in (ext.get("surrender") or {}).items()}
    beside = {(e.get("controller") or {}).get("tag") for e in ext.get("enemy_border") or []}
    foes = sorted((ext.get("enemy_controlled_provinces") or {}).items(), key=lambda x: -x[1])
    state = "  ".join(f"{t} {lost.get(t)}%/{n}省" for t, n in foes if t in beside or lost.get(t))
    return (f"{g['month']:02d}-{g['day']:02d} {g['hour']:02d}时  {len(units)}个师：" + " ".join(f"{k}{does[k]}" for k in
            ("进攻", "防守", "行军", "空闲", "疲惫")) + f"  进攻战{battles}场  补给{sum(supply) / max(1, len(supply)):.2f}  {state}")


def main() -> None:
    since, every = sys.argv[1], int(sys.argv[2]) if len(sys.argv) > 2 else 5
    until = sys.argv[3] if len(sys.argv) > 3 else "9"
    files = [f for f in sorted((ROOT / "research" / "claude_live").glob("tick_*_capture.json")) if since <= f.name[5:20] <= until]
    for k, f in enumerate(files):
        if k % every == 0 or f == files[-1]:
            print(line(decide_v0.load_input(f, None, True)))


if __name__ == "__main__":
    main()
