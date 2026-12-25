"""Hybrid commander as a decider for `live_trial tick` (2026-12-17, records/claude_c13 and c15):
the rule commander (doctrine.py) plays the whole war; on events (events.py) the language model
picks one of the options the rules prepared. Every choice is checked; a missing, late or invalid
answer means the rule default (option 0), so the war goes on without the model.

  python -I scripts/commander_loop.py --decider decide_hybrid --hours 24 --event-hours 24

Per beat:
  1. read the order of battle and plans (plan_orders.view) and the live world;
  2. events.detect lists the questions of this moment (cooldowns in the rule state);
  3. the model answers them all in one call (fixed JSON format, hybrid_prompt.md);
  4. each choice becomes a change of the rule state (force_target, mode_override, air.force,
     an assault, a stronger retake) and the doctrine carries it out with this beat's plan orders;
  5. per-division orders for an assault the model chose, to retake home provinces, to walk into
     empty enemy cities next to us and to concentrate on the weak points (focus.py).

Every beat is logged to research/claude_live/hybrid/hybrid_<time>.json.
"""
from __future__ import annotations

import json
import math
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
if str(HERE.parent / "scripts") not in sys.path:
    sys.path.insert(0, str(HERE.parent / "scripts"))

import decide_rules  # noqa: E402
import home  # noqa: E402
import focus  # noqa: E402
import grab  # noqa: E402
import doctrine  # noqa: E402
import events as ev  # noqa: E402
import generalissimo_output as contract  # noqa: E402
import map_geometry as mg  # noqa: E402
import reserve  # noqa: E402

VERSION = "decide_hybrid"
LOG_DIR = HERE.parent / "research" / "claude_live" / "hybrid"
PROMPT_FILE = HERE / "hybrid_prompt.md"
MAX_QUESTIONS = 4             # questions per call; the rest wait for the next beat (cooldown not set)
KIND_ORDER = ("本土失地", "包围圈形成", "合围机会", "出现缺口", "攻势放缓", "进攻停滞", "例行检查")
RETAKE_BOOST_H = 48           # a stronger retake the model chose lasts this long
ASSAULT_MAX_H = 120           # an assault is repeated each beat at most this long
MODES = ("rush", "balanced", "careful")


# ------------------------------------------------------------------ model
def _system_prompt() -> str:
    return PROMPT_FILE.read_text(encoding="utf-8")


def ask_model(situation: dict, questions: list[dict]) -> dict:
    """One call to the language model with every question of this beat. Returns
    {"reply": parsed json or None, "raw": text, "attempts": [...], "latency_s"}; never raises."""
    import decide_llm as dl
    rec: dict = {"attempts": []}
    key = dl.api_key()
    if not key:
        rec["error"] = "未配置 DEEPSEEK_API_KEY"
        rec["reply"] = None
        return rec
    payload = {"situation": situation,
               "questions": [{"event_id": q["id"], "kind": q["kind"], "text": q["text"], "facts": q.get("facts"),
                              "options": [{"option": o["id"], "text": o["text"]} for o in q["options"]],
                              "default_option": q.get("default", 0)} for q in questions]}
    messages = [{"role": "system", "content": _system_prompt()},
                {"role": "user", "content": json.dumps(payload, ensure_ascii=False)}]
    t0 = time.time()
    rec["reply"] = None
    for effort in (dl.REASONING_EFFORT, "none"):
        try:
            resp = dl._call(messages, key, effort=effort)
            choice = resp["choices"][0]
            text = choice["message"]["content"]
            rec["attempts"].append({"effort": effort, "usage": resp.get("usage"),
                                    "finish_reason": choice.get("finish_reason")})
            rec["raw"] = text
            rec["reply"] = json.loads(text)
            break
        except Exception as e:  # noqa: BLE001 - any failure falls back to the rule defaults
            rec["attempts"].append({"effort": effort, "error": f"{type(e).__name__}: {e}"[:300]})
    rec["latency_s"] = round(time.time() - t0, 1)
    rec["model"] = dl.MODEL
    return rec


def pick_questions(events: list[dict]) -> list[dict]:
    """The most urgent questions first, at most MAX_QUESTIONS."""
    rank = {k: i for i, k in enumerate(KIND_ORDER)}
    return sorted(events, key=lambda e: rank.get(e.get("kind"), len(rank)))[:MAX_QUESTIONS]


