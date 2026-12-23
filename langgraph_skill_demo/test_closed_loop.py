import unittest
from tempfile import TemporaryDirectory
from unittest.mock import patch
from closed_loop import Path, jobs, decide, publish, ranked, read, write, store

class LoopTest(unittest.TestCase):
    def setUp(self):
        tmp=TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.addCleanup(store.configure,store.SKILLS_DIR)
        self.folder=Path(tmp.name)
        self.skills=[dict(id=f"skill-{i:04}",name=f"rule {i}",description="applicable",steps=["do it"]) for i in (1,2)]
        self.trials=["a","b","c"]

    def measure(self,costs):
        for folder,_,trial,g in jobs(self.folder,{},self.skills,self.trials):
            folder.mkdir(parents=True,exist_ok=True)
            cost=costs[folder.name]
            write(folder/"result.json",dict(task_id=trial,trace=[dict(observation="start")],
                model="m",retrieved_skill_ids=[s["id"] for s in g],status="success",
                success=True,skill_errors=[],step_count=cost,tokens=100*cost))
        return decide(self.folder,{},self.skills,self.trials)

    def test_publish_and_reuse(self):
        result=self.measure({"none":20,"1":18,"2":15,"12":12})
        saved=publish(self.folder,self.folder/"db",self.skills,result)
        self.assertEqual(len(saved),2)
        with patch("closed_loop.search_skill",return_value=store_rows()):
            chosen=ranked("task",self.folder)
        self.assertEqual(chosen[0]["name"],"rule 2")
        self.assertNotIn("loop_score",chosen[0])
        self.assertEqual(publish(self.folder,self.folder/"db",self.skills,result),[])

    def test_no_free_credit(self):
        result=self.measure({"none":20,"1":10,"2":30,"12":12})
        self.assertLess(result["quality"]["skill-0002"],0)
        self.assertEqual(result["selected"],["skill-0001"])

    def test_no_gain(self):
        result=self.measure(dict.fromkeys(["none","1","2","12"],20))
        self.assertEqual(result["selected"],[])

    def test_unpaired(self):
        with self.assertRaises(ValueError):
            decide(self.folder,{},self.skills,["a","a","b"])

    def test_cli_loop(self):
        from main import main
        db=self.folder/"library"
        success=dict(success=True,game="test-item")
        failure=dict(success=False,game="test-item",trace=[],task="test")
        with patch("sys.argv",["main.py","--mode","alfworld","--evolve","--episodes","2",
                  "--trial-id","demo","--skills-dir",str(db),"--log-dir",str(self.folder)]), \
             patch("closed_loop.episode",side_effect=[failure,success]) as run, \
             patch("closed_loop.learn") as learn:
            main()
        self.assertEqual(run.call_count,2)
        learn.assert_called_once()
        self.assertEqual(read(db/"feedback-test.json")["last_failure"]["task"],"test")

def store_rows():
    return [s.model_dump() for s in store.load_all()]

class ValidationRegressionTests(unittest.TestCase):
    def test_index_and_evidence(self):
        from multi_extract import extract_skills, Parts
        row = dict(step=1, valid=True, observation="visible", action="open", feedback="x"*400)
        item = dict(name="open", description="closed box", steps=["open it"], source_steps=[1],
                    insight="Opening reveals contents")
        output = Parts(skills=[item, dict(item,name="missing",source_steps=[2]),
                               dict(item,name="extra",steps=["first","second"])])
        old = store.Skill(id="skill-0001", **item)
        with patch("skill_tools.extract_tool.candidates",return_value=[old]), patch(
                "multi_extract.deepseek_json",return_value=output) as model:
            drafts = extract_skills("open box",[row])
        data = model.call_args.args[1]
        self.assertEqual(data["skills"][0]["name"],"open")
        self.assertEqual(data["trace"][0]["observation"],"visible")
        self.assertEqual(data["trace"][0]["feedback"],row["feedback"])
        self.assertEqual(len(drafts),1)
        self.assertEqual(drafts[0]["evidence"][0]["rule"],"open it")

    def test_semantic_merge_precedes_publication(self):
        from closed_loop import review_drafts
        from skill_tools.schemas import SaveOutput
        self.addCleanup(store.configure,store.SKILLS_DIR)
        with TemporaryDirectory() as tmp:
            root=Path(tmp)
            store.configure(root)
            old=store.Skill(id="skill-0007",name="old",description="old text",steps=["old"])
            store.save(old)
            verdict=SaveOutput(duplicate_ids=[old.id],name="updated",description="updated text",steps=["merged"])
            with patch("skill_tools.save_tool.deepseek_json",return_value=verdict):
                drafts=review_drafts([dict(name="different",description="new text",steps=["merged"],evidence=[dict(step=1,action="open",feedback="ok",rule="merged")])])
            self.assertEqual(store.load_all(),[old])
            write(root/"drafts.json",drafts)
            skills=[dict(drafts[0],id="skill-0001")]
            publish(root,root,skills,dict(selected=["skill-0001"],quality={"skill-0001":.3}))
            self.assertEqual([(s.id,s.steps) for s in store.load_all()],[(old.id,["merged"])])

    def test_budget_reachability(self):
        from closed_loop import can_promote
        def decision(*wins):
            return dict(tests=[dict(gate=dict(wins=w)) for w in wins])
        self.assertTrue(can_promote(decision(0,1,0),1))
        self.assertFalse(can_promote(decision(1,1,0),2))
