#!/usr/bin/env python3
"""Offline tests for parts of doctrine.py. No game."""
from __future__ import annotations

import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "calling"), str(ROOT / "scripts")]

import doctrine  # noqa: E402
import orbat  # noqa: E402
import plan_orders  # noqa: E402
import staff  # noqa: E402
import world_live  # noqa: E402


class GameTimeTest(unittest.TestCase):
    def test_the_last_hour_of_a_day_is_midnight_of_the_next(self):
        def at(day, hour):
            return doctrine.game_time({"meta": {"game_time": {"year": 1939, "month": 8, "day": day, "hour": hour}}})
        self.assertEqual(at(31, 24), datetime(1939, 9, 1))
        self.assertEqual(at(31, 23), datetime(1939, 8, 31, 23))
        self.assertIsNone(doctrine.game_time({}))


class RunStateTest(unittest.TestCase):
    """What is remembered belongs to one run of one campaign."""

    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        p = mock.patch.object(doctrine, "STATE_FILE", Path(d.name) / "state.json")
        p.start()
        self.addCleanup(p.stop)

    def beat(self, tag, day, campaign="war one"):
        doc = {"meta": {"player_country": {"tag": tag}, "game_time": {"year": 1939, "month": 9, "day": day, "hour": 12}}}
        with mock.patch.dict(doctrine.cv.SCENARIO, {"name": campaign}):
            st = doctrine.load_state(doc)
            new = bool(st.get("new_run"))
            st["by_leader"]["7"] = {"role": "offensive"}
            doctrine.save_state(st)
        return new

    def test_a_later_save_of_the_same_war_goes_on(self):
        self.assertEqual([self.beat("AAA", 1), self.beat("AAA", 2), self.beat("AAA", 9)], [True, False, False])

    def test_an_earlier_date_another_country_or_another_campaign_begins_anew(self):
        self.beat("AAA", 5)
        self.assertTrue(self.beat("AAA", 4))
        self.beat("AAA", 5)
        self.assertTrue(self.beat("BBB", 9))
        self.assertTrue(self.beat("BBB", 10, "war two"))
        self.assertFalse(self.beat("BBB", 11, "war two"))


class AppointmentTest(unittest.TestCase):
    """Who cannot lead is not named again; that shows only once the clock has gone on."""

    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        p = mock.patch.object(plan_orders, "UNAVAILABLE_FILE", Path(d.name) / "unavailable.json")
        p.start()
        self.addCleanup(p.stop)

    def check(self, hour, at=None, led=None):
        """Leader 7 stands at army or group `at`; `led`: army or group -> leader."""
        return plan_orders._check_appointments({7: {"key": "seven", "assigned_group": at}, 8: {"key": "eight", "assigned_group": 5}},
                                               {5: None} if led is None else led, hour)

    def test_one_the_game_took_away_again_is_marked_the_next_beat(self):
        plan_orders._pend(7, 5, 100)
        self.assertEqual(self.check(100, 5, {5: 7}), set())  # the view is read again in the same beat: he still holds
        self.assertEqual(self.check(112), {"seven"})
        self.assertEqual(self.check(124), {"seven"})

    def test_one_who_holds_is_free_for_other_posts_later(self):
        plan_orders._pend(7, 5, 100)
        self.assertEqual(self.check(112, 5, {5: 7}), set())
        self.assertEqual(self.check(124), set())

    def test_the_army_that_has_no_leader_counts_though_he_still_points_at_it(self):
        plan_orders._pend(7, 5, 100)
        self.assertEqual(self.check(112, 5, {5: None}), {"seven"})

    def test_nothing_is_said_of_an_army_that_is_gone_another_game_or_one_who_gave_way(self):
        plan_orders._pend(7, 5, 100)
        self.assertEqual(self.check(112, None, {}), set())
        for hour in (99, 149):
            plan_orders._pend(7, 5, 100)
            self.assertEqual(self.check(hour), set())
            self.assertEqual(self.check(112), set())  # forgotten
        plan_orders._pend(7, 5, 100)
        plan_orders._pend(8, 5, 100)
        self.assertEqual(self.check(112, None, {5: 8}), set())

    def test_one_the_game_refuses_is_marked_too(self):
        for stop, marked in (("ISVALID_FALSE", {"seven"}), ("NOT_PAUSED", set())):
            with mock.patch.object(orbat, "appoint", lambda *a, **k: {"ok": False, "stop": stop}):
                self.assertFalse(plan_orders._name(7, 5, True, 100))
            self.assertEqual(self.check(112), marked)
            plan_orders.UNAVAILABLE_FILE.unlink(missing_ok=True)


