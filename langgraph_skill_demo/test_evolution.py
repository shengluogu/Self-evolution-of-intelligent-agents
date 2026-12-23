import unittest
from evolution import choose


def run(steps=10,win=True,hit=True):
    return dict(task_id="t",trace=[dict(observation="room")],step_count=steps,tokens=steps*100,
                success=win,retrieved_skill_ids=["s"] if hit else [],
                diagnostics=dict(invalid=[],potential_loops=[]))


class SelectionTest(unittest.TestCase):
    def test_improvement(self):
        d=choose(dict(parent=[run(),run()],compact=[run(6),run()]))
        self.assertEqual(d["winner"],"compact")
        self.assertIsNone(d["profiles"]["compact"]["composition"])

    def test_regression_and_miss(self):
        for row in (run(1,False),run(1,hit=False)):
            d=choose(dict(parent=[run(),run()],repair=[row,run(2)]))
            self.assertEqual(d["winner"],"parent")

    def test_success_priority(self):
        d=choose(dict(parent=[run(),run(win=False)],repair=[run(20),run(20)],compact=[run(1),run(win=False)]))
        self.assertEqual(d["winner"],"repair")

    def test_small_gain(self):
        self.assertEqual(choose(dict(parent=[run(50)],repair=[run(49)]))["winner"],"parent")

    def test_mismatch(self):
        with self.assertRaises(ValueError):
            choose(dict(parent=[run()],repair=[dict(run(),task_id="b")]))
