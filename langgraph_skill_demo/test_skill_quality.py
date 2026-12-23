import unittest
from skill_quality import source_warning, assess, compare, actions, update, verdict, weighted

ROW = dict(step=1, valid=True, action="look", observation="in room", feedback="room")
RUN = dict(task="pick",task_id="t",split="valid_unseen",model="m",game="g",
           status="success",success=True,trace=[ROW],retrieved_skill_ids=["s"],step_count=1)
GRADE = dict(generality=4, economy=4, completeness=4,boundary=4)


class QualityTests(unittest.TestCase):
    def test_evidence(self):
        skill = dict(steps=["observe"], evidence=[ROW])
        self.assertEqual(assess(skill,RUN,GRADE)["score"],1)
        with self.assertRaises(ValueError):
            assess(dict(skill,evidence=[dict(ROW,feedback="fabrication")]), RUN,GRADE)

    def test_no_hit_or_error(self):
        for r in (dict(RUN,retrieved_skill_ids=[]),dict(RUN,status="model_error"),
                  dict(RUN,retrieved_skill_ids=["s","z"]),dict(RUN,skill_errors=["timeout"])):
            result = update(.9,[r],"s")
            self.assertEqual(result["n"],0)
            self.assertIsNone(result["revised"])
            self.assertIsNone(result["online"])

    def test_smoothing(self):
        q = update(.93,[RUN,dict(RUN,task_id="b")],"s")
        self.assertEqual(q["metrics"]["success"],.75)
        self.assertAlmostEqual(q["quality"],.89805,places=4)
        self.assertAlmostEqual(q["coverage"],.55)
        self.assertIsNone(q["metrics"]["efficiency"])

    def test_loop(self):
        r = dict(RUN,trace=[ROW,dict(ROW,step=2),dict(ROW,step=3,feedback="Nothing happens.")])
        self.assertEqual(actions(r)["invalid"],[3])
        self.assertEqual(actions(r)["potential_loops"],[2])
        self.assertLess(update(.8,[r],"s")["adjusted_online"],update(.8,[r],"s")["online"])

    def test_no_duplicate(self):
        with self.assertRaises(ValueError):
            update(.5,[RUN,RUN],"s")

    def test_complete(self):
        rs=[dict(RUN,task_id=str(i),reference_steps=1,transfer_group=str(i%2)) for i in range(5)]
        q=update(.8,rs,"s")
        self.assertAlmostEqual(q["coverage"],1)
        self.assertEqual(q["metrics"]["stability"],1)

    def test_reject_mismatch(self):
        with self.assertRaises(ValueError):
            compare(RUN,dict(RUN,task_id="other"))

    def test_failure(self):
        failure = dict(RUN,status="failed",success=False)
        pair=compare(RUN,failure)
        self.assertIsNone(pair["step_count_saving"])
        self.assertEqual(verdict([pair]),"review")
        self.assertEqual(verdict([compare(failure,RUN)]),"trial")
        self.assertEqual(verdict([], [pair]),"review")
        self.assertEqual(update(.9,[failure],"s")["status"],"review")

    def test_empty(self):
        self.assertEqual(weighted({},{}),(None,0))


    def test_literal(self):
        skill = dict(name="clean cloth", description="clean cloth", steps=["wash it"])
        self.assertEqual(source_warning(skill,"clean-Cloth-None-Cabinet-1"),"cloth")
        self.assertIsNone(source_warning(skill,"clean-Bowl-None-Cabinet-1"))
