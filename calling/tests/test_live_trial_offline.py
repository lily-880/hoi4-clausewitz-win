#!/usr/bin/env python3
"""Offline tests for scripts/live_trial.py pure helpers. No game access."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

import live_trial as lt  # noqa: E402


def order(t, **kw):
    return {"order_seq": 1, "type": t, "subject": {"unit_ids": [1, 2]}, **kw}


class Expand(unittest.TestCase):
    def test_move_and_strategic_map_per_unit(self):
        self.assertEqual(lt._expand(order("move", target_province_ids=[5])),
                         [("move", 1, 5), ("move", 2, 5)])
        self.assertEqual(lt._expand(order("strategic_redeploy", target_province_ids=[5])),
                         [("strategic_redeploy", 1, 5), ("strategic_redeploy", 2, 5)])

    def test_cancel_only_current_movement(self):
        self.assertEqual(lt._expand(order("cancel", cancel_scope="current_movement")),
                         [("cancel", 1, None), ("cancel", 2, None)])
        self.assertTrue(isinstance(lt._expand(order("cancel", cancel_scope="all_queued")), str))

    def test_unverified_types_refused(self):
        for t in ("support_attack", "create_army", "train"):
            self.assertTrue(lt._expand(order(t, target_province_ids=[5])).startswith("UNSUPPORTED"))

    def test_multi_target_and_army_subject_refused(self):
        self.assertIsInstance(lt._expand(order("move", target_province_ids=[5, 6])), str)
        o = order("move", target_province_ids=[5])
        o["subject"] = {"army_ids": [10]}
        self.assertIsInstance(lt._expand(o), str)

    def test_a_way_over_several_provinces(self):
        for t in ("move", "attack"):
            self.assertEqual(lt._expand(order(t, target_province_ids=[5], path_province_ids=[4, 5])), [(t, 1, 5), (t, 2, 5)])
        self.assertIsInstance(lt._expand(order("move", target_province_ids=[5], path_province_ids=[5, 4])), str)  # ends elsewhere
        self.assertIsInstance(lt._expand(order("strategic_redeploy", target_province_ids=[5], path_province_ids=[4, 5])), str)

    def test_every_step_of_a_way_is_a_neighbour_and_our_ground(self):
        import map_geometry as mg
        a = 6521 if mg.land_neighbours(6521) else next(p for p in range(1, 13000) if mg.land_neighbours(p))
        b = mg.land_neighbours(a)[0]
        c = next(p for p in mg.land_neighbours(b) if p != a and p not in mg.land_neighbours(a))

        class S:
            ground = {a, b, c}

            def own_area(self, p):
                return p in self.ground
        s = S()
        self.assertIsNone(lt.way_fault(s, a, [b, c], attack=False))
        self.assertEqual(lt.way_fault(s, a, [c], attack=False), "WAY_BROKEN")
        s.ground = {a, b}
        self.assertEqual(lt.way_fault(s, a, [b, c], attack=False), "WAY_NOT_OUR_GROUND")
        self.assertIsNone(lt.way_fault(s, a, [b, c], attack=True))  # the last one is the enemy's
        s.ground = {a, c}
        self.assertEqual(lt.way_fault(s, a, [b, c], attack=True), "WAY_NOT_OUR_GROUND")

    def test_attack_maps_to_attack_executor(self):
        self.assertEqual(lt._expand(order("attack", target_province_ids=[9])),
                         [("attack", 1, 9), ("attack", 2, 9)])

    def test_retreat_maps_to_move_out(self):
        self.assertEqual(lt._expand(order("retreat", to_province_ids=[7])),
                         [("move", 1, 7), ("move", 2, 7)])
        self.assertIsInstance(lt._expand(order("retreat")), str)

    def test_one_order_without_effect_does_not_stop_the_tick(self):
        no_route = {"ok": False, "stop": None, "clock_after": {"pause": 1}}
        self.assertFalse(lt._must_stop(no_route, 1))
        self.assertTrue(lt._must_stop(no_route, lt.MAX_UNCONFIRMED))
        self.assertTrue(lt._must_stop({**no_route, "clock_after": {"pause": 0}}, 1))
        self.assertTrue(lt._must_stop({**no_route, "stop": "PROCESS_DIED_AFTER_POST"}, 1))

    def test_an_order_shows_in_the_route_or_in_the_place(self):
        on_its_way, there, idle = {"path": [5, 7], "province_id": 3}, {"path": [], "province_id": 7}, {"path": [], "province_id": 3}
        self.assertTrue(lt.shows("move", 7, on_its_way))
        self.assertTrue(lt.shows("attack", 7, there))  # it arrived at once
        self.assertFalse(lt.shows("move", 7, idle))
        self.assertFalse(lt.shows("move", 7, {}))
        self.assertTrue(lt.shows("cancel", None, idle))
        self.assertFalse(lt.shows("cancel", None, on_its_way))

    def test_gate_closed_at_import(self):
        import os
        self.assertNotIn("CLAUSEWITZ_ALLOW_POST", os.environ)
        self.assertFalse(lt.MARKER.exists())


if __name__ == "__main__":
    unittest.main()
