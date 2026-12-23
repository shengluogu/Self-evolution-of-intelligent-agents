"""Cost-limited paired validation with isolated libraries, no task-level API replay."""
import os
from pathlib import Path
from concurrent.futures import ProcessPoolExecutor
from closed_loop import (read, write, episode, prepare, learn, publish, validation_ids,
                         record_use, store, feedback_for)
ROOT = Path("logs/closed_v2")
CASES = ("heat", "light", "two")


def setup(k):
    folder = ROOT/k
    folder.mkdir(exist_ok=True,parents=True)
    source = read(Path("experiments/multi_v1")/k/"source.json")
    trial = read(Path("experiments/multi_v1")/k/"auto.json")["task_id"]
    opts = dict(config="config/alfworld_text.yaml",data="~/.cache/alfworld",
                split="valid_seen",history=24,memory=True,limit=80,library=str(folder/"library"))
    store.configure(opts["library"])
    prior = None
    old = Path("logs/closed_v1")/k
    exclude = []
    if (old/"decision.json").exists():
        previous = read(old/"plan.json")
        exclude = previous["trials"]
        prior = feedback_for(old,previous["skills"],read(old/"decision.json"),exclude)
    trials = validation_ids(opts,source,exclude=exclude)
    if trial in trials or source["task_id"] in trials or len(trials)<3:
        raise ValueError("Insufficient independent validation tasks")
    skills = prepare(folder,source,prior,opts)
    write(folder/"prior.json",prior)
    write(folder/"source.json",source)
    write(folder/"experiment.json",dict(skills=skills,opts=opts,trials=trials,source=source["task_id"],test=trial))
    return k


def evaluate(k):
    folder = ROOT/k
    p = read(folder/"experiment.json")
    source = read(folder/"source.json")
    opts,skills=p["opts"],p["skills"]
    learn(folder,opts,source,validation=p["trials"],prepared=skills)
    decision=read(folder/"decision.json")
    if skills:
        publish(folder,folder/"sandbox",skills,decision,trial=True)
    print(k,decision.get("quality"),decision["selected"],flush=True)
    test=dict(opts,split="valid_unseen")
    jobs=[(folder/"baseline",test,p["test"],[])]
    if skills:
        jobs.append((folder/"ranked",dict(test,library=str(folder/"sandbox")),p["test"],None))
    if decision["selected"]:
        jobs.append((folder/"active",test,p["test"],None))
    return jobs


def fixed_comparison(root):
    """Historical 3/5 comparison. Freeze the drafts and run each subset only once."""
    root = Path(root)
    root.mkdir(parents=True, exist_ok=False)
    for k in CASES:
        folder = root/k
        folder.mkdir()
        src = read(Path("experiments/multi_v1")/k/"source.json")
        test_id = read(Path("experiments/multi_v1")/k/"auto.json")["task_id"]
        trials = read(Path("experiments/closed_loop/trials.json"))[k][:5]
        if test_id in trials or len(set(trials)) != 5:
            raise ValueError("Invalid historical comparison")
        opts = dict(config="config/alfworld_text.yaml", data="~/.cache/alfworld",
                    split="valid_seen", history=24, memory=True, limit=80, library=str(folder/"library"))
        store.configure(opts["library"])
        skills = prepare(folder, src, opts=opts)
        learn(folder, opts, src, validation=trials, fixed_budget=True, prepared=skills)
        test = dict(opts, split="valid_unseen")
        episode((folder/"baseline", test, test_id, []))
        if not skills:
            continue
        publish(folder, folder/"raw", skills, {"quality":{s["id"]:0 for s in skills}}, trial=True)
        episode((folder/"raw_test", dict(test, library=str(folder/"raw"), quality=False), test_id, None))
        for n in (3, 5):
            stage = folder/f"budget{n}"
            stage.mkdir()
            write(stage/"drafts.json", read(folder/"drafts.json"))
            result = read(folder/f"stage{n}.json")
            for arm in ("ranked", "active"):
                library = stage/(arm+"_library")
                publish(stage, library, skills, result, trial=arm=="ranked")
                episode((stage/arm, dict(test, library=str(library)), test_id, None))


if __name__=="__main__":
    os.umask(0o077)
    ROOT.mkdir(parents=True,exist_ok=True)
    with ProcessPoolExecutor(3) as pool:
        list(pool.map(setup,CASES))
    todo=[]
    for k in CASES:
        todo.extend(evaluate(k))
    with ProcessPoolExecutor(4) as pool:
        results=list(pool.map(episode,todo))
    for (folder,opts,_,_),r in zip(todo,results):
        if folder.name=="active":
            record_use(folder,opts["library"],r)
