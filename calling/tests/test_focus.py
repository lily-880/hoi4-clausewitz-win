#!/usr/bin/env python3
"""Offline tests for focus.py (concentrated attacks), the defended border's garrison
(staff.assign_to_sections) and the arrow that is given up when there are too many
(doctrine._spare_line), on the opening capture of the 1939 campaign with a fake live reader for
the enemy divisions next to our ground. No game."""
from __future__ import annotations

import copy
import json
import sys
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "calling"), str(ROOT / "scripts")]

import decide_llm as dl  # noqa: E402
import decide_v0  # noqa: E402
import doctrine  # noqa: E402
import focus  # noqa: E402
import generalissimo_output as contract  # noqa: E402
import map_geometry as mg  # noqa: E402
import staff  # noqa: E402

FIX = ROOT / "research" / "rules_fixtures"
BASE = decide_v0.load_input(FIX / "start_0814_capture.json", None, True)
BORDER = [e["province_id"] for e in BASE["_ext"]["enemy_border"] if e["controller"]["tag"] == "POL"]


class FakeLive:
    def __init__(self, counts: dict[int, int]):
        self.counts = counts

    def divisions_in(self, tag, provinces):
        return {p: self.counts[p] for p in provinces if self.counts.get(p)}

    def controller_tag(self, pid):
        return None


def fresh():
    doc = copy.deepcopy(BASE)
    doc["meta"]["allow_write"] = True
    return doc


def stand(doc, at: dict[int, int]):
    """Our divisions: `at` = province -> how many, all fit; everyone else is taken off the map."""
    pool = [u for u in doc["world"]["own_units"]]
    doc["world"]["own_units"] = []
    for prov, n in at.items():
        for _ in range(n):
            u = pool.pop()
            u.update(province_id=prov, organization=70.0)
            u.pop("order", None)
            doc["world"]["own_units"].append(u)
    return doc


def ring(target):
    """Our border provinces next to an enemy province."""
    own = {b["province_id"] for b in BASE["_ext"]["own_border"]}
    return [q for q in mg.land_neighbours(target) if q in own]


CITIES = [(k["province_id"], float(k.get("surrender_gain_pct") or 0)) for k in staff.key_targets(BASE, "POL")]
RIVER = {p["province_id"]: p.get("has_river_crossing") or {} for p in BASE["world"]["provinces"]}


def dry(q, target):
    return not RIVER.get(q, {}).get(str(target))


def worth(p):
    return focus.value_of(p, CITIES, set())


# a valuable enemy province with two of ours next to it, neither across a river
TARGET = next(p for p in BORDER if worth(p) >= focus.CITY_VALUE and sum(dry(q, p) for q in ring(p)) >= 2)


