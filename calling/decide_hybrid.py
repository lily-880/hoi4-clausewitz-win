"""Hybrid commander as a decider for `live_trial tick` (2026-12-17, records/claude_c13 and c14):
the rule commander (doctrine.py) plays the whole war; the language model is asked only on events
(events.py) and answers multiple-choice questions the rules prepared. Every answer is checked;
a missing, malformed or unknown answer falls back to the option's default (the rule's own choice).

  python -I scripts/commander_loop.py --decider decide_hybrid --hours 24 --event-hours 24

Per beat:
  1. read the order of battle and plans, the rule state;
  2. detect events; if any (and a key is configured), one call with every question of this beat;
  3. apply the chosen effects to the rule state (force_target / mode_override / air.force) or as
     per-division assault orders (concentrated assault, bigger retake);
  4. the doctrine produces the beat's plan orders from that state.

The messages to the model are built by this program in a fixed format (CLAUDE.md rule). Every
beat is logged to research/claude_live/hybrid/hybrid_<time>.json.
"""
from __future__ import annotations

import json
import os
import sys
import time
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
if str(HERE.parent / "scripts") not in sys.path:
    sys.path.insert(0, str(HERE.parent / "scripts"))

import doctrine  # noqa: E402
import events as ev  # noqa: E402
import generalissimo_output as contract  # noqa: E402
import map_geometry as mg  # noqa: E402

VERSION = "decide_hybrid"
LOG_DIR = HERE.parent / "research" / "claude_live" / "hybrid"
PROMPT_FILE = HERE / "hybrid_prompt.md"
# fewer calls than decide_llm (5-10 per campaign instead of one per beat): the model may think more
EFFORT = os.environ.get("HYBRID_REASONING_EFFORT", "high")
MAX_QUESTIONS = 6             # per call; the rest take their default this beat (asked again later)
EFFECT_KINDS = {"keep", "retarget", "assault", "assault_block", "mode", "air", "retake"}
MODES = ("rush", "balanced", "careful")


# ------------------------------------------------------------------ the question
def build_messages(questions: list[dict], situation: dict, instructions: str | None) -> list[dict]:
    """Fixed format: the system prompt (format and principles only), then one JSON user message."""
    body = {
        "player_instructions": instructions or "",
        "situation": situation,
        "questions": [{"question_id": q["id"], "kind": q["kind"], "text": q["text"], "facts": q.get("facts") or {},
                       "options": [{"option": o["id"], "text": o["text"]} for o in q["options"]],
                       "default_option": q["default"]} for q in questions],
        "answer_format": {"answers": [{"question_id": "<题目编号，原样抄写>", "option": "<选项编号，整数>",
                                       "reason": "<一句话理由，40 字以内>"}],
                          "summary": "<本拍总判断，80 字以内>"},
    }
    system = PROMPT_FILE.read_text(encoding="utf-8")
    return [{"role": "system", "content": system},
            {"role": "user", "content": json.dumps(body, ensure_ascii=False, default=str)}]


def parse_answers(text: str | None, questions: list[dict]) -> tuple[dict, list[str], str]:
    """{question id: (option id, reason, from_model)} for every question, problems found, summary.
    Anything unusable takes the question's default."""
    problems: list[str] = []
    got: dict = {}
    bad: set = set()
    summary = ""
    try:
        data = json.loads(text or "")
        if not isinstance(data, dict):
            raise ValueError("回答不是 JSON 对象")
    except ValueError as e:
        data = {}
        problems.append(f"回答无法解析：{str(e)[:80]}")
    if isinstance(data.get("summary"), str):
        summary = data["summary"][:200]
    by_id = {q["id"]: q for q in questions}
    for a in data.get("answers") or []:
        if not isinstance(a, dict):
            continue
        qid = a.get("question_id")
        q = by_id.get(qid)
        if q is None:
            problems.append(f"未知题目 {str(qid)[:40]}")
            continue
        opt = a.get("option")
        if isinstance(opt, str) and opt.strip().isdigit():
            opt = int(opt.strip())
        if type(opt) is not int or opt not in {o["id"] for o in q["options"]}:
            problems.append(f"{qid}：选项 {str(opt)[:20]} 不存在，用默认")
            bad.add(qid)
            continue
        if qid in got:
            problems.append(f"{qid}：重复作答，只取第一个")
            continue
        got[qid] = (opt, str(a.get("reason") or "")[:80], True)
    for q in questions:
        if q["id"] not in got:
            if data and q["id"] not in bad:
                problems.append(f"{q['id']}：没有作答，用默认")
            got[q["id"]] = (q["default"], "规则默认", False)
    return got, problems, summary