def read_choices(questions: list[dict], reply) -> list[dict]:
    """The model's choice per question, checked: unknown question, an option that does not exist
    or no answer at all -> the rule default. Returns one row per question."""
    by_id = {}
    rows = reply.get("choices") if isinstance(reply, dict) else None
    for r in rows if isinstance(rows, list) else []:
        if isinstance(r, dict) and isinstance(r.get("event_id"), str):
            by_id.setdefault(r["event_id"], r)
    out = []
    for q in questions:
        ids = {o["id"] for o in q["options"]}
        default = q.get("default", 0)
        r = by_id.get(q["id"])
        opt = r.get("option") if r else None
        if type(opt) is int and opt in ids:
            out.append({"event_id": q["id"], "option": opt, "source": "model",
                        "reason": str(r.get("reason") or "")[:300]})
        else:
            why = "大模型没有回答这一题" if r is None else f"选项 {opt!r} 不存在"
            out.append({"event_id": q["id"], "option": default, "source": "default", "reason": f"规则默认（{why}）"})
    return out


# ------------------------------------------------------------------ effects
def _iso(dt: datetime | None) -> str | None:
    return dt.isoformat() if dt else None


def block_target(doc: dict, unit_ids: list[int], line_target: int, enemy: str | None) -> int | None:
    """The enemy province in the way of a stalled arrow: of the enemy border provinces next to
    where this formation's divisions stand, the one nearest the arrow's target; else the enemy
    border province nearest the target."""
    ext = doc.get("_ext") or {}
    border = [e["province_id"] for e in ext.get("enemy_border", [])
              if enemy is None or (e.get("controller") or {}).get("tag") == enemy]
    if not border:
        return None
    at = {u.get("province_id") for u in (doc.get("world") or {}).get("own_units", [])
          if u.get("unit_id") in set(unit_ids)} - {None}
    near = [p for p in border if at & set(mg.land_neighbours(p))]
    tgt = mg.xy(line_target)

    def dist(p):
        a = mg.xy(p)
        return math.hypot(a[0] - tgt[0], a[1] - tgt[1]) if (a and tgt) else 1e12
    pool = near or border
    return min(pool, key=dist)


def apply_choice(doc: dict, q: dict, option: dict, state: dict, pview: dict, now: datetime | None) -> dict:
    """Write the chosen option into the rule state. Returns a note for the record."""
    eff = option.get("effect") or {"kind": "keep"}
    kind = eff.get("kind")
    if kind == "keep":
        return {"done": "维持规则默认"}
    if kind == "retarget":
        state.setdefault("force_target", {})[eff["formation"]] = eff["target"]
        return {"done": f"进攻目标改为 {eff['target']}", "formation": eff["formation"]}
    if kind == "add_line":
        state.setdefault("force_add", {})[eff["formation"]] = eff["target"]
        return {"done": f"加一支箭头打 {eff['target']}，原有箭头保留", "formation": eff["formation"]}
    if kind == "mode":
        if eff.get("mode") not in MODES:
            return {"skipped": f"执行模式 {eff.get('mode')!r} 无效"}
        state.setdefault("mode_override", {})[eff["formation"]] = eff["mode"]
        return {"done": f"执行模式定为 {eff['mode']}", "formation": eff["formation"]}
    if kind == "air":
        state["air"] = {"leader_id": eff.get("leader_id"), "force": True, "set": state.get("last")}
        return {"done": f"空军改为支援将领 {eff.get('leader_id')} 的集团军"}
    if kind == "effort":
        if type(eff.get("target")) is not int:
            return {"skipped": "找不到重点城市"}
        hours = int(eff.get("hours") or ev.EFFORT_HOURS)
        state["main_effort"] = {"target": eff["target"], "until": _iso(now + timedelta(hours=hours)) if now else None}
        return {"done": f"集中突破的重点放在 {eff['target']}，持续 {hours} 小时"}
    if kind == "cut":
        cut = [p for p in eff.get("cut") or [] if type(p) is int]
        if not cut:
            return {"skipped": "找不到切断线"}
        state["operation"] = {"cut": cut, "by": "commander"}
        state.pop("no_cut", None)
        return {"done": f"合围：沿 {cut} 切断"}
    if kind == "no_cut":
        hours = int(eff.get("hours") or ev.ASK_COOLDOWN_H)
        state["no_cut"] = {"until": _iso(now + timedelta(hours=hours)) if now else None}
        return {"done": f"{hours} 小时内不做合围，兵力用来打城市"}
    if kind == "retake":
        n = int(eff.get("divisions") or home.RELIEF_MAX)
        state["retake_boost"] = {"divisions": n, "until": _iso(now + timedelta(hours=RETAKE_BOOST_H)) if now else None}
        return {"done": f"夺回本土：每个失地 {n} 个师，持续 {RETAKE_BOOST_H} 小时"}
    if kind in ("assault", "assault_block"):
        if kind == "assault":
            target = eff.get("target")
        else:
            fid = eff.get("formation")
            group = next((g for g in pview.get("army_groups", []) if g.get("army_id") == fid), None)
            if group is not None:
                units = [u for a in pview.get("armies", []) if a["army_id"] in (group.get("army_ids") or [])
                         for u in doctrine._army_units(doc, a["army_id"])]
            else:
                units = doctrine._army_units(doc, fid)
            target = block_target(doc, units, eff.get("line_target"), eff.get("enemy"))
        if type(target) is not int:
            return {"skipped": "找不到集中进攻的目标省份"}
        hours = min(int(eff.get("hours") or 72), ASSAULT_MAX_H)
        if kind == "assault_block" and q["id"].startswith("stall:"):
            # the arrow stays while the assault clears the way: the doctrine's own retarget of a
            # stalled arrow waits RETARGET_COOLDOWN_H from this moment
            _, leader, tgt = q["id"].split(":", 2)
            cur = state.setdefault("targets", {}).setdefault("leader:" + leader, {"target": int(tgt)})
            cur["set"] = state.get("last")
        state.setdefault("assaults", []).append({
            "target": target, "divisions": int(eff.get("divisions") or 6),
            "until": _iso(now + timedelta(hours=hours)) if now else None, "event": q["id"]})
        return {"done": f"集中 {eff.get('divisions')} 个师进攻 {target}，持续 {hours} 小时"}
    return {"skipped": f"未知的效果 {kind!r}"}