class FocusTest(unittest.TestCase):
    def run_focus(self, doc, counts, busy=None, exclude=(), state=None):
        return focus.focus_orders(doc, {} if state is None else state, busy if busy is not None else set(),
                                  FakeLive(counts), exclude)

    def only(self, *targets, n=1):
        """Every enemy border province strongly held but the given ones."""
        return {p: (n if p in targets else 9) for p in BORDER}

    def test_one_direction_is_filled_to_the_combat_width_and_not_more(self):
        q = next(q for q in ring(TARGET) if dry(q, TARGET))
        doc = stand(fresh(), {q: 14})
        rows, rep = self.run_focus(doc, self.only(TARGET))
        mine = [r for r in rows if r["target"] == TARGET]
        room = focus.WIDTH[mg.terrain(TARGET)][0] / 18.0
        self.assertEqual({r["type"] for r in mine}, {"attack"})
        self.assertLessEqual(abs(len(mine) - room), 1.0)
        row = next(r for r in rep if r["target"] == TARGET)
        self.assertLess(row["days"][1], row["days"][0])
        orders = []
        for r in rows:  # every row is a valid order of the output contract
            orders.append(dl._to_contract(r, len(orders) + 1))
        self.assertEqual(contract.validate_output({"orders": orders, "alerts": [], "intents": []}, doc), [])

    def test_a_second_direction_makes_room_for_more(self):
        qs = [q for q in ring(TARGET) if dry(q, TARGET)][:2]
        one, _ = self.run_focus(stand(fresh(), {qs[0]: 14}), self.only(TARGET))
        two, _ = self.run_focus(stand(fresh(), {qs[0]: 14, qs[1]: 14}), self.only(TARGET))
        count = lambda rows: sum(1 for r in rows if r["target"] == TARGET)
        self.assertGreater(count(two), count(one))

    def test_strength_of_a_battle(self):
        f = focus.front_strength
        self.assertAlmostEqual(f(2, 0, 1, "plains", 20), 2.0)
        self.assertAlmostEqual(f(9, 0, 1, "plains", 20), 3.5)       # 70 wide
        self.assertAlmostEqual(f(9, 0, 3, "plains", 20), 7.0)       # 70 + 35 + 35
        self.assertAlmostEqual(f(0, 2, 1, "plains", 20), 2 * focus.RIVER["plains"])  # across a river
        self.assertLess(f(0, 2, 1, "urban", 20), f(0, 2, 1, "plains", 20))           # ... worse still into a city
        self.assertAlmostEqual(f(3, 5, 1, "plains", 20), 3 + 0.5 * focus.RIVER["plains"])  # the dry ones stand first
        self.assertEqual(f(0, 0, 0, "plains", 20), 0.0)
        self.assertAlmostEqual(f(2, 0, 1, "plains", 20, 2), 2 * 0.7)      # a fort of level 2 ...
        self.assertAlmostEqual(f(2, 0, 2, "plains", 20, 2), 2 * 0.85)     # ... attacked from two sides ...
        self.assertAlmostEqual(f(2, 0, 4, "plains", 20, 2), 2 * 0.85)     # ... the last level stays
        self.assertAlmostEqual(f(2, 0, 1, "plains", 20, 10), 2 * focus.FORT_LEFT)

    def test_a_strong_fort_is_left_alone(self):
        q = next(q for q in ring(TARGET) if dry(q, TARGET))
        doc = stand(fresh(), {q: 14})
        count = lambda: sum(1 for r in self.run_focus(copy.deepcopy(doc), self.only(TARGET))[0] if r["target"] == TARGET)
        self.assertGreater(count(), 0)
        next(e for e in doc["_ext"]["enemy_border"] if e["province_id"] == TARGET)["fort_level"] = 10
        self.assertEqual(count(), 0)

    def test_a_province_with_an_enemy_stack_next_to_it_keeps_one_division(self):
        q = next(q for q in ring(TARGET) if dry(q, TARGET) and
                 any(n in BORDER and n != TARGET for n in mg.land_neighbours(q)))
        # nobody in the target: whoever goes leaves q at once. For plain ground one stays, for this one nobody
        with mock.patch.object(focus, "EMPTY_VALUE", 1e9):
            rows, _ = self.run_focus(stand(fresh(), {q: 1}), self.only(TARGET, n=0))
        self.assertEqual(rows, [])
        rows, _ = self.run_focus(stand(fresh(), {q: 1}), self.only(TARGET, n=0))
        self.assertEqual([r["target"] for r in rows], [TARGET])
        # defended: those who attack it stand in q until it is won
        rows, _ = self.run_focus(stand(fresh(), {q: 3}), self.only(TARGET))
        self.assertEqual(len(rows), 3)
        # a province of our own country always keeps one, near the end as well, unlike the others
        for home_ground, end, n in ((True, False, 1), (True, True, 1), (False, True, 2)):
            doc = stand(fresh(), {q: 2})
            if end:
                doc["_ext"]["surrender"] = {"POL": {"progress_pct": 100.0 - focus.LAST_PUSH}}
            if home_ground:
                doc["_home"] = {"lost": {}, "border": [q], "ground": {}, "worth": {}}
            rows, _ = self.run_focus(doc, self.only(TARGET, n=0))
            self.assertEqual(len(rows), n)

    def test_a_tired_division_finishes_off_one_that_is_worse_off(self):
        q = next(q for q in ring(TARGET) if dry(q, TARGET))
        def attack(enemy_org, org):
            doc = stand(fresh(), {q: 1})
            doc["world"]["own_units"][0]["organization"] = org
            keep, doctrine.front_org = doctrine.front_org, lambda doc, world, tag: {TARGET: enemy_org}
            try:
                return any(r["target"] == TARGET for r in self.run_focus(doc, self.only(TARGET))[0])
            finally:
                doctrine.front_org = keep
        self.assertTrue(attack(5.0, focus.MIN_ORG - 10))
        self.assertFalse(attack(40.0, focus.MIN_ORG - 10))   # that takes too long for it
        self.assertFalse(attack(5.0, focus.TIRED_ORG - 5))   # it needs rest itself
        self.assertTrue(attack(5.0, focus.MIN_ORG + 10))

    def test_a_tired_division_adds_its_weight_where_we_outweigh_him(self):
        q = next(q for q in ring(TARGET) if dry(q, TARGET))
        def attack(fresh_ones, org):
            doc = stand(fresh(), {q: fresh_ones + 1})
            doc["world"]["own_units"][0]["organization"] = org
            tired = doc["world"]["own_units"][0]["unit_id"]
            return any(r["unit_id"] == tired for r in self.run_focus(doc, self.only(TARGET))[0] if r["target"] == TARGET)
        self.assertTrue(attack(3, focus.MIN_ORG - 10))
        self.assertFalse(attack(1, focus.MIN_ORG - 10))      # two against one: an even fight, it rests
        self.assertFalse(attack(3, focus.TIRED_ORG - 5))     # worn out

    def test_near_the_end_more_cities_count_than_just_enough_and_no_cut_does(self):
        def field(progress):
            doc = stand(fresh(), {q: 2 for p in BORDER[:12] for q in ring(p)[:1]})
            doc["_ext"]["surrender"]["POL"].update(progress_pct=progress, units_still_needed=None)
            return focus._Field(doc, {}, set(), FakeLive({p: 1 for p in BORDER}))
        gain = lambda f: sum(g for p, g, *_ in f.cities if p in f.finish)
        far, near = field(100 - focus.SURE_FROM - 1), field(100 - focus.SURE_FROM + 1)
        self.assertGreaterEqual(gain(far), focus.SURE_FROM + 1)
        self.assertGreaterEqual(gain(near), focus.FINISH_SURE * (focus.SURE_FROM - 1) - 1e-6)
        self.assertFalse(any(b.trap for b in field(100 - focus.LAST_PUSH + 1).battles.values()))

    def test_the_weaker_side_attacks_only_at_good_odds_and_all_at_once(self):
        q = next(q for q in ring(TARGET) if dry(q, TARGET))
        def attacks(n, state):
            rows, _ = self.run_focus(stand(fresh(), {q: n}), self.only(TARGET), state=state)
            return sum(r["type"] == "attack" and r["target"] == TARGET for r in rows)
        self.assertGreater(attacks(2, {}), 0)
        self.assertEqual(attacks(2, {"weaker": ["POL"]}), 0)       # two against one: we wear out as he does
        self.assertGreaterEqual(attacks(4, {"weaker": ["POL"]}), 3)
        self.assertGreater(attacks(2, {"weaker": ["FRA"]}), 0)     # another enemy
        self.assertEqual(attacks(4, {"weaker": ["POL"], "far_weaker": ["POL"]}), 0)

    def test_the_far_weaker_side_attacks_only_those_who_are_cut_off(self):
        q = next(q for q in ring(TARGET) if dry(q, TARGET))
        def attacks(cut_off):
            doc = stand(fresh(), {q: 5})
            doc["_ext"]["topology"]["enemy_pockets"] = [{"owner": "POL", "province_ids": [TARGET]}] if cut_off else []
            rows, _ = self.run_focus(doc, self.only(TARGET), state={"weaker": ["POL"], "far_weaker": ["POL"]})
            return sum(r["type"] == "attack" and r["target"] == TARGET for r in rows)
        self.assertEqual(attacks(False), 0)
        self.assertGreaterEqual(attacks(True), 3)

    def test_the_weaker_side_stops_attacks_that_take_nothing(self):
        q = next(q for q in ring(TARGET) if dry(q, TARGET))
        def attacks(state):
            return sum(r["type"] == "attack" and r["target"] == TARGET for r in self.run_focus(stand(fresh(), {q: 5}), self.only(TARGET), state=state)[0])
        nothing = {mg.terrain(TARGET): [3.0, 270.0]}
        self.assertGreaterEqual(attacks({"weaker": ["POL"]}), 3)
        self.assertEqual(attacks({"weaker": ["POL"], "pace": nothing}), 0)
        self.assertGreaterEqual(attacks({"weaker": ["POL"], "pace": {mg.terrain(TARGET): [3.0, 20.0]}}), 3)  # too early to say

    def test_the_weaker_side_breaks_off_an_attack_that_costs_far_more_than_it_takes(self):
        q = next(q for q in ring(TARGET) if dry(q, TARGET))
        def run(ours, his, state, fights=True):
            doc = stand(fresh(), {q: 5})
            doc["_ext"]["topology"]["enemy_pockets"] = [{"owner": "POL", "province_ids": [TARGET]}]   # cut off: worth an attack
            doc["_ext"]["combat_reserves"] = {"1": {"attacker": [], "defender": []}}
            us = [u["unit_id"] for u in doc["world"]["own_units"] if u["province_id"] == q][:4]
            if fights:
                doc["world"]["combats"] = [{"combat_id": 1, "province_id": TARGET, "attacker_unit_ids": us, "defender_unit_ids": [900001],
                                            "casualties": {"our_org_loss": ours, "enemy_org_loss": his}}]
            rows, _ = self.run_focus(doc, self.only(TARGET), state=state)
            return [r["type"] for r in rows if r["unit_id"] in us and (r["type"] == "cancel" or r.get("target") == TARGET)]
        weak = {"weaker": ["POL"], "far_weaker": ["POL"]}
        self.assertNotIn("cancel", run(10.0, 0.0, dict(weak)))                  # too early to say
        self.assertNotIn("cancel", run(40.0, 20.0, dict(weak)))                 # he pays as well
        state = dict(weak)
        self.assertIn("cancel", run(40.0, 2.0, state))
        self.assertEqual(list(state["vain"]), [str(TARGET)])
        self.assertNotIn("attack", run(0.0, 0.0, state, fights=False))          # and not again the next day
        self.assertIn("attack", run(0.0, 0.0, dict(weak), fights=False))
        run(40.0, 2.0, strong := {})
        self.assertFalse(strong.get("vain"))                                    # the stronger side can afford it

    def test_the_weaker_side_waits_until_all_are_there(self):
        q = next(q for q in ring(TARGET) if dry(q, TARGET))
        held = set(BORDER)
        back = next(n for n in mg.land_neighbours(q) if n not in held and n not in ring(TARGET)
                    and n in {p["province_id"] for p in BASE["world"]["provinces"]} and not held & set(mg.land_neighbours(n)))
        state = {"weaker": ["POL"]}
        rows, _ = self.run_focus(stand(fresh(), {q: 2, back: 3}), self.only(TARGET), state=state)
        self.assertEqual([r for r in rows if r["type"] == "attack" and r["target"] == TARGET], [])
        self.assertTrue(any(r["type"] == "move" for r in rows))    # the others come ...
        self.assertEqual(len(state["posts"]), 2)                   # ... and these two wait for them

    def test_defenders_attack_others_but_not_those_who_attack_them(self):
        q = next(q for q in ring(TARGET) if dry(q, TARGET))
        doc = stand(fresh(), {q: 8})
        ids = [u["unit_id"] for u in doc["world"]["own_units"]]
        doc["world"]["combats"] = [{"province_id": q, "attacker_unit_ids": [90001], "defender_unit_ids": ids}]
        other = next(p for p in BORDER if p != TARGET)
        for origin, n in ((other, True), (TARGET, False)):
            doc["world"]["visible_units"] = [{"unit_id": 90001, "province_id": origin, "organization": 40.0, "owner": {"tag": "POL"}}]
            rows, _ = self.run_focus(copy.deepcopy(doc), self.only(TARGET))
            self.assertEqual(any(r["target"] == TARGET for r in rows), n)

    def test_a_guard_attacks_from_its_post_but_does_not_leave_it(self):
        q = next(q for q in ring(TARGET) if dry(q, TARGET))
        doc = stand(fresh(), {q: 4})
        post = doc["world"]["own_units"][0]["unit_id"]
        state = lambda: {"guards": {"free": [post]}}
        busy = {post}  # as home.py leaves it
        rows, _ = focus.focus_orders(copy.deepcopy(doc), state(), busy, FakeLive(self.only(TARGET)))
        self.assertIn(post, [r["unit_id"] for r in rows])
        rows, _ = focus.focus_orders(copy.deepcopy(doc), state(), {post}, FakeLive(self.only(TARGET, n=0)))
        self.assertTrue(rows)
        self.assertNotIn(post, [r["unit_id"] for r in rows])
        rows, _ = focus.focus_orders(copy.deepcopy(doc), {}, {post}, FakeLive(self.only(TARGET)))
        self.assertNotIn(post, [r["unit_id"] for r in rows])  # busy with something else

    def test_an_attack_that_would_take_too_long_is_not_reinforced(self):
        q = next(q for q in ring(TARGET) if dry(q, TARGET))
        rows, _ = self.run_focus(stand(fresh(), {q: 14}), self.only(TARGET, n=9))
        self.assertEqual([r for r in rows if r["target"] == TARGET], [])

    def test_tired_divisions_defensive_armies_and_busy_ones_stay(self):
        q = next(q for q in ring(TARGET) if dry(q, TARGET))
        doc = stand(fresh(), {q: 9})
        ids = [u["unit_id"] for u in doc["world"]["own_units"]]
        for u in doc["world"]["own_units"][:3]:
            u["organization"] = 20.0
        rows, _ = self.run_focus(doc, self.only(TARGET), busy={ids[3]}, exclude={ids[4]})
        self.assertTrue(rows)
        self.assertFalse(set(ids[:5]) & {r["unit_id"] for r in rows})

    def test_a_division_whose_last_order_had_no_effect_waits_a_beat(self):
        q = next(q for q in ring(TARGET) if dry(q, TARGET))
        doc = stand(fresh(), {q: 3})
        ids = [u["unit_id"] for u in doc["world"]["own_units"]]
        doc["feedback"] = {"last_orders": [{"subject_ids": [ids[0]], "accepted": False, "error": "unconfirmed"},
                                           {"subject_ids": [ids[1]], "accepted": True}]}
        rows, _ = self.run_focus(doc, self.only(TARGET))
        self.assertNotIn(ids[0], {r["unit_id"] for r in rows})

    def test_divisions_already_attacking_count(self):
        q = next(q for q in ring(TARGET) if dry(q, TARGET))
        doc = stand(fresh(), {q: 14})
        ids = [u["unit_id"] for u in doc["world"]["own_units"]]
        free, _ = self.run_focus(copy.deepcopy(doc), self.only(TARGET))
        doc["world"]["combats"] = [{"province_id": TARGET, "attacker_unit_ids": ids[:2], "defender_unit_ids": [90001],
                                    "casualties": {"enemy_org_loss": 3.0}}]
        rows, _ = self.run_focus(doc, self.only(TARGET))
        mine = [r["unit_id"] for r in rows if r["target"] == TARGET]
        self.assertEqual(len(mine), sum(1 for r in free if r["target"] == TARGET) - 2)
        self.assertFalse(set(mine) & set(ids[:2]))

    def test_divisions_leave_a_hopeless_attack_for_an_empty_province(self):
        # an empty province worth something next to a province whose divisions all attack a strong stack
        q, empty, strong = next((q, a, b) for a in BORDER if worth(a) >= focus.EMPTY_VALUE for q in ring(a)
                                for b in BORDER if b != a and q in ring(b))
        doc = stand(fresh(), {q: 4})
        ids = [u["unit_id"] for u in doc["world"]["own_units"]]
        counts = {p: 9 for p in BORDER if p != empty}
        doc["world"]["combats"] = [{"province_id": strong, "attacker_unit_ids": ids, "defender_unit_ids": [90001],
                                    "casualties": {"enemy_org_loss": 1.0}}]
        rows, _ = self.run_focus(copy.deepcopy(doc), counts)
        self.assertEqual([r["target"] for r in rows], [empty] * focus.EMPTY_WANT)
        counts[strong] = 1  # one defender here, one there: no running to and fro
        counts[empty] = 1
        rows, _ = self.run_focus(copy.deepcopy(doc), counts)
        self.assertLessEqual(len(rows), 1)  # at most the one beyond the width

    def test_divisions_leave_a_strong_stack_for_a_weakly_held_province(self):
        q, weak, strong = next((q, a, b) for a in BORDER for q in ring(a) for b in BORDER
                               if b != a and q in ring(b) and dry(q, a) and dry(q, b) and worth(a) > 0.8 * worth(b) > 0.8)
        doc = stand(fresh(), {q: 4})
        ids = [u["unit_id"] for u in doc["world"]["own_units"]]
        doc["world"]["combats"] = [{"province_id": strong, "attacker_unit_ids": ids, "defender_unit_ids": [90001],
                                    "casualties": {"enemy_org_loss": 1.0}}]
        rows, rep = self.run_focus(doc, {**{p: 9 for p in BORDER}, strong: 3, weak: 1})  # 9.6 days against 4
        mine = [r for r in rows if r["target"] == weak]
        self.assertGreaterEqual(len(mine), 2)
        self.assertEqual(next(r for r in rep if r["target"] == weak)["swapped"], len(mine))

    def test_a_defence_does_not_hold_everybody(self):
        # rules run 4, 1939-09-07: 13 divisions next to a city with one defender, held by one attacker
        q = next(q for q in ring(TARGET) if dry(q, TARGET))
        doc = stand(fresh(), {q: 8})
        ids = [u["unit_id"] for u in doc["world"]["own_units"]]
        doc["world"]["combats"] = [{"province_id": q, "attacker_unit_ids": [90001], "defender_unit_ids": ids}]
        rows, _ = self.run_focus(copy.deepcopy(doc), self.only(TARGET))
        self.assertGreaterEqual(len([r for r in rows if r["target"] == TARGET]), 3)
        doc["world"]["combats"][0]["attacker_unit_ids"] = [90001, 90002, 90003, 90004, 90005]
        rows, _ = self.run_focus(copy.deepcopy(doc), self.only(TARGET))
        self.assertEqual(rows, [])  # five attackers: the defence needs all eight

    def test_nobody_is_sent_to_join_a_battle_that_is_nearly_won(self):
        q = next(q for q in ring(TARGET) if dry(q, TARGET))
        doc = stand(fresh(), {q: 8})
        ids = [u["unit_id"] for u in doc["world"]["own_units"]]
        doc["world"]["combats"] = [{"province_id": TARGET, "attacker_unit_ids": ids[:3], "defender_unit_ids": [90001],
                                    "casualties": {"enemy_org_loss": 30.0}}]
        doc["world"]["visible_units"] = [{"unit_id": 90001, "province_id": TARGET, "organization": 20.0,
                                          "owner": {"tag": "POL"}}]
        state = {"battles": {}}
        rows, _ = self.run_focus(copy.deepcopy(doc), self.only(TARGET), state=state)
        early = len([r for r in rows if r["target"] == TARGET])
        for u in doc["world"]["own_units"]:  # the same battle, fought by narrow divisions and nearly over
            u["template"] = {**(u.get("template") or {}), "combat_width": 10.0}
        doc["world"]["combats"][0]["attacker_unit_ids"] = ids[:5]
        doc["world"]["visible_units"][0]["organization"] = 5.0
        rows, _ = self.run_focus(copy.deepcopy(doc), self.only(TARGET))
        self.assertLess(5.0 / (min(focus.PACE.values()) * 5), focus.WON)
        self.assertEqual([r for r in rows if r["target"] == TARGET], [])
        self.assertGreaterEqual(early, 0)

    def test_the_measured_pace_corrects_the_estimate(self):
        q = next(q for q in ring(TARGET) if dry(q, TARGET))
        doc = stand(fresh(), {q: 14})
        ids = [u["unit_id"] for u in doc["world"]["own_units"]]
        doc["world"]["combats"] = [{"province_id": TARGET, "attacker_unit_ids": ids[:2], "defender_unit_ids": [90001],
                                    "casualties": {"enemy_org_loss": 3.0}}]
        state: dict = {}
        self.run_focus(copy.deepcopy(doc), self.only(TARGET), state=state)
        self.assertEqual(state["battles"][str(TARGET)]["pace"], 1.0)
        later = copy.deepcopy(doc)
        later["meta"]["game_time"]["day"] += 1
        later["world"]["combats"][0]["casualties"]["enemy_org_loss"] = 3.5  # half a point in a day: very slow
        self.run_focus(later, self.only(TARGET), state=state)
        self.assertLess(state["battles"][str(TARGET)]["pace"], 0.7)
        took, said = state["pace"][mg.terrain(TARGET)]  # ... and is remembered for the battles to come
        self.assertAlmostEqual(took, 0.5)
        self.assertGreater(said, 3.0)

    def test_the_pace_of_this_campaign_is_learnt_by_terrain(self):
        self.assertEqual(focus.usual_pace({}, "plains"), 1.0)
        learnt = {"mountain": [100.0, 300.0], "plains": [300.0, 300.0]}  # the Japanese in China
        self.assertLess(focus.usual_pace(learnt, "mountain"), 0.45)
        self.assertGreater(focus.usual_pace(learnt, "plains"), 0.9)
        self.assertTrue(0.6 < focus.usual_pace(learnt, "hills") < 0.8)  # nothing known of it: what all battles say
        self.assertEqual(focus.usual_pace({"urban": [0.0, 1e4]}, "urban"), focus.PACE_LIMITS[0])

    def test_no_attack_where_battles_are_known_to_take_too_long(self):
        q = next(q for q in ring(TARGET) if dry(q, TARGET))
        sent = lambda state: sum(1 for r in self.run_focus(stand(fresh(), {q: 2}), self.only(TARGET), state=state)[0] if r["target"] == TARGET)
        self.assertGreater(sent({}), 0)
        self.assertEqual(sent({"pace": {mg.terrain(TARGET): [30.0, 300.0]}}), 0)

    def test_the_second_row_moves_up_behind_a_valuable_target(self):
        own = {p["province_id"] for p in BASE["world"]["provinces"]
               if (p.get("controller") or {}).get("index") == BASE["meta"]["player_country"]["index"]}
        behind = {t: [(n, q) for q in ring(t) if dry(q, t) for n in mg.land_neighbours(q) if n in own and n not in ring(t)
                      and not any(m in BORDER for m in mg.land_neighbours(n))] for t in BORDER}
        target = max((t for t in BORDER if behind[t]), key=worth)
        back, beside = behind[target][0]
        doc = stand(fresh(), {beside: 2, back: 8})
        rows, rep = self.run_focus(doc, self.only(target))
        ways = [r["way"] for r in rows if len(r.get("way") or []) > 1]
        self.assertTrue(ways)  # those next to it attack already: the others go straight in
        self.assertTrue(all(w[-1] == target and w[-2] in ring(target) for w in ways))

    def test_ground_of_a_country_at_peace_with_the_enemy_is_no_base(self):
        q = next(q for q in ring(TARGET) if dry(q, TARGET))
        doc = stand(fresh(), {q: 14})
        row = next(b for b in doc["_ext"]["own_border"] if b["province_id"] == q)
        row["friendly_controller"] = "XXX"

        class Live(FakeLive):
            war = False

            def at_war(self, a, b):
                return self.war
        live = Live(self.only(TARGET))
        rows, _ = focus.focus_orders(copy.deepcopy(doc), {}, set(), live)
        self.assertEqual([r for r in rows if r["target"] == TARGET], [])
        live.war = True  # it joins the war: its ground is as good as ours
        rows, _ = focus.focus_orders(copy.deepcopy(doc), {}, set(), live)
        self.assertTrue([r for r in rows if r["target"] == TARGET])

    def test_a_beaten_stack_is_seen_to_be_weak(self):
        class Live(FakeLive):
            bar = 60.0

            def stacks_in(self, tag, provinces):
                return {p: [self.bar] * n for p, n in self.divisions_in(tag, provinces).items()}
        q = next(q for q in ring(TARGET) if dry(q, TARGET))
        doc, live, days = stand(fresh(), {q: 4}), Live(self.only(TARGET, n=2)), {}
        for bar in (60.0, 7.0):
            live.bar = bar
            f = focus._Field(copy.deepcopy(doc), {}, set(), live, ())
            self.assertAlmostEqual(f.battles[TARGET].org, 2 * bar)
            rows, rep = focus.focus_orders(copy.deepcopy(doc), {}, set(), live)
            days[bar] = next((r["days"][1] for r in rep if r["target"] == TARGET), 99.0)
        self.assertLess(days[7.0], 0.25 * days[60.0])
        # without that reader every defender counts as an average one
        f = focus._Field(copy.deepcopy(doc), {}, set(), FakeLive(self.only(TARGET, n=2)), ())
        self.assertAlmostEqual(f.battles[TARGET].org, 2 * focus.DEFENDER_ORG)

    def test_empty_provinces_get_two_divisions_only_near_a_city(self):
        far = min(BORDER, key=worth)
        q = ring(far)[0]
        counts = self.only()
        counts.pop(far)
        rows, _ = self.run_focus(stand(fresh(), {q: 8}), counts)
        mine = [r for r in rows if r["target"] == far]
        self.assertEqual(len(mine), 2 if worth(far) >= focus.EMPTY_VALUE else 1)

    def test_plain_empty_ground_is_taken_by_divisions_with_nothing_better_to_do(self):
        # Japan in China, 1939-08: 21 undefended provinces next to our divisions, beat after beat
        q, empty, held = next((q, a, b) for a in BORDER for q in ring(a) for b in BORDER if b != a and q in ring(b))
        doc = stand(fresh(), {q: 3})
        ids = [u["unit_id"] for u in doc["world"]["own_units"]]
        attack = lambda n: [{"province_id": held, "attacker_unit_ids": ids, "defender_unit_ids": list(range(90001, 90001 + n)),
                             "casualties": {"enemy_org_loss": 1.0}}]
        counts = {p: 9 for p in BORDER if p != empty}

        def went(d, c):
            with mock.patch.object(focus, "EMPTY_VALUE", 1e9):  # every province counts as plain ground
                return sum(r["target"] == empty for r in self.run_focus(copy.deepcopy(d), c)[0])
        self.assertEqual(went(doc, counts), 1)                      # idle: one of them
        doc["world"]["combats"] = attack(9)
        self.assertEqual(went(doc, counts), 1)                      # all in a hopeless battle: one leaves it
        doc["world"]["combats"] = attack(1)
        self.assertEqual(went(doc, {**counts, held: 1}), 0)         # a battle that gets somewhere is not left for it

    def test_a_tired_division_is_good_enough_for_an_empty_city(self):
        # rules run 5, 1939-09-05: 4.8 points missing, an empty city worth 2.6 with one division next to it, organisation 39
        q = next(q for q in ring(TARGET) if dry(q, TARGET))
        doc = EndgameTest.near_the_end(self, 4.0)
        stand(doc, {q: 2})
        for u in doc["world"]["own_units"]:
            u["organization"] = focus.MIN_ORG - 6.0
        rows, _ = self.run_focus(copy.deepcopy(doc), {p: 9 for p in BORDER if p != TARGET})
        self.assertEqual([(r["type"], r["target"]) for r in rows], [("attack", TARGET)] * 2)
        rows, _ = self.run_focus(copy.deepcopy(doc), self.only(TARGET))  # held: no attack with them
        self.assertEqual([r for r in rows if r["target"] == TARGET], [])

    def test_a_division_passing_by_takes_what_lies_next_to_it(self):
        # Japan run 5, 1939-09-06..15: two provinces short of a surrender, empty ones next to a division on its way elsewhere
        q = next(q for q in ring(TARGET) if dry(q, TARGET))
        doc = stand(fresh(), {q: 1})
        u, counts = doc["world"]["own_units"][0], {p: 9 for p in BORDER if p != TARGET}
        gone = lambda state=None: [(r["type"], r["target"]) for r in self.run_focus(copy.deepcopy(doc), counts, state=state)[0]]
        u["order"] = {"type": "unknown", "path_province_ids": [1, 2, 3, 4, 5][:focus.LONG_MARCH]}
        self.assertEqual(gone(), [("attack", TARGET)])
        self.assertEqual(gone({"reserve": {str(u["unit_id"]): [1, "1939-08-14T12:00:00"]}}), [])  # sent to another front
        u["order"]["type"] = "strategic_redeploy"
        self.assertEqual(gone(), [])

    def test_a_division_passing_by_is_not_called_elsewhere(self):
        own = {b["province_id"] for b in BASE["_ext"]["own_border"]} | {u["province_id"] for u in BASE["world"]["own_units"]}
        back = next(p for q in ring(TARGET) for p in mg.land_neighbours(q)
                    if p in own and TARGET not in mg.land_neighbours(p) and p not in BORDER)
        doc = EndgameTest.near_the_end(self, 4.0)
        stand(doc, {back: 6})
        counts = {p: 9 for p in BORDER if p != TARGET}
        self.assertTrue(self.run_focus(copy.deepcopy(doc), counts)[0])
        for u in doc["world"]["own_units"]:
            u["order"] = {"type": "unknown", "path_province_ids": [1, 2, 3, 4, 5]}
        self.assertEqual(self.run_focus(copy.deepcopy(doc), counts)[0], [])

    def test_who_has_to_stay_behind(self):
        # one of ours next to an empty province and to an enemy stack
        q, empty, other = next((q, a, b) for a in BORDER if worth(a) >= focus.EMPTY_VALUE for q in ring(a)
                               for b in BORDER if b != a and q in ring(b))
        doc = stand(fresh(), {q: 1})
        counts = {p: 9 for p in BORDER if p != empty}
        def gone(d, live):
            with mock.patch.object(focus, "EMPTY_VALUE", 1e9):           # plain ground, nothing to risk for
                return [r["target"] for r in focus.focus_orders(copy.deepcopy(d), {}, set(), live)[0]]
        self.assertEqual(gone(doc, FakeLive(counts)), [])                # a fresh stack could walk in
        beaten = FakeLive(counts)
        beaten.stacks_in = lambda tag, provs: {p: [5.0] * counts[p] for p in provs if counts.get(p)}
        self.assertEqual(gone(doc, beaten), [empty])                     # a beaten one could not
        doc["_ext"]["surrender"] = {"POL": {"progress_pct": 100.0 - focus.LAST_PUSH}}
        self.assertEqual(gone(doc, FakeLive(counts)), [empty])           # and near the end it does not matter
        doc["_ext"].pop("surrender")
        self.assertEqual([r["target"] for r in focus.focus_orders(copy.deepcopy(doc), {}, set(), FakeLive(counts))[0]],
                         [empty])                                        # nor for ground worth having

    def test_divisions_are_called_to_ground_of_ours_where_none_stand(self):
        # a city next to our ground, nobody of ours next to it, fresh divisions one province behind
        own = {b["province_id"] for b in BASE["_ext"]["own_border"]} | {u["province_id"] for u in BASE["world"]["own_units"]}
        back = next(p for q in ring(TARGET) for p in mg.land_neighbours(q)
                    if p in own and TARGET not in mg.land_neighbours(p) and p not in BORDER)
        doc = EndgameTest.near_the_end(self, 4.0)
        stand(doc, {back: 6})
        rows, rep = self.run_focus(doc, {p: 9 for p in BORDER if p != TARGET})
        # nobody defends it: one march over our ground and straight in
        self.assertEqual({(r["type"], r["target"], len(r["way"]), r["way"][-1]) for r in rows}, {("attack", TARGET, 2, TARGET)})
        self.assertGreaterEqual(next(r for r in rep if r["target"] == TARGET)["moving_up"], focus.EMPTY_WANT)

    def test_orders_are_capped_and_no_division_gets_two(self):
        doc = fresh()
        for u in doc["world"]["own_units"]:
            u["organization"] = 70.0
        rows, _ = self.run_focus(doc, {p: 1 for p in BORDER})
        self.assertTrue(rows)
        self.assertLessEqual(len(rows), focus.MAX_ORDERS)
        self.assertEqual(len({r["unit_id"] for r in rows}), len(rows))


