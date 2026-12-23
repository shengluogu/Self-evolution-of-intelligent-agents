"""Run isolated 3- and 5-scene comparisons using the same frozen drafts."""
import os
from pathlib import Path
from concurrent.futures import ProcessPoolExecutor
from skill_tools import store
from closed_loop import read, write, episode, prepare, learn, publish

ROOT=Path("logs/closed_v1")
def setup(k):
    folder=ROOT/k
    src=read(Path("experiments/multi_v1")/k/"source.json")
    opts=dict(config="config/alfworld_text.yaml",data="~/.cache/alfworld",split="valid_seen",history=24,memory=True,limit=80,library=str(folder/"library"))
    store.configure(opts["library"])
    skills=prepare(folder,src)
    assert skills
    trials=read(Path("experiments/closed_loop/trials.json"))[k]
    write(folder/"plan.json",dict(skills=skills,opts=opts,trials=trials,source=src["task_id"]))




def compare(after,suffix=""):
    todo=[]
    for k in ("heat","light","two"):
        folder=ROOT/k
        p=read(folder/"plan.json")
        opts,skills=p["opts"],p["skills"]
        trial=read(Path("experiments/multi_v1")/k/"auto.json")["task_id"]
        assert trial not in p["trials"]
        test=dict(opts,split="valid_unseen")
        if after:
            source=read(Path("experiments/multi_v1")/k/"source.json")
            learn(folder,opts,source,validation=p["trials"][:5 if suffix else 3],fixed_budget=True)
            result=read(folder/"decision.json")
            print(k,result["quality"],result["selected"],flush=True)
            publish(folder,folder/("sandbox"+suffix),skills,result,trial=True)
            todo.append((folder/("ranked"+suffix),dict(test,library=str(folder/("sandbox"+suffix))),trial,None))
            todo.append((folder/("active"+suffix),test,trial,None))
        else:
            publish(folder,folder/"raw",skills,dict(quality={s["id"]:0 for s in skills}),trial=True)
            todo.append((folder/"raw_test",dict(test,library=str(folder/"raw"),quality=False),trial,None))
            todo.append((folder/"baseline",test,trial,[]))
    with ProcessPoolExecutor(6) as pool:
        list(pool.map(episode,todo))


if __name__=="__main__":
    os.umask(0o077)
    for family in ("heat","light","two"):
        setup(family)
    compare(False)
    compare(True)
    for family in ("heat","light","two"):
        setup(family)
    compare(True,"5")
