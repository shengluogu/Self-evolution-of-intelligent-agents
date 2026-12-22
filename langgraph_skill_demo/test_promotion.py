import unittest
from promotion import evaluate

def pairs(*costs):
    for i,c in enumerate(costs):
        a=dict(task_id=i,trace=[dict(observation="s")],step_count=20,tokens=2000,
               retrieved_skill_ids=["s"],success=True)
        yield a,dict(a,step_count=c,tokens=c*100)

class PromotionTest(unittest.TestCase):
    def test_clear(self):
        r=evaluate(list(pairs(19,18,17)))
        self.assertEqual(r["probability"],.9375)
        self.assertEqual(r["status"],"晋升")
        self.assertEqual(evaluate(list(pairs(21,22,23)))["status"],"保留")

    def test_ties(self):
        self.assertEqual(evaluate(list(pairs(18,18,20)))["status"],"补测")
        self.assertEqual(evaluate(list(pairs(18,18,20,20,20)))["status"],"暂缓")
        self.assertEqual(evaluate(list(pairs(18,18,20,20,18)))["status"],"晋升")

    def test_guard(self):
        for edit in (dict(success=False),dict(retrieved_skill_ids=[])):
            p=list(pairs(10,10,10,10,10))
            p[0][1].update(edit)
            self.assertEqual(evaluate(p)["status"],"否决")

    def test_pairing(self):
        p=list(pairs(10))
        with self.assertRaises(ValueError):
            evaluate(p+p)
        p[0][1]["task_id"]=123
        with self.assertRaises(ValueError):
            evaluate(p)

    def test_recovery(self):
        p=list(pairs(30,30,30))
        for a,b in p:
            a["success"]=False
        self.assertEqual(evaluate(p)["status"],"晋升")

    def test_expensive_outlier(self):
        self.assertEqual(evaluate(list(pairs(19,19,19,19,80)))["status"],"暂缓")