class OperationTest(unittest.TestCase):
    """The cut of encircle.py steers the concentrated attacks."""
    LAND = set(json.loads((FIX / "start_0814_land.json").read_text(encoding="utf-8"))["POL"])

    class Live(FakeLive):
        land: set = set()

        def controller_tag(self, pid):
            return "POL" if pid in self.land else "GER"

        def division_count(self, tag):
            return sum(self.counts.values())

    def live(self, counts, taken=()):
        w = self.Live(counts)
        w.land = self.LAND - set(taken)
        return w

    def test_the_provinces_of_the_cut_count_more_and_the_plan_is_kept(self):
        doc, state = fresh(), {}
        counts = {p: 1 for p in BORDER}
        _, plain = focus.focus_orders(copy.deepcopy(doc), {}, set(), FakeLive(counts))
        _, rep = focus.focus_orders(copy.deepcopy(doc), state, set(), self.live(counts))
        op = state["operation"]
        self.assertGreaterEqual(op["trapped"], 3)
        self.assertTrue(set(op["cut"]) & set(BORDER))
        before = {r["target"]: r["value"] for r in plain}
        for r in rep:
            self.assertEqual(r["trap"] > 0, r["target"] in op["cut"])
            if r["target"] in before:
                self.assertGreaterEqual(r["value"], before[r["target"]])
        again = dict(state)
        focus.focus_orders(copy.deepcopy(doc), again, set(), self.live(counts))
        self.assertEqual(set(again["operation"]["cut"]), set(op["cut"]))

    def test_the_provinces_that_close_a_pocket_keep_their_divisions(self):
        doc = stand(fresh(), {q: 3 for q in ring(TARGET) if dry(q, TARGET)})
        qs = [q for q in ring(TARGET) if dry(q, TARGET)]
        counts = {p: (1 if p == TARGET else 0) for p in BORDER}
        state = {"cuts": [{"cut": [qs[0]], "pocket": sorted(self.LAND)}]}  # taken: a province of ours closes it
        rows, _ = focus.focus_orders(doc, state, set(), self.live(counts))
        at = {u["unit_id"]: u["province_id"] for u in doc["world"]["own_units"]}
        self.assertLessEqual(sum(1 for r in rows if at[r["unit_id"]] == qs[0]), 3 - focus.HOLD_MIN)

    def test_the_chain_does_not_hold_up_the_cut(self):
        # Japan run 3, 1939-08-16: the next province of the cut lay open for 20 days, our division next to it guarded the last
        q = next(q for q in ring(TARGET) if dry(q, TARGET) and any(n in BORDER and n != TARGET for n in mg.land_neighbours(q)))
        behind = next(p for p in sorted(self.LAND) if p not in BORDER)
        counts = {p: 9 for p in BORDER if p != TARGET}

        def go(n, cut, home_ground=False):
            doc = stand(fresh(), {q: n})
            if home_ground:
                doc["_home"] = {"lost": {}, "border": [q], "ground": {}, "worth": {}}
            op = {"cut": cut, "pocket": sorted(self.LAND - {TARGET, behind})[:20], "trapped": 9.0, "days": 3.0, "defenders": 0, "score": 1.0}
            state = {"cuts": [{"cut": [q, TARGET, behind], "pocket": op["pocket"]}]}
            with mock.patch.object(focus.encircle, "choose", return_value=op):
                return [r["target"] for r in focus.focus_orders(doc, state, set(), self.live(counts))[0]]
        self.assertEqual(go(1, [TARGET, behind]), [TARGET])         # the only one goes on
        self.assertEqual(go(2, [TARGET, behind]), [TARGET])         # of two one stays
        self.assertEqual(go(1, [TARGET, behind], True), [])         # not from ground of our own country
        self.assertEqual(go(1, [behind]), [])                       # and no other target takes it out of the chain


