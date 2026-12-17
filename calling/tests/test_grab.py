#!/usr/bin/env python3
"""Offline tests for grab.py (seizing empty victory points) on the opening capture of the 1939
campaign (research/rules_fixtures/start_0814_capture.json). No game."""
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
import generalissimo_output as contract  # noqa: E402
import grab  # noqa: E402
import map_geometry as mg  # noqa: E402

FIX = ROOT / "research" / "rules_fixtures"
BASE = decide_v0.load_input(FIX / "start_0814_capture.json", None, True)


def fresh():
    doc = copy.deepcopy(BASE)
    doc["meta"]["allow_write"] = True
    return doc


def vp_cities(doc):
    """Enemy border provinces of an offensive enemy that are worth victory points."""
    import staff
    enemies = grab.offensive_enemies(doc)
    vp = {k["province_id"] for t in enemies for k in staff.key_targets(doc, t) if k.get("victory_points")}
    return [e["province_id"] for e in doc["_ext"]["enemy_border"]
            if e["controller"]["tag"] in enemies and e["province_id"] in vp]


class GrabTest(unittest.TestCase):
    def test_empty_cities_are_entered_by_one_division_each(self):
        doc = fresh()
        state: dict = {}
        rows = grab.grab_orders(doc, state, set())
        self.assertTrue(rows)
        targets = [r["target"] for r in rows]
        self.assertEqual(len(targets), len(set(targets)))
        self.assertEqual(len({r["unit_id"] for r in rows}), len(rows))
        own = {u["unit_id"]: u["province_id"] for u in doc["world"]["own_units"]}
        for r in rows:
            self.assertIn(r["target"], vp_cities(doc))
            self.assertIn(own[r["unit_id"]], mg.land_neighbours(r["target"]))
            self.assertIn(str(r["target"]), state["grabs"])
        orders = []
        for r in rows:  # every row is a valid order of the output contract
            orders.append(dl._to_contract(r, len(orders) + 1))
            self.assertEqual(contract.validate_output({"orders": orders, "alerts": [], "intents": []}, doc), [])

    def test_a_seen_defender_or_a_battle_keeps_the_division_home(self):
        doc = fresh()
        first = grab.grab_orders(fresh(), {}, set())[0]
        doc["world"].setdefault("visible_units", []).append(
            {"unit_id": 999999, "province_id": first["target"], "owner": {"tag": "POL"}})
        self.assertNotIn(first["target"], [r["target"] for r in grab.grab_orders(doc, {}, set())])
        doc = fresh()
        doc["world"].setdefault("combats", []).append(
            {"province_id": first["target"], "attacker_unit_ids": [], "defender_unit_ids": []})
        self.assertNotIn(first["target"], [r["target"] for r in grab.grab_orders(doc, {}, set())])

    def test_busy_divisions_and_lone_home_defenders_stay(self):
        doc = fresh()
        rows = grab.grab_orders(doc, {}, set())
        busy = {r["unit_id"] for r in rows}
        again = grab.grab_orders(fresh(), {}, set(busy))
        self.assertFalse(busy & {r["unit_id"] for r in again})
        me = doc["meta"]["player_country"]["index"]
        home = {p["province_id"] for p in doc["world"]["provinces"] if (p.get("owner") or {}).get("index") == me}
        count: dict = {}
        for u in doc["world"]["own_units"]:
            count[u["province_id"]] = count.get(u["province_id"], 0) + 1
        own = {u["unit_id"]: u["province_id"] for u in doc["world"]["own_units"]}
        for r in rows + again:
            p = own[r["unit_id"]]
            self.assertFalse(p in home and count[p] < 2, f"division {r['unit_id']} was alone in home province {p}")

    def test_a_city_that_resists_is_left_to_the_plan_then_tried_again_a_week_later(self):
        doc = fresh()
        state: dict = {}
        target = grab.grab_orders(doc, state, set())[0]["target"]
        now = grab.doctrine.game_time(doc)
        for hours, tried in ((24, True), (grab.GIVE_UP_H + 1, False), (grab.RETRY_H + 1, True)):
            st = {"grabs": {str(target): (now - timedelta(hours=hours)).isoformat()}}
            got = target in [r["target"] for r in grab.grab_orders(fresh(), st, set())]
            self.assertEqual(got, tried, f"{hours} h after the first try")

    def test_defensive_enemies_are_not_grabbed(self):
        doc = fresh()
        enemies = grab.offensive_enemies(doc)
        self.assertTrue(enemies)
        for r in grab.grab_orders(doc, {}, set()):
            tag = next(e["controller"]["tag"] for e in doc["_ext"]["enemy_border"] if e["province_id"] == r["target"])
            self.assertIn(tag, enemies)


if __name__ == "__main__":
    unittest.main()
