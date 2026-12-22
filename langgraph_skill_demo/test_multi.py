import unittest
from multi_quality import attribute
from skill_hooks import SkillHooks

def sample():
    return {frozenset(s):dict(task_id='t',trace=[dict(observation='x')],model='m',
        retrieved_skill_ids=list(s),status='success',success=True,skill_errors=[],step_count=v,tokens=v*100)
        for s,v in [('',10),('A',8),('B',11),('AB',6)]}

class MultiTests(unittest.TestCase):
    def test_interaction(self):
        q=attribute(sample())
        self.assertEqual(q['A']['steps_saved'],3.5)
        self.assertEqual(q['B']['tokens_saved'],50)
    def test_failure(self):
        r=sample()
        r[frozenset('A')]['success']=False
        q=attribute(r)
        self.assertEqual(q['A']['success'],-.5)
        self.assertIsNone(q['B']['steps_saved'])
    def test_missing(self):
        r=sample()
        r.pop(frozenset('A'))
        with self.assertRaises(ValueError):attribute(r)
    def test_mismatch(self):
        r=sample()
        r[frozenset('A')]['retrieved_skill_ids']=[]
        with self.assertRaises(ValueError):attribute(r)
    def test_hook(self):
        h=SkillHooks()
        for v in (None,{},[{},{}]):
            h.extract=lambda *_:v
            self.assertEqual(h.extract_skill('t',[]),v)
        h.extract=lambda *_:[1]
        with self.assertRaises(TypeError):h.extract_skill('t',[])