def _ask(messages: list[dict], key: str) -> dict:
    """One call (tests replace this)."""
    import decide_llm as dl
    return dl._call(messages, key, effort=EFFORT)


# ------------------------------------------------------------------ effects
def blocking_province(doc: dict, world, enemy: str | None, line_target: int) -> int | None:
    """The enemy-held province touching our soil nearest to an arrow's target: the one in the way."""
    ext = doc.get("_ext") or {}
    cands = [e["province_id"] for e in ext.get("enemy_border", [])
             if enemy is None or (e.get("controller") or {}).get("tag") == enemy]
    if not cands:
        return None
    tx = mg.xy(line_target)
    if tx is None:
        return None

    def d(p):
        xy = mg.xy(p)
        return (xy[0] - tx[0]) ** 2 + (xy[1] - tx[1]) ** 2 if xy else 1e18
    return min(cands, key=d)


def apply_choices(doc: dict, pview: dict, world, state: dict, questions: list[dict], got: dict) -> dict:
    """Write the chosen effects into the rule state; return the per-division work this beat
    (assaults for decide_llm.expand_assaults, the retake size) and a readable list of what was done."""
    work = {"assaults": [], "retake_divisions": None, "done": []}
    table = doctrine.formation_table(doc, pview, state)
    by_id = {f["id"]: f for f in table.values()}
    asked = state.setdefault("asked", {})
    for q in questions:
        opt_id, reason, from_model = got[q["id"]]
        asked[q["id"]] = state.get("last")
        if q["kind"] == "例行检查":
            asked["review"] = state.get("last")
        opt = next(o for o in q["options"] if o["id"] == opt_id)
        eff = opt.get("effect") or {"kind": "keep"}
        kind = eff.get("kind")
        line = {"question": q["id"], "option": opt_id, "text": opt["text"], "by": "大模型" if from_model else "规则默认",
                "reason": reason}
        if kind not in EFFECT_KINDS:
            line["skipped"] = "未知效果"
        elif kind == "retarget":
            state.setdefault("force_target", {})[eff["formation"]] = eff["target"]
        elif kind == "mode" and eff.get("mode") in MODES:
            state.setdefault("mode_override", {})[eff["formation"]] = eff["mode"]
        elif kind == "air":
            state["air"] = {"leader_id": eff.get("leader_id"), "set": state.get("last"), "force": True}
        elif kind == "assault":
            work["assaults"].append({"target": eff["target"], "divisions": eff.get("divisions") or 6,
                                     "reason": f"{q['kind']}，总司令选择"})
        elif kind == "assault_block":
            f = by_id.get(eff.get("formation"))
            tgt = blocking_province(doc, world, (f or {}).get("enemy"), eff["line_target"])
            if tgt is None:
                line["skipped"] = "找不到挡路的敌方省份"
            else:
                work["assaults"].append({"target": tgt, "divisions": eff.get("divisions") or 12,
                                         "reason": f"打通通往 {eff['line_target']} 的路"})
                line["assault_target"] = tgt
        elif kind == "retake":
            work["retake_divisions"] = max(1, min(int(eff.get("divisions") or 6), 24))
        work["done"].append(line)
        state.setdefault("events", []).append({"at": state.get("last"), "kind": "choice", "question": q["id"],
                                               "option": opt_id, "by": line["by"]})
    return work


# ------------------------------------------------------------------ entry
def decide(input_doc: dict) -> dict:
    meta = input_doc.get("meta") or {}
    out = {"orders": [], "alerts": [], "intents": []}
    if meta.get("allow_write") is not True:
        return out
    import decide_rules as dr
    import live_trial as lt
    import plan_orders as po
    import world_live
    s = lt.Session(check_sha=False)
    pview = po.view(input_doc, s)
    world = world_live.LiveWorld(s)
    paths = dr.plan_paths(s)
    return decide_with(input_doc, pview, world, paths)


