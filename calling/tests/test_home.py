#!/usr/bin/env python3
"""Offline tests for home.py (guarding and retaking home provinces), on the opening capture of the 1939
campaign with a fake live reader. No game."""
from __future__ import annotations

import copy
import json
import sys
import unittest
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "calling"), str(ROOT / "scripts")]

import commander_view as cv  # noqa: E402
import decide_v0  # noqa: E402
import doctrine  # noqa: E402
import focus  # noqa: E402
import home  # noqa: E402
import map_geometry as mg  # noqa: E402
import plan_orders as po  # noqa: E402

FIX = ROOT / "research" / "rules_fixtures"
BASE = decide_v0.load_input(FIX / "start_0814_capture.json", None, True)
LAND = set(json.loads((FIX / "start_0814_land.json").read_text())["POL"])
OTHER = {e["province_id"]: e["controller"]["tag"] for e in BASE["_ext"]["enemy_border"] if e["controller"]["tag"] != "POL"}
DEFENDED = {p["prov"] for s in cv.border_sections(BASE) if s["role"] == "home_defense" for p in s["provinces"]}
START = doctrine.game_time(BASE)


class World:
    """`stacks`: enemy divisions per province; `lost`: our provinces the enemy holds."""

    def __init__(self, stacks=None, lost=()):
        self.stacks, self.lost = stacks or {}, set(lost)

    def divisions_in(self, tag, provinces):
        return {p: self.stacks[p] for p in provinces if self.stacks.get(p) and self.controller_tag(p) == tag}

    def controller_tag(self, p):
        return "POL" if p in LAND or p in self.lost else OTHER.get(p, "GER")

    def owner_tag(self, p):
        return "POL" if p in LAND else OTHER.get(p, "GER")


def units(at: list[tuple], lost=(), foes=()):
    """The opening with only these divisions, each (id, province[, organisation[, route]]), and `lost` provinces.
    Every other province of ours up to two steps from `foes` has a division of its own (ids from 100)."""
    near = {y for x in foes for y in [x, *mg.land_neighbours(x)] if y in LAND or y in lost}
    at = at + [(100 + k, q) for k, q in enumerate(sorted({q for x in near for q in mg.land_neighbours(x) if q not in LAND
                                                          and q not in OTHER} - set(lost) - {row[1] for row in at} - {DOOR}))]
    doc = copy.deepcopy(BASE)
    doc["meta"]["allow_write"] = True
    pool = [u for u in doc["world"]["own_units"] if cv.unit_kind(u) == "infantry"]
    rows = []
    for uid, prov, *more in at:
        u = pool.pop()
        u.update(unit_id=uid, province_id=prov, organization=more[0] if more else 70.0, supply={"ratio": 1.0})
        u["formation"] = {"army_id": 1}
        u["order"] = {"path_province_ids": more[1]} if len(more) > 1 else None
        rows.append(u)
    doc["world"]["own_units"] = rows
    ext, me = doc["_ext"], doc["meta"]["player_country"]["index"]
    pol = next(e["controller"] for e in ext["enemy_border"] if e["controller"]["tag"] == "POL")
    border = {b["province_id"]: b for b in ext["own_border"]}
    for x in lost:
        border.pop(x, None)
        ext["enemy_border"].append({"province_id": x, "controller": dict(pol)})
        for p in doc["world"]["provinces"]:
            if p["province_id"] == x:
                p["controller"] = {"index": pol["index"]}
        for n in mg.land_neighbours(x):
            if n not in lost and n not in LAND and n not in OTHER:
                border.setdefault(n, {"province_id": n, "enemy_neighbors": []})["enemy_neighbors"].append(x)
    ext["own_border"] = list(border.values())
    assert any(p["province_id"] in border and (p.get("controller") or {}).get("index") == me for p in doc["world"]["provinces"])
    return doc


def later(doc, hours):
    t = START + timedelta(hours=hours)
    doc["meta"]["game_time"] = {"year": t.year, "month": t.month, "day": t.day, "hour": t.hour}
    return doc


