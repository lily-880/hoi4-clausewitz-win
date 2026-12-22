#!/usr/bin/env python3
"""Offline tests for scenario.py: which campaign is fought."""
from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "calling"), str(ROOT / "scripts")]

import live_input  # noqa: E402
import scenario  # noqa: E402


class ScenarioTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        tables = Path(self.dir.name)
        (tables / "scenarios").mkdir()
        (tables / "scenario.json").write_text('{"primary_targets": ["AAA"]}', encoding="utf-8")
        (tables / "scenarios" / "other.json").write_text('{"primary_targets": ["BBB", "CCC"]}', encoding="utf-8")
        for p in (mock.patch.object(scenario, "TABLES", tables), mock.patch.dict(os.environ)):
            p.start()
            self.addCleanup(p.stop)
        os.environ.pop(scenario.ENV, None)

    def test_the_campaign_at_hand_and_others_by_name_or_file(self):
        self.assertEqual(scenario.load()["primary_targets"], ["AAA"])
        self.assertEqual(scenario.load("other")["primary_targets"], ["BBB", "CCC"])
        self.assertEqual(scenario.load(str(scenario.TABLES / "scenarios" / "other.json"))["primary_targets"], ["BBB", "CCC"])
        os.environ[scenario.ENV] = "other"
        self.assertEqual(scenario.load()["primary_targets"], ["BBB", "CCC"])
        self.assertEqual(live_input._scenario(), scenario.load())   # the capture reads the same one

    def test_a_campaign_asked_for_must_exist(self):
        with self.assertRaises(OSError):
            scenario.load("nowhere")
        (scenario.TABLES / "scenario.json").unlink()
        self.assertEqual(scenario.load(), {})   # without one the caller names the targets


class FilesTest(unittest.TestCase):
    def test_every_scenario_names_its_targets(self):
        files = [scenario.TABLES / "scenario.json", *sorted((scenario.TABLES / "scenarios").glob("*.json"))]
        for f in files:
            with self.subTest(f.name):
                s = json.loads(f.read_text(encoding="utf-8"))
                self.assertTrue(s["primary_targets"] and s["name"] and s["start_save"])


if __name__ == "__main__":
    unittest.main()
