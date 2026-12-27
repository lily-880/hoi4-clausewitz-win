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

            war = True

            def own_area(self, p):
                return p in self.ground

            def controller_of(self, p):
                return 7

            def at_war_with(self, index):
                return self.war
        s = S()
        self.assertIsNone(lt.way_fault(s, a, [b, c], attack=False))
        self.assertEqual(lt.way_fault(s, a, [c], attack=False), "WAY_BROKEN")
        s.ground = {a, b}
        self.assertEqual(lt.way_fault(s, a, [b, c], attack=False), "WAY_NOT_OUR_GROUND")
        self.assertIsNone(lt.way_fault(s, a, [b, c], attack=True))  # the last one is the enemy's
        s.ground = {a, c}
        self.assertEqual(lt.way_fault(s, a, [b, c], attack=True), "WAY_NOT_OUR_GROUND")
        s.war = False  # b belongs to an ally: a march may cross it, but not end there
        self.assertIsNone(lt.way_fault(s, a, [b, c], attack=False))
        s.ground = {a}
        self.assertEqual(lt.way_fault(s, a, [b, c], attack=False), "WAY_NOT_OUR_GROUND")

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
        tick = {}
        lt._note_stop(tick, lt._must_stop(no_route, lt.MAX_UNCONFIRMED))        # no more in this tick, but the campaign goes on
        self.assertEqual(tick, {"stop": lt.WITHOUT_EFFECT})
        for bad in ({"clock_after": {"pause": 0}}, {"stop": "PROCESS_DIED_AFTER_POST"}):
            tick = {}
            lt._note_stop(tick, lt._must_stop({**no_route, **bad}, 1))
            self.assertEqual(list(tick), ["halted"])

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


class BeginTogetherTest(unittest.TestCase):
    """live_trial.begin_together: the old battle must be over before the first one attacks."""

    def run_group(self, answers=None, marching=(1, 2, 3)):
        calls = []

        def order(kind, unit, dest, live, check_sha):
            calls.append((kind, unit, dest))
            return (answers or {}).get((kind, unit), {"ok": True, "post": {}, "clock_after": {"pause": 1}})
        group = {"target": 500, "stop": [1, 2, 3], "attack": [2, 3, 4]}
        rows, halted = lt.begin_together(group, order=order, unit=lambda u: {"path": [500]} if u in marching else {"path": []})
        return calls, rows, halted

    def test_every_one_stops_before_the_first_one_attacks(self):
        calls, rows, halted = self.run_group()
        self.assertEqual(calls, [("cancel", 1, None), ("cancel", 2, None), ("cancel", 3, None),
                                 ("attack", 2, 500), ("attack", 3, 500), ("attack", 4, 500)])
        self.assertFalse(halted)
        self.assertTrue(all(r["ok"] and r["together"] for r in rows))

    def test_a_refused_attack_does_not_stop_the_others(self):
        calls, rows, halted = self.run_group({("attack", 2): {"ok": False, "stop": "ISVALID_FALSE"}})
        self.assertEqual(calls[-1], ("attack", 4, 500))
        self.assertFalse(halted)
        self.assertEqual([r["unit"] for r in rows if not r["ok"]], [2])

    def test_a_clock_that_runs_ends_the_beat(self):
        calls, _, halted = self.run_group({("cancel", 2): {"ok": False, "stop": None, "post": {}, "clock_after": {"pause": 0}}})
        self.assertTrue(halted)
        self.assertEqual(calls[-1], ("cancel", 2, None))


if __name__ == "__main__":
    unittest.main()