def decide_with(input_doc: dict, pview: dict, world, paths: dict) -> dict:
    """The beat on already-read inputs (offline tests call this directly)."""
    import decide_llm as dl
    import decide_rules as dr
    out = {"orders": [], "alerts": [], "intents": []}
    state = doctrine.load_state(input_doc)
    reset = dr._reset_run_tables() if state.get("new_run") else []
    opening = not pview.get("armies") and not pview.get("army_groups")
    questions = [] if opening else ev.detect(input_doc, pview, world, state, paths)
    asked_now, waiting = questions[:MAX_QUESTIONS], questions[MAX_QUESTIONS:]
    call = {"asked": [q["id"] for q in asked_now], "waiting": [q["id"] for q in waiting]}
    got = {q["id"]: (q["default"], "规则默认", False) for q in asked_now}
    if asked_now:
        key = dl.api_key()
        if not key:
            call["problem"] = "未配置 DEEPSEEK_API_KEY，本拍全部用规则默认"
        else:
            messages = build_messages(asked_now, ev.situation(input_doc, pview, state, world), dl._instructions())
            call["messages"] = messages
            t0 = time.time()
            try:
                resp = _ask(messages, key)
                text = ((resp.get("choices") or [{}])[0].get("message") or {}).get("content")
                call["reply"] = text
                call["usage"] = resp.get("usage")
                got, problems, summary = parse_answers(text, asked_now)
                call["problems"] = problems
                call["summary"] = summary
            except Exception as e:  # network, quota: the rules carry the beat
                call["problem"] = f"调用失败（{type(e).__name__}），本拍全部用规则默认"
            call["latency_s"] = round(time.time() - t0, 1)
    work = apply_choices(input_doc, pview, world, state, asked_now, got)
    res = doctrine.decide(input_doc, pview, world, paths, state=state)
    doctrine.save_state(res["state"])
    input_doc["_plan_orders"] = {"orders": res["plan_orders"], "view": pview}
    # per-division orders: retaking home provinces first (the player's hard rule), then assaults
    lost = dl.home_lost(input_doc)
    busy: set = set()
    saved = dr.RETAKE_DIVISIONS
    try:
        if work["retake_divisions"]:
            dr.RETAKE_DIVISIONS = work["retake_divisions"]
        raw = dr.retake_orders(input_doc, lost[:4], busy) if lost else []
    finally:
        dr.RETAKE_DIVISIONS = saved
    assault_report = []
    if work["assaults"]:
        extra, assault_report = dl.expand_assaults(input_doc, work["assaults"], busy)
        raw += extra
    dropped = []
    for r in raw:
        cand = dl._to_contract(r, len(out["orders"]) + 1)
        if cand is None:
            continue
        trial = {"orders": out["orders"] + [cand], "alerts": [], "intents": []}
        errs = contract.validate_output(trial, input_doc)
        if errs:
            dropped.append({"order": r, "why": errs[0]["message"]})
            continue
        out["orders"].append(cand)
    if out["orders"]:
        out["intents"].append({"intent_id": "hybrid-units", "kind": "custom",
                               "subject": {"unit_ids": sorted({o["subject"]["unit_ids"][0] for o in out["orders"]})},
                               "expands_to_order_seqs": [o["order_seq"] for o in out["orders"]],
                               "notes": "规则：夺回本土；总司令：集中进攻"[:200]})
    kinds: dict = {}
    for o in res["plan_orders"]:
        kinds[o["type"]] = kinds.get(o["type"], 0) + 1
    chosen = [d for d in work["done"] if d["by"] == "大模型" and d["option"] != 0]
    out["brief"] = {
        "game_time": (input_doc.get("meta") or {}).get("game_time"),
        "stance_applied": str((input_doc.get("policy") or {}).get("stance") or "annihilate"),
        "summary": (f"【混合】{'开局由规则部署；' if opening else ''}事件 {len(asked_now)} 个"
                    f"（大模型改动 {len(chosen)} 个）；计划命令 {len(res['plan_orders'])} 条 {kinds}；"
                    f"逐师命令 {len(out['orders'])} 条") + (f"。{call['summary']}" if call.get("summary") else ""),
        "risks": ([call["problem"]] if call.get("problem") else []) +
                 [str(n)[:200] for n in res["notes"] if isinstance(n, dict) and ("warning" in n or "hold" in n)]}
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    rec = {"at": datetime.now().isoformat(timespec="seconds"), "game": (input_doc.get("meta") or {}).get("game_time"),
           "version": VERSION, "reset_tables": reset, "opening": opening, "call": call, "choices": work["done"],
           "assaults": assault_report, "plan_orders": res["plan_orders"], "notes": res["notes"],
           "unit_orders": out["orders"], "dropped": dropped, "lost_home": lost,
           "state": {k: v for k, v in res["state"].items() if k != "events"}}
    (LOG_DIR / f"hybrid_{datetime.now().strftime('%Y%m%d_%H%M%S_%f')}.json").write_text(
        json.dumps(rec, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    return out
