#!/usr/bin/env python3
"""Offline tests for encircle.py on a small made-up map: a grid of provinces, the enemy's land a
square with a salient three provinces high that sticks out to the west into our ground. No game."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "calling"), str(ROOT / "scripts")]

import encircle  # noqa: E402

W, H = 14, 9


def pid(x, y):
    return y * 100 + x + 1


def around(p):
    x, y = (p - 1) % 100, (p - 1) // 100
    return [pid(a, b) for a, b in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)) if 0 <= a < W and 0 <= b < H]


MAIN = {pid(x, y) for x in range(7, 13) for y in range(1, 8)}
SALIENT = {pid(x, y) for x in range(2, 7) for y in range(3, 6)}
LAND = MAIN | SALIENT


def at_once(land):
    """The provinces next to our ground, our divisions standing ready there."""
    return {p: 0.0 for p in land if any(n not in land for n in around(p))}


class EncircleTest(unittest.TestCase):
    def setUp(self):
        for name in ("neighbours", "land_neighbours"):
            p = mock.patch.object(encircle.mg, name, around)
            p.start()
            self.addCleanup(p.stop)
        # the enemy holds the whole front, thinly at the neck of the salient and behind it
        self.seen = {p: (1 if p in SALIENT else 2) for p in at_once(LAND)}
        for y in (3, 5):
            self.seen[pid(6, y)] = 0

    def test_the_salient_is_cut_at_its_neck(self):
        best = encircle.options(LAND, at_once(LAND), self.seen)[0]
        self.assertEqual(set(best["cut"]), {pid(6, 3), pid(6, 4), pid(6, 5)})
        self.assertEqual(set(best["pocket"]), SALIENT - set(best["cut"]))
        self.assertAlmostEqual(best["trapped"], sum(self.seen.get(p, encircle.UNSEEN) for p in best["pocket"]), 1)
        self.assertLess(best["days"], encircle.MAX_DAYS)

    def test_a_cut_the_commander_chose_is_kept_against_a_better_one(self):
        best = encircle.options(LAND, at_once(LAND), self.seen)[0]
        poor = [pid(5, y) for y in (3, 4, 5)]  # one province further west: more defenders, fewer trapped
        seen = {**self.seen, **{p: 2 for p in poor}}
        self.assertNotEqual(set(encircle.choose(LAND, at_once(LAND), seen, poor)["cut"]), set(poor))
        self.assertEqual(set(encircle.choose(LAND, at_once(LAND), seen, poor, firm=True)["cut"]), set(poor))
        gone = {**seen, **{p: 9 for p in poor}}  # it can no longer be closed in time
        self.assertEqual(set(encircle.choose(LAND, at_once(LAND), gone, poor, firm=True)["cut"]), set(best["cut"]))

    def test_the_operation_goes_on_until_the_pocket_is_closed(self):
        cut = encircle.options(LAND, at_once(LAND), self.seen)[0]["cut"]
        land = LAND - {pid(6, 3)}  # the first province is taken
        op = encircle.choose(land, at_once(land), {**self.seen, pid(6, 4): 1}, cut)
        self.assertEqual(set(op["cut"]), {pid(6, 4), pid(6, 5)})
        land = LAND - set(cut)
        self.assertIsNone(encircle.running(cut, land, at_once(land), self.seen))

    def test_a_running_operation_that_became_hopeless_is_given_up(self):
        cut = encircle.options(LAND, at_once(LAND), self.seen)[0]["cut"]
        strong = {**self.seen, **{pid(6, y): 9 for y in (3, 4, 5)}}
        self.assertNotEqual(set((encircle.choose(LAND, at_once(LAND), strong, cut) or {"cut": []})["cut"]), set(cut))

    def test_a_square_without_a_salient_offers_nothing_quick(self):
        for o in encircle.options(MAIN, at_once(MAIN), dict.fromkeys(at_once(MAIN), 2)):
            self.assertLessEqual(o["days"], encircle.MAX_DAYS)
            self.assertGreaterEqual(o["trapped"], encircle.MIN_TRAPPED)

    def test_the_enemys_land_hangs_together(self):
        island = {pid(0, 0)}
        tag = lambda p: "ENY" if p in LAND | island else "US"
        self.assertEqual(encircle.enemy_land(tag, [pid(2, 3)], {"ENY"}), LAND)

    def test_both_ends_work_towards_each_other(self):
        chain = [1, 2, 3, 4]
        price = {1: 1.0, 2: 1.0, 3: 1.0, 4: 1.0}
        self.assertEqual(encircle.closing_days(chain, price, {1: 0.0, 4: 0.0}), 2.0)
        self.assertEqual(encircle.closing_days(chain, price, {1: 0.0}), 4.0)
        self.assertEqual(encircle.closing_days(chain, price, {1: 0.0, 4: 1.5}), 3.0)  # the right end waits
        self.assertGreater(encircle.closing_days(chain, price, {}), 1e6)

    def test_a_cut_where_our_divisions_stand_comes_before_one_they_must_march_to(self):
        near = at_once(LAND)
        far = {p: 4.0 if p in SALIENT else 0.0 for p in near}
        a = encircle.options(LAND, near, self.seen)[0]
        b = [o for o in encircle.options(LAND, far, self.seen) if set(o["cut"]) == set(a["cut"])]
        self.assertTrue(not b or b[0]["score"] < a["score"])


class CostTest(unittest.TestCase):
    def test_a_single_defender_is_beaten_much_faster_than_three(self):
        one, three = (encircle.cost(1, {1: n}, {1}) - encircle.WALK for n in (1, 3))
        self.assertGreater(three, 4 * one)
        self.assertLess(encircle.cost(1, {1: 3}, {1}, org={1: 20.0}), encircle.WALK + three)  # worn stacks count less
        self.assertLess(encircle.cost(1, {1: 3}, set()), encircle.cost(1, {1: 1}, {1}))  # nobody seen: only a guess


if __name__ == "__main__":
    unittest.main()
