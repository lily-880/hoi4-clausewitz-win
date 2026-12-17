#!/usr/bin/env python3
"""Offline tests for decide_hybrid on the stored captures (research/rules_fixtures) with a fake
model and a fake live world. No network, no game.

  python -I calling/tests/test_decide_hybrid.py
"""
from __future__ import annotations

import copy
import json
import re
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "calling"), str(ROOT / "scripts")]

import decide_hybrid as dh  # noqa: E402
import decide_llm as dl  # noqa: E402
import decide_rules as dr  # noqa: E402
import decide_v0  # noqa: E402
import doctrine  # noqa: E402
import events as ev  # noqa: E402
import generalissimo_output as contract  # noqa: E402

FIX = ROOT / "research" / "rules_fixtures"
_CACHE: dict = {}


class FakeWorld:
    """controller_tag from the capture (border lists and province controllers), division counts
    as read live on 2026-12-17 (records/claude_c14), no capital."""

    def __init__(self, doc):
        ext = doc.get("_ext") or {}
        me = (doc.get("meta") or {}).get("player_country") or {}
        idx = {me.get("index"): me.get("tag")}
        self.ctrl = {}
        for e in ext.get("enemy_border", []):
            c = e.get("controller") or {}
            idx[c.get("index")] = c.get("tag")
            self.ctrl[e["province_id"]] = c.get("tag")
        for p in (doc.get("world") or {}).get("provinces", []):
            t = idx.get((p.get("controller") or {}).get("index"))
            if t:
                self.ctrl.setdefault(p["province_id"], t)

    def controller_tag(self, pid):
        return self.ctrl.get(pid)

    def division_count(self, tag):
        return {"POL": 64, "FRA": 115}.get(tag)

    def capital(self, tag):
        return None


def load(name):
    if name not in _CACHE:
        doc = decide_v0.load_input(FIX / f"{name}_capture.json", None, True)
        pview = json.loads((FIX / f"{name}_llm.json").read_text(encoding="utf-8"))["digest"]["order_of_battle"]
        _CACHE[name] = (doc, pview)
    doc, pview = copy.deepcopy(_CACHE[name][0]), copy.deepcopy(_CACHE[name][1])
    doc["meta"]["allow_write"] = True  # a beat that may order (the capture was read only)
    return doc, pview


def reply(obj):
    text = obj if isinstance(obj, str) else json.dumps(obj, ensure_ascii=False)
    return {"choices": [{"message": {"content": text}}], "usage": {"total_tokens": 10}}


