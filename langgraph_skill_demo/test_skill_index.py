import tempfile
import json
import numpy as np
import unittest
from pathlib import Path
from unittest.mock import patch

from skill_tools import index, store
from skill_tools.schemas import SaveOutput, SearchOutput, Skill
from skill_tools.search_tool import search_skill
from skill_tools.save_tool import save_skill
from skill_tools.extract_tool import extract_skill
from skill_tools.schemas import ExtractOutput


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

    def test_extract_uses_index(self):
        trace = [dict(step=1, valid=True, action="type", feedback="ok")]
        with patch.object(store, "load_all", side_effect=AssertionError), patch(
                "skill_tools.extract_tool.deepseek_json", return_value=ExtractOutput(is_new=False)) as llm:
            extract_skill("edit form", trace)
        rows = llm.call_args.args[1]["skills"]
        self.assertEqual(len(rows), 10)
        self.assertEqual(set(rows[0]), {"name", "description", "steps"})

    def test_utf8_budget_includes_array_and_separators(self):
        skills = [Skill(id=str(i), name=name, description="", steps=[])
                  for i, name in enumerate(["超长" * 500, "中文", "a", "b"])]
        rows = index.prompt_rows(skills, {"name"}, 35)
        self.assertEqual(rows, [{"name": "中文"}, {"name": "a"}])
        self.assertEqual(len(json.dumps(rows, ensure_ascii=False).encode()), 35)

    def test_unseen_merge_cannot_delete_oversize_record(self):
        self.put(1, "长" * 2000)
        library = store.load_all()[:2]
        draft = dict(name="new", description="new", steps=["new"])
        verdict = SaveOutput(duplicate_ids=["skill-0001"], **draft)
        with patch("skill_tools.save_tool.candidates", return_value=library), patch(
                "skill_tools.save_tool.deepseek_json", return_value=verdict):
            self.assertEqual(save_skill(draft)["action"], "created")
        self.assertEqual(store.load_all()[0], library[0])
        with patch("skill_tools.save_tool.candidates", return_value=library[:1]):
            with self.assertRaises(ValueError):
                save_skill(draft)

    def test_partial_top_matches_stable_sort(self):
        values = np.random.default_rng(42).integers(0, 10, 1000)
        for k in (1, 5, 10, 1000):
            np.testing.assert_array_equal(index._top(values, k),
                                          np.argsort(-values, kind="stable")[:k])

    def test_diversity_and_gap(self):
        vectors = np.array([[.8, .6], [.8, .6], [.8, -.6], [0., 1.]])
        scores = vectors @ np.array([1., 0.])
        self.assertEqual(index._diverse(vectors, scores, 4), [0, 2, 1])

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