class CallUpTest(unittest.TestCase):
    """Divisions further back are called up to the province that matters."""
    LAND = set(json.loads((FIX / "start_0814_land.json").read_text(encoding="utf-8"))["POL"])

    class Live(FakeLive):
        def controller_tag(self, pid):  # our own ground as well as the front (the capture shows only that)
            return None if pid in CallUpTest.LAND else BASE["meta"]["player_country"]["tag"]

    def setUp(self):
        quiet = lambda n: n not in self.LAND and not any(m in self.LAND for m in mg.land_neighbours(n))
        # an empty province worth a city, one of ours next to it, another behind that, a third behind both
        self.target, self.ring, self.mid, self.far = next(
            (t, q, m, f) for t in sorted(BORDER, key=worth, reverse=True) for q in ring(t) if dry(q, t)
            for m in mg.land_neighbours(q) if quiet(m) for f in mg.land_neighbours(m)
            if quiet(f) and f != q and f not in mg.land_neighbours(q)
            and focus.home.WALK[False] * focus.MARCH_H[False] < mg.dist(q, m) + mg.dist(m, f) < focus.home.WALK[True] * focus.MARCH_H[True])
        self.assertGreaterEqual(worth(self.target), focus.CITY_VALUE)
        self.counts = {p: 9 for p in BORDER if p != self.target}

    def doc(self, fast):
        doc = fresh()
        kinds = {True: ("armor", "motorized"), False: ("infantry",)}[fast]
        there = [u for u in doc["world"]["own_units"] if focus.cv.unit_kind(u) in kinds][:5]
        for i, u in enumerate(there):
            u.update(province_id=self.ring if i == 0 else self.far, organization=70.0)
            u.pop("order", None)
        doc["world"]["own_units"] = there
        doc["_home"] = {"lost": {}, "border": [self.ring], "ground": {}, "worth": {}}  # the one next to the target has to stay
        return doc

    def test_infantry_comes_from_far_only_for_a_province_worth_it(self):
        rows, _ = focus.focus_orders(self.doc(False), {}, set(), self.Live(self.counts))
        self.assertEqual({r["target"] for r in rows if len(r["way"]) > 2}, {self.target})
        most = focus.MARCH_H_MAX
        try:
            focus.MARCH_H_MAX = 0.0  # as for a province of ordinary worth
            rows, _ = focus.focus_orders(self.doc(False), {}, set(), self.Live(self.counts))
        finally:
            focus.MARCH_H_MAX = most
        self.assertEqual(rows, [])

    def test_fast_divisions_come_from_two_provinces_back(self):
        state = {}
        rows, rep = focus.focus_orders(self.doc(True), state, set(), self.Live(self.counts))
        # nobody defends it: straight in, in one march
        self.assertEqual([(r["type"], r["target"], r["way"]) for r in rows],
                         [("attack", self.target, [self.mid, self.ring, self.target])] * focus.EMPTY_WANT)
        self.assertEqual(next(r for r in rep if r["target"] == self.target)["moving_up"], focus.EMPTY_WANT)
        self.assertEqual(state["sent"], {str(r["unit_id"]): [self.target, self.ring, self.target] for r in rows})

    def test_a_division_on_its_way_is_left_alone_and_counted(self):
        doc, state = self.doc(True), {}
        first, _ = focus.focus_orders(copy.deepcopy(doc), state, set(), self.Live(self.counts))
        gone = {r["unit_id"] for r in first}
        for u in doc["world"]["own_units"]:
            if u["unit_id"] in gone:
                u["order"] = {"path_province_ids": [self.mid, self.ring, self.target]}
        rows, _ = focus.focus_orders(copy.deepcopy(doc), state, set(), self.Live(self.counts))
        self.assertEqual(rows, [])  # they keep walking, nobody else is needed
        self.assertEqual({int(u) for u in state["sent"]}, gone)
        for u in doc["world"]["own_units"]:  # the last step: it counts among those going in
            if u["unit_id"] in gone:
                u.update(province_id=self.ring, order={"path_province_ids": [self.target]})
        rows, _ = focus.focus_orders(copy.deepcopy(doc), state, set(), self.Live(self.counts))
        self.assertEqual((rows, state["sent"]), ([], {}))

    def test_a_division_stopped_on_its_way_gets_the_rest_of_it(self):
        doc, state = self.doc(True), {}
        first, _ = focus.focus_orders(copy.deepcopy(doc), state, set(), self.Live(self.counts))
        gone = {r["unit_id"] for r in first}
        for u in doc["world"]["own_units"]:
            if u["unit_id"] in gone:
                u.update(province_id=self.mid, order={"path_province_ids": []})
        rows, _ = focus.focus_orders(copy.deepcopy(doc), state, set(), self.Live(self.counts))
        self.assertEqual({(r["unit_id"], tuple(r["way"])) for r in rows}, {(u, (self.ring, self.target)) for u in gone})

    def test_against_defenders_they_wait_next_to_it_until_they_are_enough(self):
        doc, state = self.doc(True), {}
        rows, _ = focus.focus_orders(copy.deepcopy(doc), state, set(), self.Live({**self.counts, self.target: 1}))
        there = [r for r in rows if r.get("way") and state["sent"][str(r["unit_id"])][2] == self.target]
        self.assertTrue(there)
        begun = any(r["target"] == self.target and not r.get("way") for r in rows)  # somebody next to it attacks already
        for r in there:
            end, x, _ = state["sent"][str(r["unit_id"])]
            self.assertEqual((r["type"], r["target"], r["way"][-1]), ("attack" if begun else "move", end, end))
            self.assertEqual(end, self.target if begun else x)
            self.assertIn(self.target, mg.land_neighbours(x))

    def test_who_arrives_first_waits_for_the_others(self):
        doc, state = self.doc(True), {}
        doc["world"]["own_units"][0]["organization"] = 5.0  # the one next to the target cannot begin
        live = self.Live({**self.counts, self.target: 1})
        focus.focus_orders(copy.deepcopy(doc), state, set(), live)
        called = [int(u) for u, (end, x, p) in state["sent"].items() if p == self.target]
        self.assertGreaterEqual(len(called), focus.FORCE)
        units = {u["unit_id"]: u for u in doc["world"]["own_units"]}
        for i, uid in enumerate(called):  # one is there and the battle plan wants it elsewhere; the others are still walking
            there = state["sent"][str(uid)][1]
            if i == 0:
                units[uid].update(province_id=there, order={"path_province_ids": [self.mid, 1, 2, 3, 4]})
            else:
                units[uid].update(province_id=self.mid, order={"path_province_ids": [there]})
        apart = copy.deepcopy(state)  # the others come to the same province, but for another target
        for uid in called[1:]:
            apart["sent"][str(uid)] = [there, there, -1]
        rows, _ = focus.focus_orders(copy.deepcopy(doc), apart, set(), self.Live({**self.counts, self.target: 9}))
        self.assertEqual([(r["type"], r["unit_id"]) for r in rows], [("cancel", called[0])])
        rows, _ = focus.focus_orders(copy.deepcopy(doc), state, set(), live)
        self.assertEqual([(r["type"], r["unit_id"]) for r in rows], [("cancel", called[0])])
        self.assertEqual({u: v[:2] for u, v in state["posts"].items()}, {str(called[0]): [there, self.target]})
        units[called[0]]["order"] = {}
        rows, _ = focus.focus_orders(copy.deepcopy(doc), state, set(), live)
        self.assertEqual((rows, list(state["posts"])), ([], [str(called[0])]))  # it stands: nothing to stop
        alone = copy.deepcopy(state)
        alone["sent"] = {}
        for uid in called[1:]:
            units[uid]["order"] = {}
            units[uid]["organization"] = 5.0
        units[called[0]]["order"] = {"path_province_ids": [self.mid, 1, 2, 3, 4]}
        rows, _ = focus.focus_orders(copy.deepcopy(doc), alone, set(), live)
        self.assertEqual((rows, alone["posts"]), ([], {}))  # nobody comes any more: it is as free as any other
        for uid in called[1:]:  # the others are there, wherever the plan wants them: they begin together
            units[uid].update(province_id=there, organization=70.0, order={"path_province_ids": [self.mid, 1, 2, 3, 4]})
        rows, _ = focus.focus_orders(copy.deepcopy(doc), state, set(), live)
        self.assertEqual({(r["type"], r["target"], r["unit_id"]) for r in rows}, {("attack", self.target, u) for u in called})
        self.assertEqual(state["posts"], {})

    def test_an_order_from_the_battle_plan_is_no_reason_to_leave_it_walking(self):
        doc = self.doc(True)
        for u in doc["world"]["own_units"][1:]:
            u["order"] = {"path_province_ids": [self.mid]}
        rows, _ = focus.focus_orders(doc, {}, set(), self.Live(self.counts))
        self.assertEqual(len(rows), focus.EMPTY_WANT)


