import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from experience import history, induction, summarize, action_path


def trial(uid, feedback="You turn on the desklamp 1.", status="success"):
    return dict(game="look_at_obj_in_light-CD-None-DeskLamp-302", task_id=uid,
                task="inspect", split="valid_seen", status=status, success=status=="success",
                trace=[dict(step=1, valid=True, action="use desklamp 1", feedback=feedback)])


class ExperienceTests(unittest.TestCase):
    def test_exact_merge_keeps_independent_refs_across_rounds(self):
        from types import SimpleNamespace
        from skill_tools.save_tool import merged_evidence

        def source(uid):
            row = dict(trial(uid)["trace"][0], source_id=uid)
            return SimpleNamespace(steps=["activate"], evidence=[row])

        a, b, c = (source(uid) for uid in "abc")
        a.evidence = merged_evidence(a.steps, [a, b])
        row, = merged_evidence(a.steps, [c, a, b])
        self.assertEqual([r["source_id"] for r in row["supporting_steps"]], ["c","a","b"])
        self.assertIsNone(merged_evidence(["unverified"], [a, b]))

    def test_repeat_support_and_counterexample_are_distinct_scenes(self):
        with TemporaryDirectory() as tmp:
            first = trial("one")
            for run in [first, first, trial("two"), trial("three", "Nothing happens.", "step_limit"),
                        trial("four", "unknown", "step_limit"), trial("error", status="model_error")]:
                history(tmp, run, record=True)
            rows = history(tmp, trial("next"))
            self.assertEqual(len(rows), 4)
            pattern, = induction(rows)["patterns"]
            self.assertEqual((pattern["confirmed"], pattern["rejected"]), (2, 1))
            self.assertTrue(pattern["possible_conflict"])
            self.assertEqual(induction(rows)["successful_paths"], {"use": 2})
            self.assertEqual(len(history(tmp, first)), 3)
            self.assertFalse(history(tmp, dict(first, split="valid_unseen")))
            self.assertFalse(history(tmp, dict(first, game="other-task")))

    def test_same_scene_never_counts_twice_or_refutes_on_timeout(self):
        run = trial("one", status="step_limit")
        run["trace"].append(dict(run["trace"][0], step=2))
        row = summarize(run)
        self.assertEqual(induction([row,row])["patterns"], [])
        self.assertFalse(induction([row])["successful_paths"])
        self.assertTrue(all(f["result"]=="confirmed" for f in row["facts"]))

    def test_paths_keep_source_variation(self):
        row = dict(facts=[dict(command=f"take cd {i} from shelf {place}", result="confirmed")
                          for i, place in enumerate([7,7,2])])
        self.assertEqual(action_path(row), "take@source1 take@source1 take@source2")

    def test_no_reuse_of_history_for_validation(self):
        from closed_loop import learn
        from skill_tools import store
        with TemporaryDirectory() as tmp, patch.object(store, "SKILLS_DIR", Path(tmp)):
            history(tmp, trial("prior"), record=True)
            with self.assertRaisesRegex(ValueError, "prior experience"):
                learn(Path(tmp), dict(library=tmp), trial("new"), prepared=[{}],
                      validation=["prior","a","b"])

    def test_drop_retake_probed_as_a_unit_and_not_taught(self):
        from loop_support import deletion_probes
        from multi_extract import Parts, extract_skills
        run = trial("scene")
        run["trace"] = [dict(step=i, valid=True, observation="room", action=cmd, feedback="ok")
                        for i,cmd in enumerate(["move cd 1 to desk 1","look",
                                               "take cd 1 from desk 1","use desklamp 1"],1)]
        with TemporaryDirectory() as tmp, patch("environments.alfworld_adapter.ALFWorldAdapter"), patch(
                "evolution.replay", side_effect=[dict(success=True),dict(success=True,trace=[
                    dict(step=4,observation="light on")])]) as replay:
            kept = deletion_probes(Path(tmp), run, dict(config="",data="",split="valid_seen"))
        self.assertEqual(replay.call_args.args[2], [1,2,3])
        result = Parts(skills=[dict(name="bad",description="must park",steps=["put down"],
                                    source_steps=[1],insight="desk")])
        context = induction([summarize(trial("previous"))])
        with patch("skill_tools.extract_tool.candidates",return_value=[]), patch(
                "multi_extract.deepseek_json",return_value=result) as model:
            self.assertFalse(extract_skills("inspect",run["trace"],replay_trace=kept,experience=context))
        self.assertEqual(model.call_args.args[1]["prior_experience"],context)
