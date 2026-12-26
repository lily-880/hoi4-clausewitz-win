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
    def run_hold(self, at, stacks, battles=(), foes=(FOE,), busy=(), state=None, cities=None):
        doc = units(at, foes=foes)
        doc["world"]["combats"] = list(battles)
        doc["_ext"]["own_surrender"] = {"total_units": 1000, "surrender_limit_pct": 80.0}
        w = World(stacks)
        w.victory_points = lambda p: (cities or {}).get(p, 0)
        home.survey(doc, w)
        rows, rep = hold.orders(doc, {} if state is None else state, set(busy), w)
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

    def test_who_was_sent_to_a_post_gets_there(self):
        state = {}
        rows, _ = self.run_hold([(1, BACK), (2, BACK)], {FOE: 1}, state=state)
        u = next(u for u, (_, q) in rows.items() if q == DOOR)
        self.assertEqual(state["hold"], {str(u): DOOR})
        rows, rep = self.run_hold([(u, BACK, 70.0, [DOOR]), (3 - u, BACK)], {FOE: 1}, state=state)
        self.assertEqual((rep["posts"][u], rows.get(u)), (DOOR, None))   # not called off for the other one

    def test_the_most_valuable_city_has_a_garrison_before_he_comes(self):
        at = [(1, DOOR), *((i, BACK) for i in range(2, 9))]
        _, rep = self.run_hold(at, {FOE: 1}, cities={FAR: 25, BACK: 1})
        self.assertEqual(list(rep["core"]), [FAR])                       # the small town is not needed
        self.assertGreaterEqual(rep["core"][FAR], hold.GARRISON)
        _, rep = self.run_hold(at, {FOE: 1}, cities={FAR: 10, BACK: 1})  # ... here it is, but so few divisions hold one city
        self.assertEqual(list(rep["core"]), [FAR])

    def test_the_garrison_of_the_core_is_not_sent_to_the_front(self):
        _, rep = self.run_hold([(i, BACK) for i in range(1, 4)], {FOE: 1}, cities={BACK: 25})
        self.assertEqual((rep["core"], len(rep["empty"])), ({BACK: 3}, 1))

    def test_the_neighbour_steps_into_an_empty_city(self):
        rows, rep = self.run_hold([(2, FAR)], {FOE: 1}, cities={DOOR: 10, BACK: 25})
        self.assertNotIn(DOOR, rep["empty"])
        self.assertNotEqual(rep["posts"].get(2), DOOR)                   # he would need a day more

    def test_a_city_gets_more_than_a_field(self):
        at = [(1, DOOR), *((i, BACK) for i in range(2, 14))]
        n = lambda rep: sum(1 for q in rep["posts"].values() if q == DOOR)  # noqa: E731
        self.assertGreater(n(self.run_hold(at, {FOE: 16}, cities={DOOR: 20})[1]), n(self.run_hold(at, {FOE: 16})[1]))

    def test_the_tired_rest_behind_the_line_unless_a_post_is_empty(self):
        _, rep = self.run_hold([(1, DOOR), (2, BACK, hold.REST_ORG - 5)], {FOE: 9})
        self.assertNotEqual(rep["posts"].get(2), DOOR)
        _, rep = self.run_hold([(2, BACK, hold.REST_ORG - 5)], {FOE: 9})
        self.assertEqual(rep["posts"].get(2), DOOR)


if __name__ == "__main__":
    unittest.main()
