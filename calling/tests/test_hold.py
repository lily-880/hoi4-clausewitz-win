#!/usr/bin/env python3
"""Offline tests for hold.py (the weaker side gives every division a post), on the opening capture of the 1939
campaign with a fake live reader. No game."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path[:0] = [str(Path(__file__).resolve().parents[1]), str(Path(__file__).resolve().parent)]
import hold  # noqa: E402
import home  # noqa: E402
import map_geometry as mg  # noqa: E402
from test_home import BACK, BORDER, DOOR, FAR, FOE, LAND, OTHER, World, units  # noqa: E402


class HoldTest(unittest.TestCase):
    def run_hold(self, at, stacks, battles=(), foes=(FOE,), busy=(), state=None, cities=None, reserve=(), ally=(), seen=()):
        doc = units(at, foes=foes)
        doc["world"]["combats"] = list(battles)
        doc["_ext"]["own_surrender"] = {"total_units": 1000, "surrender_limit_pct": 80.0}
        doc["_ext"]["combat_reserves"] = {"7": {"attacker": [], "defender": list(reserve)}}
        if seen:
            doc["world"]["visible_units"] = [{"unit_id": u, "province_id": p, "relation_to_player": "enemy"} for u, p in seen]
        w = World(stacks)
        w.victory_points = lambda p: (cities or {}).get(p, 0)
        w.controller_tag = lambda p: "ITA" if p in ally else World.controller_tag(w, p)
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
        self.assertEqual(state["hold"], {str(u): [DOOR, DOOR]})
        rows, rep = self.run_hold([(u, BACK, 70.0, [DOOR]), (3 - u, BACK)], {FOE: 1}, state=state)
        self.assertEqual((rep["posts"][u], rows.get(u)), (DOOR, None))   # not called off for the other one

    def test_the_most_valuable_city_has_a_garrison_before_he_comes(self):
        at = [(1, DOOR), *((i, BACK) for i in range(2, 9))]
        _, rep = self.run_hold(at, {FOE: 1}, cities={FAR: 25, BACK: 1})
        self.assertEqual(list(rep["core"]), [FAR])                       # the small town is not needed
        self.assertGreaterEqual(rep["core"][FAR], hold.GARRISON)
        _, rep = self.run_hold(at, {FOE: 1}, cities={FAR: 10, BACK: 1})  # ... here it is, but so few divisions hold one city
        self.assertEqual(list(rep["core"]), [FAR])

    def test_a_town_near_the_line_has_a_garrison_before_he_comes(self):
        at = [(1, DOOR), (2, FAR)]
        _, rep = self.run_hold(at, {FOE: 1}, cities={BACK: hold.TOWN, FAR: 25})
        self.assertEqual((rep["towns"], rep["posts"][1], rep["posts"][2]), ({BACK: 1}, DOOR, FAR))  # from a less urgent post
        _, rep = self.run_hold(at, {FOE: 1}, cities={BACK: hold.TOWN - 1, FAR: 25})
        self.assertEqual(rep["towns"], {})

    def test_the_garrison_of_the_core_is_not_sent_to_the_front(self):
        _, rep = self.run_hold([(i, BACK) for i in range(1, 4)], {FOE: 1}, cities={BACK: 25})
        self.assertEqual((rep["core"], len(rep["empty"])), ({BACK: 3}, 1))

    def test_the_neighbour_steps_into_an_empty_city(self):
        rows, rep = self.run_hold([(2, FAR)], {FOE: 1}, cities={DOOR: 10, BACK: 25})
        self.assertNotIn(DOOR, rep["empty"])
        self.assertNotEqual(rep["posts"].get(2), DOOR)                   # he would need a day more

    def test_a_city_he_cannot_reach_soon_needs_no_garrison_yet(self):
        at = [(1, DOOR), *((i, FAR) for i in range(2, 6))]
        with mock.patch.object(hold, "CORE_AHEAD", 0):
            _, rep = self.run_hold(at, {FOE: 1}, cities={FAR: 25})
            self.assertEqual(rep["core"], {})
            _, rep = self.run_hold(at, {FOE: 1}, cities={DOOR: 25})
            self.assertEqual(list(rep["core"]), [DOOR])

    def test_what_he_left_empty_is_taken_back(self):
        def run(stacks, whose, way=None):
            with mock.patch.object(World, "owner_tag", lambda s, p: whose if p == FOE else "POL" if p in LAND else OTHER.get(p, "GER")):
                rows, rep = self.run_hold([(1, DOOR, 70.0, way) if way else (1, DOOR)], stacks)
            return rows.get(1), rep["back"]
        self.assertEqual(run({}, "GER"), (("attack", FOE), {FOE: 1}))
        self.assertEqual(run({}, "POL"), (None, {}))                       # not our country
        self.assertEqual(run({FOE: 1}, "GER"), (None, {}))                 # somebody stands there
        self.assertEqual(run({}, "GER", [FOE]), (None, {FOE: 1}))          # already on his way: he goes on
        self.assertEqual(run({FOE: 1}, "GER", [FOE]), (("cancel", None), {}))  # somebody came to meet him

    def test_a_city_he_left_empty_is_worth_more_than_the_post_next_to_it(self):
        mine = lambda n: n not in LAND and n not in OTHER and mg.is_land(n)  # noqa: E731
        q, x, y = next((q, x, y) for q in sorted(BORDER) for x in mg.land_neighbours(q) if x in LAND
                       and [n for n in mg.land_neighbours(x) if mine(n)] == [q] for y in mg.land_neighbours(q) if y in LAND and y != x)
        far = next(n for m in mg.land_neighbours(q) if mine(m) for n in mg.land_neighbours(m) if mine(n) and n not in BORDER and n != q)
        def run(at, points):
            with mock.patch.object(World, "owner_tag", lambda s, p: "GER" if p == x else "POL" if p in LAND else OTHER.get(p, "GER")):
                return self.run_hold(at, {y: 1}, foes=(x, y), cities={x: points})
        self.assertEqual(run([(1, q)], 10)[0].get(1), ("attack", x))
        self.assertIsNone(run([(1, q)], 0)[0].get(1))           # no city: the only one stays on his post
        rows, rep = run([(1, q, 20.0), (2, far)], 10)           # he is too tired: another one is sent
        self.assertEqual((rows.get(1), rep["posts"].get(2)), (None, q))

    def test_a_march_that_became_an_attack_is_called_off(self):
        fight = {"combat_id": 5, "province_id": FOE, "attacker_unit_ids": [1], "defender_unit_ids": [900001]}
        def run(way, state):
            return self.run_hold([(1, DOOR, 60.0, way), (2, DOOR, 60.0)], {FOE: 1}, [fight], state=state)[0].get(1)
        stop = ("cancel", None)
        self.assertEqual(run([FOE, 3473], {}), stop)                      # the way to a post led through a province that fell
        self.assertEqual(run([FOE], {"hold": {"1": [FOE, FOE]}}), stop)    # the post itself fell
        self.assertEqual(run([FOE], {"hold_back": {"1": FOE}}), stop)      # somebody came into the empty province
        self.assertIsNone(run([FOE], {}))                                  # an attack ordered by others (focus.py)

    def test_who_has_nothing_to_do_leaves_a_pocket_before_it_closes(self):
        class G:  # 1 - 2 - 3 - 4 in a row: he stands next to 2
            at, attackers = {1: [7, 8]}, {}
            passable = mine = staticmethod(lambda p: p in (1, 2, 3, 4))
        rows = {1: [2], 2: [1, 3], 3: [2, 4], 4: [3]}
        with mock.patch.object(hold.mg, "land_neighbours", lambda p: rows.get(p, [])):
            self.assertEqual(hold._heart(G, {2: (1, 0)}, {4: 5.0}), {3, 4})
            self.assertEqual(hold._heart(G, {2: (0, 1)}, {4: 5.0}), {1, 2, 3, 4})   # he is not next to it yet
        with mock.patch.object(hold, "_heart", lambda g, danger, points: {FAR}):
            self.assertEqual(self.run_hold([(1, DOOR), (2, DOOR), (3, DOOR)], {FOE: 2})[0].get(3), ("move", FAR))
        with mock.patch.object(hold, "_heart", lambda g, danger, points: {BACK, FAR}):  # one step away from it: no hurry
            self.assertIsNone(self.run_hold([(1, DOOR), (2, DOOR), (3, DOOR)], {FOE: 2})[0].get(3))

    def test_the_reserve_leaves_a_closing_ring_even_to_a_crowded_province(self):
        fight = {"combat_id": 7, "province_id": DOOR, "attacker_unit_ids": [900001, 900002], "defender_unit_ids": [1, 2]}
        def run(ring):
            with mock.patch.object(hold, "CAMP", 0), mock.patch.object(hold, "RING", ring):
                return self.run_hold([(1, DOOR, 60.0), (2, DOOR, 10.0)], {FOE: 2}, [fight], reserve=[2])[0].get(2)
        self.assertIsNone(run(0))
        self.assertEqual(run(9)[0], "move")

    def test_a_lake_is_no_post(self):
        self.assertEqual(self.run_hold([(1, BACK)], {FOE: 1})[1]["posts"].get(1), DOOR)
        with mock.patch.object(hold.mg, "is_lake", lambda p: p == DOOR):
            self.assertNotIn(DOOR, self.run_hold([(1, BACK)], {FOE: 1})[1]["posts"].values())

    def test_marches_lead_over_the_ground_of_an_ally(self):
        self.assertEqual(self.run_hold([(1, BACK), (2, FAR)], {FOE: 1}, ally=[BACK])[1]["posts"].get(1), DOOR)

    def test_a_city_of_an_ally_is_not_ours_to_hold(self):
        at = [(1, DOOR), (2, BACK), (3, FAR)]
        self.assertEqual(list(self.run_hold(at, {FOE: 1}, cities={BACK: 30, FAR: 25})[1]["core"]), [BACK])
        self.assertEqual(list(self.run_hold(at, {FOE: 1}, cities={BACK: 30, FAR: 25}, ally=[BACK])[1]["core"]), [FAR])

    def test_an_empty_post_is_filled_from_afar_when_nobody_is_near(self):
        with mock.patch.object(hold, "NEAR_H", 1.0):
            _, rep = self.run_hold([(1, BACK), (2, FAR)], {FOE: 1})
        self.assertEqual(rep["empty"], [])

    def test_a_city_gets_more_than_a_field(self):
        at = [(1, DOOR), *((i, BACK) for i in range(2, 14))]
        n = lambda rep: sum(1 for q in rep["posts"].values() if q == DOOR)  # noqa: E731
        self.assertGreater(n(self.run_hold(at, {FOE: 16}, cities={DOOR: 20})[1]), n(self.run_hold(at, {FOE: 16})[1]))

    def test_the_tired_leave_the_reserve_of_a_battle_and_get_to_their_rest(self):
        fight = {"combat_id": 7, "province_id": DOOR, "attacker_unit_ids": [900001], "defender_unit_ids": [1, 2]}
        state = {}
        at = [(1, DOOR, 60.0), (2, DOOR, 10.0)]
        rows, rep = self.run_hold(at, {FOE: 1}, [fight], reserve=[2], state=state)
        self.assertEqual((rep["posts"].get(1), 1 in rows), (DOOR, False))    # who fights stays
        kind, camp = rows[2]
        self.assertEqual((kind, rep["rest"], state["hold"]), ("move", 1, {"2": [camp, camp]}))
        self.assertNotIn(FOE, mg.land_neighbours(camp))
        rows, _ = self.run_hold([(1, DOOR, 60.0), (2, DOOR, 10.0, [camp])], {FOE: 1}, [dict(fight, defender_unit_ids=[1])], state=state)
        self.assertNotIn(2, rows)                                            # on its way: not called back
        rows, _ = self.run_hold([(1, DOOR, 60.0), (2, camp, 10.0)], {FOE: 1}, [dict(fight, defender_unit_ids=[1])], state=state)
        self.assertEqual((rows, state["hold"]), ({}, {}))                    # there it rests

    def test_out_of_a_battle_it_goes_step_by_step(self):
        fight = {"combat_id": 7, "province_id": DOOR, "attacker_unit_ids": [900001], "defender_unit_ids": [1, 2]}
        state = {}
        next_door = [(10 + k, q) for k, q in enumerate(mg.land_neighbours(DOOR)) if q not in LAND and q not in OTHER]
        with mock.patch.object(hold, "CAMP", 1):                             # so there is no room next door
            rows, _ = self.run_hold([(1, DOOR, 60.0), (2, DOOR, 10.0), *next_door], {FOE: 1}, [fight], reserve=[2], state=state)
            goal, step = state["hold"]["2"]
            self.assertEqual(rows[2], ("move", step))
            self.assertIn(step, mg.land_neighbours(DOOR))
            self.assertNotEqual(goal, step)
            rows, _ = self.run_hold([(1, DOOR, 60.0), (2, DOOR, 10.0, [step]), *next_door], {FOE: 1}, [fight], reserve=[2], state=state)
            self.assertNotIn(2, rows)                                        # not out of the battle yet
            rows, _ = self.run_hold([(1, DOOR, 60.0), (2, step, 10.0), *next_door], {FOE: 1}, [dict(fight, defender_unit_ids=[1])], state=state)
            self.assertEqual((rows[2], state["hold"]["2"]), (("move", goal), [goal, goal]))

    def test_the_fresh_leave_the_reserve_where_they_are_of_no_use(self):
        fight = {"combat_id": 7, "province_id": DOOR, "attacker_unit_ids": [900001], "defender_unit_ids": [1, 2, 3, 4]}
        rows, rep = self.run_hold([(i, DOOR) for i in range(1, 5)], {FOE: 1}, [fight], reserve=[2, 3, 4])
        self.assertEqual({rows[i][0] for i in (2, 3, 4)}, {"move"})
        self.assertEqual([i for i in (1, 2, 3, 4) if rep["posts"].get(i) == DOOR], [1])

    def test_a_city_of_the_core_keeps_its_fresh_reserve(self):
        fight = {"combat_id": 7, "province_id": DOOR, "attacker_unit_ids": [900001, 900002], "defender_unit_ids": [1, 2, 3, 4]}
        at = [(1, DOOR), (2, DOOR), (3, DOOR), (4, DOOR, 10.0)]
        rows, rep = self.run_hold(at, {FOE: 16}, [fight], reserve=[2, 3, 4], cities={DOOR: 25})
        self.assertEqual([i for i in (1, 2, 3) if rep["posts"].get(i) == DOOR], [1, 2, 3])
        self.assertEqual(rows.get(4, ("",))[0], "move")

    def test_the_tired_rest_behind_the_line_unless_a_post_is_empty(self):
        _, rep = self.run_hold([(1, DOOR), (2, BACK, hold.REST_ORG - 5)], {FOE: 9})
        self.assertNotEqual(rep["posts"].get(2), DOOR)
        _, rep = self.run_hold([(2, BACK, hold.REST_ORG - 5)], {FOE: 9})
        self.assertEqual(rep["posts"].get(2), DOOR)


if __name__ == "__main__":
    unittest.main()
