#!/usr/bin/env python3
"""Offline tests for reserve.py (divisions go to the fronts that are short of them), on a small made-up war with a
main front and a bridgehead overseas, and on the opening capture of the 1939 campaign. No game."""
from __future__ import annotations

import copy
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "calling"), str(ROOT / "scripts")]

import decide_v0  # noqa: E402
import doctrine  # noqa: E402
import reserve  # noqa: E402
import staff  # noqa: E402

# main front: provinces 1..4 of ours (land 0) against 11..14 of theirs with a division each;
# bridgehead: 21 and 22 (land 5) against 31..35, where nobody stands; 40 is at home, on no front's land
BESIDE = {1: [11], 2: [12], 3: [13], 4: [14], 21: [31, 32, 33], 22: [34, 35]}
SEEN = {11: 1, 12: 1, 13: 1, 14: 1}
LAND = {1: 0, 2: 0, 3: 0, 4: 0, 21: 5, 22: 5, 40: 9}
MAIN = {"key": "BBB/0", "enemy": "BBB", "role": "offensive", "region": 0, "provinces": [1, 2, 3, 4]}
SOUTH = {"key": "BBB/5", "enemy": "BBB", "role": "offensive", "region": 5, "provinces": [21, 22]}


class Live:
    def divisions_in(self, tag, provinces):
        return {}


def war(at: dict[int, int], day=14, supply=1.0):
    """Our divisions: province -> how many; those in 21 and 22 belong to army 2, the others to army 1."""
    rows, uid = [], 0
    for p, n in at.items():
        for _ in range(n):
            uid += 1
            rows.append({"unit_id": uid, "province_id": p, "organization": 60.0, "formation": {"army_id": 2 if LAND[p] == 5 else 1},
                         "supply": {"ratio": supply if LAND[p] == 5 else 1.0}})
    foes = [{"province_id": x, "controller": {"tag": "BBB"}} for xs in BESIDE.values() for x in xs]
    doc = {"meta": {"game_time": {"year": 1939, "month": 8, "day": day, "hour": 12}}, "world": {"own_units": rows},
           "_ext": {"enemy_border": foes, "own_border": [{"province_id": p, "enemy_neighbors": xs} for p, xs in BESIDE.items()]}}
    pview = {"armies": [{"army_id": 1, "leader_id": 7, "fronts": [{"plan_id": 5, "divisions_on_plan": 9}]},
                        {"army_id": 2, "leader_id": 8, "fronts": [{"plan_id": 6, "divisions_on_plan": 1}]}]}
    return doc, pview


def move(doc, to: dict[int, int]):
    """The next beat: `to` = division -> the province it stands in now."""
    for u in doc["world"]["own_units"]:
        u["province_id"] = to.get(u["unit_id"], u["province_id"])


