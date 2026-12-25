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

import play_runs as pr  # noqa: E402


class LineTest(unittest.TestCase):
    def test_a_game_of_the_default_campaign(self):
        r = pr.parse("rules9 decide_rules CC_base 80   # a repeat")
        self.assertEqual((r["name"], r["decider"], r["save"], r["beats"], r["scenario"], r["tables"]),
                         ("rules9", "decide_rules", "CC_base", 80, None, None))
        self.assertNotIn("--scenario", pr.loop_arguments(r))
        self.assertEqual(pr.loop_arguments(r)[-2:], ["--max-ticks", "80"])

    def test_another_campaign_going_on_with_earlier_tables(self):
        for line in ("japan2 decide_hybrid CC_x 60 jap_1939_08 tables=a/b", "japan2 decide_hybrid CC_x 60 tables=a/b jap_1939_08"):
            r = pr.parse(line)
            self.assertEqual((r["scenario"], r["tables"]), ("jap_1939_08", "a/b"))
            self.assertEqual(pr.loop_arguments(r)[-2:], ["--scenario", "jap_1939_08"])

    def test_another_country_of_the_same_save(self):
        r = pr.parse("poland decide_rules CC_base 150 pol_1939_08 tag=POL")
        self.assertEqual((r["scenario"], r["tag"], r["tables"]), ("pol_1939_08", "POL", None))
        self.assertIsNone(pr.parse("rules9 decide_rules CC_base 80")["tag"])

    def test_empty_lines_and_mistakes(self):
        self.assertEqual([pr.parse(x) for x in ("", "   ", "# later: rules10")], [None] * 3)
        for bad in ("rules9 decide_rules CC_base", "rules9 decide_rules CC_base many", "a b c 5 one two", "a b c 5 country=POL"):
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


if __name__ == "__main__":
    unittest.main()