class Hybrid(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        saved = (doctrine.STATE_FILE, dl.HOME_FILE, dh.LOG_DIR, dr._reset_run_tables, dh._ask, dl.api_key)
        doctrine.STATE_FILE = self.tmp / "rules_state.json"
        dl.HOME_FILE = self.tmp / "home.json"
        dh.LOG_DIR = self.tmp / "hybrid"
        dr._reset_run_tables = lambda: []
        dl.api_key = lambda: "test-key"
        self.calls = []

        def restore():
            (doctrine.STATE_FILE, dl.HOME_FILE, dh.LOG_DIR, dr._reset_run_tables, dh._ask, dl.api_key) = saved
        self.addCleanup(restore)

    def fake(self, answer):
        def _a(messages, key):
            self.calls.append(messages)
            if isinstance(answer, Exception):
                raise answer
            return reply(answer(json.loads(messages[1]["content"])) if callable(answer) else answer)
        dh._ask = _a

    def run_beat(self, name="mid_0911"):
        doc, pview = load(name)
        out = dh.decide_with(doc, pview, FakeWorld(doc), {})
        self.assertEqual(contract.validate_output(out, doc), [])
        logs = sorted(dh.LOG_DIR.glob("hybrid_*.json"))
        return doc, out, json.loads(logs[-1].read_text(encoding="utf-8"))

    # ---------------------------------------------------------------- parsing
    def test_parse_answers(self):
        qs = [{"id": "a", "default": 0, "options": [{"id": 0}, {"id": 1}]},
              {"id": "b", "default": 0, "options": [{"id": 0}, {"id": 1}, {"id": 2}]},
              {"id": "c", "default": 0, "options": [{"id": 0}]}]
        got, problems, summary = dh.parse_answers(json.dumps({
            "answers": [{"question_id": "a", "option": 1, "reason": "近"},
                        {"question_id": "b", "option": 7},
                        {"question_id": "x", "option": 0},
                        {"question_id": "a", "option": 0}],
            "summary": "稳"}), qs)
        self.assertEqual(got["a"], (1, "近", True))
        self.assertEqual(got["b"][0], 0)
        self.assertEqual(got["c"][0], 0)
        self.assertEqual(summary, "稳")
        self.assertEqual(len(problems), 4)  # bad option, unknown question, repeat, c unanswered
        got, problems, _ = dh.parse_answers("不是 JSON", qs)
        self.assertEqual({k: v[0] for k, v in got.items()}, {"a": 0, "b": 0, "c": 0})
        self.assertTrue(problems)
        got, _, _ = dh.parse_answers(json.dumps({"answers": [{"question_id": "b", "option": "2"}]}), qs)
        self.assertEqual(got["b"][0], 2)

    # ---------------------------------------------------------------- beats
    def test_opening_never_calls_model(self):
        self.fake({"answers": []})
        doc, out, log = self.run_beat("start_0814")
        self.assertEqual(self.calls, [])
        self.assertTrue(log["opening"])
        self.assertTrue(any(o["type"] == "create_army" for o in log["plan_orders"]))

    def test_mid_campaign_asks_once_with_fixed_format(self):
        self.fake(lambda body: {"answers": [], "summary": "维持"})
        doc, out, log = self.run_beat()
        self.assertEqual(len(self.calls), 1)
        body = json.loads(self.calls[0][1]["content"])
        self.assertEqual(set(body), {"player_instructions", "situation", "questions", "answer_format"})
        self.assertTrue(all("default_option" in q and q["options"] for q in body["questions"]))
        self.assertTrue(all(c["by"] == "规则默认" for c in log["choices"]))
        # the same questions are not asked again on the next beat (cooldown)
        self.calls.clear()
        self.run_beat()
        asked2 = [m for m in self.calls]
        if asked2:
            body2 = json.loads(asked2[0][1]["content"])
            self.assertFalse({q["question_id"] for q in body2["questions"]} & {q["question_id"] for q in body["questions"]})

    def test_retarget_choice_becomes_the_arrow(self):
        picked = {}

        def answer(body):
            for q in body["questions"]:
                if q["kind"] == "进攻停滞":
                    opt = next(o for o in q["options"] if o["text"].startswith("改打"))
                    picked["target"] = int(re.match(r"改打 (\d+)", opt["text"]).group(1))
                    picked["qid"] = q["question_id"]
                    return {"answers": [{"question_id": q["question_id"], "option": opt["option"], "reason": "更近"}]}
            return {"answers": []}
        self.fake(answer)
        doc, out, log = self.run_beat()
        self.assertIn("target", picked)
        lines = [o for o in log["plan_orders"] if o["type"] == "offensive_line" and o["path"] == [picked["target"]]
                 and o["reason"].startswith("总司令")]
        self.assertTrue(lines, "the chosen target is drawn as a new arrow")
        self.assertTrue(any(c["by"] == "大模型" and c["question"] == picked["qid"] for c in log["choices"]))

    def test_assault_block_gives_division_orders(self):
        def answer(body):
            for q in body["questions"]:
                for o in q["options"]:
                    if "集中进攻挡在路上" in o["text"]:
                        return {"answers": [{"question_id": q["question_id"], "option": o["option"]}]}
            return {"answers": []}
        self.fake(answer)
        doc, out, log = self.run_beat()
        block = [c for c in log["choices"] if c.get("assault_target")]
        self.assertTrue(block)
        self.assertTrue(log["assaults"])
        self.assertTrue(out["orders"], "nearby divisions get attack / move-up orders")
        self.assertTrue(all(o["type"] in ("attack", "move") for o in out["orders"]))

    def test_model_failure_and_missing_key_fall_back_to_rules(self):
        self.fake(TimeoutError())
        doc, out, log = self.run_beat()
        self.assertIn("调用失败", log["call"]["problem"])
        self.assertTrue(log["plan_orders"])
        self.assertTrue(any("调用失败" in r for r in out["brief"]["risks"]))
        doctrine.STATE_FILE.unlink()
        dl.api_key = lambda: None
        self.calls.clear()
        doc, out, log = self.run_beat()
        self.assertEqual(self.calls, [])
        self.assertIn("DEEPSEEK_API_KEY", log["call"]["problem"])

    def test_rules_only_and_hybrid_defaults_agree(self):
        """With every answer at its default, the hybrid beat gives the rule commander's plan orders."""
        doc, pview = load("mid_0911")
        rules = doctrine.decide(doc, pview, FakeWorld(doc), {})["plan_orders"]
        doctrine.STATE_FILE.unlink(missing_ok=True)
        self.fake({"answers": []})
        doc, out, log = self.run_beat()
        self.assertEqual(log["plan_orders"], rules)


if __name__ == "__main__":
    unittest.main()
