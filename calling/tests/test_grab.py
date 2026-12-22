#!/usr/bin/env python3
"""Offline tests for grab.py (seizing empty victory points) and doctrine.front_seen on the opening
capture of the 1939 campaign (research/rules_fixtures/start_0814_capture.json), with a fake live
reader for the enemy divisions next to our ground. No game."""
from __future__ import annotations

import copy
import sys
import unittest
from datetime import timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "calling"), str(ROOT / "scripts")]

import decide_llm as dl  # noqa: E402
import decide_v0  # noqa: E402
import doctrine  # noqa: E402
import generalissimo_output as contract  # noqa: E402
import grab  # noqa: E402
import map_geometry as mg  # noqa: E402

FIX = ROOT / "research" / "rules_fixtures"
BASE = decide_v0.load_input(FIX / "start_0814_capture.json", None, True)
BORDER = [e["province_id"] for e in BASE["_ext"]["enemy_border"] if e["controller"]["tag"] == "POL"]


class FakeLive:
    """Enemy divisions per province, as world_live.LiveWorld.divisions_in answers."""

    def __init__(self, counts: dict[int, int]):
        self.counts = counts
        self.asked: set = set()

    def divisions_in(self, tag, provinces):
        self.asked |= set(provinces)
        return {p: self.counts[p] for p in provinces if self.counts.get(p)}

    def controller_tag(self, pid):
        return None


def fresh():
    doc = copy.deepcopy(BASE)
    doc["meta"]["allow_write"] = True
    return doc


def held_everywhere_but(*empty):
    """Every Polish border province holds a division except the given ones."""
    return FakeLive({p: 1 for p in BORDER if p not in empty})


def own_province(doc):
    return {u["unit_id"]: u["province_id"] for u in doc["world"]["own_units"]}


