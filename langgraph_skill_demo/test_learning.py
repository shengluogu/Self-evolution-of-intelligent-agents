import unittest
from contextlib import nullcontext
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from skill_tools.learn_rule import Contrast, learn_rule
from skill_tools.schemas import Skill


class LearningTests(unittest.TestCase):
    def test_paired_draft_is_gated_and_survives_ranking(self):
        from closed_loop import failure_path, prepare, publish, ranked, store, write

        self.addCleanup(store.configure, store.SKILLS_DIR)
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            db = root / "library"
            store.configure(db)
            original = Skill(id="skill-0007", name="heat", description="heat food",
                             steps=["heat"], recovery_rules=["old"])
            store.save(original)
            common = dict(task_id="trial", task="heat food", split="valid_seen",
                          retrieved_skill_ids=[original.id], retrieved_skills=[original.model_dump()])
            failure = failure_path(db, common)
            failure.parent.mkdir()
            write(failure, dict(common, success=False, status="step_limit",
                                trace=[dict(step=1, valid=True, action="close", feedback="closed")]))
            source = dict(common, success=True,
                          trace=[dict(step=2, valid=True, action="heat", feedback="heated")])
            rule = Contrast(rule="Use heat", failed_steps=[1], successful_steps=[2])
            with patch("closed_loop.logging_to", return_value=nullcontext()), \
                    patch("skill_tools.learn_rule.deepseek_json", return_value=rule):
                skills = prepare(root, source)
            self.assertEqual(skills[0]["recovery_rules"], ["old", "Use heat"])
            self.assertNotIn("evidence", skills[0])
            decision = dict(selected=[], quality={skills[0]["id"]: .5})
            self.assertEqual(publish(root, db, skills, decision), [])
            self.assertEqual(store.load_all(), [original])
            decision["selected"] = [skills[0]["id"]]
            saved, = publish(root, db, skills, decision)
            self.assertEqual(saved["id"], original.id)
            self.assertEqual(saved["evidence"][-1]["failure"][0]["step"], 1)
            with patch("closed_loop.search_skill", return_value=[saved]):
                chosen, = ranked("heat food", root)
            self.assertEqual(chosen, dict(skills[0], id=original.id))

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