def worth_of(gain):
    return focus.BASE_VALUE + gain


class EndgameTest(unittest.TestCase):
    def test_the_cities_that_complete_the_points_soonest(self):
        # hybrid run 1 at 94.9 %: 5.1 points missing, one city worth 4.3 and small ones next to us
        cities = [(1, 4.28, 4.0), (2, 0.92, 5.0), (3, 0.92, 5.5), (4, 2.6, 11.0), (5, 2.6, 14.0)]
        self.assertEqual(focus.finishing_cities(5.1, cities), {1, 2})
        self.assertEqual(focus.finishing_cities(4.0, cities), {1})
        self.assertEqual(focus.finishing_cities(20.0, cities), set())  # not all of them together
        # a quick small city the slower big one makes needless is dropped
        self.assertEqual(focus.finishing_cities(4.0, [(1, 1.0, 1.0), (2, 4.5, 3.0)]), {2})

    def near_the_end(self, need):
        q = next(q for q in ring(TARGET) if dry(q, TARGET))
        doc = stand(fresh(), {q: 14})
        doc["_ext"]["surrender"] = {"POL": {"progress_pct": 100.0 - need}}
        top = doc["_ext"]["topology"]
        top["key_targets"] = [{"province_id": TARGET, "victory_points": 5, "owner": "POL", "hops_from_our_land": 1,
                               "surrender_gain_pct": 4.3}]
        return doc

    def test_a_finishing_city_counts_more(self):
        live = FakeLive({p: (1 if p == TARGET else 9) for p in BORDER})
        _, far = focus.focus_orders(self.near_the_end(40.0), {}, set(), live)
        _, near = focus.focus_orders(self.near_the_end(4.0), {}, set(), live)
        a, b = (next(r for r in rep if r["target"] == TARGET) for rep in (far, near))
        self.assertFalse(a["finish"])
        self.assertTrue(b["finish"])
        self.assertGreater(b["value"], 2 * a["value"])

    def test_a_weak_city_counts_though_everyone_next_to_it_is_worn_out(self):
        # rules run 4: a city with one defender never entered the finishing set, because no fresh division
        # stood next to it; those a day's march behind can be called up
        q = next(q for q in ring(TARGET) if dry(q, TARGET))
        own = {b["province_id"] for b in BASE["_ext"]["own_border"]} | {u["province_id"] for u in BASE["world"]["own_units"]}
        back = next(p for p in mg.land_neighbours(q) if p in own and TARGET not in mg.land_neighbours(p))
        live = FakeLive({p: (1 if p == TARGET else 9) for p in BORDER})

        def days(behind):
            doc = self.near_the_end(4.0)
            stand(doc, {q: 1, **({back: behind} if behind else {})})
            next(u for u in doc["world"]["own_units"] if u["province_id"] == q)["organization"] = 15.0
            return next(r for r in focus.outlook(doc, {}, live) if r["province_id"] == TARGET)["days"]
        self.assertLess(days(8), focus.MAX_DAYS_CITY)
        self.assertGreater(days(0), days(8))

    def test_the_slowest_of_the_finishing_cities_counts_most(self):
        other = next(p for p in BORDER if p != TARGET and ring(p) and any(dry(q, p) for q in ring(p))
                     and not set(ring(p)) & set(ring(TARGET)))
        q = next(q for q in ring(TARGET) if dry(q, TARGET)); q2 = next(q for q in ring(other) if dry(q, other))
        doc = stand(fresh(), {q: 8, q2: 8})
        doc["_ext"]["surrender"] = {"POL": {"progress_pct": 94.0}}
        doc["_ext"]["topology"]["key_targets"] = [
            {"province_id": p, "victory_points": 5, "owner": "POL", "hops_from_our_land": 1, "surrender_gain_pct": 4.3}
            for p in (TARGET, other)]
        f = focus._Field(doc, {}, set(), FakeLive({p: {TARGET: 1, other: 3}.get(p, 9) for p in BORDER}), ())
        self.assertEqual(f.finish, {TARGET, other})
        quick, slow = f.battles[TARGET], f.battles[other]
        self.assertGreater(slow.value / worth_of(4.3), quick.value / worth_of(4.3))

    def test_the_commanders_main_effort_counts_more_while_it_lasts(self):
        live = FakeLive({p: (1 if p == TARGET else 9) for p in BORDER})
        value = lambda state: next(r for r in focus.focus_orders(self.near_the_end(40.0), state, set(), live)[1]
                                   if r["target"] == TARGET)["value"]
        plain = value({})
        self.assertGreater(value({"main_effort": {"target": TARGET, "until": "1939-09-30T00:00:00"}}), 1.5 * plain)
        self.assertEqual(value({"main_effort": {"target": TARGET, "until": "1939-08-01T00:00:00"}}), plain)

    def test_outlook_lists_the_cities_with_their_defence_and_the_days_they_take(self):
        live = FakeLive({p: (1 if p == TARGET else 9) for p in BORDER})
        doc = self.near_the_end(40.0)
        doc["_ext"]["topology"]["key_targets"].append({"province_id": 999999, "victory_points": 5, "owner": "POL",
                                                       "hops_from_our_land": 4, "surrender_gain_pct": 4.3})
        state = {}
        rows = {r["province_id"]: r for r in focus.outlook(doc, state, live)}
        self.assertTrue(rows[TARGET]["next_to_us"])
        self.assertEqual((rows[TARGET]["defenders"], rows[TARGET]["near"]), (1, 14))
        self.assertLess(rows[TARGET]["days"], focus.MAX_DAYS_CITY)
        self.assertEqual(rows[999999]["days"], 3 * focus.DAYS_PER_HOP + focus.DAYS_CITY)
        self.assertEqual(state, {})  # a look, not a move


