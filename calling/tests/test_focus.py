#!/usr/bin/env python3
"""Offline tests for focus.py (concentrated attacks), the defended border's garrison
(staff.assign_to_sections) and the arrow that is given up when there are too many
(doctrine._spare_line), on the opening capture of the 1939 campaign with a fake live reader for
the enemy divisions next to our ground. No game."""
from __future__ import annotations

import copy
import sys
import unittest
from pathlib import Path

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
        self.assertAlmostEqual(f(0, 2, 1, "plains", 20), 1.0)       # across a river
        self.assertAlmostEqual(f(3, 5, 1, "plains", 20), 3.25)      # the dry ones stand first
        self.assertEqual(f(0, 0, 0, "plains", 20), 0.0)

    def test_a_province_with_an_enemy_stack_next_to_it_keeps_one_division(self):
        q = next(q for q in ring(TARGET) if dry(q, TARGET) and
                 any(n in BORDER and n != TARGET for n in mg.land_neighbours(q)))
        rows, _ = self.run_focus(stand(fresh(), {q: 3}), self.only(TARGET))
        self.assertEqual(len(rows), 2)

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
        counts[strong] = 1  # an attack that gets somewhere is not robbed
        rows, _ = self.run_focus(copy.deepcopy(doc), counts)
        self.assertEqual([r for r in rows if r["target"] == empty], [])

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

    def test_the_second_row_moves_up_behind_a_valuable_target(self):
        own = {p["province_id"] for p in BASE["world"]["provinces"]
               if (p.get("controller") or {}).get("index") == BASE["meta"]["player_country"]["index"]}
        behind = {t: [(n, q) for q in ring(t) if dry(q, t) for n in mg.land_neighbours(q) if n in own and n not in ring(t)
                      and not any(m in BORDER for m in mg.land_neighbours(n))] for t in BORDER}
        target = max((t for t in BORDER if behind[t]), key=worth)
        back, beside = behind[target][0]
        doc = stand(fresh(), {beside: 2, back: 8})
        rows, rep = self.run_focus(doc, self.only(target))
        moves = [r for r in rows if r["type"] == "move"]
        self.assertTrue(moves)
        self.assertTrue(all(r["target"] in ring(target) for r in moves))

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

    def test_empty_provinces_get_two_divisions_only_near_a_city(self):
        far = min(BORDER, key=worth)
        q = ring(far)[0]
        counts = self.only()
        counts.pop(far)
        rows, _ = self.run_focus(stand(fresh(), {q: 8}), counts)
        mine = [r for r in rows if r["target"] == far]
        self.assertEqual(len(mine), 2 if worth(far) >= focus.EMPTY_VALUE else 0)

    def test_orders_are_capped_and_no_division_gets_two(self):
        doc = fresh()
        for u in doc["world"]["own_units"]:
            u["organization"] = 70.0
        rows, _ = self.run_focus(doc, {p: 1 for p in BORDER})
        self.assertTrue(rows)
        self.assertLessEqual(len(rows), focus.MAX_ORDERS)
        self.assertEqual(len({r["unit_id"] for r in rows}), len(rows))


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


if __name__ == "__main__":
    unittest.main()
