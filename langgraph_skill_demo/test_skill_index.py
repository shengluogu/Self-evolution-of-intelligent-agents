import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from skill_tools import index, store
from skill_tools.schemas import SaveOutput, SearchOutput, Skill
from skill_tools.search_tool import search_skill
from skill_tools.save_tool import save_skill


class SkillIndexTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.enterContext(patch.object(store, "SKILLS_DIR", Path(tmp.name)))
        self.addCleanup(index._library.cache_clear)
        for i in range(1, 16):
            self.put(i, f"edit form field {i}")

    def put(self, i, name):
        store.save(Skill(id=f"skill-{i:04}", name=name, description=name, steps=[name]))

    def test_prompt_limits_and_unseen_ids(self):
        with patch("skill_tools.search_tool.deepseek_json", return_value=SearchOutput(
                skill_ids=["skill-9999"])) as search:
            self.assertEqual(search_skill("edit form"), [])
            self.assertEqual(len(search.call_args.args[1]["skills"]), 10)
        draft = dict(name="sort", description="sort rows", steps=["click header"])
        with patch("skill_tools.save_tool.deepseek_json", return_value=SaveOutput(
                duplicate_ids=["skill-9999"], **draft)) as save:
            self.assertEqual(save_skill(draft)["action"], "created")
            self.assertEqual(len(save.call_args.args[1]["skills"]), 5)
        self.assertEqual(len(store.load_all()), 16)

    def test_offline_fallback(self):
        self.put(16, "calendar")
        with patch.object(index, "MODEL", store.SKILLS_DIR), self.assertWarns(UserWarning):
            self.assertEqual(index.candidates("calendar", 1)[0].id, "skill-0016")

    @unittest.skipUnless((index.MODEL / "model.onnx").exists(), "requires local MiniLM")
    def test_semantic_refresh_and_persistence(self):
        self.put(16, "book airline tickets")
        self.assertEqual(index.candidates("订飞机票", 1)[0].id, "skill-0016")
        self.put(16, "wash dishes")
        self.put(17, "book airline tickets")
        self.assertEqual(index.candidates("订飞机票", 1)[0].id, "skill-0017")
        store.delete("skill-0017")
        self.assertNotIn("skill-0017", [s.id for s in index.candidates("订飞机票", 5)])
        index._library.cache_clear()
        with patch.object(index, "_encoder", return_value=index._encoder()) as encoder:
            self.assertEqual(index.candidates("wash dishes", 1)[0].id, "skill-0016")
            encoder.assert_called_once()
