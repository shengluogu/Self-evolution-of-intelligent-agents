"""Offline regressions for the daily ALFWorld feedback path."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import MagicMock, patch

from closed_loop import publish, review_drafts, rank, read, write, store
from loop_support import check_cache, record_use, scoring_view, routing_check
from skill_tools.schemas import SaveOutput, SearchOutput
from multi_extract import Parts
from policies.reflection import Reflection
from policies.llm_policy import ActionChoice
from llm import deepseek_json


class FeedbackTests(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.addCleanup(store.configure,store.SKILLS_DIR)
        self.folder = Path(tmp.name)
        self.library = self.folder/"library"
        store.configure(self.library)
        self.item = dict(id="skill-0001", name="old", description="apply", steps=["use lamp"])
        self.draft = dict(name="revision",description="improved trigger",steps=["use lamp"],
                          evidence=[dict(step=1,action="use lamp",feedback="on",rule="use lamp")])

    def test_stale_cache(self):
        check_cache(self.folder,self.item)
        check_cache(self.folder,self.item)
        with self.assertRaises(ValueError):
            check_cache(self.folder,dict(self.item,steps=["changed"]))

    def test_conflict_cancels_whole_group(self):
        store.save(store.Skill(**self.item))
        items=[dict(self.item,name="free"),dict(self.item,id="skill-0002")]
        decision=dict(selected=[s["id"] for s in items],quality={s["id"]:1 for s in items})
        self.assertFalse(publish(self.folder,self.library,items,decision))
        self.assertEqual(len(store.load_all()),1)
        self.assertEqual(read(self.folder/"decision.json")["selected"],[])
        self.assertEqual(decision["published"],{})

    def test_unsupported_merge_rejected(self):
        store.save(store.Skill(**self.item))
        v=SaveOutput(duplicate_ids=[self.item["id"]],name="revision",description="another",
                     steps=["use lamp","invented"])
        with patch("skill_tools.save_tool.deepseek_json",return_value=v):
            self.assertEqual(review_drafts([self.draft]),[])

    def test_description_change_retained(self):
        store.save(store.Skill(**self.item))
        v=SaveOutput(duplicate_ids=[self.item["id"]],name="revision",description="another",
                     steps=["use lamp"])
        with patch("skill_tools.save_tool.deepseek_json",return_value=v):
            drafts=review_drafts([self.draft])
        self.assertEqual(drafts[0]["description"],"another")
        write(self.folder/"drafts.json",drafts)
        candidate=dict(self.item,description="another")
        with patch("closed_loop.logging_to"), patch("skill_tools.search_tool.search_skill",
                       side_effect=[[],[],[self.item],[]]):
            self.assertTrue(routing_check(self.folder,self.library,dict(task="lamp",game="look_at"),
                                          [candidate],dict(selected=[candidate["id"]])))
        self.assertEqual(store.load_all()[0].description,"apply")

    def test_reuse_does_not_change_shapley(self):
        store.save(store.Skill(**self.item,loop_score=.1))
        record_use(self.folder,self.library,dict(status="failed",success=False,retrieved_skills=[self.item]))
        scored=store.load_all()[0].model_dump()
        self.assertEqual(scored["loop_score"],.1)
        other=dict(self.item,id="skill-0002",loop_score=.1)
        self.assertEqual(rank([scored,other])[0]["id"],"skill-0002")

    def test_retry_cost_separated(self):
        row=dict(tokens=100,retry_tokens=40)
        self.assertEqual(scoring_view(row)["tokens"],60)
        self.assertEqual(row["tokens"],100)

    @patch.dict(os.environ,DEEPSEEK_API_KEY="test-key")
    @patch("llm.OpenAI")
    def test_truncated_even_when_valid(self,client):
        call=client.return_value.__enter__.return_value.chat.completions.create
        for schema,body,first in [(ActionChoice,'{"action":"look"}',2048),
                                  (SearchOutput,'{"skill_ids":[]}',512),
                                  (Parts,'{"skills":[]}',3200),
                                  (Reflection,'{"cause":"loop","lessons":["stop"],"evidence_steps":[1]}',4096)]:
            response=MagicMock()
            response.choices[0].message.content=body
            response.choices[0].finish_reason="length"
            call.return_value=response
            call.reset_mock()
            with self.assertRaisesRegex(ValueError,"truncated"):
                deepseek_json("test",{},schema)
            self.assertEqual([c.kwargs["max_tokens"] for c in call.call_args_list],[first,first*2])
            req=call.call_args.kwargs
            if schema==SearchOutput:
                self.assertEqual(req["extra_body"]["thinking"]["type"],"disabled")
            else:
                self.assertEqual(req["reasoning_effort"],"low")

    def test_episode_lock_and_cache(self):
        from concurrent.futures import ThreadPoolExecutor
        from closed_loop import episode
        import time
        calls = []
        def fake(job):
            cache = job[0]/"result.json"
            if cache.exists():
                return read(cache)
            calls.append(True)
            time.sleep(.05)
            write(cache, {"ok": True})
            return read(cache)
        with patch("closed_loop._episode", side_effect=fake), ThreadPoolExecutor(2) as pool:
            results = list(pool.map(episode, [(self.folder,)]*2))
        self.assertEqual(results, [{"ok": True}]*2)
        self.assertEqual(len(calls), 1)

    def test_changed_trigger_cannot_bypass_recheck(self):
        store.save(store.Skill(**self.item))
        write(self.folder/"drafts.json",[self.item])
        candidate = dict(self.item, description="always")
        with patch("closed_loop.logging_to"), patch("skill_tools.search_tool.search_skill",
                       side_effect=[[],[],[self.item],[self.item],[self.item],[self.item]]), patch("loop_support.rewrite_description",return_value="still too broad"):
            self.assertFalse(routing_check(self.folder,self.library,dict(task="lamp",game="look_at"),
                                           [candidate],dict(selected=[candidate["id"]])))

    def test_no_candidate_does_not_run_validation(self):
        from closed_loop import learn
        with patch("closed_loop.ProcessPoolExecutor") as pool:
            learn(self.folder, dict(library=self.library), dict(game="family-source"), prepared=[])
            pool.assert_not_called()
        self.assertEqual(read(self.folder/"decision.json")["published"], {})

    def test_repair_after_miss_only_changes_description(self):
        store.save(store.Skill(**self.item))
        write(self.folder/"drafts.json",[self.item])
        candidate=dict(self.item, description="old narrow")
        decision=dict(selected=[candidate["id"]],quality={candidate["id"]:0.15})
        with patch("closed_loop.logging_to"), patch("skill_tools.search_tool.search_skill",side_effect=[[],[],[],[],[self.item],[]]), \
                patch("loop_support.rewrite_description",return_value="broader but correct") as rewrite:
            self.assertTrue(routing_check(self.folder,self.library,dict(task="lamp",game="look_at"),
                                          [candidate],decision))
            rewrite.assert_called_once()
        self.assertEqual(candidate,dict(self.item,description="broader but correct"))
        self.assertEqual(read(self.library/"skill-0001.json"),self.item)
        publish(self.folder,self.library,[candidate],decision)
        self.assertEqual(read(self.library/"skill-0001.json")["description"],"broader but correct")

    def test_repair_error_preserves_library_and_draft(self):
        store.save(store.Skill(**self.item))
        write(self.folder/"drafts.json",[self.item])
        decision=dict(selected=[self.item["id"]])
        candidate=dict(self.item,description="too narrow")
        with patch("closed_loop.logging_to"), patch("skill_tools.search_tool.search_skill",return_value=[]), \
                patch("loop_support.rewrite_description",side_effect=ValueError("bad response")):
            self.assertFalse(routing_check(self.folder,self.library,dict(task="lamp",game="look_at"),
                                           [candidate],decision))
        self.assertEqual(candidate["description"],"too narrow")
        self.assertEqual(decision["routing_error"],"ValueError")
        self.assertEqual(read(self.library/"skill-0001.json"),self.item)
        self.assertEqual(store.SKILLS_DIR,self.library)

    def test_new_skill_probe_uses_assigned_id_and_actual_top_two(self):
        store.save(store.Skill(**self.item))
        write(self.folder/"drafts.json",[dict(self.item,id="draft-1")])
        new=dict(self.item,id="skill-0002")
        decision=dict(selected=[self.item["id"]])
        with patch("closed_loop.logging_to"), patch("skill_tools.search_tool.search_skill",
                   side_effect=[[self.item,dict(self.item,id="other"),new],[],[new],[]]), \
                patch("loop_support.rewrite_description",return_value="use the lamp") as rewrite:
            self.assertTrue(routing_check(self.folder,self.library,dict(task="lamp",game="look_at"),
                                          [dict(self.item)],decision))
            rewrite.assert_called_once()
        self.assertNotIn("routing",decision)
        self.assertTrue(decision["retrieval_checks"]["skill-0002"]["passed"])
