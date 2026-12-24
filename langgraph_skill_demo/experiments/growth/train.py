from pathlib import Path
from types import SimpleNamespace
import random
from closed_loop import daily, read, write, snapshot, validation_ids

HERE=Path(__file__).resolve().parent
ROOT=Path("logs/growth")
LIB=ROOT/"library"
OPTIONS=dict(config="config/alfworld_text.yaml",data="~/.cache/alfworld",history=24,memory=True,limit=30)
FAMILIES=("heat","light","two")


def select():
    rng=random.Random(3301)
    blocks=[]
    for c in FAMILIES:
        src=read(HERE.parent/"multi_v1"/c/"source.json")
        family=src["game"].split("-")[0]
        paths=sorted((Path.home()/".cache/alfworld/json_2.1.1/valid_seen").glob(family+"-*/*/game.tw-pddl"))
        reserved=set()
        for obj in sorted({p.parent.parent.name.split("-")[1] for p in paths}):
            reserved.update(validation_ids(OPTIONS,dict(game=family+"-"+obj,task_id="")))
        rng.shuffle(paths)
        picks={}
        for p in paths:
            obj=p.parent.parent.name.split("-")[1]
            if p.parent.name not in reserved and "Sliced" not in obj and read(p).get("solvable"):
                picks.setdefault(obj,p.parent.name)
        assert len(picks)>=3
        blocks.append(list(picks.values())[:3])
    test=read(HERE.parent/"search_check"/"plan.json")
    return dict(train=[t for block in zip(*blocks) for t in block],
                test=[(c,t) for trials in test.values() for c,t in trials if c in FAMILIES])


def run():
    ROOT.mkdir(parents=True,exist_ok=True)
    path=HERE/"plan.json"
    if not path.exists():
        write(path,select())
    plan=read(path)
    if not (ROOT/"stage0.json").exists():
        assert not LIB.exists()
        write(ROOT/"stage0.json",[])
    for i,t in enumerate(plan["train"],1):
        log=ROOT/str(i)
        if (log/"done.json").exists():
            continue
        assert not log.exists(), "Inspect interrupted episode before resuming"
        print("TRAIN",i,t,flush=True)
        daily(SimpleNamespace(skills_dir=LIB,alfworld_config=OPTIONS["config"],alfworld_data=OPTIONS["data"],
            split="valid_seen",alf_history=24,no_alf_memory=False,max_steps=30,trial_id=t,episodes=1,log_dir=log))
        if i%3==0:
            write(ROOT/f"stage{i}.json",snapshot(LIB))
        write(log/"done.json",dict(trial=t,active=len(snapshot(LIB))))


if __name__=="__main__":
    run()