class LastProvinceTest(unittest.TestCase):
    def test_one_province_missing_is_not_nothing(self):
        self.assertEqual(focus.missing({"progress_pct": 100.0, "units_still_needed": 1, "per_province_gain_pct": 0.529}), 0.529)
        self.assertEqual(focus.missing({"progress_pct": 88.0}), 12.0)
        self.assertEqual(focus.missing({}), 100.0)

    def test_any_ground_of_his_completes_it(self):
        q = next(q for q in ring(TARGET) if dry(q, TARGET))
        value = {}
        for left in (1, 3, 40):
            doc = stand(fresh(), {q: 6})
            doc["_ext"]["topology"]["key_targets"] = []
            doc["_ext"]["surrender"] = {"POL": {"progress_pct": 99.9, "units_still_needed": left, "per_province_gain_pct": 0.5}}
            f = focus._Field(doc, {}, set(), FakeLive({p: (1 if p == TARGET else 9) for p in BORDER}), ())
            self.assertEqual(len(f.finish), {1: 2, 3: 5}.get(left, 0))  # half as many again as are missing
            value[left] = f.battles[TARGET].value
            if left == 1:
                self.assertIn(TARGET, f.finish)  # the one taken soonest
        self.assertGreater(value[1], 5 * value[40])


class StallTest(unittest.TestCase):
    """An attack with one or two divisions that gets nowhere is broken off."""
    Q = next(q for q in ring(TARGET) if dry(q, TARGET))

    def beat(self, state, hours, org=60.0, attackers=1, idle=0, mode="careful"):
        doc = stand(fresh(), {self.Q: attackers + idle})
        ids = [u["unit_id"] for u in doc["world"]["own_units"]]
        for u in doc["world"]["own_units"][attackers:]:
            u["organization"] = 70.0 if idle > 1 else 20.0  # too tired to help
        doc["world"]["combats"] = [{"province_id": TARGET, "attacker_unit_ids": ids[:attackers], "defender_unit_ids": []}] if attackers else []
        at = datetime(1939, 8, 20, 12) + timedelta(hours=hours)
        doc["meta"]["game_time"] = {"year": at.year, "month": at.month, "day": at.day, "hour": at.hour}
        live = FakeLive({p: (1 if p == TARGET else 9) for p in BORDER})
        live.stacks_in = lambda tag, provs: {p: [org] * live.counts[p] for p in provs if live.counts.get(p)}
        state["modes"] = {"POL": mode}
        return [r for r in focus.focus_orders(doc, state, set(), live)[0] if r["type"] == "cancel" or r["target"] == TARGET], ids

    def run_for(self, days, org=lambda day: 60.0, **kw):
        state = {}
        for h in range(0, 24 * days + 1, 12):
            rows, ids = self.beat(state, h, org(h / 24), **kw)
            if rows:
                return h / 24, rows, ids, state
        return None, [], [], state

    def test_after_four_days_without_progress(self):
        day, rows, ids, state = self.run_for(8)
        self.assertEqual((day, [(r["type"], r["unit_id"]) for r in rows]), (focus.STALL_DAYS, [("cancel", ids[0])]))
        self.assertIsNotNone(dl._to_contract(rows[0], 1))
        # the plan sent it in again: no second order while the rest lasts
        self.assertEqual(self.beat(copy.deepcopy(state), 108)[0], [])
        # two rested divisions do not begin again at once, FORCE of them may, and after REST_DAYS two may
        self.assertEqual(self.beat(copy.deepcopy(state), 120, org=12.0, attackers=0, idle=2)[0], [])
        self.assertEqual(len(self.beat(copy.deepcopy(state), 120, org=12.0, attackers=0, idle=focus.FORCE)[0]), focus.FORCE)
        self.assertEqual(len(self.beat(copy.deepcopy(state), 240, org=12.0, attackers=0, idle=2)[0]), 2)

    def test_many_stop_as_well_against_far_more_than_they_can_wear_down(self):
        day, rows, ids, state = self.run_for(8, org=lambda day: 400.0 - 2 * day, attackers=focus.FORCE)
        self.assertEqual((day, {(r["type"], r["unit_id"]) for r in rows}),
                         (focus.STALL_DAYS, {("cancel", u) for u in ids[:focus.FORCE]}))
        self.assertIn("守军组织度还有 392", rows[0]["reason"])
        # as many again would get no further; once he is worn out they may
        again = dict(attackers=0, idle=focus.FORCE)
        self.assertEqual(self.beat(copy.deepcopy(state), 120, org=390.0, **again)[0], [])
        self.assertEqual(len(self.beat(copy.deepcopy(state), 120, org=12.0, **again)[0]), focus.FORCE)
        self.assertIsNone(self.run_for(6, org=lambda day: 400.0 - 2 * day, attackers=focus.FORCE, mode="rush")[0])

    def test_not_when_it_goes_on_well_or_enough_attack_or_the_plans_rush(self):
        self.assertIsNone(self.run_for(6, org=lambda day: 100.0 - 10 * day)[0])
        self.assertIsNone(self.run_for(6, attackers=focus.FORCE)[0])
        self.assertIsNone(self.run_for(6, mode="rush")[0])