class GrabTest(unittest.TestCase):
    def test_an_empty_city_is_entered_by_one_division_next_to_it(self):
        doc = fresh()
        state: dict = {}
        rows = grab.grab_orders(doc, state, set(), held_everywhere_but(3295))
        self.assertEqual([r["target"] for r in rows], [3295])
        self.assertIn(own_province(doc)[rows[0]["unit_id"]], mg.land_neighbours(3295))
        self.assertIn("3295", state["grabs"])
        order = dl._to_contract(rows[0], 1)  # a valid order of the output contract
        self.assertEqual(contract.validate_output({"orders": [order], "alerts": [], "intents": []}, doc), [])

    def test_held_cities_are_left_to_the_battle_plan(self):
        self.assertEqual(grab.grab_orders(fresh(), {}, set(), held_everywhere_but()), [])

    def test_a_battle_or_a_division_fighting_us_keeps_the_division_home(self):
        doc = fresh()
        doc["world"].setdefault("combats", []).append(
            {"province_id": 3295, "attacker_unit_ids": [], "defender_unit_ids": []})
        self.assertEqual(grab.grab_orders(doc, {}, set(), held_everywhere_but(3295)), [])
        doc = fresh()
        doc["world"].setdefault("visible_units", []).append(
            {"unit_id": 999999, "province_id": 3295, "owner": {"tag": "POL"}})
        self.assertEqual(grab.grab_orders(doc, {}, set(), held_everywhere_but(3295)), [])

    def test_a_lone_home_division_stays_while_an_enemy_division_stands_next_to_it(self):
        # 362's only neighbour of ours (3380) holds one division; 3380 also faces 389, 3295, 3324;
        # 3380's neighbour 3351 holds two: without them nobody can take the lone one's place
        def without_3351():  # a new doc per call: the seen divisions are cached in the doc
            doc = fresh()
            doc["world"]["own_units"] = [u for u in doc["world"]["own_units"] if u["province_id"] != 3351]
            return doc
        self.assertEqual(grab.grab_orders(without_3351(), {}, set(), held_everywhere_but(362)), [])
        rows = grab.grab_orders(without_3351(), {}, set(), held_everywhere_but(362, 389, 3295, 3324))
        self.assertIn(362, [r["target"] for r in rows])

    def test_a_lone_home_division_goes_when_a_neighbour_steps_in_for_it(self):
        doc = fresh()
        rows = grab.grab_orders(doc, {}, set(), held_everywhere_but(362))
        where = own_province(doc)
        self.assertEqual([(r["type"], r["target"]) for r in rows], [("attack", 362), ("move", 3380)])
        self.assertEqual(where[rows[0]["unit_id"]], 3380)
        self.assertEqual(where[rows[1]["unit_id"]], 3351)
        for i, r in enumerate(rows, 1):
            self.assertEqual(contract.validate_output(
                {"orders": [dl._to_contract(r, i)], "alerts": [], "intents": []}, doc), [])

    def test_a_province_gives_one_division_per_beat_at_most_down_to_one(self):
        # 3351 holds two: it may give one to step in, never both
        doc = fresh()
        rows = grab.grab_orders(doc, {}, set(), held_everywhere_but(362, 3295))
        where = own_province(doc)
        from_3351 = [r for r in rows if where[r["unit_id"]] == 3351]
        self.assertLessEqual(len(from_3351), 1)

    def test_busy_divisions_are_not_used_twice(self):
        live = held_everywhere_but(3295, 279)
        rows = grab.grab_orders(fresh(), {}, set(), live)
        busy = {r["unit_id"] for r in rows}
        again = grab.grab_orders(fresh(), {}, set(busy), live)
        self.assertFalse(busy & {r["unit_id"] for r in again})

    def test_a_city_that_resists_is_left_to_the_plan_then_tried_again_a_week_later(self):
        doc = fresh()
        now = doctrine.game_time(doc)
        for hours, tried in ((24, True), (grab.GIVE_UP_H + 1, False), (grab.RETRY_H + 1, True)):
            st = {"grabs": {"3295": (now - timedelta(hours=hours)).isoformat()}}
            got = 3295 in [r["target"] for r in grab.grab_orders(fresh(), st, set(), held_everywhere_but(3295))]
            self.assertEqual(got, tried, f"{hours} h after the first try")

    def test_a_division_leaves_the_battle_for_a_lesser_province_to_take_an_empty_city(self):
        # rules run 4: a city stood empty for five days next to a division attacking a worthless province
        vp = {k["province_id"]: k.get("victory_points") or 0 for k in BASE["_ext"]["topology"]["key_targets"]}
        worthless = next(p for p in BORDER if not vp.get(p))
        richer = next(p for p, v in vp.items() if v > vp[3295])

        def rows(target, side):
            doc = fresh()
            near = [u for u, p in own_province(doc).items() if p in mg.land_neighbours(3295)]
            c = {"province_id": target, "attacker_unit_ids": [], "defender_unit_ids": []}
            c[side] = near
            doc["world"].setdefault("combats", []).append(c)
            return [r["target"] for r in grab.grab_orders(doc, {}, set(), held_everywhere_but(3295))]
        self.assertEqual(rows(worthless, "attacker_unit_ids"), [3295])
        self.assertEqual(rows(richer, "attacker_unit_ids"), [])
        self.assertEqual(rows(worthless, "defender_unit_ids"), [])

    def test_only_enemies_we_attack(self):
        doc = fresh()
        enemies = grab.offensive_enemies(doc)
        self.assertEqual(enemies, {"POL"})
        for r in grab.grab_orders(doc, {}, set(), held_everywhere_but(3295, 279)):
            tag = next(e["controller"]["tag"] for e in doc["_ext"]["enemy_border"] if e["province_id"] == r["target"])
            self.assertIn(tag, enemies)


class FrontSeenTest(unittest.TestCase):
    def test_live_stacks_next_to_our_ground_and_nothing_deeper(self):
        doc = fresh()
        deep = 3544  # a province far behind the border
        live = FakeLive({BORDER[0]: 2, BORDER[1]: 1, deep: 5})
        seen = doctrine.front_seen(doc, live, "POL")
        self.assertEqual(seen.get(BORDER[0]), 2)
        self.assertEqual(seen.get(BORDER[1]), 1)
        self.assertNotIn(deep, seen)
        self.assertTrue(live.asked <= set(BORDER))

    def test_without_a_live_reader_only_the_divisions_fighting_us(self):
        doc = fresh()
        doc["world"].setdefault("visible_units", []).append(
            {"unit_id": 999999, "province_id": BORDER[2], "owner": {"tag": "POL"}})
        self.assertEqual(doctrine.front_seen(doc, None, "POL"), {BORDER[2]: 1})


if __name__ == "__main__":
    unittest.main()