class TraitsTest(unittest.TestCase):
    def setUp(self):
        self.table = {7: {"id": 7, "leader_id": 1, "is_group": True, "role": "offensive", "unit_ids": []}}
        self.first, self.second = staff.trait_priority("field_marshal", "offensive", 0.0)[:2]
        self.pview = {"commanders": [{"leader_id": 1, "learnable_traits": [self.first, self.second]}]}

    def doc(self, day, refused=None):
        fb = {"last_plan_orders": [{"order": {"type": "learn_trait", "leader_id": 1, "trait": refused}, "ok": False,
                                    "stop": "ISVALID_FALSE"}]} if refused else {}
        return {"meta": {"game_time": {"year": 1939, "month": 9, "day": day, "hour": 12}}, "feedback": fb,
                "world": {"own_units": []}}

    def pick(self, state, *args):
        return [o["trait"] for o in doctrine._traits(self.doc(*args), self.pview, self.table, state)]

    def test_a_refused_trait_waits_and_the_next_one_is_tried(self):
        state = {}
        self.assertEqual(self.pick(state, 1), [self.first])
        self.assertEqual(self.pick(state, 2, self.first), [self.second])
        self.assertEqual(self.pick(state, 3, self.second), [])
        self.assertEqual(self.pick(state, 2 + doctrine.TRAIT_RETRY_H // 24), [self.first])

    def test_command_power_is_not_spent_on_what_does_nothing(self):
        for trait in ("fortress_buster", "combined_arms_expert", "fast_planner", "thorough_planner"):
            for rank in ("field_marshal", "general"):
                for armor in (0.0, 0.5):
                    self.assertNotIn(trait, staff.trait_priority(rank, "offensive", armor))

    def test_those_who_defend_learn_only_once_they_fight(self):
        self.table[7].update(role="defensive", unit_ids=[5, 6])
        first = staff.trait_priority("field_marshal", "defensive", 0.0)[0]
        self.pview["commanders"][0]["learnable_traits"] = [first]
        doc = self.doc(1)
        self.assertEqual(doctrine._traits(doc, self.pview, self.table, {}), [])
        doc["world"]["combats"] = [{"province_id": 1, "attacker_unit_ids": [900], "defender_unit_ids": [6]}]
        self.assertEqual([o["trait"] for o in doctrine._traits(doc, self.pview, self.table, {})], [first])


class OpeningTest(unittest.TestCase):
    """The first orders of a war against two countries: one with a long front and strips of ground
    elsewhere, one with a short front."""

    def setUp(self):
        self.war(strips=4)

    def war(self, strips):
        size = {"AAA/0": 30, **{f"AAA/{k + 1}": 3 for k in range(strips)}, "BBB/0": 4}
        secs, self.at, units = [], {}, []
        for k, (key, n) in enumerate(size.items()):
            secs.append({"key": key, "enemy": key[:3], "region": k, "role": "offensive", "provinces": list(range(100 * k, 100 * k + n)),
                         "centre": (0.0, 0.0), "axis": (1.0, 0.0), "at_war": True, "divisions_now": n})
            self.at[key] = list(range(1000 * k + 1, 1000 * k + 1 + n))
            units += [{"unit_id": i, "province_id": None, "organization": 60, "strength": {"current": 200.0, "max": 200.0},
                       "template": {"battalions": [{"type": "infantry", "count": 8}]}} for i in self.at[key]]
        self.doc = {"world": {"own_units": units, "leaders": [{"leader_id": i, "skill": 3} for i in range(1, 12)]},
                    "_ext": {"enemy_border": [{"province_id": 9, "controller": {"tag": "AAA"}}, {"province_id": 8, "controller": {"tag": "BBB"}}]}}
        self.pview = {"unassigned_leaders": [{"leader_id": i, "rank": "field_marshal" if i < 4 else "general"} for i in range(1, 12)]}
        self.army = {"AAA": 40, "BBB": 8}                       # divisions of the enemies
        self.bars = {9: [(100.0, 60.0)] * 10, 8: [(200.0, 60.0)] * 4}  # those next to our ground: 4 and 8 battalions
        for name, value in (("sections", lambda doc: secs), ("assign_to_sections", lambda doc, ids, s: self.at),
                            ("deep_target", lambda doc, front, tag, world: {"target": {"AAA": 71, "BBB": 72}[tag], "capital": 70})):
            p = mock.patch.object(staff, name, value)
            p.start()
            self.addCleanup(p.stop)

    def orders(self):
        world = mock.Mock(division_count=self.army.get, bars_in=lambda tag, at: {p: self.bars[p] for p in at})
        self.state, self.notes = {"by_leader": {}, "targets": {}, "events": [], "last": "x"}, []
        return doctrine.opening(self.doc, self.pview, world, self.state, self.notes)

    def groups_and_fronts(self, rows):
        groups = {o["ref"]: o["army_ids"] for o in rows if o["type"] == "create_army_group"}
        fronts = {o["army_id"]: o["enemy"] for o in rows if o["type"] == "front_line"}
        size = {"@" + o["ref"]: len(o["unit_ids"]) for o in rows if o["type"] == "create_army"}
        return groups, fronts, size

    def test_a_group_of_one_army_joins_another(self):
        rows = self.orders()
        groups, fronts, size = self.groups_and_fronts(rows)
        self.assertEqual({k: len(v) for k, v in groups.items()}, {"G1": 5, "G3": 2})  # 7 armies, two marshals
        self.assertEqual({a for a, n in size.items() if n == 3}, {a for a in fronts if a.startswith("@A")})  # the strips
        self.assertEqual((fronts["@G1"], fronts["@G3"]), ("AAA", "BBB"))
        self.assertFalse([o for o in rows if o["type"] == "promote"])

    def test_a_group_with_no_army_on_the_main_front_has_no_plan(self):
        self.war(strips=7)
        rows = self.orders()
        groups, fronts, size = self.groups_and_fronts(rows)
        self.assertEqual({k: len(v) for k, v in groups.items()}, {"G1": 5, "G2": 5})  # the one against BBB joined the strips
        for kind in ("front_line", "offensive_line", "execution_type", "execute"):
            self.assertNotIn("@G2", {o["army_id"] for o in rows if o["type"] == kind})
        self.assertEqual({fronts[a] for a in groups["G2"]}, {"AAA", "BBB"})  # each its own, against its own enemy

    def test_every_army_aims_at_its_own_enemy(self):
        rows = self.orders()
        arrows = {o["army_id"]: o["path"] for o in rows if o["type"] == "offensive_line"}
        self.assertEqual(arrows["@G1"], [71])
        self.assertEqual(arrows["@G3"], [72])  # led against the second enemy, with a strip of the first in it
        self.assertEqual({tuple(v) for k, v in arrows.items() if k.startswith("@A")}, {(71,)})

    def test_the_ratio_counts_all_divisions_facing_an_enemy_and_what_his_are_worth(self):
        rows = self.orders()
        ratio = {n["force_ratio"]["enemy"]: n["force_ratio"]["ratio"] for n in self.notes if "force_ratio" in n}
        self.assertEqual(ratio, {"AAA": round(42 * 8 / (40 * 4), 2), "BBB": round(4 * 8 / (8 * 8), 2)})
        on = {o["army_id"] for o in rows if o["type"] == "execute"}
        self.assertIn("@G1", on)
        self.assertNotIn("@G3", on)  # half as strong as the second enemy: no offensive there
        self.assertEqual(len(on), 5)  # the main front and the four strips

    def test_nobody_seen_yet_they_count_as_ours(self):
        self.bars = {9: [], 8: []}
        self.orders()
        self.assertEqual([n["force_ratio"]["ratio"] for n in self.notes if "force_ratio" in n], [round(42 / 40, 2), 0.5])


class AlliesTest(unittest.TestCase):
    """Two enemies on one side: the divisions of the first hold the ground of the second."""

    def setUp(self):
        self.world = world_live.LiveWorld.__new__(world_live.LiveWorld)
        self.world._enemies = ["AAA", "BBB"]
        self.world._bars_of = {"AAA": [(1, 100.0, 50.0), (8, 100.0, 40.0), (8, 100.0, 30.0), (9, 100.0, 20.0)],  # province, hit points, org
                               "BBB": [(77, 150.0, 60.0)]}
        self.world.division_count = {"AAA": 40, "BBB": 1}.get
        ours = {"unit_id": 1, "province_id": 5, "organization": 60, "strength": {"current": 200.0, "max": 200.0},
                "template": {"battalions": [{"type": "infantry", "count": 8}]}}
        self.doc = {"world": {"own_units": [ours], "visible_units": [{"unit_id": 5, "owner": {"tag": "AAA"}, "province_id": 8}]},
                    "_ext": {"enemy_border": [{"province_id": p, "controller": {"tag": t}} for p, t in ((1, "AAA"), (8, "BBB"), (9, "BBB"), (10, "BBB"))]}}

    def test_ground_held_by_an_ally_is_not_empty(self):
        self.assertEqual(doctrine.front_seen(self.doc, self.world, "BBB"), {8: 2, 9: 1})
        self.assertEqual(doctrine.front_seen(self.doc, self.world, "AAA"), {1: 1})
        self.assertEqual(doctrine.all_seen(self.doc, self.world), {1: 1, 8: 2, 9: 1})
        self.assertEqual(doctrine.front_org(self.doc, self.world, "BBB"), {8: 70.0, 9: 20.0})

    def test_without_the_live_reader_those_in_battle_are_known(self):
        self.assertEqual(doctrine.front_seen(self.doc, None, "BBB"), {8: 1})
        self.assertEqual(doctrine.front_seen(self.doc, None, "AAA"), {})

    def test_they_count_in_the_force_ratio(self):
        weak, strong = (staff.force_ratio(self.doc, t, [1], self.world) for t in ("BBB", "AAA"))
        self.assertEqual((weak["enemy_divisions"], weak["enemy_seen"]), (4, 3))  # his own one and three guests
        self.assertEqual((strong["enemy_divisions"], strong["enemy_seen"]), (40, 1))

    def test_who_is_at_war_with_us_is_read_in_one_go(self):
        memory = {100 + 0xF88: 0x20000, 0x20008: 0x30000, 0x30000: 0, 0x30008: 0x40000, 0x30010: 0x50000, 0x30018: 0x60000,
                  0x402E8: 0x70000, 0x502E8: 0, 0x602E8: 0x80000, 0x70049: 0, 0x80049: 1}  # a war, none, one that is over
        read = lambda a, n: b"".join((memory[a + k] if n > 1 else memory[a]).to_bytes(min(n, 8), "little") for k in range(0, n, 8))
        world = world_live.LiveWorld(mock.Mock(country=100, countries=lambda: [0] * 4, tag="WXYZ".__getitem__, p=mock.Mock(read=read)))
        self.assertEqual(world.enemies(), ["X"])


class ModeTest(unittest.TestCase):
    def test_the_plans_rush_with_a_clear_lead_and_are_careful_without(self):
        self.assertEqual([staff.execution_mode(r) for r in (None, 1.6, 1.4, 0.9)], ["balanced", "rush", "careful", "careful"])

    def test_nobody_rushes_against_a_fortified_line(self):
        self.assertEqual([staff.execution_mode(3.0, f) for f in ([10] * 7, [5, 0], [4, 4], [5, 0, 0], [])],
                         ["careful", "careful", "rush", "rush", "rush"])
        doc = {"_ext": {"enemy_border": [{"province_id": 1, "controller": {"tag": "AAA"}, "fort_level": 7},
                                         {"province_id": 2, "controller": {"tag": "AAA"}}, {"province_id": 3, "controller": {"tag": "BBB"}}]}}
        self.assertEqual(doctrine._forts(doc, "AAA"), [7, 0])


class FrontTest(unittest.TestCase):
    """Where a front can be drawn, and against whom an army turns when its enemy is out of reach."""

    def test_the_part_of_a_common_front_that_faces_one_of_the_enemies(self):
        t, f = True, False
        self.assertEqual(orbat.facing([f, t, f, f, t, f, f, f, t]), [f, t, t, t, t, f, f, f, t])
        row = {"controllers": ["AAA"] * 6 + ["SUB"] * 2 + ["AAA"] * 2, "facing": [t] * 3 + [f] * 2 + [t] * 5}
        self.assertEqual(orbat.own_facing(row, "AAA"), (0, 30000))
        self.assertEqual(orbat.own_facing(dict(row, facing=None), "AAA"), (0, 60000))
        self.assertIsNone(orbat.own_facing(dict(row, facing=[f] * 6 + [t] * 2 + [f] * 2), "AAA"))  # on the subject's ground

    def test_a_border_on_foreign_ground_only_is_no_front(self):
        side = lambda p, foe, friend=None: {"province_id": p, "enemy_neighbors": [foe], "friendly_controller": friend}
        doc = {"_ext": {"own_border": [side(1, 11), side(2, 11, "SUB"), side(3, 12, "SUB")],
                        "enemy_border": [{"province_id": 11, "controller": {"tag": "BBB"}}, {"province_id": 12, "controller": {"tag": "CCC"}}]},
               "world": {"own_units": []}}
        self.assertEqual([(s["enemy"], s["own"]) for s in staff.sections(doc)], [("BBB", 1), ("CCC", 0)])
        self.assertEqual([s["enemy"] for s in staff.fronts(doc)], ["BBB"])
        doc["_ext"]["own_border"][0]["friendly_controller"] = "SUB"
        self.assertEqual([s["enemy"] for s in staff.fronts(doc)], ["BBB", "CCC"])  # sent abroad: better than none

    def test_an_army_whose_enemy_gave_up_turns_to_the_nearest(self):
        secs = [{"key": "BBB/0", "enemy": "BBB", "role": "offensive"}, {"key": "CCC/0", "enemy": "CCC", "role": "offensive"}]
        doc = {"world": {"own_units": [{"unit_id": i, "province_id": 5, "formation": {"army_id": 7}} for i in (1, 2)]}}
        state = {"by_leader": {"3": {"role": "offensive", "enemy": "DDD"}}}
        pview = {"armies": [{"army_id": 7, "leader_id": 3, "fronts": []}]}
        with mock.patch.object(staff, "fronts", lambda doc: secs), mock.patch.object(doctrine, "attack_targets", lambda doc: ["BBB", "CCC"]), \
                mock.patch.object(staff, "distance_to", lambda s, p: {"BBB/0": 9.0, "CCC/0": 2.0}[s["key"]]):
            self.assertEqual(doctrine.formation_table(doc, pview, state)[7]["enemy"], "CCC")
        self.assertEqual(state["by_leader"]["3"]["enemy"], "CCC")  # and stays with him


class NewArmyTest(unittest.TestCase):
    """Five free divisions stand at the border with BBB, two at that with AAA."""

    def test_free_divisions_attack_the_enemy_next_to_them(self):
        secs = [{"key": f"{t}/1", "enemy": t, "role": "offensive", "provinces": [p]} for t, p in (("AAA", 1), ("BBB", 9))]
        doc = {"world": {"own_units": [{"unit_id": i, "province_id": 9 if i < 5 else 1} for i in range(7)]}}
        with mock.patch.object(staff, "sections", return_value=secs), \
                mock.patch.object(staff, "distance_to", side_effect=lambda s, p: abs(s["provinces"][0] - p)), \
                mock.patch.object(doctrine, "attack_targets", return_value=["AAA", "BBB"]), \
                mock.patch.object(doctrine.cv, "border_sections", return_value=[]):
            made = doctrine._new_armies(doc, {}, {}, None, {"targets": {}, "by_leader": {}, "events": [], "last": None}, [])
        self.assertEqual((made[0]["unit_ids"], made[1]["enemy"]), ([0, 1, 2, 3, 4], "BBB"))


class SupplyTrucksTest(unittest.TestCase):
    """Armies 1 and 2 attack under group 7, army 3 holds a border under group 8."""

    def orders(self, trucks=50, supply=(1.0, 1.0, 1.0), level="low", role2="offensive"):
        units = [{"unit_id": 10 * a + i, "formation": {"army_id": a}, "supply": {"ratio": r}}
                 for a, r in zip((1, 2, 3), supply) for i in range(4)]
        doc = {"world": {"own_units": units, "shortages": {
            "equipment": [{"equipment_type": "motorized_equipment", "stockpile": trucks}] if trucks is not None else []}}}
        row = lambda i, role, ids, group=(): {"id": i, "is_group": bool(group), "role": role, "enemy": "XXX",
                                              "unit_ids": ids, "army_ids": list(group)}
        ids = lambda a: [10 * a + i for i in range(4)]
        table = {1: row(1, "offensive", ids(1)), 2: row(2, role2, ids(2)), 3: row(3, "defensive", ids(3)),
                 7: row(7, "offensive", ids(1) + ids(2), (1, 2)), 8: row(8, "defensive", ids(3), (3,))}
        pview = {"armies": [{"army_id": i, "supply_trucks": level} for i in (1, 2, 3)],
                 "army_groups": [{"army_id": i, "supply_trucks": level} for i in (7, 8)]}
        return [(o["army_id"], o["level"]) for o in doctrine._supply_trucks(doc, pview, table)]

    def test_the_attacking_armies_get_trucks_in_one_order(self):
        self.assertEqual(self.orders(), [(7, "high")])
        self.assertEqual(self.orders(trucks=None), [(7, "high")])  # the number is not shown

    def test_a_defending_army_gets_them_when_it_is_short_of_supply(self):
        self.assertEqual(self.orders(supply=(1.0, 1.0, 0.5)), [(7, "high"), (8, "high")])

    def test_a_group_with_an_army_that_needs_none_is_set_army_by_army(self):
        self.assertEqual(self.orders(role2="defensive"), [(1, "high")])

    def test_nothing_to_do_without_trucks_or_when_it_is_set(self):
        self.assertEqual(self.orders(trucks=0), [])
        self.assertEqual(self.orders(level="high"), [])
        self.assertEqual(self.orders(level=None), [])  # not readable: leave it alone


class OutnumberedTest(unittest.TestCase):
    def test_it_is_the_whole_army_that_counts(self):
        row = lambda ours, his: {"our_value": ours, "enemy_value": his, "ratio": round(ours / his, 2)}
        self.assertEqual(staff.outnumbered({"A": row(380.0, 990.0)}), ["A"])
        self.assertEqual(staff.outnumbered({"A": row(600.0, 500.0), "B": row(25.0, 45.0)}), [])   # one weak front of a strong side
        self.assertEqual(staff.outnumbered({"A": row(300.0, 900.0), "B": row(50.0, 40.0)}), ["A"])
        self.assertEqual(staff.outnumbered({"A": {"ratio": None}}), [])
        self.assertEqual((staff.far_outnumbered({"A": row(600.0, 1000.0)}), staff.far_outnumbered({"A": row(390.0, 1000.0)})), ([], ["A"]))


if __name__ == "__main__":
    unittest.main()
