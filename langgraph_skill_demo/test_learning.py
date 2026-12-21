import unittest
from unittest.mock import patch

from policies.exploration import exploration_memory
from skill_tools.learn_rule import Contrast, learn_rule
from skill_tools.schemas import Skill


class LearningTests(unittest.TestCase):
    def test_memory_distinguishes_arrival_inspection_and_movement(self):
        trace = []

        def observe(feedback):
            trace.append({"valid": True, "feedback": feedback})
            return exploration_memory(trace)

        memory = observe("You arrive at fridge 1. The fridge 1 is closed.")
        self.assertEqual(memory["visited_only"], ["fridge 1"])
        self.assertEqual(memory["inspected"], {})
        memory = observe("You open the fridge 1. The fridge 1 is open. In it, you see a egg 3.")
        self.assertEqual(memory["visited_only"], [])
        self.assertEqual(memory["inspected"]["fridge 1"], ["egg 3"])
        observe("You pick up the egg 3 from the fridge 1.")
        trace.extend([{"valid": False, "feedback": "You arrive at cabinet 1."}] * 15)
        memory = observe("On the countertop 1, you see nothing.")
        self.assertEqual(memory["holding"], "egg 3")
        self.assertEqual(memory["inspected"], {"fridge 1": [], "countertop 1": []})
        memory = observe("You move the egg 3 to the countertop 1.")
        self.assertIsNone(memory["holding"])
        self.assertEqual(memory["inspected"]["countertop 1"], ["egg 3"])
        self.assertEqual(exploration_memory([])["inspected"], {})

    @patch("skill_tools.learn_rule.deepseek_json")
    def test_rule_needs_both_traces_and_preserves_existing_skill(self, model):
        skill = Skill(id="skill-0001", name="heat", description="heat food",
                      steps=["heat"], recovery_rules=["old"])
        common = dict(task_id="trial", task="heat food", retrieved_skill_ids=[skill.id])
        failed = dict(common, success=False, status="step_limit", trace=[
            dict(step=1, valid=True, action="close microwave 1", feedback="closed"),
            dict(step=2, valid=False, action="heat", feedback="invalid")])
        success = dict(common, success=True, trace=[
            dict(step=3, valid=True, action="heat food", feedback="heated")])
        with self.assertRaises(ValueError):
            learn_rule(skill, failed, dict(success, task_id="different"))
        model.assert_not_called()
        model.return_value = Contrast(rule="Use heat", failed_steps=[1], successful_steps=[3])
        candidate = learn_rule(skill, failed, success)
        self.assertEqual(skill.recovery_rules, ["old"])
        self.assertEqual(candidate.recovery_rules, ["old", "Use heat"])
        self.assertEqual(candidate.evidence[-1]["failure"][0]["step"], 1)
        self.assertIsNone(learn_rule(candidate, failed, success))
        for bad_refs in ([], [2], [99]):
            model.return_value.failed_steps = bad_refs
            self.assertIsNone(learn_rule(skill, failed, success))
        model.return_value.failed_steps = [1]
        model.return_value.successful_steps = [999]
        self.assertIsNone(learn_rule(skill, failed, success))