BORDER = {b["province_id"]: b for b in BASE["_ext"]["own_border"] if not b.get("friendly_controller")}
# a home province next to the enemy, the enemy province, one of ours behind it (not itself next to the enemy) and one behind that
DOOR, FOE, BACK, FAR = next(
    (q, x, m, f) for q in sorted(BORDER) if q not in DEFENDED for x in mg.land_neighbours(q) if x in LAND
    for m in mg.land_neighbours(q) if m not in LAND and m not in OTHER and m not in BORDER
    for f in mg.land_neighbours(m) if f not in LAND and f not in OTHER and f not in BORDER and f != q and f not in mg.land_neighbours(q)
    and mg.dist(q, m) + mg.dist(m, f) < 0.5 * home.WALK[False] * home.GUARD_H)
PVIEW = {"armies": [{"army_id": 1, "leader_id": 11}], "army_groups": [], "unassigned_leaders": []}


class SurveyTest(unittest.TestCase):
    def test_nothing_is_lost_at_the_start_and_no_foreign_ground_is_home(self):
        doc = units([(1, DOOR)])
        h = home.survey(doc, World())
        self.assertEqual(h["lost"], {})
        self.assertTrue(set(h["border"]) <= set(BORDER))
        self.assertFalse(set(h["border"]) & (LAND | set(OTHER)))
        self.assertGreater(len(h["ground"]), 100)  # everything that hangs together with the border

    def test_a_lost_city_of_ours_is_found_and_is_no_target(self):
        deep = next(n for n in mg.land_neighbours(BACK) if n == DOOR)
        doc = units([(1, BACK)], lost=[deep])
        doc["_ext"]["topology"]["key_targets"].append({"province_id": deep, "owner": "POL", "victory_points": 10,
                                                       "surrender_gain_pct": 8.5, "hops_from_our_land": 1})
        w = World(lost=[deep])
        self.assertEqual(home.survey(doc, w)["lost"], {deep: {"enemy": "POL", "victory_points": 10}})
        self.assertNotIn(deep, [k["province_id"] for k in doc["_ext"]["topology"]["key_targets"]])
        self.assertEqual(home.lost(doc), [deep])

    def test_without_the_game_the_owner_in_the_capture_is_used(self):
        shown = next(q for q in sorted(BORDER) if q not in DEFENDED
                     and any(p["province_id"] == q and (p.get("owner") or {}).get("index") for p in BASE["world"]["provinces"]))
        self.assertEqual(home.lost(units([(1, shown)])), [])
        self.assertEqual(home.lost(units([(1, BACK)], lost=[shown])), [shown])


