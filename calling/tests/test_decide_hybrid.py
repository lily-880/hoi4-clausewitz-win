#!/usr/bin/env python3
"""Offline tests for decide_hybrid with a fake model and a fake world, on two saved captures of
the 1939 campaign (research/rules_fixtures): the opening (08-14) and a stalled middle (09-11).
No network, no game."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from unittest import mock
from datetime import timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "calling"), str(ROOT / "scripts")]

import decide_hybrid as dh  # noqa: E402
import decide_v0  # noqa: E402
import doctrine  # noqa: E402
import focus  # noqa: E402

FIX = ROOT / "research" / "rules_fixtures"


class FakeWorld:
    """Controllers of the enemy's key targets and border provinces as captured; enemy army sizes
    as read live on 2026-12-17 (records/claude_c14)."""

    def __init__(self, doc):
        ext = doc["_ext"]
        self.c = {k["province_id"]: k["owner"] for k in ext["topology"].get("key_targets", [])}
        for e in ext["enemy_border"]:
            self.c[e["province_id"]] = e["controller"]["tag"]

    def controller_tag(self, pid):
        return self.c.get(pid)

    def division_count(self, tag):
        return {"POL": 64, "FRA": 115}.get(tag)

    def capital(self, tag):
        return None


class SeeingWorld(FakeWorld):
    """One that also knows who holds the ground behind the front and where the enemy's stacks next to
    our ground stand: one division in every other province of it."""

    def __init__(self, doc):
        super().__init__(doc)
        me = doc["meta"]["player_country"]
        ours = {b["province_id"] for b in doc["_ext"]["own_border"]} | {
            p["province_id"] for p in doc["world"]["provinces"] if (p.get("controller") or {}).get("index") == me["index"]}
        land = set(json.loads((FIX / "start_0814_land.json").read_text(encoding="utf-8"))["POL"]) - ours
        self.c.update({p: me["tag"] for p in ours} | {p: "POL" for p in land if p not in self.c})

    def divisions_in(self, tag, provinces):
        return {p: 1 for p in provinces if p % 2}


def load(name):
    doc = decide_v0.load_input(FIX / f"{name}_capture.json", None, True)
    pview = json.loads((FIX / f"{name}_llm.json").read_text(encoding="utf-8"))["digest"]["order_of_battle"]
    return doc, pview


def slow_state(doc):
    """Rule state of a war 12 days old whose surrender progress stopped rising 4 days ago."""
    state = doctrine.load_state(doc)
    now = doctrine.game_time(doc)
    cur = doc["_ext"]["surrender"]["POL"]["progress_pct"]
    state["progress"] = {"POL": [[(now - timedelta(days=d)).isoformat(), max(0.0, cur - (d - 6) * 4 if d > 6 else cur - 0.1 * d)]
                                 for d in (12, 10, 8, 7, 6, 5, 4, 3, 2, 1)]}
    return state


def question_with(qs, kind):
    """The first question offering an option of this effect kind, and that option."""
    for q in qs:
        for o in q["options"]:
            if o["effect"]["kind"] == kind:
                return q, o
    raise AssertionError(f"no question offers {kind}: {[q['id'] for q in qs]}")


class Hybrid(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        saved = doctrine.STATE_FILE
        doctrine.STATE_FILE = Path(self.tmp.name) / "state.json"
        self.addCleanup(setattr, doctrine, "STATE_FILE", saved)
        self.calls = []

    def run_beat(self, name, answer):
        doc, pview = load(name)
        state = slow_state(doc) if name == "mid_0911" else doctrine.load_state(doc)

        def ask(situation, questions):
            self.calls.append(questions)
            self.situation = situation
            return {"reply": answer(questions) if callable(answer) else answer}
        rec = dh.decide_core(doc, pview, FakeWorld(doc), {}, state, ask)
        return doc, state, rec

    def test_opening_is_rules_only(self):
        _, _, rec = self.run_beat("start_0814", None)
        self.assertEqual(self.calls, [])
        kinds = [o["type"] for o in rec["plan_orders"]]
        self.assertIn("create_army", kinds)
        self.assertIn("create_army_group", kinds)
        self.assertIn("execute", kinds)

    def test_no_answer_means_rule_defaults(self):
        _, _, rec = self.run_beat("mid_0911", "这不是 JSON")
        self.assertTrue(rec["questions"])
        self.assertTrue(all(c["source"] == "default" and c["option"] == 0 for c in rec["choices"]))
        # same plan orders as the rule commander alone
        doc, pview = load("mid_0911")
        doctrine.STATE_FILE.unlink(missing_ok=True)
        rules = doctrine.decide(doc, pview, FakeWorld(doc), {}, state=slow_state(doc))
        self.assertEqual([o for o in rec["plan_orders"] if "守备军" not in o["reason"]], rules["plan_orders"])
        self.assertEqual(rec["assault_report"], [])  # no assault: only the model orders one
        self.assertTrue(all(r["reason"].startswith("规则：") for r in rec["unit_rows"]))

    def test_the_players_instructions_go_with_the_questions(self):
        with mock.patch.dict(dh.ev.cv.SCENARIO, {"instructions": "先守住边境"}):
            self.run_beat("mid_0911", None)
        self.assertEqual(self.situation["player_instructions"], "先守住边境")
        self.assertIn("player_instructions", dh.PROMPT_FILE.read_text(encoding="utf-8"))

    def test_enemies_out_of_reach_are_left_out_of_the_message(self):
        doc, pview = load("mid_0911")
        state = slow_state(doc)
        state["progress"]["XYZ"] = [["1939-08-20T01:00:00", 0.0]]  # attacked once, not next to us any more
        self.assertEqual(set(dh.ev.situation(doc, pview, state)["surrender_history"]), {"POL"})

    def test_bad_option_falls_back(self):
        _, _, rec = self.run_beat("mid_0911", lambda qs: {"choices": [{"event_id": qs[0]["id"], "option": 99}]})
        self.assertEqual(rec["choices"][0]["source"], "default")
        self.assertIn("99", rec["choices"][0]["reason"])

    def test_retarget_choice_moves_the_arrow(self):
        def answer(qs):
            q, opt = question_with(qs, "retarget")
            self.chosen = opt["effect"]["target"]
            return {"choices": [{"event_id": q["id"], "option": opt["id"], "reason": "测试"}]}
        _, state, rec = self.run_beat("mid_0911", answer)
        lines = [o for o in rec["plan_orders"] if o["type"] == "offensive_line"]
        self.assertIn([self.chosen], [o["path"] for o in lines])
        self.assertTrue(any("总司令" in o["reason"] for o in lines))
        self.assertEqual(state.get("force_target"), {})  # consumed by the doctrine

    def test_assault_block_holds_the_arrow_and_attacks(self):
        def answer(qs):
            q, opt = question_with(qs, "assault_block")
            self.formation = opt["effect"]["formation"]
            return {"choices": [{"event_id": q["id"], "option": opt["id"], "reason": "测试"}]}
        doc, state, rec = self.run_beat("mid_0911", answer)
        self.assertTrue(state["assaults"])
        target = state["assaults"][0]["target"]
        self.assertIsInstance(target, int)
        self.assertTrue(rec["unit_rows"] or rec["assault_report"])
        # the doctrine does not drop this formation's arrow in the same beat
        name = next(f["name"] for f in doctrine.formation_table(doc, load("mid_0911")[1], state).values()
                    if f["id"] == self.formation)
        retargets = [e for e in state["events"] if e.get("kind") == "retarget" and e.get("formation") == name]
        self.assertEqual(retargets, [])
        deletes = [o for o in rec["plan_orders"] if o["type"] == "delete_offensive_line" and o.get("army_id") == self.formation]
        self.assertEqual(deletes, [])

    def test_add_line_keeps_the_old_arrows(self):
        def answer(qs):
            q, opt = question_with(qs, "add_line")
            self.chosen = opt["effect"]["target"]
            return {"choices": [{"event_id": q["id"], "option": opt["id"], "reason": "测试"}]}
        _, state, rec = self.run_beat("mid_0911", answer)
        lines = [o for o in rec["plan_orders"] if o["type"] == "offensive_line" and o["path"] == [self.chosen]]
        self.assertTrue(lines and "总司令" in lines[0]["reason"])
        self.assertEqual(state.get("force_add"), {})  # consumed by the doctrine

    def test_main_effort_turns_the_concentrated_attacks_to_the_city(self):
        def answer(qs):
            q, opt = question_with(qs, "effort")
            self.question, self.city = q, opt["effect"]["target"]
            return {"choices": [{"event_id": q["id"], "option": opt["id"], "reason": "测试"}]}
        doc, state, rec = self.run_beat("mid_0911", answer)
        self.assertEqual(state["main_effort"]["target"], self.city)
        self.assertGreater(state["main_effort"]["until"], doctrine.game_time(doc).isoformat())
        self.assertIn(self.city, [k["province_id"] for k in doc["_ext"]["topology"]["key_targets"]])
        self.assertTrue(self.question["facts"]["剩下的城市"])
        self.assertTrue(any("重点" in o["text"] for o in self.question["options"]))
        # the arrows stay as the rules would have them
        doctrine.STATE_FILE.unlink(missing_ok=True)
        doc2, pview = load("mid_0911")
        rules = doctrine.decide(doc2, pview, FakeWorld(doc2), {}, state=slow_state(doc2))
        self.assertEqual([o for o in rec["plan_orders"] if "守备军" not in o["reason"]], rules["plan_orders"])

    def beat_with_cuts(self, kind, state=None):
        """One beat in which the model takes the first option of this kind in the encirclement question."""
        doc, pview = load("mid_0911")
        for u in doc["world"]["own_units"]:
            u["organization"] = 70.0
        state = state or doctrine.load_state(doc)
        questions = []

        def ask(situation, qs):
            questions.extend(qs)
            q = next(q for q in qs if q["id"] == "cut")
            opt = next(o for o in q["options"] if o["effect"]["kind"] == kind)
            return {"reply": {"choices": [{"event_id": "cut", "option": opt["id"], "reason": "测试"}]}}
        rec = dh.decide_core(doc, pview, SeeingWorld(doc), {}, state, ask)
        return next((q for q in questions if q["id"] == "cut"), None), state, rec

    def test_the_commander_is_told_what_he_chose_before(self):
        doc, pview = load("mid_0911")
        state, seen = slow_state(doc), []

        def ask(situation, questions):
            seen.append({q["id"]: dict(q["facts"]) for q in questions})
            q, o = question_with(questions, "effort")
            return {"reply": {"choices": [{"event_id": q["id"], "option": o["id"], "reason": "x"}]}}
        rec = dh.decide_core(doc, pview, FakeWorld(doc), {}, state, ask)
        q = next(q for q in rec["questions"] if q["id"].startswith("slow:"))
        target = state["main_effort"]["target"]
        self.assertNotIn("以前的选择", seen[0][q["id"]])  # never asked before
        doc, pview = load("mid_0911")
        then = doc["_ext"]["surrender"]["POL"]["progress_pct"]
        doc["_ext"]["surrender"]["POL"]["progress_pct"] = then + 0.4
        doc["meta"]["game_time"]["day"] += 5
        state["progress"]["POL"][-1][1] = then
        dh.decide_core(doc, pview, FakeWorld(doc), {}, state, ask)
        said = seen[1][q["id"]]["以前的选择"]
        self.assertEqual(len(said), 1)
        self.assertIn(f"把集中突破的重点放在 {target}", said[0])
        self.assertIn("目标到现在还没有拿下", said[0])
        self.assertIn(f"POL {then}% → {then + 0.4}%", said[0])
        self.assertIn("以前的选择", dh.PROMPT_FILE.read_text(encoding="utf-8"))

    def test_an_earlier_encirclement_says_how_much_of_the_cut_is_ours(self):
        doc, _ = load("mid_0911")
        world, state = FakeWorld(doc), {"last": "1939-09-11T01:00:00"}
        cut = [e["province_id"] for e in doc["_ext"]["enemy_border"]][:3]
        for option in ({"effect": {"kind": "keep"}, "cut": cut}, {"effect": {"kind": "cut", "cut": cut}}):  # the rules' own or another
            state.pop("choices", None)
            dh.ev.remember(doc, state, {"id": "cut"}, {"text": "沿线切断", **option})
            self.assertIn("切断线 3 个省里还有 3 个没有拿下", dh.ev.earlier(doc, state, {"id": "cut"}, world)[0])
        world.c.update({p: doc["meta"]["player_country"]["tag"] for p in cut})
        self.assertIn("切断线已全部拿下", dh.ev.earlier(doc, state, {"id": "cut"}, world)[0])

    def test_only_the_last_answers_are_kept(self):
        doc, _ = load("mid_0911")
        state = {"last": "1939-09-11T01:00:00"}
        for n in range(5):
            dh.ev.remember(doc, state, {"id": "slow:POL"}, {"text": f"第 {n} 次", "effect": {"kind": "keep"}})
            dh.ev.remember(doc, state, {"id": "pocket:POL:7"}, {"text": "x", "effect": {"kind": "keep"}})
        self.assertEqual([r["text"] for r in state["choices"]["slow:POL"]], ["第 2 次", "第 3 次", "第 4 次"])
        self.assertEqual(set(state["choices"]), {"slow:POL"})  # a pocket is asked about only once
        self.assertEqual(len(dh.ev.earlier(doc, state, {"id": "slow:POL"})), 3)

    def test_the_chosen_encirclement_is_worked_on_and_kept(self):
        q, state, rec = self.beat_with_cuts("cut")
        self.assertEqual(q["options"][0]["effect"], {"kind": "keep"})
        self.assertIn("切断", q["options"][0]["text"])
        self.assertTrue(any("补给枢纽" in c for c in q["facts"]["剩下的城市"]))  # the state of the railways near a big city
        chosen = next(o for o in q["options"] if o["effect"]["kind"] == "cut")["effect"]["cut"]
        op = state["operation"]
        self.assertEqual((op["cut"], op["by"]), (chosen, "commander"))
        self.assertGreaterEqual(op["trapped"], 3)
        json.dumps(state)
        # the next beat does not ask again and stays with it, whatever the rules would prefer
        doc, pview = load("mid_0911")
        asked = []
        dh.decide_core(doc, pview, SeeingWorld(doc), {}, state, lambda s, qs: asked.extend(qs) or {"reply": None})
        self.assertNotIn("cut", [x["id"] for x in asked])
        self.assertEqual((state["operation"]["cut"], state["operation"]["by"]), (chosen, "commander"))

    def test_no_encirclement_for_a_while(self):
        q, state, rec = self.beat_with_cuts("no_cut")
        self.assertIsNone(state["operation"])
        self.assertTrue(all(r["trap"] == 0 for r in rec["focus"]))
        doc, _ = load("mid_0911")
        self.assertTrue(focus.lasts(state["no_cut"], doctrine.game_time(doc)))
        self.assertFalse(focus.lasts(state["no_cut"], doctrine.game_time(doc) + timedelta(hours=97)))

    def test_the_rules_choice_leaves_the_operation_to_the_rules(self):
        _, state, _ = self.beat_with_cuts("keep")
        self.assertTrue(state["operation"])
        self.assertNotIn("by", state["operation"])

    def test_no_stall_in_the_opening_days(self):
        doc, pview = load("mid_0911")
        state = doctrine.load_state(doc)
        now = doctrine.game_time(doc)
        state["progress"] = {"POL": [[(now - timedelta(days=d)).isoformat(), 1.0] for d in (6, 5, 4, 3, 2, 1)]}
        self.assertFalse(doctrine.campaign_progress(state, "POL", now)["stalled"])
        self.assertTrue(doctrine.campaign_progress(slow_state(doc), "POL", now)["stalled"])

    def test_questions_not_repeated_within_cooldown(self):
        doc, pview = load("mid_0911")
        state = slow_state(doc)
        asked = []

        def ask(situation, questions):
            asked.append([q["id"] for q in questions])
            return {"reply": {"choices": []}}
        dh.decide_core(doc, pview, FakeWorld(doc), {}, state, ask)
        dh.decide_core(doc, pview, FakeWorld(doc), {}, state, ask)
        self.assertEqual(len(asked), 1)

    def test_read_choices(self):
        qs = [{"id": "a", "options": [{"id": 0}, {"id": 1}], "default": 0},
              {"id": "b", "options": [{"id": 0}, {"id": 1}, {"id": 2}], "default": 0}]
        rows = dh.read_choices(qs, {"choices": [{"event_id": "b", "option": 2, "reason": "x"},
                                                {"event_id": "a", "option": "1"}]})
        self.assertEqual([(r["option"], r["source"]) for r in rows], [(0, "default"), (2, "model")])
        self.assertEqual([r["option"] for r in dh.read_choices(qs, None)], [0, 0])

    def test_prompt_is_generic(self):
        text = dh.PROMPT_FILE.read_text(encoding="utf-8")
        for word in ("波兰", "德国", "法国", "POL", "GER", "FRA"):
            self.assertNotIn(word, text)


if __name__ == "__main__":
    unittest.main()
