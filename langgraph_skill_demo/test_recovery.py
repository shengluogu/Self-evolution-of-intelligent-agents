import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from core.contracts import Snapshot, ValidationResult
from core.runner import build_graph
from policies.recovery import learning_trace, recoveries, temperature_correction
from skill_hooks import SkillHooks
from skill_tools import store
from skill_tools.schemas import ExtractOutput, SaveOutput, Skill


OPEN = "open fridge 1"
TAKE = "take apple 1 from fridge 1"


class Fridge:
    def reset(self):
        self.allowed = [OPEN]
        return Snapshot("get apple", "closed", self.allowed)

    def validate_action(self, action):
        return ValidationResult(action in self.allowed, "unavailable")

    def step(self, action):
        self.allowed = [TAKE] if action == OPEN else []
        return Snapshot("get apple", "opened" if action == OPEN else "taken", self.allowed,
                        done=action == TAKE, won=action == TAKE)


def run(actions, hooks, recovery=True):
    graph = build_graph(Fridge(), hooks, lambda state: actions[state["step_count"]],
                        max_steps=len(actions), recovery=recovery)
    return graph.invoke({})


class RecoveryTests(unittest.TestCase):
    def test_temperature_follows_confirmed_item_not_destination(self):
        cool = "cool apple 1 with fridge 1"
        move = "move apple 1 to microwave 1"
        heat = "heat apple 1 with microwave 1"
        state = dict(task="put a cold apple in microwave.", trace=[],
                     allowed_actions=[heat, move, "go to fridge 1"])
        proposal = {"tool": "execute", "command": heat}
        self.assertEqual(temperature_correction(state, proposal)["replacement"], "go to fridge 1")
        state["trace"] = [dict(action=cool, valid=True, allowed_actions=[cool],
                               feedback="You cool the apple 1 using the fridge 1.")]
        self.assertIsNone(temperature_correction(state, move))
        self.assertEqual(temperature_correction(state, heat)["replacement"], move)
        state["trace"][0]["feedback"] = "Nothing happens."
        self.assertEqual(temperature_correction(state, move)["replacement"], "go to fridge 1")
        state["allowed_actions"] = [move]
        self.assertIsNone(temperature_correction(state, move))

    def test_do_not_transfer_temperature_between_objects(self):
        heat = "heat egg 1 with microwave 1"
        move = "move egg 2 to microwave 1"
        state = dict(task="heat some egg and put it in fridge.",
                     allowed_actions=[move, "heat egg 2 with microwave 1"],
                     trace=[dict(action=heat, valid=True, allowed_actions=[heat],
                                 feedback="You heat the egg 1 using the microwave 1.")])
        self.assertEqual(temperature_correction(state, move)["replacement"], "heat egg 2 with microwave 1")
        state["task"] = "put an egg in microwave."
        self.assertIsNone(temperature_correction(state, move))

    def test_hot_egg_must_be_heated_before_placement(self):
        class Kitchen:
            def reset(self):
                return Snapshot("put a hot egg in fridge.", "You pick up the egg 3.",
                                ["cool egg 3 with fridge 1", "move egg 3 to fridge 1", "go to microwave 1"])

            def validate_action(self, action):
                return ValidationResult(True)

            def step(self, action):
                return Snapshot("put a hot egg in fridge.", "arrived", done=True)

        for proposal in ("move egg 3 to fridge 1", "cool egg 3 with fridge 1"):
            state = build_graph(Kitchen(), SkillHooks(), lambda s: proposal, goal_check=True).invoke({})
            self.assertEqual(state["trace"][0]["action"], "go to microwave 1")
            self.assertEqual(state["trace"][0]["goal_check"]["proposal"], proposal)
            original = build_graph(Kitchen(), SkillHooks(), lambda s: proposal).invoke({})
            self.assertEqual(original["trace"][0]["action"], proposal)

    def test_correct_existing_skill_and_keep_evidence(self):
        hooks = SkillHooks(extract="a_module:extract_skill", save="a_module:save_skill")
        old = Skill(id="skill-0001", name="get", description="fetch item", steps=["take"])
        steps = ["open if closed", "take"]
        draft = ExtractOutput(is_new=True, name="get", description="fetch item",
                              steps=steps, source_steps=[2, 3])
        merged = SaveOutput(duplicate_ids=[old.id], name="get", description="fetch item", steps=steps)
        with TemporaryDirectory() as directory, patch.object(store, "SKILLS_DIR", Path(directory)), \
                patch("skill_tools.extract_tool.deepseek_json", return_value=draft) as extract, \
                patch("skill_tools.save_tool.deepseek_json", return_value=merged):
            store.save(old)
            state = run([TAKE, OPEN, TAKE], hooks)
            self.assertEqual(state["save_result"], {"action": "merged", "id": old.id})
            self.assertEqual(len(state["trace"]), 3)
            payload = extract.call_args.args[1]
            self.assertEqual(payload["skills"][0]["steps"], ["take"])
            self.assertEqual([row["step"] for row in payload["trace"]], [2, 3])
            saved, = store.load_all()
            self.assertEqual(saved.steps, old.steps)
            self.assertEqual(saved.recovery_rules, [state["recovery_events"][0]["rule"]])
            self.assertEqual(saved.evidence[0]["recovery"]["rejected"], TAKE)
            run([TAKE, OPEN, TAKE], hooks)
            repeated, = store.load_all()
            self.assertEqual(repeated.recovery_rules, saved.recovery_rules)
            self.assertEqual(repeated.evidence, saved.evidence)
            draft.steps, draft.source_steps = ["open"], [2]
            self.assertEqual(run([TAKE, OPEN, TAKE], hooks)["skill_status"], "no_candidate")

    def test_failed_episode_only_logs_local_recovery(self):
        hooks = SkillHooks()
        hooks.extract = Mock()
        state = run(["go to fridge 1", OPEN], hooks)
        self.assertEqual(state["recovery_events"][0]["kind"], "skip_navigation")
        self.assertEqual(state["skill_status"], "skipped_failed_task")
        hooks.extract.assert_not_called()

    def test_retry_once_and_keep_original_on_empty_search(self):
        hooks = SkillHooks()
        hooks.search = Mock(side_effect=[[{"id": "original"}], []])
        actions = [TAKE] * 4 + [OPEN, TAKE]
        state = run(actions, hooks)
        self.assertEqual(state["retry_search"]["step"], 2)
        self.assertEqual(hooks.search.call_count, 2)
        self.assertIn(TAKE, hooks.search.call_args.args[0])
        self.assertEqual(state["retrieved_skill_ids"], ["original"])
        hooks.search = Mock(return_value=[])
        self.assertNotIn("recovery_events", run(actions, hooks, recovery=False))
        hooks.search.assert_called_once_with("get apple")

    def test_same_target_and_actual_feedback_required(self):
        trace = run(["go to fridge 1", OPEN], SkillHooks())["trace"]
        trace[1]["action"] = {"tool": "execute", "command": OPEN}
        self.assertEqual(len(recoveries(trace)), 1)
        for change in ({"environment_error": True}, {"feedback": "Nothing happens."},
                       {"allowed_actions": []}):
            self.assertEqual(recoveries([trace[0], {**trace[1], **change}]), [])
        trace[0]["action"] = "go to fridge 11"
        self.assertEqual(recoveries(trace), [])

    def test_only_redundant_observations_collapsed(self):
        row = dict(action="look", valid=True, feedback="room", allowed_actions=["look"])
        trace = [dict(row, step=1), dict(row, step=2), dict(row, step=3, feedback="changed")]
        self.assertEqual([r["step"] for r in learning_trace(trace, [])], [1, 3])
        self.assertEqual(len(trace), 3)
