#!/usr/bin/env python3
"""Offline tests for live_input.py: what our capture tolerates and the sealed one does not. No game."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "calling")]

import input_loaded_fields as fields  # noqa: E402
import live_input  # noqa: E402
from input_observation import ObservationError  # noqa: E402


class LeaderTest(unittest.TestCase):
    def test_a_leader_whose_army_is_gone_has_none(self):
        def handle(reader, country, typ, iid):
            if iid == 7:
                return {"kind": "army", "id": 7}
            raise ObservationError("assigned_to handle did not resolve" if iid == 8 else "unknown assigned_to handle type")

        def own(reader, country):  # the sealed function looks the handle up by its module's name
            return [{"leader_id": i, **({"assigned_to": fields.assigned_to_from_handle(reader, country, 53, i)} if i else {})}
                    for i in reader], {"rows": len(reader)}

        with mock.patch.multiple(fields, assigned_to_from_handle=handle, own_leaders=own):
            notes: list = []
            leaders, evidence = live_input._leaders([7, 8, 0], None, notes)
            self.assertEqual(leaders, [{"leader_id": 7, "assigned_to": {"kind": "army", "id": 7}}, {"leader_id": 8}, {"leader_id": 0}])
            self.assertEqual((notes, evidence), ([[53, 8]], {"rows": 3}))
            with self.assertRaises(ObservationError):  # any other doubt still stops the capture
                live_input._leaders([9], None, notes)
            self.assertIs(fields.assigned_to_from_handle, handle)  # put back every time


if __name__ == "__main__":
    unittest.main()
