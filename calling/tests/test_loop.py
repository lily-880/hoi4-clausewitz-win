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
        name = loop.scenario.load().get("name")
        self.assertEqual(self.age("1939-08-15", 24, dict(state, campaign=["AAA", name])), 36.0)
        self.assertEqual(self.age("1939-08-15", 24, dict(state, campaign=["AAA", "another war"])), 0.0)
        self.assertEqual(self.age(None, None, state), 0.0)

    def test_the_opening_has_short_beats(self):
        for age, soon, want in ((0, False, 6), (71, True, 6), (72, False, 12), (200, True, 9)):
            with mock.patch.object(loop, "run_age_hours", return_value=age):
                self.assertEqual(loop.beat_hours(ARGS, {}, soon), want)
        with mock.patch.object(loop, "run_age_hours", return_value=0):
            self.assertEqual(loop.beat_hours(argparse.Namespace(**{**vars(ARGS), "opening_days": 0}), {}), 12)


class HomeTest(unittest.TestCase):
    def test_provinces_of_our_own_country_in_enemy_hands_are_added_up(self):
        home: dict = {}
        for at, lost in (("d1", {}), ("d2", {"5": 10}), ("d3", {"5": 10, "7": 0}), ("d4", None), ("d5", {"7": 0})):
            loop.note_home(home, {"measured_at": at, "home_lost": lost})
        self.assertEqual(home, {"5": {"victory_points": 10, "since": "d2", "beats": 2, "until": "d3"},
                                "7": {"victory_points": 0, "since": "d3", "beats": 2, "until": "d5"}})


class RetryTest(unittest.TestCase):
    def test_a_failed_beat_is_tried_again_a_few_times(self):
        row = {"error": "ObservationError: ...", "halted": None}
        self.assertEqual([loop.tries_again(row, n) for n in range(loop.RETRIES + 1)], [True] * loop.RETRIES + [False])
        self.assertFalse(loop.tries_again({"error": None, "halted": None}, 0))
        self.assertFalse(loop.tries_again({"error": "x", "halted": "home"}, 0))

    def test_an_hour_of_the_game_in_between(self):
        for lt, want in ((mock.Mock(run_hours=mock.Mock(return_value={"pause": "OK"})), True),
                         (mock.Mock(run_hours=mock.Mock(return_value={"pause": "FAILED"})), False),
                         (mock.Mock(run_hours=mock.Mock(side_effect=RuntimeError("no game"))), False)):
            self.assertEqual(loop.play_on(lt), want)
            lt.run_hours.assert_called_once_with(1)


class FinishTest(unittest.TestCase):
    CLOCK = {"ui_date": "1939-09-10", "ui_hour": 17, "pause": 1}

    def test_a_closed_game_is_no_victory(self):
        war = {"AAA": {"index": 3, "at_war": False}}
        self.assertEqual(loop.stopped_resisting({"AAA"}, {"AAA": 90}, {"AAA": 77.0}, war, {}), [])
        self.assertEqual(loop.stopped_resisting({"AAA"}, {"AAA": 90}, {"AAA": 77.0}, war, self.CLOCK), ["AAA"])

    def test_surrender_and_no_land_left(self):
        war = {"AAA": {"index": 3, "at_war": True}}
        self.assertEqual(loop.stopped_resisting({"AAA"}, {"AAA": 0}, {}, war, self.CLOCK), ["AAA"])
        # rules run 5: every point lost, but the game had not carried the surrender out yet
        self.assertEqual(loop.stopped_resisting({"AAA"}, {"AAA": 60}, {"AAA": 100.0}, war, self.CLOCK), [])
        self.assertEqual(loop.stopped_resisting({"AAA"}, {}, {"AAA": 100.0}, war, self.CLOCK), ["AAA"])
        self.assertEqual(loop.stopped_resisting({"AAA"}, {"AAA": 60}, {"AAA": 99.0}, war, self.CLOCK), [])


class DefeatTest(unittest.TestCase):
    """The campaign is over as well when our own country has capitulated."""

    def told(self, session):
        with mock.patch.dict(sys.modules, {"live_trial": mock.Mock(Session=session)}):
            return loop.surrendered()

    def test_the_flag_the_game_sets(self):
        for flag, want in ((1, True), (0, False)):
            memory = {100 + 0xF88: (0x2000).to_bytes(8, "little"), 0x2000 + 0x328: bytes([flag])}
            s = mock.Mock(country=100, p=mock.Mock(read=lambda a, n: memory[a]))
            self.assertEqual(self.told(mock.Mock(return_value=s)), want)

    def test_a_closed_game_is_no_defeat(self):
        self.assertFalse(self.told(mock.Mock(side_effect=RuntimeError("no game"))))


if __name__ == "__main__":
    unittest.main()
