#!/usr/bin/env python3
"""Offline tests for play_runs.py: what a line of the file asks for. No game."""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "calling"), str(ROOT / "scripts")]

import make_start_save as mss  # noqa: E402
import play_runs as pr  # noqa: E402


class LineTest(unittest.TestCase):
    def test_a_game_of_the_default_campaign(self):
        r = pr.parse("rules9 decide_rules CC_base 80   # a repeat")
        self.assertEqual((r["name"], r["decider"], r["save"], r["beats"], r["scenario"], r["tables"]),
                         ("rules9", "decide_rules", "CC_base", 80, None, None))
        self.assertNotIn("--scenario", pr.loop_arguments(r))
        self.assertEqual(pr.loop_arguments(r)[-2:], ["--max-ticks", "80"])

    def test_shorter_beats(self):
        said = pr.loop_arguments(pr.parse("rules9 decide_rules CC_base 80 hours=4"))
        self.assertEqual([said[said.index(k) + 1] for k in ("--opening-hours", "--hours", "--event-hours")], ["4", "4", "4"])
        usual = pr.loop_arguments(pr.parse("rules9 decide_rules CC_base 80"))
        self.assertEqual([usual[usual.index(k) + 1] for k in ("--opening-hours", "--hours", "--event-hours")], ["6", "12", "12"])

    def test_another_campaign_going_on_with_earlier_tables(self):
        for line in ("japan2 decide_hybrid CC_x 60 jap_1939_08 tables=a/b", "japan2 decide_hybrid CC_x 60 tables=a/b jap_1939_08"):
            r = pr.parse(line)
            self.assertEqual((r["scenario"], r["tables"]), ("jap_1939_08", "a/b"))
            self.assertEqual(pr.loop_arguments(r)[-2:], ["--scenario", "jap_1939_08"])

    def test_empty_lines_and_mistakes(self):
        self.assertEqual([pr.parse(x) for x in ("", "   ", "# later: rules10")], [None] * 3)
        for bad in ("rules9 decide_rules CC_base", "rules9 decide_rules CC_base many", "a b c 5 one two", "a b c 5 hours=x", "a b c 5 speed=4"):
            self.assertRaises(ValueError, pr.parse, bad)


class QueueTest(unittest.TestCase):
    def played(self, text, during=None):
        with tempfile.TemporaryDirectory() as d:
            f, seen = Path(d) / "runs.txt", []
            f.write_text(text, encoding="utf-8")

            def play(run):
                seen.append(run["name"])
                if during:
                    during(f, Path(d), run["name"])
                return "ok"
            with mock.patch.object(pr, "HOLD", Path(d) / "HOLD"), mock.patch.object(pr, "play", play), \
                    mock.patch.object(sys, "argv", ["play_runs.py", str(f)]), mock.patch.object(sys, "stdout", mock.Mock()):
                pr.main()
            return seen

    def test_a_line_added_while_it_runs_is_played_too(self):
        def add(f, d, name):
            if name == "a":
                f.write_text(f.read_text(encoding="utf-8") + "\nb decide_rules CC_y 2\n", encoding="utf-8")
        self.assertEqual(self.played("a decide_rules CC_x 1\n", add), ["a", "b"])

    def test_hold_stops_between_two_games(self):
        self.assertEqual(self.played("a decide_rules CC_x 1\nb decide_rules CC_x 1\n", lambda f, d, name: (d / "HOLD").touch()), ["a"])


class StartSaveTest(unittest.TestCase):
    HEAD = mss.PLAYER + b"GER\x3e\x2e\x01\x00\x17\x00\x07\x00fascism" + mss.ENTRY + b"GER\x01\x00\x03\x00"

    def test_the_copy_names_the_other_country_and_nothing_else_changes(self):
        save = self.HEAD + b"owner=\x0f\x00\x03\x00GER" * 3
        new = mss.played_by(save, "pol")
        self.assertEqual([i for i in range(len(save)) if save[i] != new[i]],
                         [len(mss.PLAYER) + i for i in range(3)] + [self.HEAD.rindex(b"GER") + i for i in range(3)])
        self.assertEqual(new.count(b"POL"), 2)

    def test_what_is_not_such_a_save_is_refused(self):
        for bad, tag in ((b"HOI4txt player=\"GER\"", "POL"), (self.HEAD, "POLAND"),
                         (self.HEAD[:-7] + b"FRA\x01\x00\x03\x00", "POL")):
            self.assertRaises(ValueError, mss.played_by, bad, tag)


if __name__ == "__main__":
    unittest.main()