class GuardTest(unittest.TestCase):
    def run_home(self, doc, w, state=None, **kw):
        state = {} if state is None else state
        doc["_home"] = None or home.survey(doc, w)
        return (*home.orders(doc, state, kw.pop("busy", set()), w, pview=kw.pop("pview", PVIEW), **kw), state)

    def test_an_open_province_gets_the_nearest_division(self):
        doc = units([(1, BACK), (2, FAR)], foes=[FOE])
        rows, plan, rep, state = self.run_home(doc, World({FOE: 1}))
        self.assertIn(DOOR, rep["open"])
        self.assertEqual(rep["guards"], {1: DOOR})
        self.assertEqual([(r["type"], r["unit_id"], r["target"]) for r in rows], [("move", 1, DOOR)])
        self.assertEqual((plan[0]["type"], plan[0]["unit_ids"]), ("transfer", [1]))

    def test_a_city_taken_from_the_enemy_gets_a_guard_after_home_ground(self):
        # Japan in China, 1939-09-05: a detached army marched on from its port, a city of 10 victory points
        def beat(points, share=home.GUARD_SHARE):
            doc = units([(1, BACK), (2, BACK)], foes=[FOE])
            row = next(p for p in doc["world"]["provinces"] if p["province_id"] == DOOR)
            row["victory_points"] = {"value": points}
            world = World({FOE: 2})
            world.owner_tag = lambda p: "POL" if p in LAND or p == DOOR else OTHER.get(p, "GER")  # we took it
            rep = home.orders(doc, {}, set(), world)[2]
            return doc["_home"], rep
        safe, rep = beat(home.CITY)
        self.assertNotIn(DOOR, safe["border"])
        self.assertEqual((safe["cities"], list(rep["guards"].values())), ([DOOR], [DOOR]))
        safe, rep = beat(1)
        self.assertEqual((safe["cities"], safe["gates"]), ([], [DOOR]))  # no city, but home ground behind it stands empty

    def test_a_town_of_a_small_country_is_worth_a_guard(self):
        # Guangxi, Japan run 6, 1939-09-03: one victory point, 5.8 % of the surrender
        def cities(**row):
            doc = units([(1, BACK), (2, BACK)], foes=[FOE])
            next(p for p in doc["world"]["provinces"] if p["province_id"] == DOOR)["victory_points"] = {"value": 1}
            doc["_ext"]["surrender"]["POL"].update(row)
            world = World({FOE: 2})
            world.owner_tag = lambda p: "POL" if p in LAND or p == DOOR else OTHER.get(p, "GER")
            return home.survey(doc, world)["cities"]
        self.assertEqual(cities(), [])
        self.assertEqual(cities(per_province_gain_pct=0.529), [DOOR])
        self.assertEqual(cities(per_province_gain_pct=0.529, capitulated=True), [])  # it has given up already

    def test_a_city_far_from_our_divisions_is_found_too(self):
        # Japan in China, 1939-08-22 .. 25: nobody stood in or near the city we had taken, the capture had no row for
        # it, it seemed to be worth nothing, and two enemy divisions next to it walked in
        doc = units([(1, BACK), (2, BACK)], foes=[FOE])
        doc["world"]["provinces"] = [p for p in doc["world"]["provinces"] if p["province_id"] != DOOR]
        world = World({FOE: 2})
        world.owner_tag = lambda p: "POL" if p in LAND or p == DOOR else OTHER.get(p, "GER")
        world.victory_points = lambda p: 5 if p == DOOR else 0
        self.assertEqual(home.survey(doc, world)["cities"], [DOOR])

    def test_no_guard_without_an_enemy_or_with_a_division_that_stays(self):
        self.assertEqual(self.run_home(units([(1, BACK)]), World())[2]["guards"], {})
        self.assertEqual(self.run_home(units([(1, DOOR), (2, BACK)], foes=[FOE]), World({FOE: 1}))[2]["guards"], {})

    def test_the_one_about_to_leave_is_kept(self):
        doc = units([(1, DOOR, 70.0, [BACK]), (2, BACK)], foes=[FOE])
        rows, _, rep, _ = self.run_home(doc, World({FOE: 3}))
        self.assertEqual(rep["guards"], {1: DOOR})
        self.assertEqual([(r["type"], r["unit_id"]) for r in rows], [("cancel", 1)])

    def test_divisions_of_a_defending_army_and_busy_ones_are_not_taken(self):
        rep = self.run_home(units([(1, BACK), (2, FAR)], foes=[FOE]), World({FOE: 1}), exclude={1, *range(100, 120)}, busy={2})[2]
        self.assertEqual((rep["guards"], rep["without"]), ({}, [DOOR]))

    def test_a_guard_stays_until_the_danger_has_been_over_for_a_day(self):
        state, w = {}, World({FOE: 1})
        self.run_home(later(units([(1, BACK), (2, FAR)], foes=[FOE]), 0), w, state)
        rows, plan, rep, _ = self.run_home(later(units([(1, DOOR), (2, FAR)], foes=[FOE]), 12), w, state)
        self.assertEqual((rows, rep["guards"]), ([], {1: DOOR}))
        rep = self.run_home(later(units([(1, DOOR), (2, FAR)]), 30), World(), state)[2]
        self.assertEqual(rep["guards"], {1: DOOR})
        rep = self.run_home(later(units([(1, DOOR), (2, FAR)]), 48), World(), state)[2]
        self.assertEqual(rep["guards"], {})

    def test_a_guard_attacks_from_its_post_and_is_called_back_when_it_has_won(self):
        two = next((q, a, b) for q in sorted(BORDER) if q not in DEFENDED for a in mg.land_neighbours(q) if a in LAND
                   for b in mg.land_neighbours(q) if b in LAND and b != a)
        q, a, b = two
        for stacks, org, types in (({a: 1, b: 1}, 70.0, []), ({b: 1}, 70.0, ["cancel"]), ({a: 1, b: 1}, 20.0, ["cancel"])):
            doc = units([(1, q, org, [a])], foes=[a, b])
            if stacks.get(a):
                doc["world"]["combats"] = [{"province_id": a, "attacker_unit_ids": [1], "defender_unit_ids": [900]}]
            state = {"guards": {"at": {"1": [q, START.isoformat()]}}}
            rows = self.run_home(doc, World(stacks), state)[0]
            self.assertEqual([r["type"] for r in rows if r["unit_id"] == 1], types)

    def test_a_guard_is_free_when_others_stand_there(self):
        state = {"guards": {"at": {"1": [DOOR, START.isoformat()]}}}
        rep = self.run_home(units([(1, DOOR), (2, DOOR)], foes=[FOE]), World({FOE: 1}), copy.deepcopy(state))[2]
        self.assertEqual(rep["guards"], {})
        rep = self.run_home(units([(1, DOOR), (2, DOOR, 70.0, [BACK])], foes=[FOE]), World({FOE: 1}), copy.deepcopy(state))[2]
        self.assertEqual(rep["guards"], {1: DOOR})

    def test_no_guard_where_a_division_is_about_to_arrive(self):
        doc = units([(1, BACK, 70.0, [DOOR]), (2, FAR)], foes=[FOE])
        for u in doc["world"]["own_units"]:  # as if it were nearly there
            u["order"] = u["order"] if u["unit_id"] == 1 else None
        slow = home._hours(next(u for u in doc["world"]["own_units"] if u["unit_id"] == 1), [DOOR])
        keep = home.ARRIVE_H
        try:
            home.ARRIVE_H = slow + 1
            self.assertEqual(self.run_home(doc, World({FOE: 1}))[2]["open"], [])
            home.ARRIVE_H = slow - 1
            self.assertEqual(self.run_home(doc, World({FOE: 1}))[2]["open"], [DOOR])
        finally:
            home.ARRIVE_H = keep

    def test_guards_without_work_attack_the_weakest_stack_next_to_them(self):
        near = [x for x in mg.land_neighbours(DOOR) if x in LAND]
        def attacks(stacks, org=70.0, given=(), combats=(), river=()):
            doc = units([(1, DOOR, org)], foes=list(stacks))
            for p in doc["world"]["provinces"]:
                if p["province_id"] == DOOR:
                    p["has_river_crossing"] = {str(x): True for x in river}
            doc["world"]["combats"] = list(combats)
            w, state, busy = World(stacks), {"guards": {"at": {"1": [DOOR, START.isoformat()]}}}, set()
            rows = self.run_home(doc, w, state, busy=busy)[0]
            return [(r["unit_id"], r["target"]) for r in home.sorties(doc, state, busy, w, [*rows, *given]) if r["unit_id"] == 1]
        self.assertEqual(attacks({FOE: 1}), [(1, FOE)])
        self.assertEqual(attacks({FOE: home.SORTIE_MAX + 1}), [])                      # too many for one
        self.assertEqual(attacks({FOE: 1}, org=home.MIN_ORG - 5), [])                  # it rests
        self.assertEqual(attacks({FOE: 1}, river=[FOE]), [])                           # not alone across a river
        together = [{"province_id": FOE, "attacker_unit_ids": [100, 101], "defender_unit_ids": [900]}]
        self.assertEqual(attacks({FOE: 1}, river=[FOE], combats=together), [(1, FOE)])
        self.assertEqual(attacks({FOE: 1}, given=[{"type": "attack", "unit_id": 1, "target": 9}]), [])  # it has work
        if len(near) > 1:
            other = next(x for x in near if x != FOE)
            fight = [{"province_id": FOE, "attacker_unit_ids": [100], "defender_unit_ids": [900]}]
            self.assertEqual(attacks({FOE: 1, other: 2}, combats=fight), [(1, other)])  # the one nobody holds yet

    def test_focus_leaves_the_guard_and_may_take_the_others(self):
        doc = units([(i, DOOR) for i in range(1, 6)])
        w, state, busy = World({FOE: 1, **{x: 2 for x in mg.land_neighbours(DOOR) if x in LAND and x != FOE}}), {}, set()
        state["guards"] = {"at": {"1": [DOOR, START.isoformat()]}}
        self.run_home(doc, w, state, busy=busy)
        self.assertIn(1, busy)
        f = focus._Field(doc, state, busy, w)
        self.assertEqual(f.must_stay(DOOR, FOE), 1 if any(x != FOE and w.stacks.get(x) for x in mg.land_neighbours(DOOR)) else 0)
        self.assertNotIn(1, [r["id"] for r in f.rows_at[DOOR]])