def _active(rows: list[dict], now: datetime | None) -> list[dict]:
    out = []
    for r in rows:
        try:
            if now is None or r.get("until") is None or datetime.fromisoformat(r["until"]) > now:
                out.append(r)
        except ValueError:
            continue
    return out


def unit_orders(doc: dict, state: dict, world, now: datetime | None, pview: dict | None = None,
                planned: list | None = None) -> tuple[list[dict], list[dict], dict]:
    """Per-division orders of this beat in decide_llm's row format: guard and retake home provinces
    (home.py, the player's hard rule) first, then the assaults the commander chose, then reserves for the
    fronts that are short of divisions (reserve.py), empty enemy cities next to us (grab.py) and concentrated
    attacks at the weak points (focus.py). Returns (rows, plan orders of the guards and reserves, reports)."""
    import decide_llm as dl
    busy: set = set()
    rows: list[dict] = []
    report: list[dict] = []
    defensive = doctrine.defensive_units(doc, pview or {}, state)
    boost = state.get("retake_boost") or {}
    more, plan, home_report = home.orders(doc, state, busy, world, exclude=defensive, pview=pview, planned=planned,
                                          most=int(boost.get("divisions") or 0) if boost and _active([boost], now) else 0)
    rows += more
    me = ((doc.get("meta") or {}).get("player_country") or {}).get("tag")
    live = []
    for a in _active(state.get("assaults") or [], now):
        holder = world.controller_tag(a["target"]) if world is not None else None
        if holder is not None and holder == me:
            report.append({"target": a["target"], "ok": True, "why": "已拿下，停止集中进攻"})
            continue
        live.append(a)
    state["assaults"] = live
    if live:
        more, rep = dl.expand_assaults(doc, [{"target": a["target"], "divisions": a["divisions"],
                                              "reason": "总司令选择"} for a in live], busy)
        rows += more
        report += rep
    moves, reserve_report = reserve.orders(doc, pview or {}, state, busy, world)  # divisions to the fronts that are short
    rows += grab.grab_orders(doc, state, busy, world)  # empty enemy cities next to us
    more, focus_report = focus.focus_orders(doc, state, busy, world, exclude=defensive)
    more += home.sorties(doc, state, busy, world, rows + more)
    return rows + more, plan + moves, {"assault_report": report, "focus": focus_report, "home": home_report, "reserve": reserve_report}


def to_contract(rows: list[dict], doc: dict) -> tuple[list[dict], list[dict]]:
    import decide_llm as dl
    orders, dropped = [], []
    for r in rows:
        cand = dl._to_contract(r, len(orders) + 1)
        if cand is None:
            dropped.append({"order": r, "why": "命令格式不对"})
            continue
        trial = {"orders": orders + [cand], "alerts": [], "intents": []}
        errs = contract.validate_output(trial, doc)
        if errs:
            dropped.append({"order": r, "why": errs[0]["message"]})
            continue
        orders.append(cand)
    return orders, dropped


