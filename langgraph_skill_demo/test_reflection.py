import unittest
from unittest.mock import patch
from core.runner import build_graph
from environments.mock import MockEnvironment
from policies.llm_policy import decision_payload
from policies.reflection import Reflection, detect, reflect
from skill_hooks import SkillHooks


def row(i, action="look"):
    return dict(step=i, action=action, observation="room", feedback="room",
                allowed_actions=["look"], valid=True)


class ReflectionTests(unittest.TestCase):
    def test_no_progress(self):
        self.assertFalse(detect([row(1), row(2)])[0])
        self.assertTrue(detect([row(i) for i in range(3)])[0])
        self.assertFalse(detect([dict(row(i),feedback=str(i)) for i in range(3)])[0])

    def test_loop_threshold(self):
        self.assertEqual(detect([row(i,str(i%4)) for i in range(10)]),(False,6))
        self.assertEqual(detect([row(i,str(i%5)) for i in range(10)]),(False,5))

    @patch("policies.reflection.deepseek_json")
    def test_budget_and_injection(self, model):
        model.return_value=Reflection(cause="stuck",lessons=["try another"],evidence_steps=[1])
        seen=[]
        def choose(s):
            seen.append(decision_payload(s).get("reflection_advice",[]))
            return "illegal"
        result=build_graph(MockEnvironment(),SkillHooks(),choose,80,reflector=reflect).invoke(
            {},config={"recursion_limit":170})
        self.assertEqual(result["step_count"],80)
        self.assertFalse(seen[2])
        self.assertTrue(seen[3])
        self.assertIn(["try another"],seen[10])
        self.assertEqual([(e["type"],e["step"]) for e in result["reflections"]],
                         [("loop",10),("loop",20),("failure",80)])
        self.assertEqual(model.call_count,3)
        self.assertIsNone(result["candidate_skill"])

    @patch("policies.reflection.deepseek_json")
    def test_no_technical_lessons(self,model):
        for status in ("model_error","environment_error","no_legal_actions"):
            self.assertFalse(reflect(dict(status=status,trace=[row(1)]),True))
        model.assert_not_called()

    @patch("policies.reflection.deepseek_json",side_effect=TimeoutError("timeout"))
    def test_reflection_failure_is_logged(self,model):
        r=build_graph(MockEnvironment(),SkillHooks(),lambda s:"illegal",12,reflector=reflect).invoke(
            {},config={"recursion_limit":40})
        self.assertEqual(r["step_count"],12)
        self.assertEqual(r["reflections"][-1]["error"],"timeout")
