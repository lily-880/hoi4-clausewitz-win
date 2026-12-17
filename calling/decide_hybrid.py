"""Hybrid commander as a decider for `live_trial tick` (2026-12-17, records/claude_c13, c14): the
rule commander (doctrine.py) plays the whole war; on events (events.py) DeepSeek chooses one of
the options the rules prepared for each.

Fixed pipeline: the message is built by this program from fixed fields and the fixed prompt
hybrid_prompt.md; the answer is checked, and a missing or invalid answer (or no key, or a failed
call) takes each event's default option, which is what the rules do anyway.

  python -I scripts/commander_loop.py --decider decide_hybrid --hours 24 --event-hours 24
"""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import decide_llm as dl  # noqa: E402
import decide_rules as dr  # noqa: E402
import events as ev  # noqa: E402
import map_geometry as mg  # noqa: E402

PROMPT_FILE = HERE / "hybrid_prompt.md"
LOG_DIR = HERE.parent / "research" / "claude_live" / "hybrid"
MAX_EVENTS = 4
EFFORT = os.environ.get("HYBRID_REASONING_EFFORT", "high")


def build_messages(situation: dict, events: list[dict]) -> list[dict]:
    q = {"态势": situation,
         "事件": [{"事件编号": e["id"], "类型": e["kind"], "说明": e["text"], "事实": e["facts"],
                  "选项": [{"编号": o["id"], "内容": o["text"]} for o in e["options"]],
                  "默认选项": e["default"]} for e in events]}
    return [{"role": "system", "content": PROMPT_FILE.read_text(encoding="utf-8")},
            {"role": "user", "content": json.dumps(q, ensure_ascii=False)}]


def parse(text: str, events: list[dict]) -> tuple[dict, list[str]]:
    """{event id: (option, why)} for every event; an invalid or missing answer takes the default."""
    problems: list[str] = []
    try:
        obj = json.loads(text)
    except (TypeError, ValueError):
        obj, problems = {}, ["回答不是 JSON，全部用默认选项"]
    picks = {}
    for c in (obj.get("choices") or []) if isinstance(obj, dict) else []:
        if isinstance(c, dict) and isinstance(c.get("event"), str):
            picks[c["event"]] = c
    out = {}
    for e in events:
        c = picks.get(e["id"])
        opt = c.get("option") if c else None
        if isinstance(opt, str) and opt.strip().isdigit():
            opt = int(opt.strip())
        if opt not in {o["id"] for o in e["options"]}:
            problems.append(f"{e['id']}：" + (f"选项 {opt} 不存在" if c else "没有回答") + "，用默认选项")
            opt = e["default"]
        out[e["id"]] = (opt, str((c or {}).get("why") or "")[:200])
    return out, problems


def ask(situation: dict, events: list[dict]) -> tuple[dict, dict]:
    default = {e["id"]: (e["default"], "") for e in events}
    key = dl.api_key()
    if not key:
        return default, {"error": "没有 DEEPSEEK_API_KEY，全部用默认选项"}
    msgs = build_messages(situation, events)
    t = time.time()
    try:
        resp = dl._call(msgs, key, effort=EFFORT)
        text = resp["choices"][0]["message"]["content"]
    except Exception as e:  # a failed call must never stop the war: the rules go on
        return default, {"error": f"调用失败：{type(e).__name__}，全部用默认选项", "messages": msgs}
    choices, problems = parse(text, events)
    return choices, {"seconds": round(time.time() - t, 1), "messages": msgs, "reply": text,
                     "usage": resp.get("usage"), "problems": problems}


def _blocking(doc: dict, target: int) -> int | None:
    """The enemy province on our front nearest to `target` (where an assault toward it starts)."""
    ext = doc.get("_ext") or {}
    import doctrine
    enemies = set(doctrine.attack_targets(doc))
    border = [e["province_id"] for e in ext.get("enemy_border", [])
              if (e.get("controller") or {}).get("tag") in enemies]
    return min(border, key=lambda p: mg.dist(p, target) or 1e9, default=None)


def apply(doc: dict, state: dict, event: dict, option: int, busy: set) -> tuple[list[dict], dict]:
    """Put the chosen option into the rule state, or expand it into division orders."""
    eff = next(o for o in event["options"] if o["id"] == option)["effect"]
    k = eff["kind"]
    if k == "add_line":
        state.setdefault("force_add", {})[eff["formation"]] = eff["target"]
    elif k == "retarget":
        state.setdefault("force_target", {})[eff["formation"]] = eff["target"]
    elif k == "mode":
        state.setdefault("mode_override", {})[eff["formation"]] = eff["mode"]
    elif k == "air":
        state["air"] = {"leader_id": eff["leader_id"], "set": state.get("last"), "force": True}
    elif k in ("assault", "assault_toward"):
        tgt = eff["target"] if k == "assault" else _blocking(doc, eff["target"])
        if tgt is None:
            return [], {"effect": eff, "ok": False, "why": "找不到进攻起点"}
        orders, report = dl.expand_assaults(doc, [{"target": tgt, "divisions": eff["divisions"],
                                                   "reason": event["kind"]}], busy)
        return orders, {"effect": eff, "target": tgt, "orders": len(orders), "report": report}
    elif k == "retake":
        lost = dl.home_lost(doc)
        orders = dr.retake_orders(doc, lost[:4], busy, per_target=eff["divisions"]) if lost else []
        return orders, {"effect": eff, "orders": len(orders)}
    return [], {"effect": eff}


def hook(doc: dict, pview: dict, world, paths: dict, state: dict, busy: set) -> tuple[list[dict], dict | None]:
    events = ev.detect(doc, pview, world, state, paths)[:MAX_EVENTS]
    if not events:
        return [], None
    choices, rec = ask(ev.situation(doc, pview, state), events)
    asked = state.setdefault("asked", {})
    for e in events:
        asked[e["id"]] = state.get("last")
        base = e["id"].split(":")[0]
        if base in ("slow", "gap"):
            asked[":".join(e["id"].split(":")[:2])] = state.get("last")
        if base == "home_lost":
            asked["home_lost"] = state.get("last")
    if not any(e["id"] == "review" for e in events):
        asked.setdefault("review", state.get("last"))
    orders, applied = [], []
    for e in events:
        opt, why = choices[e["id"]]
        o, a = apply(doc, state, e, opt, busy)
        orders += o
        text = next(x["text"] for x in e["options"] if x["id"] == opt)
        applied.append(dict(a, event=e["id"], kind=e["kind"], option=opt, text=text, why=why))
        state["events"].append({"at": state.get("last"), "kind": "commander", "event": e["id"],
                                "option": opt, "text": text[:120], "why": why[:120]})
    rec = dict(rec, choices={k: v[0] for k, v in choices.items()}, applied=applied,
               events=[{k: v for k, v in e.items()} for e in events])
    return orders, rec


def decide(input_doc: dict) -> dict:
    return dr.decide(input_doc, hook=hook, log_dir=LOG_DIR, tag="混合")