class RetakeTest(unittest.TestCase):
    run_home = GuardTest.run_home

    def test_those_next_to_it_attack_and_others_are_called(self):
        crew = [DOOR, *[x for x in mg.land_neighbours(DOOR) if x in LAND]]  # those next to it have guards of their own
        doc = units([(1, BACK), (2, FAR), (3, FAR), (4, FAR), (5, FAR)], lost=[DOOR], foes=crew)
        for u in doc["world"]["own_units"]:
            u["organization"] = 70.0 if u["unit_id"] < 100 else 20.0
        rows, _, rep, state = self.run_home(doc, World({DOOR: 1}, [DOOR]))
        self.assertEqual(rep["lost"], [DOOR])
        self.assertIn(("attack", 1, DOOR), [(r["type"], r["unit_id"], r.get("target")) for r in rows])
        called = [r for r in rows if r["type"] == "move" and r["unit_id"] in rep["relief"]]
        self.assertEqual(len(called) + sum(r["type"] == "attack" for r in rows), 3)  # two for the defender and one more
        self.assertTrue(all(DOOR in mg.land_neighbours(r["target"]) for r in called))
        # next beat they are on their way: nobody else is called, no order is repeated
        doc = units([(1, BACK, 70.0, [DOOR]), *[(i, FAR, 70.0, [rep["relief"][i][0]]) if i in rep["relief"] else (i, FAR) for i in (2, 3, 4, 5)]],
                    lost=[DOOR], foes=crew)
        for u in doc["world"]["own_units"]:
            u["organization"] = 70.0 if u["unit_id"] < 100 else 20.0
        again, _, rep2, _ = self.run_home(doc, World({DOOR: 1}, [DOOR]), state)
        self.assertEqual((again, rep2["relief"]), ([], rep["relief"]))
        # and when it is ours again they are free
        rep3 = self.run_home(units([(1, DOOR), (2, FAR), (3, FAR)], foes=[FOE]), World({FOE: 1}), state)[2]
        self.assertEqual(rep3["relief"], {})

    def test_one_division_is_enough_for_a_lost_province_nobody_holds(self):
        doc = units([(1, BACK, 14.0), (2, BACK), (3, FAR)], lost=[DOOR])
        rows, _, rep, _ = self.run_home(doc, World({}, [DOOR]))
        self.assertEqual([(r["type"], r["unit_id"]) for r in rows if r.get("target") == DOOR], [("attack", 2)])
        self.assertEqual(rep["relief"], {})

    def test_a_march_gets_its_whole_way_over_our_own_ground(self):
        # from two provinces back into the lost province nobody holds: one march, straight in
        doc = units([(1, FAR), (2, FAR)], lost=[DOOR])
        rows, _, rep, state = self.run_home(doc, World({}, [DOOR]))
        self.assertEqual([(r["type"], r["unit_id"], r["target"]) for r in rows], [("attack", 1, DOOR)])
        way = rows[0]["way"]
        self.assertGreater(len(way), 1)
        self.assertEqual(way[-1], DOOR)
        for a, b in zip([FAR, *way], way):
            self.assertIn(b, mg.land_neighbours(a))
            self.assertNotIn(a, LAND | {DOOR})
        # on its way it is left alone
        again = self.run_home(units([(1, way[0], 70.0, way[1:]), (2, FAR)], lost=[DOOR]), World({}, [DOOR]), state)
        self.assertEqual((again[0], again[2]["relief"]), ([], {1: [DOOR, DOOR]}))

    def test_ground_we_took_before_an_empty_home_province_keeps_a_division(self):
        gate = next(x for x in sorted(LAND) if x not in OTHER and any(q in BORDER and q not in DEFENDED for q in mg.land_neighbours(x))
                    and any(n in LAND for n in mg.land_neighbours(x)))
        behind = next(q for q in mg.land_neighbours(gate) if q in BORDER and q not in DEFENDED)
        foe = next(n for n in mg.land_neighbours(gate) if n in LAND and n not in BORDER)

        def day(at, stacks):
            doc = units(at)
            ext = doc["_ext"]
            pol = next(e["controller"] for e in ext["enemy_border"] if e["controller"]["tag"] == "POL")
            ext["enemy_border"] = [e for e in ext["enemy_border"] if e["province_id"] not in (gate, foe)] + [{"province_id": foe, "controller": dict(pol)}]
            ext["own_border"] = [{"province_id": gate, "enemy_neighbors": [foe]}]
            w = World(stacks)
            w.controller_tag = lambda p: "GER" if p == gate else World.controller_tag(w, p)
            rows, _, rep, _ = GuardTest.run_home(self, doc, w)
            return doc["_home"]["gates"], rep["guards"], [(r["type"], r["unit_id"]) for r in rows]
        leaving = [(1, gate, 70.0, [behind]), (2, gate, 60.0, [behind])]
        gates, guards, rows = day(leaving, {foe: 2})
        self.assertEqual(gates, [gate])
        self.assertEqual(list(guards.values()), [gate])          # both march on: one is kept
        self.assertEqual(day(leaving, {})[1], {})                # nobody next to it
        self.assertEqual(day([*leaving, (3, behind)], {foe: 2})[0], [gate] if any(
            q not in (behind, gate) and q not in LAND and q not in OTHER for q in mg.land_neighbours(gate)) else [])

    def test_the_weaker_side_takes_ground_back_only_where_it_is_many_against_few(self):
        def attacks(n, state, stacks):
            doc = units([(i, BACK) for i in range(1, n + 1)], lost=[DOOR])
            return sum(r["type"] == "attack" for r in self.run_home(doc, World(stacks, [DOOR]), state)[0])
        self.assertEqual(attacks(2, {}, {DOOR: 1}), 2)
        self.assertEqual(attacks(2, {"weaker": ["POL"]}, {DOOR: 1}), 0)
        self.assertEqual(attacks(4, {"weaker": ["POL"]}, {DOOR: 1}), 3)
        self.assertEqual(attacks(2, {"weaker": ["POL"]}, {}), 1)   # nobody holds it: walk in
        far = lambda: {"weaker": ["POL"], "far_weaker": ["POL"]}
        self.assertEqual((attacks(4, far(), {DOOR: 1}), attacks(2, far(), {})), (0, 1))

    def test_the_weaker_side_stops_going_for_a_lost_province_he_has_filled(self):
        def day(state, stacks):
            state["guards"] = {"relief": {"1": [DOOR, DOOR]}}
            rows = self.run_home(units([(1, BACK, 70.0, [DOOR])], lost=[DOOR]), World(stacks, [DOOR]), state)[0]
            return [r["type"] for r in rows if r.get("unit_id") == 1], "1" in state["guards"]["relief"]
        self.assertEqual(day({"weaker": ["POL"]}, {DOOR: 1}), (["cancel"], False))
        self.assertEqual(day({"weaker": ["POL"]}, {}), ([], True))    # it stands empty: go on
        self.assertNotIn("cancel", day({}, {DOOR: 1})[0])

    def test_nobody_is_sent_where_no_way_leads(self):
        doc = units([(1, FAR)], lost=[DOOR])
        g = home._Ground(doc, World({}, [DOOR]), home.survey(doc, World({}, [DOOR])))
        self.assertEqual(g.way(FAR, FAR), [])
        self.assertTrue(g.way(FAR, DOOR))
        island = next(p for p in range(1, 14000) if mg.land_neighbours(p) and p not in g.around([DOOR], 2 * home.RELIEF_H))
        self.assertEqual(g.way(island, DOOR), [])

    def test_the_commander_may_ask_for_more(self):
        doc = units([(i, BACK) for i in range(1, 12)], lost=[DOOR])
        n = lambda **kw: sum(r["type"] == "attack" for r in self.run_home(copy.deepcopy(doc), World({DOOR: 1}, [DOOR]), **kw)[0])
        self.assertEqual((n(), n(most=10)), (3, 10))


