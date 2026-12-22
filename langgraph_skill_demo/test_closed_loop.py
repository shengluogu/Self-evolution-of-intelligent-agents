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
