#!/usr/bin/env python3
"""Offline tests for hold.py (the weaker side gives every division a post), on the opening capture of the 1939
campaign with a fake live reader. No game."""
from __future__ import annotations

import json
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
    def run_hold(self, at, stacks, battles=(), foes=(FOE,), busy=(), state=None, cities=None, reserve=(), ally=(), seen=(), held=None, size=None):
        doc = units(at, foes=foes)
        doc["world"]["combats"] = list(battles)
        for u in doc["world"]["own_units"]:
            u["strength"] = {"current": (size or {}).get(int(u["unit_id"]), 200.0)}
        doc["_ext"]["own_surrender"] = {"total_units": 1000, "surrender_limit_pct": 80.0, "held_units": held}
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

    def test_who_is_in_the_battle_next_door_already_gets_no_order(self):
        fight = {"combat_id": 7, "province_id": DOOR, "attacker_unit_ids": [900001], "defender_unit_ids": [1, 2, 3]}
        at = [(1, DOOR, 60.0), (2, BACK, 5.0), (3, BACK, 60.0)]        # 2 and 3 are on their way into it
        for reserve in ((), (2, 3)):
            with mock.patch.object(hold, "_heart", lambda g, danger, points: {FAR}), mock.patch.object(hold, "_open", lambda g, heart: {FAR}):
                rows, _ = self.run_hold(at, {FOE: 1}, [fight], reserve=reserve, held=900)
            self.assertEqual((rows.get(2), rows.get(3)), (None, None))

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

    def test_who_is_far_weaker_holds_the_cities_that_cost_least(self):
        doc = {"_ext": {"own_surrender": {"total_units": 1500, "surrender_limit_pct": 80.0}}}  # 300 points keep us alive
        towns = {1: 25.0, 2: 10.0, 3: 20.0, 4: 5.0, 5: 1.0}
        with mock.patch.object(hold, "siege", {1: 3.0, 2: 1.3, 3: 2.7, 4: 5.4, 5: 9.0}.get):
            self.assertEqual(hold.core(doc, towns), [1, 3])                  # by value
            self.assertEqual(hold.core(doc, towns, True), [1, 2, 3])         # the cheapest to hold, and one more for the day 2 falls
            self.assertEqual(hold.core(doc, {q: v for q, v in towns.items() if q != 2}, True, [1, 3]), [1, 3, 4])  # it fell
            self.assertEqual(hold.core(doc, {5: 1.0, 1: 25.0, 4: 5.0}, True), [1, 4, 5])  # all together are not enough
            self.assertEqual(hold.core(doc, {1: 40.0, 2: 10.0}, True), [1])  # one alone is
            self.assertEqual(hold.core(doc, {}, True), [])
        with mock.patch.object(hold, "siege", {1: 3.0, 2: 1.3, 3: 2.7, 6: 3.3}.get):
            for edge, third in (((), 3), ((3,), 6)):                         # he will be at 3 tomorrow
                self.assertEqual(hold.core(doc, {1: 25.0, 2: 10.0, 3: 20.0, 6: 10.0}, True, (), edge), [1, 2, third])
        self.assertEqual(hold.core({}, {2: 30.0}, True), [])
        self.assertLess(hold.siege(362), hold.siege(3544))                   # a port with three neighbours; a capital behind a river
        self.assertLess(hold.siege(3544), hold.siege(3458) / 1.5)            # a town on open ground
        at = [(1, DOOR), *((i, BACK) for i in range(2, 18))]
        for held, state, stand in ((900, {"far_weaker": [1]}, [FAR, BACK]), (450, {}, [FAR])):  # 200 keep us alive
            self.assertEqual(list(self.run_hold(at, {FOE: 1}, cities={FAR: 15, BACK: 4}, held=held, state=state)[1]["core"]), stand)

    def test_the_city_with_which_the_war_is_lost_gets_as_much_as_the_capital(self):
        at = [(1, DOOR), *((i, BACK) for i in range(2, 14)), *((i, FAR) for i in range(14, 25))]
        def in_it(capital):
            with mock.patch.object(hold, "siege", lambda q: 2.0), mock.patch.object(hold, "core", lambda *a: [FAR, BACK]):
                posts = self.run_hold(at, {FOE: 1}, cities={FAR: capital, BACK: 8}, held=900, state={"far_weaker": [1]})[1]["posts"]
            return sum(1 for q in posts.values() if q == BACK)
        self.assertEqual(in_it(15), 8)                                       # 200 keep us alive
        self.assertLess(in_it(25), 7)                                        # the capital alone is enough: a spare one

    def test_a_city_is_held_with_the_ability_of_a_general(self):
        def unit(u, p, org, army=1):
            return {"unit_id": u, "province_id": p, "organization": org, "strength": {"current": 200.0 - u}, "formation": {"army_id": army},
                    "template": {"battalions": [{"type": "infantry", "count": 9}]}}
        worth = {str(FAR): 251, str(DOOR): 101, str(BACK): 101}
        def run(units, points=50.0, running=(), state=None, at=(DOOR,), leaders=(7, 8), forts=(FAR, DOOR), line=0.0):
            state = state if state is not None else {}
            state.update(stand=state.get("stand", True), forts=list(forts), must=298, worth=worth)
            doc = {"world": {"own_units": units, "combats": [{"combat_id": 5 + k, "province_id": p, "attacker_unit_ids": [*range(900001, 900007)],
                                                             "defender_unit_ids": [u["unit_id"] for u in units if u["province_id"] == p]} for k, p in enumerate(at)]},
                   "_ext": {"command_power": points, "abilities": list(running), "combat_reserves": {"5": {"defender": [3]}}}}
            armies = sorted({u["formation"]["army_id"] for u in units})
            pview = {"armies": [{"army_id": a, "leader_id": {1: 11, 9: 7, 10: 8}.get(a)} for a in armies], "army_groups": [{"army_group_id": 4, "army_ids": [1]}],
                     "unassigned_leaders": [{"leader_id": i, "rank": "general"} for i in leaders]}
            with mock.patch("staff.leader_scores", return_value={7: {"defense": 5}, 8: {"defense": 2}}), mock.patch.object(hold, "LINE_POINTS", line):
                return hold.stand(doc, state, pview), state
        units = [unit(1, DOOR, 40.0), unit(2, DOOR, 30.0), unit(3, DOOR, 50.0), unit(4, BACK, 50.0)]
        rows, state = run(units)
        self.assertEqual([(r["type"], r.get("unit_ids"), r.get("army_id"), r["leader_id"], r.get("army_group_id")) for r in rows],
                         [("transfer", [1, 2], None, 7, 4), ("ability", None, None, 7, None)])
        self.assertEqual(state["stands"], {str(DOOR): 7})                        # not the reserve, not those elsewhere
        for u in units[:2]:
            u["formation"]["army_id"] = 9
        rows, state = run(units, state=state)
        self.assertEqual([(r["type"], r["leader_id"], r["ability"]) for r in rows], [("ability", 7, "last_stand")])
        self.assertEqual(state["guards"]["members"], [1, 2])
        self.assertEqual(run(units, state=state, running=[{"leader_id": 7, "ability": "last_stand"}])[0], [])   # a week each time
        with mock.patch.object(hold, "SOON", 4.0):                               # it holds for weeks without
            self.assertEqual(run(units, state=state)[0], [])
        units[0]["organization"] = units[1]["organization"] = 55.0
        self.assertEqual(run(units, state=state)[0], [])                         # not tired
        units[0]["organization"] = units[1]["organization"] = 30.0
        self.assertEqual(run(units, points=1.0)[0], [])                          # cannot be paid
        self.assertEqual(run(units, points=None)[0], [])                         # an old recording
        self.assertEqual(run(units, state={"stand": False})[0], [])
        # with a spare city the one that falls first is given up, unless there is more command power than can be kept
        both = [*units, unit(5, BACK, 40.0), unit(6, FAR, 50.0)]
        state = {"stands": {str(DOOR): 7}}
        self.assertEqual([r["type"] for r in run(both, state=dict(state), at=(DOOR,), forts=(FAR, DOOR, BACK))[0]], [])
        self.assertEqual([r["type"] for r in run(both, points=70.0, state=dict(state), at=(DOOR,), forts=(FAR, DOOR, BACK))[0]], ["ability"])
        # two at a time, each with its own general; the general of a city that is lost goes to the next one
        rows, state = run([*units, unit(5, BACK, 30.0), unit(7, BACK, 30.0)], state=dict(state), at=(DOOR, BACK))
        self.assertEqual([(r["type"], r.get("leader_id")) for r in rows], [("ability", 7)])   # not one of the cities we hold to the last
        rows, state = run([*units, unit(5, BACK, 30.0), unit(7, BACK, 30.0)], state={"stands": {str(DOOR): 7}}, at=(DOOR, BACK), forts=(DOOR, BACK))
        self.assertEqual([(r["type"], r.get("leader_id")) for r in rows], [("ability", 7), ("transfer", 8), ("ability", 8)])
        rows, state = run([unit(1, BACK, 30.0), unit(2, FAR, 30.0, 9)], state={"stands": {str(DOOR): 7}}, at=(BACK,), forts=(FAR, BACK))
        self.assertEqual(([(r["type"], r.get("unit_ids"), r.get("army_id")) for r in rows], state["stands"]),
                         ([("transfer", [1], 9), ("transfer", [2], 1), ("ability", None, None)], {str(BACK): 7}))
        # in the line: those hit hardest of those who can bear it for a week (six on four, not six on one), however fresh they are
        line, rear = [unit(1, DOOR, 56.0), *(unit(u, BACK, 56.0) for u in (2, 4, 5, 6))], {"stand": False, "rear": [FAR], "ways": [FAR]}
        rows, state = run(line, at=(DOOR, BACK), forts=(), line=22.0, state=dict(rear))
        self.assertEqual([(r["type"], r.get("unit_ids"), r["leader_id"]) for r in rows], [("transfer", [2, 4, 5, 6], 7), ("ability", None, 7)])
        self.assertEqual((state["stands"], state["stood"]["2"]), ({"line": 7}, [198.0, 14]))
        self.assertEqual(run(line, at=(DOOR, BACK), forts=(), line=22.0, state={"stand": False, "rear": []})[0], [])  # cut off within the week
        self.assertEqual(run(line, at=(DOOR, BACK), points=16.0, line=22.0, state={"rear": [FAR]})[0], [])   # that much stays for the cities
        for u in line[1:]:
            u["formation"]["army_id"] = 9
        def later(**new):  # while it runs
            rows, after = run(line, at=(DOOR, BACK), forts=(), line=22.0, state={**json.loads(json.dumps(state)), **new}, running=[{"leader_id": 7, "ability": "last_stand"}])
            return [(r["type"], r.get("unit_ids"), r.get("army_id")) for r in rows], after["stood"]["2"][1]
        self.assertEqual(later(), ([], 13))
        self.assertEqual(later(rear=[])[0], [("transfer", [2, 4, 5, 6], 1)])            # about to be cut off: they must be able to retreat
        self.assertEqual(later(rear=[], ways=[])[0], [])                                # no way out: better so than worn out
        line[1]["strength"]["current"] = 90.0
        self.assertEqual(later()[0], [("transfer", [2], 1)])                            # half of his strength is gone

    def test_when_there_is_no_ground_left_to_rest_on_all_go_into_the_cities(self):
        fight = {"combat_id": 7, "province_id": DOOR, "attacker_unit_ids": [900001, 900002], "defender_unit_ids": [1, 2]}
        at = [(1, DOOR), (2, DOOR), (3, BACK), (4, BACK), (5, BACK, 10.0), (6, FAR)]
        def run(over, held=450):
            state = {"far_weaker": [1], "over": over}
            with mock.patch.object(hold, "CAMP", 0 if over else 100):
                rows, rep = self.run_hold(at, {FOE: 2}, [fight], cities={FAR: 30}, held=held, state=state)
            return rows, rep["posts"], state["over"]
        rows, posts, over = run(True)
        self.assertEqual((set(posts.values()), over), ({FAR}, True))
        self.assertEqual((rows[1], rows[2]), (("move", BACK), ("move", BACK)))   # out of the battle, one province at a time
        self.assertEqual({rows[u][1] for u in (3, 4, 5)}, {FAR})
        self.assertIsNone(rows.get(6))
        for rows, posts, over in (run(False), run(True, 900)):                   # there is; or we hold more than twice what we must
            self.assertEqual((posts[1], posts[2], over), (DOOR, DOOR, False))

    def test_they_go_where_they_keep_us_alive_longest(self):
        points, price = {1: 25.0, 2: 10.0, 3: 5.0}, {1: 3.0, 2: 1.3, 3: 5.4}
        with mock.patch.object(hold, "siege", price.get):
            pick = lambda port, before=(): hold._shelters([1, 2, 3], [1, 3], {2: port}.get, 40.0, points, 298, before)  # noqa: E731
            self.assertEqual(pick(10.0), [1])                                    # the port lasts longer than both of the others would
            self.assertEqual(pick(1.0), [1, 3])                                  # it falls soon: without another city it is over
            self.assertEqual(pick(9.0, [1, 3]), [1, 3])                          # not much better: no other choice
            self.assertEqual(hold._shelters([1, 3], [1, 3], None, 40.0, points, 298), [1, 3])
            self.assertEqual(hold._shelters([1, 3], [], None, 40.0, points, 298), [])

    def test_the_last_stand_is_for_those_he_presses_hard(self):
        fight = {"combat_id": 7, "province_id": DOOR, "attacker_unit_ids": [900001], "defender_unit_ids": [1]}
        at, state = [(1, DOOR), *((i, BACK) for i in range(2, 21))], {"far_weaker": [1]}
        stood = []
        with mock.patch.object(hold, "PRESS_N", 4):
            for _ in range(6):                                               # one of his for twenty of ours
                self.run_hold(at, {FOE: 1}, [fight], cities={FAR: 30}, held=900, state=state)
                stood.append(state["stand"])
        self.assertEqual(stood, [True] * 2 + [False] * 4)                    # who does not know yet expects the worst
        state.update(press=0.3)
        self.run_hold(at, {FOE: 1}, [fight], cities={FAR: 30}, held=900, state=state)
        self.assertFalse(state["stand"])                                     # ... and does not go back and forth
        state.update(press=0.6)
        self.run_hold(at, {FOE: 1}, [fight], cities={FAR: 30}, held=900, state=state)
        self.assertTrue(state["stand"])
        self.run_hold(at, {FOE: 1}, [fight], cities={FAR: 30}, held=900, state=(calm := {"press": 0.6}))
        self.assertFalse(calm["stand"])                                      # he may attack: we are not far weaker

    def test_the_choice_of_these_cities_stays(self):
        at, state = [(1, DOOR), *((i, BACK) for i in range(2, 9)), (9, FAR), (10, FAR)], {"far_weaker": [1]}
        cities, price = {FAR: 24, BACK: 24}, {FAR: 1.0, BACK: 2.0}
        with mock.patch.object(hold, "siege", lambda q: price.get(q, 9.0)), mock.patch.object(hold, "CORE_AHEAD", 20):
            self.assertEqual(list(self.run_hold(at, {FOE: 1}, cities=cities, held=900, state=state)[1]["core"]), [FAR])
            self.assertEqual(state["forts"], [FAR])
            with mock.patch.object(hold, "_open", lambda g, heart: {DOOR}):  # a battle on the way there: two are in it, they stay
                rows, rep = self.run_hold(at, {FOE: 1}, cities=cities, held=900, state=state)
                self.assertEqual((list(rep["core"]), rows.get(9), rows.get(10)), ([FAR], None, None))
                rows, rep = self.run_hold(at[:-2], {FOE: 1}, cities=cities, held=900, state=state)  # nobody in it: another one
                self.assertEqual(list(rep["core"]), [BACK])

    def test_who_stands_in_such_a_city_stays_whoever_is_on_the_way(self):
        at = [(1, DOOR), *((i, BACK, 60.0, [FAR]) for i in range(2, 8)), (8, FAR), (9, FAR)]
        state = {"far_weaker": [1], "forts": [FAR], "hold": {str(i): [FAR, FAR] for i in range(2, 8)}}
        rows, rep = self.run_hold(at, {FOE: 1}, cities={FAR: 30}, held=900, state=state)
        self.assertEqual((rep["posts"].get(8), rep["posts"].get(9), rows.get(8), rows.get(9)), (FAR, FAR, None, None))

    def test_these_cities_get_big_divisions(self):
        at = [(1, DOOR), *((i, BACK) for i in range(2, 6)), *((i, FAR) for i in range(6, 14))]
        small = {i: 50.0 for i in range(2, 6)}
        def big_ones(state):
            with mock.patch.object(hold, "siege", lambda q: 1.25):
                posts = self.run_hold(at, {FOE: 1}, cities={BACK: 30}, held=900, state=state, size=small)[1]["posts"]
            return sum(1 for u, q in posts.items() if q == BACK and u > 5)
        self.assertEqual((big_ones({"far_weaker": [1]}), big_ones({})), (4, 1))   # four small ones count as one; as four

    def test_the_capital_is_filled_up_while_its_neighbours_fall(self):
        at = [(1, DOOR), *((i, BACK) for i in range(2, 7)), *((i, FAR, 30.0) for i in range(7, 12)), *((i, FAR, 60.0) for i in range(12, 22))]
        def garrison(lost, held=450):
            with mock.patch.object(hold, "_lost", lambda g, q: lost):
                posts = self.run_hold(at, {FOE: 1}, cities={BACK: 30}, held=held, state={"far_weaker": [1]})[1]["posts"]
            return [u for u, q in posts.items() if q == BACK]
        with mock.patch.object(hold, "siege", lambda q: 3.0):
            self.assertEqual(len(garrison(0.25)), 12)                          # he is one province away
        with mock.patch.object(hold, "siege", lambda q: 1.0):
            self.assertEqual(len(garrison(0.25)), 4)
        with mock.patch.object(hold, "siege", lambda q: 1.0):
            half, most = garrison(0.5), garrison(0.75)
        self.assertEqual((len(half), len(most)), (9, 14))
        self.assertFalse(set(half) & set(range(7, 12)))                        # the fresh ones first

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

    def test_what_is_cut_off_is_held_by_the_most_worn_out_one(self):
        fight = {"combat_id": 7, "province_id": DOOR, "attacker_unit_ids": [900001, 900002], "defender_unit_ids": [1, 2, 3]}
        door = {"combat_id": 8, "province_id": BACK, "attacker_unit_ids": [900003], "defender_unit_ids": [4]}
        at = [(1, DOOR, 40.0), (2, DOOR, 9.0), (3, DOOR, 50.0)]
        def run(ways, more=(), battles=(), held=900, state=None):
            with mock.patch.object(hold, "_heart", lambda g, danger, points: {FAR}), mock.patch.object(hold, "_open", lambda g, heart: ways):
                rows = self.run_hold([*at, *more], {FOE: 2}, [fight, *battles], cities={DOOR: 25}, held=held, state=state)[0]
            return [rows.get(u) for u in (1, 2, 3)]
        self.assertEqual(run({FAR}), [("move", BACK), None, ("move", BACK)])
        self.assertEqual(run({FAR, BACK}), [None] * 3)                         # there is a way he does not attack
        self.assertEqual(run({FAR}, [(4, BACK, 60.0)], [door]), [None] * 3)    # the battle on the last one will take long
        self.assertEqual(run({FAR}, [(4, BACK, 5.0)], [door])[1], None)
        self.assertEqual(run({FAR}, [(4, BACK, 5.0)], [door])[2], ("move", BACK))
        self.assertEqual(run({FAR}, held=460), [None] * 3)                     # without this city we would surrender
        self.assertEqual(run({FAR}, state={"far_weaker": [1]}), [None] * 3)    # one of those we hold to the last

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
