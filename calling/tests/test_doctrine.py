#!/usr/bin/env python3
"""Offline tests for parts of doctrine.py. No game."""
from __future__ import annotations

import sys
import unittest
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "calling"), str(ROOT / "scripts")]

import doctrine  # noqa: E402
import staff  # noqa: E402


class GameTimeTest(unittest.TestCase):
    def test_the_last_hour_of_a_day_is_midnight_of_the_next(self):
        def at(day, hour):
            return doctrine.game_time({"meta": {"game_time": {"year": 1939, "month": 8, "day": day, "hour": hour}}})
        self.assertEqual(at(31, 24), datetime(1939, 9, 1))
        self.assertEqual(at(31, 23), datetime(1939, 8, 31, 23))
        self.assertIsNone(doctrine.game_time({}))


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

    def test_command_power_is_not_spent_on_what_does_nothing(self):
        for trait in ("fortress_buster", "combined_arms_expert", "fast_planner", "thorough_planner"):
            for rank in ("field_marshal", "general"):
                for armor in (0.0, 0.5):
                    self.assertNotIn(trait, staff.trait_priority(rank, "offensive", armor))

    def test_those_who_defend_learn_only_once_they_fight(self):
        self.table[7].update(role="defensive", unit_ids=[5, 6])
        first = staff.trait_priority("field_marshal", "defensive", 0.0)[0]
        self.pview["commanders"][0]["learnable_traits"] = [first]
        doc = self.doc(1)
        self.assertEqual(doctrine._traits(doc, self.pview, self.table, {}), [])
        doc["world"]["combats"] = [{"province_id": 1, "attacker_unit_ids": [900], "defender_unit_ids": [6]}]
        self.assertEqual([o["trait"] for o in doctrine._traits(doc, self.pview, self.table, {})], [first])


class SupplyTrucksTest(unittest.TestCase):
    """Armies 1 and 2 attack under group 7, army 3 holds a border under group 8."""

    def orders(self, trucks=50, supply=(1.0, 1.0, 1.0), level="low", role2="offensive"):
        units = [{"unit_id": 10 * a + i, "formation": {"army_id": a}, "supply": {"ratio": r}}
                 for a, r in zip((1, 2, 3), supply) for i in range(4)]
        doc = {"world": {"own_units": units, "shortages": {
            "equipment": [{"equipment_type": "motorized_equipment", "stockpile": trucks}] if trucks is not None else []}}}
        row = lambda i, role, ids, group=(): {"id": i, "is_group": bool(group), "role": role, "enemy": "XXX",
                                              "unit_ids": ids, "army_ids": list(group)}
        ids = lambda a: [10 * a + i for i in range(4)]
        table = {1: row(1, "offensive", ids(1)), 2: row(2, role2, ids(2)), 3: row(3, "defensive", ids(3)),
                 7: row(7, "offensive", ids(1) + ids(2), (1, 2)), 8: row(8, "defensive", ids(3), (3,))}
        pview = {"armies": [{"army_id": i, "supply_trucks": level} for i in (1, 2, 3)],
                 "army_groups": [{"army_id": i, "supply_trucks": level} for i in (7, 8)]}
        return [(o["army_id"], o["level"]) for o in doctrine._supply_trucks(doc, pview, table)]

    def test_the_attacking_armies_get_trucks_in_one_order(self):
        self.assertEqual(self.orders(), [(7, "high")])
        self.assertEqual(self.orders(trucks=None), [(7, "high")])  # the number is not shown

    def test_a_defending_army_gets_them_when_it_is_short_of_supply(self):
        self.assertEqual(self.orders(supply=(1.0, 1.0, 0.5)), [(7, "high"), (8, "high")])

    def test_a_group_with_an_army_that_needs_none_is_set_army_by_army(self):
        self.assertEqual(self.orders(role2="defensive"), [(1, "high")])

    def test_nothing_to_do_without_trucks_or_when_it_is_set(self):
        self.assertEqual(self.orders(trucks=0), [])
        self.assertEqual(self.orders(level="high"), [])
        self.assertEqual(self.orders(level=None), [])  # not readable: leave it alone


if __name__ == "__main__":
    unittest.main()
