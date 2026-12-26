#!/usr/bin/env python3
"""Offline tests for hold.py (the weaker side gives every division a post), on the opening capture of the 1939
campaign with a fake live reader. No game."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parents[1]), str(Path(__file__).resolve().parent)]
import hold  # noqa: E402
import home  # noqa: E402
import map_geometry as mg  # noqa: E402
from test_home import BACK, DOOR, FAR, FOE, World, units  # noqa: E402


class HoldTest(unittest.TestCase):
    def run_hold(self, at, stacks, battles=(), foes=(FOE,), busy=()):
        doc = units(at, foes=foes)
        doc["world"]["combats"] = list(battles)
        w = World(stacks)
        home.survey(doc, w)
        rows, rep = hold.orders(doc, {}, set(busy), w)
        return {r["unit_id"]: (r["type"], r.get("target")) for r in rows}, rep

    def test_an_empty_province_next_to_him_gets_the_nearest(self):
        rows, rep = self.run_hold([(1, BACK), (2, FAR)], {FOE: 1})
        self.assertEqual(rep["posts"].get(1), DOOR)
        self.assertEqual(rows[1], ("move", DOOR))
        self.assertEqual(rep["empty"], [])

    def test_who_stands_on_his_post_stays(self):
        rows, rep = self.run_hold([(1, DOOR), (2, BACK)], {FOE: 1})
        self.assertEqual(rep["posts"].get(1), DOOR)
        self.assertNotIn(1, rows)

    def test_one_who_is_marched_away_from_an_endangered_province_is_stopped(self):
        rows, _ = self.run_hold([(1, DOOR, 70.0, [BACK])], {FOE: 1})
        self.assertEqual(rows[1], ("cancel", None))

    def test_he_who_defends_is_left_alone(self):
        fight = {"province_id": DOOR, "attacker_unit_ids": [900001, 900002, 900003], "defender_unit_ids": [1]}
        rows, rep = self.run_hold([(1, DOOR, 20.0), (2, BACK, 60.0)], {FOE: 3}, [fight])
        self.assertEqual(rep["posts"][1], DOOR)
        self.assertNotIn(1, rows)
        self.assertTrue(rep["second"])                 # it will fall: those behind it get a post
        self.assertTrue(all(q != DOOR for q in rep["second"]))

    def test_where_he_is_strong_there_are_more_of_us(self):
        rows, rep = self.run_hold([(1, DOOR), *((i, BACK) for i in range(2, 14))], {FOE: 20})
        self.assertGreater(sum(1 for q in rep["posts"].values() if q == DOOR), 1)
        self.assertLessEqual(sum(1 for q in rep["posts"].values() if q == DOOR), hold.STACK)

    def test_the_tired_rest_behind_the_line_unless_a_post_is_empty(self):
        _, rep = self.run_hold([(1, DOOR), (2, BACK, hold.REST_ORG - 5)], {FOE: 9})
        self.assertNotEqual(rep["posts"].get(2), DOOR)
        _, rep = self.run_hold([(2, BACK, hold.REST_ORG - 5)], {FOE: 9})
        self.assertEqual(rep["posts"].get(2), DOOR)


if __name__ == "__main__":
    unittest.main()