class ArmyTest(unittest.TestCase):
    run_home = GuardTest.run_home

    def test_a_new_army_in_the_group_that_does_not_attack(self):
        pview = {"armies": [{"army_id": 1, "leader_id": 11}],
                 "army_groups": [{"army_group_id": 7, "army_id": 7, "leader_id": 70, "army_ids": [1]},
                                 {"army_group_id": 8, "army_id": 8, "leader_id": 80, "army_ids": [6]}],
                 "unassigned_leaders": [{"leader_id": l["leader_id"], "rank": "general"} for l in BASE["world"]["leaders"][:3]]}
        state = {"by_leader": {"70": {"role": "offensive"}, "80": {"role": "defensive"}}}
        plan = self.run_home(units([(1, BACK)]), World({FOE: 1}), state, pview=pview)[1]
        self.assertEqual((plan[0]["army_group_id"], "army_id" in plan[0]), (8, False))
        self.assertIn(plan[0]["leader_id"], [l["leader_id"] for l in BASE["world"]["leaders"][:3]])

    def test_on_the_first_beat_the_group_has_only_a_name(self):
        planned = [{"type": "create_army_group", "ref": "G1", "leader_id": 70, "army_ids": ["@A1"]},
                   {"type": "create_army_group", "ref": "G2", "leader_id": 80, "army_ids": ["@A2"]}]
        state = {"by_leader": {"70": {"role": "offensive"}, "80": {"role": "defensive"}}}
        plan = self.run_home(units([(1, BACK)]), World({FOE: 1}), state, pview={"armies": []}, planned=planned)[1]
        self.assertEqual(plan[0]["army_group_id"], "@G2")
        self.assertEqual(po.resolve_refs(plan[0], {"G2": 8}), (dict(plan[0], army_group_id=8), []))
        self.assertEqual(po.resolve_refs(plan[0], {"G2": None})[0]["army_group_id"], None)  # an army without a group will do

    def test_the_second_guard_joins_and_the_last_ones_go_back_onto_the_plan(self):
        doc = units([(1, DOOR), (2, BACK), (3, FAR)])
        doc["world"]["own_units"][0]["formation"]["army_id"] = 9
        fronts = [{"plan_id": 4, "front_provinces": 5, "divisions_on_plan": 2, "offensive_lines": []}]
        pview = {"armies": [{"army_id": 1, "leader_id": 11, "fronts": fronts}, {"army_id": 9, "leader_id": None, "fronts": []}],
                 "army_groups": [], "unassigned_leaders": []}
        long_ago = (START - timedelta(hours=100)).isoformat()
        state = {"guards": {"members": [1], "at": {"1": [DOOR, long_ago]}}, "by_leader": {"11": {"role": "offensive", "enemy": "POL"}}}
        self.assertEqual(doctrine.guard_army(doc, state), 9)
        table = doctrine.formation_table(doc, pview, state)
        self.assertEqual((table[9]["role"], doctrine.plan_holder(table[9], table), table[1]["role"]), ("guard", False, "offensive"))
        plan = self.run_home(doc, World(), state, pview=pview)[1]
        self.assertEqual([(p["type"], p["unit_ids"], p["army_id"], p["plan_id"]) for p in plan], [("transfer", [1], 1, 4)])

    def test_the_guard_army_gets_no_front(self):
        doc = units([(1, DOOR), (2, BACK), (3, FAR)])
        doc["world"]["own_units"][0]["formation"]["army_id"] = 9
        pview = {"armies": [{"army_id": 1, "leader_id": 11, "fronts": []}, {"army_id": 9, "leader_id": 12, "fronts": []}],
                 "army_groups": [], "unassigned_leaders": [], "commanders": [{"leader_id": 12, "learnable_traits": ["trickster"]}]}
        state = {"guards": {"members": [1], "at": {}}, "by_leader": {"11": {"role": "offensive", "enemy": "POL"}},
                 "targets": {}, "events": [], "last": START.isoformat(), "progress": {}}
        plan = doctrine.routine(doc, pview, World({FOE: 1}), state, {}, [])
        self.assertEqual([p["army_id"] for p in plan if p["type"] == "front_line"], [1])
        self.assertFalse([p for p in plan if p["type"] == "learn_trait"])


if __name__ == "__main__":
    unittest.main()
