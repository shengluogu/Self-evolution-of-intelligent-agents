from pathlib import Path
import sys
import random
import re
from concurrent.futures import ProcessPoolExecutor

HERE = Path(__file__).resolve().parent
ROOT = Path("logs/search_check")
baseline = "--baseline" in sys.argv
if baseline:
    if not (ROOT/"base/closed_loop.py").is_file():
        raise RuntimeError("Export the baseline per README.md before running --baseline")
    sys.path.insert(0,str((ROOT/"base").resolve()))
from closed_loop import episode, read, write


def plan():
    earlier = read(HERE.parent/"paired_check/plan.json")
    for c,p in read(HERE.parent/"six_tasks/plan.json").items():
        earlier.extend([c,t] for t in p["valid_unseen"])
    used = set()
    for path in [*Path("experiments").rglob("*.json"), *Path("logs").rglob("result.json")]:
        used.update(re.findall(r"trial_T[0-9_]+",path.read_text(errors="ignore")))
    files = {p.parent.name:p for p in (Path.home()/".cache/alfworld/json_2.1.1/valid_unseen").glob("*/*/game.tw-pddl")}
    rng = random.Random(8093)
    fresh = []
    for c in dict.fromkeys(k for k,_ in earlier):
        trial = next(t for k,t in earlier if k==c)
        family = files[trial].parent.parent.name.split("-")[0]
        available = sorted(t for t,p in files.items() if t not in used and
                           p.parent.parent.name.startswith(family+"-") and read(p).get("solvable"))
        fresh.extend([c,t] for t in rng.sample(available,2))
    return dict(earlier=earlier,fresh=fresh)


def skills():
    data = read(HERE.parent/"experience/results.json")
    data.update(read(HERE.parent/"six_tasks/skills.json"))
    return {k:v["skills"] for k,v in data.items()}


if __name__=="__main__":
    path = HERE/"plan.json"
    if not path.exists():
        write(path,plan())
    groups = read(path)
    frozen = skills()
    opts = dict(config="config/alfworld_text.yaml",data="~/.cache/alfworld",split="valid_unseen",
                history=24,memory=True,limit=30,library=str(ROOT/"empty"))
    jobs = [(ROOT/t/("old" if baseline else "new"),opts,t,frozen[c])
            for c,t in groups["fresh"]+([] if baseline else groups["earlier"])]
    with ProcessPoolExecutor(4 if baseline else 6) as pool:
        list(pool.map(episode,jobs))