class ReserveTest(unittest.TestCase):
    def setUp(self):
        for obj, name, value in ((staff, "fronts", lambda doc: [MAIN, SOUTH]), (staff, "own_region", lambda doc, p: LAND.get(p)),
                                 (staff, "distance_to", lambda s, p: 0.0 if p in s["provinces"] else 50.0),
                                 (staff, "is_armor", lambda u: False), (doctrine, "attack_targets", lambda doc: ["BBB"]),
                                 (doctrine, "front_seen", lambda doc, world, tag: SEEN)):
            p = mock.patch.object(obj, name, value)
            p.start()
            self.addCleanup(p.stop)

    def test_a_front_with_open_ground_gets_divisions_from_the_crowded_one(self):
        doc, pview = war({1: 3, 2: 3, 3: 3, 4: 3, 21: 1})
        state, busy = {}, set()
        out, rep = reserve.orders(doc, pview, state, busy, Live())
        self.assertEqual({k: (r["need"], r["have"]) for k, r in rep["fronts"].items()}, {"BBB/0": (4, 8), "BBB/5": (5, 5)})
        self.assertEqual([(o["type"], len(o["unit_ids"]), o["army_id"], o["plan_id"]) for o in out], [("transfer", 4, 2, 6)])
        self.assertEqual(busy, set(out[0]["unit_ids"]))
        # the next day they are still where they were, but nobody else is sent for the same need
        doc2, _ = war({1: 3, 2: 3, 3: 3, 4: 3, 21: 1}, day=15)
        for u in doc2["world"]["own_units"]:
            if u["unit_id"] in busy:
                u["formation"] = {"army_id": 2}
        self.assertEqual(reserve.orders(doc2, pview, state, set(), Live())[0], [])
        self.assertEqual(len(state["reserve"]), 4)

    def test_nobody_leaves_a_province_with_an_enemy_next_to_it_empty(self):
        doc, pview = war({1: 1, 2: 1, 3: 1, 4: 9, 21: 1})
        out, _ = reserve.orders(doc, pview, {}, set(), Live())
        where = {u["unit_id"]: u["province_id"] for u in doc["world"]["own_units"]}
        self.assertEqual({where[i] for o in out for i in o["unit_ids"]}, {4})

    def test_no_transfer_when_all_have_what_they_need_or_nobody_can_spare_any(self):
        for at in ({1: 3, 2: 3, 3: 3, 4: 3, 21: 2, 22: 2}, {1: 1, 2: 1, 3: 1, 4: 2, 21: 1}):
            doc, pview = war(at)
            self.assertEqual(reserve.orders(doc, pview, {}, set(), Live())[0], [])

    def test_nobody_is_sent_where_supply_is_short_or_the_enemy_cannot_be_seen(self):
        doc, pview = war({1: 3, 2: 3, 3: 3, 4: 3, 21: 1}, supply=0.4)
        self.assertEqual(reserve.orders(doc, pview, {}, set(), Live())[0], [])
        doc, pview = war({1: 3, 2: 3, 3: 3, 4: 3, 21: 1})
        self.assertEqual(reserve.orders(doc, pview, {}, set(), None), ([], {}))

    def test_those_with_an_order_or_in_battle_stay(self):
        doc, pview = war({1: 3, 2: 3, 3: 3, 4: 3, 21: 1})
        doc["world"]["combats"] = [{"attacker_unit_ids": list(range(1, 10)), "defender_unit_ids": []}]
        out, _ = reserve.orders(doc, pview, {}, {10}, Live())
        self.assertEqual([i for o in out for i in o["unit_ids"]], [11, 12])  # 1..9 fight, 10 has an order

    def test_the_nearest_go_and_nobody_on_a_long_way(self):
        def sent(way):
            doc, pview = war({1: 3, 2: 3, 3: 3, 4: 3, 21: 1})
            with mock.patch.object(staff, "distance_to", lambda s, p: 0.0 if p in s["provinces"] else way.get(p, 900.0)):
                out, _ = reserve.orders(doc, pview, {}, set(), Live())
            where = {u["unit_id"]: u["province_id"] for u in doc["world"]["own_units"]}
            return sorted(where[i] for o in out for i in o["unit_ids"])
        limit = reserve.DAYS * reserve.DAY
        self.assertEqual(sent({1: limit, 2: limit - 50, 3: 100.0, 4: 90.0}), [3, 3, 4, 4])
        self.assertEqual(sent({1: limit + 1, 2: limit + 1, 3: 100.0, 4: limit + 1}), [3, 3])
        self.assertEqual(sent({}), [])

    def test_at_the_opening_those_at_home_go_first(self):
        doc, _ = war({1: 3, 2: 3, 3: 3, 4: 3, 21: 1, 40: 3})
        ids = [u["unit_id"] for u in doc["world"]["own_units"]]
        asg = {"BBB/0": ids[:12] + ids[13:], "BBB/5": [ids[12]]}
        moved = reserve.spread(doc, asg, Live())
        self.assertEqual([(m["from"], m["to"], m["units"]) for m in moved], [("BBB/0", "BBB/5", ids[13:])])
        self.assertEqual((len(asg["BBB/0"]), len(asg["BBB/5"])), (12, 4))  # those on the border are not taken


class OneFrontTest(unittest.TestCase):
    def test_nothing_is_moved_at_the_polish_opening(self):
        doc = decide_v0.load_input(ROOT / "research" / "rules_fixtures" / "start_0814_capture.json", None, True)
        border = [e["province_id"] for e in doc["_ext"]["enemy_border"] if e["controller"]["tag"] == "POL"]

        class World:
            def divisions_in(self, tag, provinces):
                return {p: 1 for p in provinces if p in border}
        asg = staff.assign_to_sections(doc, [u["unit_id"] for u in doc["world"]["own_units"]], staff.fronts(doc))
        before = copy.deepcopy(asg)
        self.assertEqual(reserve.spread(doc, asg, World()), [])
        self.assertEqual(asg, before)


if __name__ == "__main__":
    unittest.main()