# ------------------------------------------------------------------ one beat
def decide_core(doc: dict, pview: dict, world, paths: dict, state: dict, ask=ask_model) -> dict:
    """The whole beat without the game: questions, the model's choices, the doctrine's plan
    orders and the per-division rows. `ask` is the model (a fake in tests)."""
    if "_home" not in doc:  # first of all: cities of our own in enemy hands are no targets
        home.survey(doc, world)
    now = doctrine.game_time(doc)
    doctrine.track_progress(doc, state)  # the questions about a slowing campaign read this beat too
    state.setdefault("asked", {"review": state.get("last")})  # first review a week after the start
    rec: dict = {"questions": [], "choices": [], "effects": []}
    opening = not pview.get("armies")
    questions = [] if opening else pick_questions(ev.detect(doc, pview, world, state, paths))
    if questions:
        for q in questions:  # asked before: what was chosen then and what came of it
            past = ev.earlier(doc, state, q, world)
            if past:
                q["facts"] = dict(q.get("facts") or {}, **{"以前的选择": past})
        situation = ev.situation(doc, pview, state, world)
        answer = ask(situation, questions)
        rec["model_call"] = {k: v for k, v in answer.items() if k != "reply"}
        rec["model_reply"] = answer.get("reply")
        choices = read_choices(questions, answer.get("reply"))
        state["llm_calls"] = int(state.get("llm_calls") or 0) + 1
        for q, c in zip(questions, choices):
            opt = next(o for o in q["options"] if o["id"] == c["option"])
            eff = apply_choice(doc, q, opt, state, pview, now)
            state["asked"][q["id"]] = state.get("last")
            ev.remember(doc, state, q, opt)
            state.setdefault("events", []).append({"at": state.get("last"), "kind": "choice", "event": q["id"],
                                                   "option": c["option"], "source": c["source"]})
            rec["effects"].append(dict(eff, event_id=q["id"]))
        rec["questions"] = questions
        rec["choices"] = choices
    res = doctrine.decide(doc, pview, world, paths, state=state)
    rows, guard_plan, reports = unit_orders(doc, res["state"], world, now, pview, res["plan_orders"])
    rec.update(plan_orders=res["plan_orders"] + guard_plan, notes=res["notes"], unit_rows=rows, **reports)
    return rec


def _summary(rec: dict, orders: list[dict]) -> str:
    kinds: dict = {}
    for o in rec["plan_orders"]:
        kinds[o["type"]] = kinds.get(o["type"], 0) + 1
    ask = ""
    if rec["questions"]:
        by_model = sum(1 for c in rec["choices"] if c["source"] == "model")
        ask = f"；问了大模型 {len(rec['questions'])} 题（采纳 {by_model} 个回答，其余按规则默认）"
    return f"【混合】计划命令 {len(rec['plan_orders'])} 条 {kinds}；逐师命令 {len(orders)} 条{ask}"


def decide(input_doc: dict) -> dict:
    meta = input_doc.get("meta") or {}
    out = {"orders": [], "alerts": [], "intents": []}
    if meta.get("allow_write") is not True:
        return out
    import live_trial as lt
    import plan_orders as po
    import world_live
    s = lt.Session(check_sha=False)
    state = doctrine.load_state(input_doc)
    reset = decide_rules._reset_run_tables() if state.get("new_run") else []
    if state.get("new_run"):
        input_doc.pop("feedback", None)  # the receipts are those of the last run, perhaps of another war
    pview = po.view(input_doc, s)
    world = world_live.LiveWorld(s)
    paths = decide_rules.plan_paths(s)
    rec = decide_core(input_doc, pview, world, paths, state, ask_model)
    doctrine.save_state(state)
    input_doc["_plan_orders"] = {"orders": rec["plan_orders"], "view": pview}
    orders, dropped = to_contract(rec["unit_rows"], input_doc)
    out["orders"] = orders
    if orders:
        out["intents"].append({"intent_id": "hybrid-units", "kind": "custom",
                               "subject": {"unit_ids": sorted({o["subject"]["unit_ids"][0] for o in orders})},
                               "expands_to_order_seqs": [o["order_seq"] for o in orders],
                               "notes": "守备和夺回本土、总司令选择的集中进攻、占领无人防守的胜利点"})
    out["brief"] = {"game_time": meta.get("game_time"), "stance_applied": "作战计划为主，逐师命令补充",
                    "summary": _summary(rec, orders),
                    "risks": [str(n)[:200] for n in rec["notes"] if isinstance(n, dict) and ("warning" in n or "hold" in n)]}
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    log = {"at": datetime.now().isoformat(timespec="seconds"), "game": meta.get("game_time"), "reset_tables": reset,
           "fronts": decide_rules.fronts_summary(pview),
           "lost_home": home.lost(input_doc), "unit_orders": orders, "dropped": dropped, "front_seen": input_doc.get("_front_seen"), "front_org": input_doc.get("_front_org"),
           "enemy_divisions": decide_rules.enemy_divisions(input_doc, world),
           "state": {k: v for k, v in state.items() if k != "events"}, **rec}
    (LOG_DIR / f"hybrid_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json").write_text(
        json.dumps(log, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    return out
