#!/usr/bin/env python3
"""Offline tests for decide_llm with a fake model. No network, no game."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "calling"))

import decide_llm  # noqa: E402
import generalissimo_output as g  # noqa: E402
import plan_orders  # noqa: E402

GT = {"year": 1936, "month": 1, "day": 5, "hour": 12}


def doc(allow=True):
    return {"meta": {"game_time": GT, "allow_write": allow, "geography_scope": {"kind": "global"},
                     "player_country": {"index": 44, "tag": "ETH"}},
            "policy": {"stance": "annihilate"},
            "world": {"own_units": [{"unit_id": 1, "province_id": 10, "organization": 50},
                                    {"unit_id": 2, "province_id": 10, "organization": 45}],
                      "provinces": [{"province_id": 10, "neighbors": [11, 30],
                                     "controller": {"index": 44}}],
                      "visible_units": [], "combats": [], "wars": []}}


def reply(obj):
    text = obj if isinstance(obj, str) else json.dumps(obj, ensure_ascii=False)
    return {"choices": [{"message": {"content": text}}], "usage": {"total_tokens": 10}}


class DecideLLM(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        tmp = Path(self.tmp.name)
        # nothing of the live run may be read or written: the order of battle comes from the game,
        # the campaign plan and the assault report are files of the running commander
        for owner, name, value in ((decide_llm, "_call", None), (decide_llm, "ARCHIVE", tmp),
                                   (decide_llm, "api_key", lambda: "test-key"),
                                   (decide_llm, "PLAN_FILE", tmp / "plan.json"),
                                   (decide_llm, "ASSAULT_FILE", tmp / "assaults.json"),
                                   (plan_orders, "view", lambda doc, *a, **k: {
                                       "armies": [], "army_groups": [], "border_fronts": {}})):
            self.addCleanup(setattr, owner, name, getattr(owner, name))
            setattr(owner, name, value)
        self.calls = []

    def fake(self, obj):
        def _c(messages, key, retries=3, effort=None):
            self.calls.append(messages)
            if isinstance(obj, Exception):
                raise obj
            return reply(obj)
        decide_llm._call = _c

    def test_observation_only_never_calls_model(self):
        self.fake({"orders": []})
        out = decide_llm.decide(doc(allow=False))
        self.assertEqual(self.calls, [])
        self.assertEqual(out["orders"], [])

    def test_no_key_falls_back_without_call(self):
        self.fake({"orders": []})
        decide_llm.api_key = lambda: None
        out = decide_llm.decide(doc())
        self.assertEqual(self.calls, [])
        self.assertTrue(any("DEEPSEEK_API_KEY" in r for r in out["brief"]["risks"]))

    def test_valid_orders_accepted_invalid_dropped(self):
        self.fake({"orders": [
            {"type": "move", "unit_id": 1, "target": 11, "reason": "前出"},
            {"type": "move", "unit_id": 999, "target": 11},        # unknown unit
            {"type": "build_division", "unit_id": 2, "target": 11},  # not allowed
            {"type": "cancel", "unit_id": 2}],
            "intent": "稳住", "summary": "局势平稳。", "risks": ["敌军集结"]})
        d = doc()
        out = decide_llm.decide(d)
        self.assertEqual(g.validate_output(out, d), [])
        self.assertEqual([(o["type"], o["subject"]["unit_ids"]) for o in out["orders"]],
                         [("move", [1]), ("cancel", [2])])
        self.assertTrue(out["brief"]["summary"].startswith("【大模型】"))
        self.assertTrue(any("2 条命令不合规" in r for r in out["brief"]["risks"]))
        rec = json.loads(next(Path(self.tmp.name).glob("llm_*.json")).read_text(encoding="utf-8"))
        self.assertEqual(len(rec["dropped"]), 2)
        self.assertNotIn("test-key", json.dumps(rec))

    def test_garbage_reply_falls_back_to_rules(self):
        self.fake("这不是 JSON")
        out = decide_llm.decide(doc())
        self.assertEqual(len(self.calls), 2)  # asked again once, with less thinking
        self.assertEqual(out["orders"], [])
        self.assertTrue(any("没有给出可用答复" in r for r in out["brief"]["risks"]))

    def test_network_error_falls_back(self):
        import urllib.error
        self.fake(urllib.error.URLError("offline"))
        out = decide_llm.decide(doc())
        self.assertEqual(g.validate_output(out, doc()), [])

    def test_incomplete_read_falls_back(self):
        import http.client
        self.fake(http.client.IncompleteRead(b"x"))
        out = decide_llm.decide(doc())
        self.assertEqual(len(self.calls), 2)  # asked again once, with less thinking
        self.assertEqual(out["orders"], [])
        self.assertTrue(any("没有给出可用答复" in r for r in out["brief"]["risks"]))

    def test_digest_is_compact_and_has_no_evidence(self):
        dig = decide_llm.digest(doc())
        row = dict(zip(dig["units_columns"], dig["units"][0]))
        self.assertEqual(row, {"id": 1, "name": "#1", "prov": 10, "kind": "unknown", "org": 50, "army_id": None,
                               "marching": 0, "combat": None, "region": None})
        self.assertNotIn("evidence", json.dumps(dig))

    def test_home_defense_guard(self):
        """West-line province 10 faces FRA (not a primary target): with 2 divisions
        and DEFENSE_MIN 2, moving one of them away is dropped."""
        d = doc()
        d["_ext"] = {"own_border": [{"province_id": 10, "neighbors": [11, 30], "enemy_neighbors": [11]}],
                     "enemy_border": [{"province_id": 11, "controller": {"index": 5, "tag": "FRA"}}],
                     "topology": {"regions": [{"region": 0, "provinces": 2, "border_provinces": [10]}],
                                  "region_of_province": {"10": 0, "30": 0}}}
        orders = [{"order_seq": 1, "type": "move", "subject": {"unit_ids": [1]}, "target_province_ids": [30]},
                  {"order_seq": 2, "type": "attack", "subject": {"unit_ids": [2]}, "target_province_ids": [11]}]
        kept, dropped, added = decide_llm.home_defense_guard(orders, d, {"orders": []})
        self.assertEqual([o["order_seq"] for o in kept], [2])
        self.assertEqual(len(dropped), 1)
        self.assertEqual(added, [])


if __name__ == "__main__":
    unittest.main()