class GarrisonTest(unittest.TestCase):
    def test_divisions_standing_on_a_defended_border_stay_there(self):
        doc = fresh()
        secs = staff.sections(doc)
        units = staff.own_divisions(doc)
        asg = staff.assign_to_sections(doc, list(units), secs)
        for s in secs:
            if s["role"] != "home_defense":
                continue
            here = {i for i, u in units.items() if u["province_id"] in s["provinces"] and not staff.is_armor(u)}
            self.assertEqual(len(asg[s["key"]]), staff.defense_need(s))
            self.assertGreaterEqual(len(here & set(asg[s["key"]])), min(len(here), staff.defense_need(s)))


class SpareLineTest(unittest.TestCase):
    def test_the_main_thrust_is_not_given_up(self):
        lines = [{"path": [1], "plan_id": 1, "no_progress_since": "1939-08-20"},
                 {"path": [2], "plan_id": 2, "no_progress_since": "1939-08-28"},
                 {"path": [3], "plan_id": 3}]
        self.assertEqual(doctrine._spare_line(lines, {"target": 1})["plan_id"], 2)
        self.assertEqual(doctrine._spare_line(lines[:1], {"target": 1})["plan_id"], 1)


class TogetherTest(unittest.TestCase):
    """Who comes to a battle that goes on only waits in its reserve: all begin anew in one hour."""
    run_focus, only = FocusTest.run_focus, FocusTest.only

    def siege(self, front: int, waiting: int, others: int = 0):
        q = next(q for q in ring(TARGET) if dry(q, TARGET))
        doc = stand(fresh(), {q: front + waiting + others})
        ids = [u["unit_id"] for u in doc["world"]["own_units"]]
        doc["world"]["combats"] = [{"combat_id": 7, "province_id": TARGET, "attacker_unit_ids": ids[:front + waiting],
                                    "defender_unit_ids": [90001], "casualties": {"enemy_org_loss": 3.0}}]
        doc["_ext"]["combat_reserves"] = {"7": {"attacker": ids[front:front + waiting], "defender": []}}
        return doc, ids

    def test_the_reserve_does_not_count_as_fighting(self):
        doc, _ = self.siege(1, 2)
        f = focus._Field(doc, {}, set(), FakeLive(self.only(TARGET)), ())
        b = f.battles[TARGET]
        self.assertEqual((b.fighting(), b.strength()), (focus.massed(1, 1), focus.massed(3, 1)))
        self.assertAlmostEqual(b.before, b.fighting())

    def test_his_divisions_in_front_share_what_they_parry(self):
        self.assertEqual(focus.massed(2, 1), 2)
        self.assertGreater(focus.massed(6, 1), 2 * focus.massed(3, 1))  # twice as many take more than twice as much
        self.assertEqual(focus.massed(6, 3), 6)
        doc, _ = self.siege(6, 0)
        doc["world"]["visible_units"] += [{"unit_id": u, "province_id": TARGET, "organization": 40.0} for u in (90002, 90003)]
        doc["world"]["combats"][0]["defender_unit_ids"] = [90001, 90002, 90003]
        doc["_ext"]["combat_reserves"]["7"]["defender"] = [90002, 90003]
        f = focus._Field(doc, {}, set(), FakeLive(self.only(TARGET, n=3)), ())
        self.assertEqual(f.battles[TARGET].facing, 1)
        self.assertGreater(f.battles[TARGET].fighting(), f.battles[TARGET].strength())  # begun anew all three stand in front

    def test_all_begin_anew_when_most_of_them_only_wait(self):
        doc, ids = self.siege(1, 3)
        state: dict = {"worn": {str(TARGET): [["1939-08-10T12:00:00", 60.0]]}}
        rows, _ = self.run_focus(doc, self.only(TARGET), state=state)
        group, = state["together"]
        self.assertEqual((group["target"], group["stop"], sorted(group["attack"])), (TARGET, sorted(ids), sorted(ids)))
        self.assertGreater(group["days"][0], group["days"][1])
        self.assertFalse([r for r in rows if r["target"] == TARGET])  # no order besides, it would end in the reserve
        self.assertNotIn(str(TARGET), state["worn"])

    def test_nobody_begins_anew_when_all_fight_or_nothing_is_known(self):
        for front, waiting in ((4, 0), (4, 0)):
            doc, _ = self.siege(front, waiting)
            state: dict = {}
            self.run_focus(doc, self.only(TARGET), state=state)
            self.assertEqual(state["together"], [])
        doc, _ = self.siege(1, 3)
        del doc["_ext"]["combat_reserves"]  # a capture from before this was read
        self.run_focus(doc, self.only(TARGET), state=state)
        self.assertEqual(state["together"], [])

    def test_divisions_that_would_join_the_battle_begin_it_anew_with_the_others(self):
        doc, ids = self.siege(1, 0, others=4)
        state: dict = {}
        rows, _ = self.run_focus(doc, self.only(TARGET), state=state)
        group, = state["together"]
        self.assertEqual(group["stop"], ids[:1])
        self.assertGreater(len(group["attack"]), 2)
        self.assertIn(ids[0], group["attack"])
        self.assertFalse([r for r in rows if r["type"] == "attack" and r["target"] == TARGET])

    def test_worn_out_ones_leave_the_battle_and_rest(self):
        doc, ids = self.siege(1, 3)
        doc["world"]["own_units"][0]["organization"] = 5.0
        state: dict = {}
        self.run_focus(doc, self.only(TARGET), state=state)
        group, = state["together"]
        self.assertIn(ids[0], group["stop"])
        self.assertNotIn(ids[0], group["attack"])

    def test_who_is_attacked_from_there_does_not_attack_it(self):
        doc, ids = self.siege(1, 3)
        q = doc["world"]["own_units"][0]["province_id"]
        doc["world"]["visible_units"].append({"unit_id": 90001, "province_id": TARGET, "organization": 30.0})
        doc["world"]["combats"].append({"combat_id": 8, "province_id": q, "attacker_unit_ids": [90001], "defender_unit_ids": ids[:1]})
        state: dict = {}
        self.run_focus(doc, self.only(TARGET), state=state)
        group, = state["together"]
        self.assertEqual((group["stop"], sorted(group["attack"])), (sorted(ids), sorted(ids[1:])))

    def test_a_battle_nearly_won_goes_on(self):
        doc, _ = self.siege(2, 2)
        with mock.patch.object(focus.doctrine, "front_org", lambda doc, world, tag: {TARGET: 4.0} if tag == "POL" else {}):
            state: dict = {}
            self.run_focus(doc, self.only(TARGET), state=state)
        self.assertEqual(state["together"], [])


if __name__ == "__main__":
    unittest.main()
