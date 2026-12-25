#!/usr/bin/env python3
"""Plays test games one after the other in the background and puts the results of each aside.

    python -I scripts/play_runs.py runs.txt

One game per line:  <name> <decider> <save without .hoi4> <beats> [<scenario>] [tables=<folder>] [hours=<n>]

    rules9   decide_rules   CC_GER_1939_08_14_base    80
    japan7   decide_rules   CC_JAP_1939_08_14_start   72   jap_1939_08

A beat has 12 hours of the game, `hours` changes that (the first three days have beats of 6 at most).
`tables` goes on with an earlier run: army_fronts.json and rules_state.json are taken from that folder first.
To play another country of a save: make_start_save.py.
Lines may be added while it runs. research/claude_live/HOLD stops it between two games, research/claude_live/STOP
ends the game in progress (commander_loop.py). The results of a game go to research/claude_live/runs/<name>/:
rows.jsonl (its lines of loop_progress.jsonl), out.txt (what the loop printed) and the state tables at the end.

Only for test games: a game that is still running is closed without saving. The window stays in the background."""
from __future__ import annotations

import shutil
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "calling"), str(ROOT / "scripts")]
from commander_loop import OUT, PROGRESS, SAVES, STATUS, STOP  # noqa: E402

RUNS = OUT / "runs"
HOLD = OUT / "HOLD"
TABLES = ROOT / "calling" / "tables"
STATE = ("army_fronts.json", "rules_state.json", "unavailable_leaders.json")
HOURS = 12                    # of the game in a beat; at most 6 in the first three days
CLOSING_S = 240               # a game that was closed can linger for more than a minute
LOADING_S = 400


def parse(line: str) -> dict | None:
    """One line of the file; None for an empty one or a comment."""
    words = line.split("#", 1)[0].split()
    if not words:
        return None
    if len(words) < 4 or not words[3].isdigit():
        raise ValueError(f"a line needs name, decider, save and beats: {line.strip()!r}")
    said = dict(w.split("=", 1) for w in words[4:] if "=" in w)
    more = [w for w in words[4:] if "=" not in w]
    if len(more) > 1 or set(said) - {"tables", "hours"} or not said.get("hours", "1").isdigit():
        raise ValueError(f"more than one scenario or an unknown word: {line.strip()!r}")
    return {"name": words[0], "decider": words[1], "save": words[2], "beats": int(words[3]),
            "scenario": more[0] if more else None, "tables": said.get("tables"), "hours": int(said.get("hours", HOURS))}


def loop_arguments(run: dict) -> list[str]:
    h = run["hours"]
    return (["--decider", run["decider"], "--opening-days", "3", "--opening-hours", str(min(6, h)), "--hours", str(h),
             "--event-hours", str(h), "--max-ticks", str(run["beats"])]
            + (["--scenario", run["scenario"]] if run["scenario"] else []))


def lines() -> list[str]:
    return [x for x in PROGRESS.read_text(encoding="utf-8").splitlines() if x.strip()] if PROGRESS.exists() else []


def games() -> int:
    return subprocess.run(["tasklist", "/FI", "IMAGENAME eq hoi4.exe"], capture_output=True).stdout.lower().count(b"hoi4.exe")


def until(ready, seconds: float, pause: float = 3.0) -> bool:
    end = time.time() + seconds
    while time.time() < end:
        try:
            if ready():
                return True
        except Exception:  # the game is not there yet
            pass
        time.sleep(pause)
    return False


def loaded() -> bool:
    import live_trial as lt

    c = lt.Session(check_sha=False).clock()
    return bool(c.get("ui_date")) and c.get("pause") == 1


def play(run: dict) -> str:
    if not (SAVES / f"{run['save']}.hoi4").exists():
        return "没有这个存档"
    folder = RUNS / run["name"]
    folder.mkdir(parents=True, exist_ok=True)
    launch = subprocess.Popen([sys.executable, "-I", str(ROOT / "scripts" / "game_ui.py"), "launch-bg", "--save", run["save"]],
                              cwd=str(ROOT), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(10)
    if not until(lambda: games() == 1, CLOSING_S) or not until(loaded, LOADING_S):
        return "读档失败"
    if run["tables"]:
        for f in STATE[:2]:
            shutil.copy2(Path(run["tables"]) / f, TABLES / f)
    before = len(lines())
    with (folder / "out.txt").open("w", encoding="utf-8") as out:
        subprocess.run([sys.executable, "-I", str(ROOT / "scripts" / "commander_loop.py"), *loop_arguments(run)],
                       cwd=str(ROOT), stdout=out, stderr=subprocess.STDOUT)
    mine = lines()[before:]
    (folder / "rows.jsonl").write_text("".join(x + "\n" for x in mine), encoding="utf-8", newline="\n")
    for f in [TABLES / x for x in STATE] + [STATUS]:
        if f.exists():
            shutil.copy2(f, folder / f.name)
    launch.wait()
    return f"{len(mine)} 拍，进度文件第 {before + 1}～{before + len(mine)} 行"


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8", line_buffering=True)
    source, done = Path(sys.argv[1]), 0
    while True:
        runs = [r for r in map(parse, source.read_text(encoding="utf-8").splitlines()) if r]  # lines may have been added
        if done >= len(runs):
            print("全部打完")
            return 0
        if HOLD.exists():
            print(f"暂停：还剩 {len(runs) - done} 局没有打")
            return 0
        run = runs[done]
        print(f"{datetime.now():%H:%M:%S} 开始 {run['name']}（{run['save']}，{run['decider']}）")
        result = play(run)
        print(f"{datetime.now():%H:%M:%S} 结束 {run['name']}：{result}")
        done += 1


if __name__ == "__main__":
    sys.exit(main())
