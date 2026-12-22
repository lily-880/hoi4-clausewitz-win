#!/usr/bin/env python3
"""Offline tests for supply_lines.py on the railways of the 1939 map (tables/supply_nodes.json) and
the enemy's land at the start of the campaign. No game."""
from __future__ import annotations

import copy
import json
import sys
import unittest
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "calling"), str(ROOT / "scripts")]

import decide_v0  # noqa: E402
import doctrine  # noqa: E402
import focus  # noqa: E402
import map_geometry as mg  # noqa: E402
import staff  # noqa: E402
import supply_lines as sl  # noqa: E402

FIX = ROOT / "research" / "rules_fixtures"
LAND = set(json.loads((FIX / "start_0814_land.json").read_text())["POL"])
NOW = datetime(1939, 8, 20)
CAPITAL = 3544                       # worth 21 points; hubs two provinces away: 402, 3458, 9508
LINE = [9508, 493, 11515, 17, 6558]  # one railway towards it
SOUTH = {388, 11232, 279, 3324, 389}  # joins 6558 to our country
BYPASS = {11428, 584, 506, 6464, 243}  # the ways round 11515


def lines(enemy, taken=None, seen=None, mine=None, city=CAPITAL, gain=21.0):
    mine = mine or (lambda p: p not in enemy)
    return sl.lines([(city, gain)], enemy, taken or {}, mine, seen or {}, NOW, home=lambda p: p not in LAND)


class LinesTest(unittest.TestCase):
    def test_the_line_with_the_fewest_missing_provinces_is_chosen(self):
        # 6558 has no railway to our country on the 1939 map but through its neighbours to the south
        r = lines(LAND - set(LINE[2:]) - SOUTH)[0]
        self.assertEqual((r["hub"], r["missing"]), (9508, [9508, 493]))
        self.assertAlmostEqual(r["value"], sl.LINE * 21.0 / 2, places=1)
        self.assertIsNone(r["opens"])

    def test_open_ground_is_preferred_among_lines_of_equal_length(self):
        way = lines(LAND, mine=lambda p: p not in LAND)[0]["missing"]
        self.assertEqual(len(way), 6)
        rough = lambda ps: sum(sl.GROUND.get(mg.terrain(p) or "", 1.0) for p in ps)
        for other in ([9508, 548, 3230, 3295, 3324, 389], [9508, 493, 11428, 584, 506, 6464], [402, 9544, 3392, 11247, 11301, 11357]):
            self.assertLess(rough(way), rough(other))

    def test_the_last_missing_province_is_worth_the_whole_line(self):
        enemy = (LAND - set(LINE) - SOUTH) | {11515}
        enemy -= BYPASS  # ... unless there is a way round it
        self.assertEqual(lines(enemy)[0]["missing"], [])
        enemy |= BYPASS
        r = lines(enemy)[0]
        self.assertEqual(r["missing"], [11515])
        self.assertAlmostEqual(sl.worth([r])[11515], sl.LINE * 21.0, places=1)

    def test_a_defended_province_is_gone_round(self):
        enemy = (LAND - set(LINE) - SOUTH) | {11515, 11428}
        enemy -= BYPASS - {11428}
        self.assertEqual(lines(enemy, seen={11515: 7, 11428: 2})[0]["missing"], [11428])
        self.assertEqual(lines(enemy, seen={11515: 1, 11428: 6})[0]["missing"], [11515])

    def test_a_complete_line_opens_ten_days_after_its_last_province(self):
        enemy = LAND - set(LINE) - SOUTH
        taken = {p: NOW - timedelta(days=n) for n, p in enumerate(LINE)}
        r = lines(enemy, taken)[0]
        self.assertEqual((r["missing"], r["value"]), ([], 0.0))
        self.assertEqual(datetime.fromisoformat(r["opens"]), NOW + timedelta(days=sl.CONVERSION_DAYS))
        old = {p: t - timedelta(days=11) for p, t in taken.items()}
        r = lines(enemy, old)[0]
        self.assertEqual((r["missing"], r["opens"]), ([], None))  # it works

    def test_neutral_ground_and_small_cities(self):
        enemy = LAND - set(LINE) - SOUTH
        neutral = {17, 243, 11428}  # every way from 9508 to the west
        around = lines(enemy, mine=lambda p: p not in enemy and p not in neutral)
        self.assertTrue(not around or around[0]["missing"])  # not through neutral ground: another line
        self.assertEqual(lines(enemy, gain=sl.MIN_GAIN - 0.1), [])

    def test_captures_are_dated_and_forgotten_when_the_enemy_is_back(self):
        state: dict = {}
        self.assertEqual(sl.note_captures(state, LAND, lambda p: p not in LAND, NOW), {})
        after = LAND - {17}
        self.assertEqual(sl.note_captures(state, after, lambda p: p not in after, NOW), {17: NOW})
        later = NOW + timedelta(days=2)
        self.assertEqual(sl.note_captures(state, after, lambda p: p not in after, later), {17: NOW})
        json.dumps(state)  # goes into the rule state
        self.assertEqual(sl.note_captures(state, LAND, lambda p: p not in LAND, later), {})
        self.assertEqual(sl.note_captures(state, after, lambda p: p not in after, later), {17: later})

    def test_a_province_lost_to_a_third_country_is_not_ours(self):
        state: dict = {}
        sl.note_captures(state, LAND, lambda p: False, NOW)
        self.assertEqual(sl.note_captures(state, LAND - {17}, lambda p: False, NOW), {})


class FocusTest(unittest.TestCase):
    """The missing railway provinces count in the choice of the attacks until the end game."""

    class Live:
        def __init__(self):
            self.counts = {}

        def divisions_in(self, tag, provinces):
            return {}

        def controller_tag(self, pid):
            return "POL" if pid in LAND else "GER"

        owner_tag = controller_tag

    def field(self, progress):
        doc = copy.deepcopy(decide_v0.load_input(FIX / "start_0814_capture.json", None, True))
        doc["_ext"]["surrender"] = {"POL": {"progress_pct": progress}}
        state: dict = {}
        return focus._Field(doc, state, set(), self.Live(), ()), state

    def test_the_first_province_of_a_line_counts_more_before_the_end_game(self):
        early, state = self.field(0.0)
        late, _ = self.field(100.0 - focus.ENDGAME_PCT)
        self.assertTrue(early.rail)
        self.assertFalse(late.rail)
        next_to_us = [p for p in early.rail if p in early.battles]
        self.assertTrue(next_to_us)
        plain, _ = self.field(0.0)
        plain.rail = {}
        plain._values({})
        for p in next_to_us:
            self.assertGreaterEqual(early.battles[p].value, plain.battles[p].value + early.rail[p])
        self.assertTrue(state["supply_lines"])


if __name__ == "__main__":
    unittest.main()
