import unittest
from contextlib import nullcontext
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from skill_tools.learn_rule import Contrast, learn_rule
from skill_tools.schemas import Skill


class LearningTests(unittest.TestCase):
    def test_replay_compares_but_never_replaces_original_evidence(self):
        from unittest.mock import patch
        from multi_extract import Parts, extract_skills

        search = dict(step=1, valid=True, observation="room", action="look", feedback="box")
        use = dict(search, step=3, action="open box", feedback="original")
        item = dict(name="discover", description="closed container", steps=["inspect"], source_steps=[1])
        result = Parts(skills=[dict(item, insight="look reveals box"),
                               dict(item, name="open", insight="   ")])
        with patch("skill_tools.extract_tool.candidates", return_value=[]), patch(
                "multi_extract.deepseek_json", return_value=result) as model:
            drafts = extract_skills("find item", [search, use], replay_trace=[dict(use, feedback="replayed")])
        data = model.call_args.args[1]
        self.assertEqual(data["successful_replay"], {
            "omitted": [1], "retained": [3], "changed_feedback": {3: "replayed"}})
        self.assertEqual(data["trace"][1]["feedback"], "original")
        self.assertEqual([s["name"] for s in drafts], ["discover"])
        self.assertEqual(drafts[0]["evidence"][0]["step"], 1)
        self.assertNotIn("insight", drafts[0])

    def test_graph_passes_skill_guidance_without_private_metadata(self):
        import json
        from core.runner import build_graph
        from environments.mock import MockEnvironment
        from policies.llm_policy import choose_first_legal_action
        from skill_hooks import SkillHooks

        visible = dict(id="skill-0001", name="take", description="Pick up an object",
                       steps=["take object from shelf"], preconditions="Object visible",
                       effects="Object held", success_criteria="Check inventory",
                       recovery_rules=["Open the container first"])
        hooks = SkillHooks()
        hooks.search = lambda task: [dict(visible, evidence=[1], loop_score=1, usage={})]
        graph = build_graph(MockEnvironment(), hooks, choose_first_legal_action)
        self.assertEqual(json.loads(graph.invoke({})["agent_context"]), [visible])

    def test_verified_operation_gets_a_slot_only_after_screening(self):
        from loop_support import screen
        drafts = [dict(name=name, evidence=[{}]) for name in ("take", "move", "heat", "cool")]
        for draft in drafts[2:]:
            draft["evidence"][0]["changes"] = {"last_operations": {"egg 1": draft["name"]}}
        grades = [dict(score=s) for s in (.95, .9, .8, .55)]
        with TemporaryDirectory() as tmp, patch("loop_support.review", return_value={}), \
                patch("loop_support.assess", side_effect=grades):
            results = screen(Path(tmp), {"task_id": "trial"}, drafts)
        self.assertEqual([item["name"] for item in results], ["heat", "take", "move"])

    def test_cumulative_replay_rejects_joint_removal(self):
        from loop_support import deletion_probes
        rows = [dict(step=i, observation="room", action="look", feedback="room", valid=True)
                for i in (1, 2)]
        source = dict(trace=rows, task_id="scene")
        opts = dict(config="config", data="data", split="valid_seen")
        with TemporaryDirectory() as tmp, patch("environments.alfworld_adapter.ALFWorldAdapter"), \
                patch("evolution.replay") as replay:
            replay.side_effect = [
                dict(success=True),
                dict(success=True, trace=[dict(step=2, observation="confirmed")]),
                dict(success=False, trace=[]),
            ]
            kept = deletion_probes(Path(tmp), source, opts)
        self.assertEqual(replay.call_args.args[2], [1, 2])
        self.assertEqual([r["step"] for r in kept], [2])
        self.assertEqual(kept[0]["feedback"], "confirmed")
        self.assertEqual(rows[1]["feedback"], "room")

    def test_effect_evidence_and_policy_fields(self):
        from multi_extract import Parts, extract_skills
        from loop_support import public_skill
        from closed_loop import review_drafts
        part = dict(name="heat", description="heat held food", steps=["heat held item"],
                    source_steps=[7], insight="Heating works directly", preconditions="holding food", effects="hot food",
                    success_criteria="environment confirms heat")
        trace = [dict(step=7, valid=True, action="heat egg 1 with microwave 1",
                      feedback="You heat the egg 1 using the microwave 1.")]
        with patch("multi_extract.deepseek_json", return_value=Parts(skills=[part])), \
                patch("skill_tools.extract_tool.candidates", return_value=[]), \
                patch("closed_loop.candidates", return_value=[]):
            drafts = review_drafts(extract_skills("heat egg", trace))
        self.assertEqual(drafts[0]["evidence"][0]["changes"]["last_operations"], {"egg 1":"heat"})
        visible = public_skill(drafts[0])
        for key in ("preconditions", "effects", "success_criteria"):
            self.assertEqual(visible[key], part[key])
        self.assertNotIn("evidence", visible)

    def test_composite_uses_outer_boundaries_only(self):
        from skill_tools.save_tool import skill_conditions
        source = Skill(id="a", name="first", description="first", steps=["take"],
                       preconditions="empty hands", effects="holding", success_criteria="picked up")
        end = Skill(id="b", name="last", description="last", steps=["put"],
                    preconditions="holding", effects="placed", success_criteria="moved")
        self.assertEqual(skill_conditions(["take", "put"], [end, source]),
                         dict(preconditions="empty hands", effects="placed", success_criteria="moved"))
        self.assertEqual(skill_conditions(["take", "unknown"], [end, source]), {})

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
