import unittest
from policies.alfworld_memory import build_memory, target_search
from policies.llm_policy import decision_payload
from environments.alfworld_tools import ALFWorldTools


def event(text, valid=True):
    return dict(action="look", valid=valid, feedback=text)


class MemoryTests(unittest.TestCase):
    def test_exact_pickup_without_changing_environment(self):
        allowed = ["take cup 1 from desk 1", "take mug 2 from desk 1", "look"]
        state = dict(task="Put a clean mug in coffeemachine.", trace=[], observation="room",
                     action_spec=ALFWorldTools(None).action_spec(), allowed_actions=allowed, agent_context="[]")
        payload = decision_payload(state)
        self.assertEqual(payload["allowed_actions"], allowed[1:])
        self.assertEqual(payload["search"]["pickup"], [allowed[1]])
        self.assertEqual(len(state["allowed_actions"]), 3)
        for changes in [dict(use_memory=False), dict(task="put a cup or mug on desk."),
                        dict(trace=[event("You pick up the mug 2 from the desk 1.")])]:
            output = decision_payload(dict(state, **changes))
            self.assertNotIn("search", output)
            self.assertEqual(output["allowed_actions"], allowed)

    def test_only_remaining_targets_are_suggested(self):
        trace = [event("You arrive at desk 1. On it, you see a cd 1, a cd 2, and a mug 1."),
                 event("You pick up the cd 1 from the desk 1."),
                 event("You move the cd 1 to the safe 1.")]
        allowed = ["take cd 1 from safe 1", "go to desk 1"]
        choices, info = target_search("find two cd and put them in safe.", build_memory(trace, allowed),
                                      allowed, trace)
        self.assertEqual(choices, ["go to desk 1"])
        self.assertEqual(info["known"], {"cd 2":"desk 1"})

    def test_supported_templates_and_no_dead_end(self):
        for task in ("put some pan on table.", "cool some pan and put it in drawer.",
                     "heat a pan and put it in cabinet.", "look at pan under the desklamp.",
                     "examine the pan with the desklamp.", "put two pan in cabinet."):
            allowed = ["take pot 1 from stoveburner 1", "look"]
            choices, info = target_search(task, build_memory([], allowed), allowed, [])
            self.assertEqual(choices, ["look"])
            self.assertEqual(info["target"], "pan")
            self.assertEqual(target_search(task, build_memory([], []), allowed[:1], [])[0], allowed[:1])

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
