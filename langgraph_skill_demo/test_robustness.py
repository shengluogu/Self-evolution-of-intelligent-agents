import json
import os
import unittest
from tempfile import TemporaryDirectory
from unittest.mock import MagicMock, patch

from llm import deepseek_json
from policies.llm_policy import ActionChoice, decision_payload
from environments.alfworld_tools import ALFWorldTools


class RobustnessTests(unittest.TestCase):
    def test_web_and_alfworld(self):
        for action in ({"tool": "click", "ref": 24},
                       {"tool": "type_text", "ref": 5, "text": "Riley"},
                       {"tool": "execute", "command": "look"}):
            self.assertEqual(ActionChoice.model_validate(action).action, action)
            self.assertEqual(ActionChoice(action=action).action, action)
        self.assertEqual(ActionChoice(action="look").action, "look")
        tools = ALFWorldTools(None)
        tools.update(["look"])
        self.assertFalse(tools.validate(ActionChoice.model_validate(
            {"tool": "execute", "command": "go north"}).action).valid)

    def test_payload(self):
        state = dict(task="test", observation="room", allowed_actions=["look"],
                     agent_context="[]", action_spec=ALFWorldTools(None).action_spec(),
                     trace=[dict(action="look", feedback="room", valid=True)] * 30)
        payload = decision_payload(state)
        self.assertEqual(len(payload["history"]), 24)
        self.assertEqual(payload["history"][0]["feedback"], "room")
        self.assertIn("action", payload["action_spec"]["format"])
        state.update(observation='{"dom_elements":[]}', action_spec={"tools":[{"name":"click"}]})
        self.assertNotIn("feedback", decision_payload(state)["history"][0])

    @patch.dict(os.environ, DEEPSEEK_API_KEY="test-key")
    @patch("llm.OpenAI")
    def test_retries_and_log(self, client):
        create = client.return_value.__enter__.return_value.chat.completions.create
        def reply(content, reason="length"):
            r = MagicMock()
            r.choices[0].message.content = content
            r.choices[0].finish_reason = reason
            r.model_dump.return_value = {"content":content}
            return r
        with TemporaryDirectory() as d, patch.dict(os.environ, DEEPSEEK_LOG_PATH=d+"/api.jsonl"):
            create.side_effect = [reply('{"action":"bad"}'), reply('{"action":"look"}', "stop")]
            self.assertEqual(deepseek_json("test", {}, ActionChoice).action, "look")
            self.assertEqual(create.call_count, 2)
            with open(d+"/api.jsonl", encoding="utf8") as f:
                self.assertEqual([json.loads(x)["request"]["max_tokens"] for x in f], [2048,4096])
            create.side_effect = [reply("")]*2
            with self.assertRaises(ValueError):
                deepseek_json("test", {}, ActionChoice)
            self.assertEqual(create.call_count, 4)
