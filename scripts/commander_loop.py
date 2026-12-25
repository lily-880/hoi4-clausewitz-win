#!/usr/bin/env python3
"""Run commander ticks until the stage goal is met (or a stop condition).

  python -I scripts/commander_loop.py --decider decide_llm --hours 12 --max-ticks 200

The campaign is over when every target of the scenario stopped resisting:
it controls no province any more, or is no longer at war with us. The game
date this is first observed is its score; the last one is the score of the run.

Safety:
  * every tick ends paused (live_trial.tick -> run_hours finally);
  * a separate watchdog process presses pause if the game stays unpaused for
    more than WATCHDOG_S seconds (covers this process dying mid-run); it exits
    once this loop is gone and the game is paused;
  * create research/claude_live/STOP to end the loop after the current tick.

Progress: research/claude_live/loop_progress.jsonl (one line per tick) and
research/claude_live/loop_status.json (latest; read by humans and resumes).
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "calling"))

import scenario  # noqa: E402

OUT = ROOT / "research" / "claude_live"
PROGRESS = OUT / "loop_progress.jsonl"
STATUS = OUT / "loop_status.json"
STOP = OUT / "STOP"
RETRIES = 3  # see tries_again
WATCHDOG_S = 240


def watchdog(parent_pid: int) -> int:
    import live_trial as lt

    unpaused_since = None
    while True:
        try:
            parent_alive = lt.process_health(parent_pid)["alive"]
            clk = lt.Session(check_sha=False).clock()
        except SystemExit:
            return 0  # game gone
        except Exception:
            time.sleep(5)
            continue
        if clk["pause"] == 0:
            unpaused_since = unpaused_since or time.time()
            if time.time() - unpaused_since > WATCHDOG_S:
                lt.set_clock(False)
                with (OUT / "watchdog.log").open("a", encoding="utf-8") as f:
                    f.write(f"{datetime.now().isoformat()} paused game left running "
                            f"(unpaused > {WATCHDOG_S}s) at {clk}\n")
                unpaused_since = None
        else:
            unpaused_since = None
            if not parent_alive:
                return 0
        time.sleep(5)


KEY_MOMENTS = OUT / "key_moments.jsonl"


def key_moments(prev: dict | None, ext: dict, targets: set[str]) -> list[dict]:
    """Typical turning points worth saving as practice starts.
    prev/ext: commander_ext of the previous and current tick."""
    if not ext:
        return []
    top = ext.get("topology") or {}
    out = []
    ptop = (prev or {}).get("topology") or {}
    prev_pockets = {tuple(x["sample"][:3]) for x in ptop.get("enemy_pockets", [])}
    for pk in top.get("enemy_pockets", []):
        if pk["owner"] in targets and tuple(pk["sample"][:3]) not in prev_pockets:
            out.append({"kind": "包围圈形成", "detail": f"{pk['owner']} 有 {pk['provinces']} 个省被我方切断（例如 {pk['sample'][:4]}）"})
    pn = {x["province_id"] for x in ptop.get("near_closed", [])}
    new_close = [x for x in top.get("near_closed", []) if x["owner"] in targets and x["province_id"] not in pn]
    if len(new_close) >= 2:
        out.append({"kind": "口袋即将合拢", "detail": "敌方省份大部分邻省已在我方手中：" +
                    "、".join(f"{x['province_id']}({x['ours']}/{x['neighbors']})" for x in new_close[:6])})
    if prev:
        for tag in targets:
            a_ = (prev.get("enemy_controlled_provinces") or {}).get(tag)
            b_ = (ext.get("enemy_controlled_provinces") or {}).get(tag)
            if a_ and b_ is not None and a_ - b_ >= 4 and b_ > 0:
                out.append({"kind": "敌方前线被撕开", "detail": f"{tag} 一拍丢失 {a_ - b_} 个省（{a_}→{b_}）"})
        def best(tp):
            kt = [k for k in tp.get("key_targets", []) if k["owner"] in targets]
            return min((k["hops_from_our_land"] for k in kt if k["victory_points"] >= 20), default=None)
        hb, ha = best(ptop), best(top)
        if hb is not None and ha is not None and hb - ha >= 2:
            out.append({"kind": "逼近要地", "detail": f"离高价值胜利点的最短距离 {hb}→{ha} 个省"})
        if len(top.get("own_region_sizes", [])) > len(ptop.get("own_region_sizes", [])):
            out.append({"kind": "我方部队被围", "detail": f"我方陆地块由 {len(ptop.get('own_region_sizes', []))} 块变为 {len(top.get('own_region_sizes', []))} 块"})
    return out


SAVES = Path(os.path.expanduser("~")) / "Documents" / "Paradox Interactive" / "Hearts of Iron IV" / "save games"


def save_moment(game: str, moments: list[dict]) -> str | None:
    """Save in the background via the console (`savegame`) and give the file the
    CC_ prefix (user 2026-11-25: saves made for/by Claude start with CC_)."""
    import ai_benchmark as ab
    before = {p.name for p in SAVES.glob("*.hoi4")}
    t0 = time.time()
    ab.console_bg("savegame")
    for _ in range(40):
        new = [p for p in SAVES.glob("*.hoi4") if p.name not in before and not p.name.startswith("autosave")
               and p.stat().st_mtime >= t0 - 1]
        if new:
            time.sleep(1.5)  # let the writer finish
            src = max(new, key=lambda p: p.stat().st_mtime)
            kind = moments[0]["kind"] if moments else "关键时刻"
            dst = SAVES / f"CC_练习_{kind}_{src.stem}.hoi4"
            k = 2
            while dst.exists():  # same game date in an earlier run (exam 8 crashed on 10-29 01h)
                dst = SAVES / f"CC_练习_{kind}_{src.stem}_{k}.hoi4"
                k += 1
            src.rename(dst)
            return dst.name
        time.sleep(0.5)
    return None


def target_state(targets: set[str]) -> dict:
    import live_trial as lt

    s = lt.Session(check_sha=False)
    out = {}
    for i in range(len(s.countries())):
        tag = s.tag(i)
        if tag in targets:
            out[tag] = {"index": i, "at_war": s.at_war_with(i)}
    return out


def surrendered() -> bool:
    """Has our own country capitulated? The flag the game sets then (live_input.surrender_of reads it for the enemies);
    our divisions are gone, there is nothing left to command."""
    import live_trial as lt

    try:
        s = lt.Session(check_sha=False)
        relations = int.from_bytes(s.p.read(s.country + 0xF88, 8), "little")
        return bool(relations and s.p.read(relations + 0x328, 1)[0])
    except Exception:  # the game is closed
        return False


def run_age_hours(clock: dict, state_file: Path | None = None) -> float:
    """Game hours since the rule commander took this save over (rules_state.json: `start`, and `last`
    = its latest beat). A date before the latest beat means an earlier save was loaded: a new run."""
    try:
        now = datetime.fromisoformat(clock["ui_date"]) + timedelta(hours=int(clock["ui_hour"]))
        st = json.loads((state_file or ROOT / "calling" / "tables" / "rules_state.json").read_text(encoding="utf-8"))
        start, last = datetime.fromisoformat(st["start"]), datetime.fromisoformat(st["last"])
        if (st.get("campaign") or [None, None])[1] not in (None, scenario.load().get("name")):
            return 0.0  # that was another campaign
    except (OSError, KeyError, TypeError, ValueError):
        return 0.0
    return 0.0 if now < last else max(0.0, (now - start).total_seconds() / 3600)


def beat_hours(a, clock: dict, soon: bool = False) -> int:
    """Game hours of the next beat. The opening is short: the enemy's line is thin, a fast division
    is in the province behind it after a day, and what it finds there decides where it goes next
    (rules run 4, 1939-08-15: three fast divisions broke through within 27 hours, were sent against
    held provinces a day later, and the empty ones behind the breach were filled by then)."""
    if a.opening_days and run_age_hours(clock) < 24 * a.opening_days:
        return a.opening_hours
    return a.event_hours if soon else a.hours


def tries_again(row: dict, failed: int) -> bool:
    """A beat that failed is tried again, RETRIES times in a row: a reading the capture does not accept, a key the
    window dropped. In a long war one such beat must not end the campaign. What the safety checks halted stays halted."""
    return bool(row["error"]) and not row["halted"] and failed < RETRIES


def play_on(lt) -> bool:
    """An hour of the game, paused again: what the capture stumbled over is often gone with the next hour."""
    try:
        return lt.run_hours(1).get("pause") in ("OK", "ALREADY")
    except Exception:  # the game is closed, no window
        return False


def note_home(home: dict, row: dict) -> None:
    """Keep account of the provinces of our own country the enemy held during the run: none may be lost
    (the player's hard rule), so a run is judged by this as much as by the day the enemy surrenders."""
    for p, points in (row.get("home_lost") or {}).items():
        x = home.setdefault(p, {"victory_points": points, "since": row.get("measured_at"), "beats": 0})
        x["beats"] += 1
        x["until"] = row.get("measured_at")


def stopped_resisting(targets: set[str], counts: dict, surr: dict, war: dict, clock: dict) -> list[str]:
    """Targets that gave up. Peace counts only while the game's clock can be read: with the game
    closed every country reads as not at war (rules run 4 ended with such a false finish).
    100 % of the surrender points is not yet the surrender: the game handles that later (rules run 5,
    1939-09-06 23h: 100 %, 96 provinces still held, at war the next noon); a country that has
    surrendered holds no province."""
    alive = bool(clock.get("ui_date")) and clock.get("pause") is not None
    return [t for t in targets
            if (counts[t] == 0 if t in counts else (surr.get(t) or 0) >= 100)
            or (alive and t in war and war[t]["at_war"] is False)]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--decider", default="decide_llm")
    ap.add_argument("--hours", type=int, default=48, help="game hours between decisions in quiet times")
    ap.add_argument("--event-hours", type=int, default=12,
                    help="game hours to the next decision right after a key moment")
    ap.add_argument("--opening-days", type=float, default=0,
                    help="days from the start of the run with short beats (rule and hybrid commander)")
    ap.add_argument("--opening-hours", type=int, default=6, help="game hours between decisions in these days")
    ap.add_argument("--speed-slot", type=int, default=3, help="game speed slot 0..3 (background numpad +/-)")
    ap.add_argument("--save-moments", action="store_true",
                    help="at key moments save in the background (CC_ prefix) and keep going")
    ap.add_argument("--max-ticks", type=int, default=200)
    ap.add_argument("--scenario", help="another campaign than tables/scenario.json: a file or a name in tables/scenarios/")
    ap.add_argument("--targets", help="the campaign is over when these have surrendered (default: those of the scenario)")
    ap.add_argument("--key-moments", action="store_true",
                    help="stop (paused) at typical turning points so the user can save a practice start")
    ap.add_argument("--watchdog", action="store_true", help=argparse.SUPPRESS)
    ap.add_argument("--parent", type=int, help=argparse.SUPPRESS)
    a = ap.parse_args(argv)
    if a.watchdog:
        return watchdog(a.parent)

    if a.scenario:
        os.environ[scenario.ENV] = str(scenario.path(a.scenario))  # every beat is a process of its own
    a.targets = a.targets or ",".join(scenario.load().get("primary_targets") or [])
    targets = set(a.targets.split(","))
    OUT.mkdir(parents=True, exist_ok=True)
    if STOP.exists():
        STOP.unlink()
    dog = subprocess.Popen([sys.executable, "-I", __file__, "--watchdog", "--parent", str(os.getpid())],
                           cwd=str(ROOT), creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    score = None
    scores: dict = {}  # target -> between which two readings it gave up
    prev_ext = None
    prev_measured = None
    failed = 0  # beats in a row that failed
    beaten = None  # between which two readings our own country gave up
    home: dict = {}
    try:
        import live_trial as lt0
        for _ in range(8):  # for some seconds after loading the window takes no keys (2026-12-24, short of memory)
            spd = lt0.set_speed(a.speed_slot)
            if spd["result"] == "OK":
                break
            time.sleep(5)
        if spd["result"] != "OK":
            print(json.dumps({"stop": "SPEED_NOT_SET", **spd}, ensure_ascii=False))
            return 2
        next_hours = beat_hours(a, lt0.Session(check_sha=False).clock())
        done_before = sum(1 for x in PROGRESS.read_text(encoding="utf-8").splitlines() if x.strip())             if PROGRESS.exists() else 0
        for n in range(done_before + 1, done_before + a.max_ticks + 1):
            t0 = time.time()
            proc = subprocess.run([sys.executable, "-I", str(ROOT / "scripts" / "live_trial.py"), "tick",
                                   "--decider", a.decider, "--allow-write", "--hours", str(next_hours)],
                                  cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8")
            try:
                tick = json.loads(proc.stdout)
            except ValueError:
                tick = {"error": (proc.stderr or proc.stdout)[-600:]}
            ext = {}
            try:
                # newest by write time: a name sort put an old "tick_..._practice_0826" file last forever,
                # so the score and key moments read stale data for a whole mock exam
                cap = max(OUT.glob("tick_*_capture.json"), key=lambda p: p.stat().st_mtime)
                # only a capture written by THIS tick counts: a failed tick once left the
                # previous run's file newest (Poland 0 provinces) and faked a capitulation
                if cap.stat().st_mtime >= t0:
                    ext = json.loads(cap.read_text(encoding="utf-8")).get("commander_ext") or {}
            except (IndexError, ValueError, OSError):
                pass
            counts = {k: v for k, v in (ext.get("enemy_controlled_provinces") or {}).items() if k in targets}
            surr = {k: (v or {}).get("progress_pct") for k, v in (ext.get("surrender") or {}).items() if k in targets}
            moments = key_moments(prev_ext, ext, targets)
            built = any(p.get("ok") and (p.get("order") or {}).get("type") in ("create_army", "create_army_group", "promote")
                        for p in tick.get("plan_orders") or [])
            prev_ext = ext or prev_ext
            war = target_state(targets)
            clock = ((tick.get("clock") or {}).get("end")) or {}
            # right after a key moment, or after new armies were built (they still need lines), decide sooner
            next_hours = beat_hours(a, clock, soon=bool(moments or built))
            # "game" is the clock when the beat ended, but provinces and surrender progress were read
            # when it began: "measured_at" is their date (without it every run looked a day slower)
            began = ((tick.get("clock") or {}).get("start")) or {}
            measured = f"{began.get('ui_date')} {began.get('ui_hour')}h" if began.get("ui_date") else None
            executed = tick.get("executed") or []
            row = {"tick": n, "at": datetime.now().isoformat(timespec="seconds"),
                   "game": f"{clock.get('ui_date')} {clock.get('ui_hour')}h", "measured_at": measured,
                   "pause": clock.get("pause"),
                   "target_provinces": counts, "target_surrender_pct": surr, "target_war": war,
                   "home_lost": tick.get("home_lost"),
                   "own_surrender_pct": (ext.get("own_surrender") or {}).get("progress_pct"),
                   "own_provinces": ext.get("own_controlled_provinces"),
                   "peace_conferences": ext.get("peace_conferences"),  # while there is one nobody capitulates
                   "orders_ok": sum(1 for e in executed if e.get("ok")),
                   "orders_refused": sum(1 for e in executed if not e.get("ok")),
                   "halted": tick.get("halted"),
                   # the clock not starting is an error too: rules run 3 (2026-12-18) spent two beats at
                   # 08-14 12h because the unpause key was dropped, and the loop went on as if all was well
                   "error": tick.get("error") or tick.get("stop") or (
                       None if ((tick.get("clock") or {}).get("run") or "OK") == "OK"
                       else f"CLOCK_RUN_{(tick.get('clock') or {}).get('run')}"),
                   "seconds": round(time.time() - t0), "summary": (tick.get("brief_summary") or "")[:300],
                   "key_moments": moments}
            note_home(home, row)
            with PROGRESS.open("a", encoding="utf-8") as f:
                f.write(json.dumps(row, ensure_ascii=False) + "\n")
            done = stopped_resisting(targets - set(scores), counts, surr, war, clock)
            scores.update({t: {"after": prev_measured, "by": measured or row["game"]} for t in done})
            STATUS.write_text(json.dumps({"last": row, "score": score, "scores": scores, "done": sorted(scores), "home_lost": home},
                                         ensure_ascii=False, indent=2), encoding="utf-8")
            if done and targets <= set(scores):
                score = measured or row["game"]
                STATUS.write_text(json.dumps({"last": row, "score": score, "score_after": prev_measured, "scores": scores,
                                              "done": sorted(scores), "home_lost": home,
                                              "note": "target stopped resisting (no provinces or not at war) "
                                                      "between score_after and score"},
                                             ensure_ascii=False, indent=2), encoding="utf-8")
                if a.save_moments and clock.get("pause") == 1:
                    save_moment(row["game"], [{"kind": "目标停止抵抗"}])
                break
            if surrendered():
                beaten = {"after": prev_measured or measured, "by": row["game"]}
                STATUS.write_text(json.dumps({"last": row, "score": score, "scores": scores, "own_country_surrendered": beaten,
                                              "home_lost": home}, ensure_ascii=False, indent=2), encoding="utf-8")
                break
            prev_measured = measured or prev_measured
            if moments and clock.get("pause") == 1 and a.save_moments:
                row["saved_as"] = save_moment(row["game"], moments)
                with KEY_MOMENTS.open("a", encoding="utf-8") as f:
                    f.write(json.dumps({"tick": n, "game": row["game"], "moments": moments,
                                        "saved_as": row["saved_as"]}, ensure_ascii=False) + chr(10))
            elif moments and clock.get("pause") == 1 and a.key_moments:
                with KEY_MOMENTS.open("a", encoding="utf-8") as f:
                    f.write(json.dumps({"tick": n, "game": row["game"], "moments": moments,
                                        "suggested_save": "practice_" + row["game"].replace("-", "_").replace(" ", "_").replace("h", "")},
                                       ensure_ascii=False) + chr(10))
                STATUS.write_text(json.dumps({"last": row, "score": score, "paused_for_key_moment": moments, "home_lost": home},
                                             ensure_ascii=False, indent=2), encoding="utf-8")
                break  # game stays paused so the user can save this position
            if tries_again(row, failed) and not STOP.exists() and play_on(lt0):
                failed += 1
                continue
            if row["error"] or row["halted"] or clock.get("pause") != 1:
                break  # anything unexpected: stop and let a human/Claude look
            failed = 0
            if STOP.exists():
                break
    finally:
        # the tick already paused; make sure, then let the watchdog finish
        try:
            import live_trial as lt
            lt.set_clock(False)
        except BaseException:
            pass
    print(json.dumps({"score": score, "scores": scores, "own_country_surrendered": beaten, "home_lost": home}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
