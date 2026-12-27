#!/usr/bin/env python3
"""Offline tests for map_geometry.py (what the map says about walking from one province to another). No game."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "calling")]

import map_geometry as mg  # noqa: E402


class MapTest(unittest.TestCase):
    def test_nobody_walks_into_a_lake(self):
        lakes = [int(p) for p, row in mg.table().items() if row[3] == "lake"]
        self.assertTrue(lakes)
        for p in lakes:
            self.assertTrue(mg.is_lake(p))
            self.assertFalse(mg.is_land(p))
            for q in mg.neighbours(p):
                self.assertNotIn(p, mg.land_neighbours(q))

    def test_neighbours_go_both_ways(self):
        for p in (int(k) for k in mg.table()):
            for q in mg.neighbours(p):
                self.assertIn(p, mg.neighbours(q))

    @unittest.skipUnless((mg.GAME_DIR / "map" / "adjacencies.csv").exists(), "the game is not installed here")
    def test_impassable_borders_are_no_way(self):
        closed = mg.impassable()
        self.assertTrue(closed)
        for a, b in closed:
            self.assertNotIn(b, mg.neighbours(a))


class Rivers(unittest.TestCase):
    def test_rivers_between_provinces(self):
        self.assertEqual((mg.river(3544, 6259), mg.river(6259, 3544)), (2, 2))   # the Vistula at Warsaw, both ways
        self.assertEqual((mg.river(388, 3532), mg.river(3544, 3544)), (1, 0))


if __name__ == "__main__":
    unittest.main()
