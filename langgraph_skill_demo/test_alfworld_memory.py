import unittest
from policies.alfworld_memory import build_memory
from policies.llm_policy import decision_payload
from environments.alfworld_tools import ALFWorldTools


def event(text, valid=True):
    return dict(action="look", valid=valid, feedback=text)


class MemoryTests(unittest.TestCase):
    def test_closed(self):
        t = [event("You arrive at drawer 1. The drawer 1 is closed.")]
        m = build_memory(t, ["go to drawer 1","go to bed 1"])
        self.assertEqual(m["unvisited"], ["bed 1"])
        self.assertEqual(m["closed_not_inspected"], ["drawer 1"])
        self.assertFalse(m["inspected"])
        t += [event("You open the drawer 1. The drawer 1 is open. In it, you see a book 1."),
              event("You close the drawer 1.")]
        m = build_memory(t, [])
        self.assertEqual(m["known_objects"], {"book 1":"drawer 1"})
        self.assertFalse(m["closed_not_inspected"])
        self.assertFalse(m["open_now"])

    def test_inventory(self):
        t = [event("You arrive at bed 1. On the bed 1, you see a mug 1."),
             event("You pick up the mug 1 from the bed 1."),
             event("You move the mug 1 to the desk 1.",False)]
        self.assertEqual(build_memory(t,[])["holding"], "mug 1")
        t.extend([event("You heat the mug 1 using the microwave 1."),
                  event("You move the mug 1 to the desk 1.")])
        m=build_memory(t,[])
        self.assertEqual(m["known_objects"],{"mug 1":"desk 1"})
        self.assertEqual(m["last_operations"],{"mug 1":"heat"})
        self.assertIsNone(m["holding"])
        self.assertFalse(build_memory([],[])["known_objects"])

    def test_window(self):
        t = [event("You arrive at bed 1. On it, you see a book 1.")]+[event("room")]*30
        s = dict(trace=t,task="x",agent_context="[]",observation="room",
                 action_spec=ALFWorldTools(None).action_spec(),allowed_actions=[])
        self.assertEqual(decision_payload(s)["episode_memory"]["known_objects"]["book 1"],"bed 1")
        self.assertNotIn("episode_memory",decision_payload(dict(s,use_memory=False)))
        self.assertEqual(len(decision_payload(s)["history"]),24)
        self.assertEqual(len(decision_payload(dict(s,history_limit=12))["history"]),12)
        web = decision_payload(dict(s,action_spec={"tools":[{"name":"click"}]},observation="{}"))
        self.assertEqual(len(web["history"]),12)
        self.assertNotIn("episode_memory",web)
