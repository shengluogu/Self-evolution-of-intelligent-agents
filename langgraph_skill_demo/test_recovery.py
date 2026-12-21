import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from core.contracts import Snapshot, ValidationResult
from core.runner import build_graph
from policies.recovery import learning_trace, recoveries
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
