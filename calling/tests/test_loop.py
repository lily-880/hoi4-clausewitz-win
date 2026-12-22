#!/usr/bin/env python3
"""Offline tests for commander_loop.py: the length of a beat and when a run is over. No game."""
from __future__ import annotations

import argparse
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "calling"), str(ROOT / "scripts")]

import commander_loop as loop  # noqa: E402

ARGS = argparse.Namespace(hours=12, event_hours=9, opening_hours=6, opening_days=3)


class BeatTest(unittest.TestCase):
    def age(self, date, hour, state):
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "state.json"
            if state is not None:
                f.write_text(json.dumps(state), encoding="utf-8")
            return loop.run_age_hours({"ui_date": date, "ui_hour": hour}, f)

    def test_hours_since_the_run_began(self):
        state = {"start": "1939-08-14T12:00:00", "last": "1939-08-15T12:00:00"}
        self.assertEqual(self.age("1939-08-15", 24, state), 36.0)
        self.assertEqual(self.age("1939-08-14", 12, state), 0.0)   # the save was loaded again
        self.assertEqual(self.age("1939-08-14", 12, None), 0.0)    # no run yet
        self.assertEqual(self.age(None, None, state), 0.0)

    def test_the_opening_has_short_beats(self):
        for age, soon, want in ((0, False, 6), (71, True, 6), (72, False, 12), (200, True, 9)):
            with mock.patch.object(loop, "run_age_hours", return_value=age):
                self.assertEqual(loop.beat_hours(ARGS, {}, soon), want)
        with mock.patch.object(loop, "run_age_hours", return_value=0):
            self.assertEqual(loop.beat_hours(argparse.Namespace(**{**vars(ARGS), "opening_days": 0}), {}), 12)


class FinishTest(unittest.TestCase):
    CLOCK = {"ui_date": "1939-09-10", "ui_hour": 17, "pause": 1}

    def test_a_closed_game_is_no_victory(self):
        war = {"AAA": {"index": 3, "at_war": False}}
        self.assertEqual(loop.stopped_resisting({"AAA"}, {"AAA": 90}, {"AAA": 77.0}, war, {}), [])
        self.assertEqual(loop.stopped_resisting({"AAA"}, {"AAA": 90}, {"AAA": 77.0}, war, self.CLOCK), ["AAA"])

    def test_surrender_and_no_land_left(self):
        war = {"AAA": {"index": 3, "at_war": True}}
        self.assertEqual(loop.stopped_resisting({"AAA"}, {"AAA": 0}, {}, war, self.CLOCK), ["AAA"])
        self.assertEqual(loop.stopped_resisting({"AAA"}, {"AAA": 60}, {"AAA": 100.0}, war, self.CLOCK), ["AAA"])
        self.assertEqual(loop.stopped_resisting({"AAA"}, {"AAA": 60}, {"AAA": 99.0}, war, self.CLOCK), [])


if __name__ == "__main__":
    unittest.main()
