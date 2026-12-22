#!/usr/bin/env python3
"""Offline tests for parts of doctrine.py. No game."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "calling"), str(ROOT / "scripts")]

import doctrine  # noqa: E402
import staff  # noqa: E402


class TraitsTest(unittest.TestCase):
    def setUp(self):
        self.table = {7: {"id": 7, "leader_id": 1, "is_group": True, "role": "offensive", "unit_ids": []}}
        self.first, self.second = staff.trait_priority("field_marshal", "offensive", 0.0)[:2]
        self.pview = {"commanders": [{"leader_id": 1, "learnable_traits": [self.first, self.second]}]}

    def doc(self, day, refused=None):
        fb = {"last_plan_orders": [{"order": {"type": "learn_trait", "leader_id": 1, "trait": refused}, "ok": False,
                                    "stop": "ISVALID_FALSE"}]} if refused else {}
        return {"meta": {"game_time": {"year": 1939, "month": 9, "day": day, "hour": 12}}, "feedback": fb,
                "world": {"own_units": []}}

    def pick(self, state, *args):
        return [o["trait"] for o in doctrine._traits(self.doc(*args), self.pview, self.table, state)]

    def test_a_refused_trait_waits_and_the_next_one_is_tried(self):
        state = {}
        self.assertEqual(self.pick(state, 1), [self.first])
        self.assertEqual(self.pick(state, 2, self.first), [self.second])
        self.assertEqual(self.pick(state, 3, self.second), [])
        self.assertEqual(self.pick(state, 2 + doctrine.TRAIT_RETRY_H // 24), [self.first])


if __name__ == "__main__":
    unittest.main()
