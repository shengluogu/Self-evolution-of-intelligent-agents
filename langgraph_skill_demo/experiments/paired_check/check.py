"""Run from langgraph_skill_demo with PYTHONPATH=. and WSL."""
import json
import random
import re
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from closed_loop import episode, read, write
from loop_report import audit
from loop_support import scoring_view
from promotion import evaluate

HERE = Path(__file__).resolve().parent
LOG = Path("logs/paired_check")
ARMS = ("none", "single", "off", "multi")
CASES = ("heat", "light", "two")


def select():
    used = set()
    for path in [*Path("experiments").rglob("*.json"), *Path("logs").rglob("result.json")]:
        used.update(re.findall(r"trial_T[\d_]+", path.read_text(errors="ignore")))
    rng = random.Random(1207)
    plan = []
    for case in CASES:
        game = read(Path("experiments/multi_v1")/case/"source.json")["game"]
        family, obj = game.split("-")[:2]
        data = Path.home()/".cache/alfworld/json_2.1.1/valid_unseen"
        paths = sorted(data.glob(family+"-*/*/game.tw-pddl"))
        rng.shuffle(paths)
        seen = {obj}
        for p in paths:
            target = p.parent.parent.name.split("-")[1]
            if target in seen or "Sliced" in target or p.parent.name in used or not read(p).get("solvable"):
                continue
            seen.add(target)
            plan.append([case, p.parent.name])
            if len(seen) == 6:
                break
        assert len(seen) == 6
    return plan


def main():
    path = HERE/"plan.json"
    if not path.exists():
        write(path, select())
    plan = read(path)
    assert len(set(t for _,t in plan)) == 15
    opts = dict(config="config/alfworld_text.yaml", data="~/.cache/alfworld",
                split="valid_unseen", history=24, memory=True, limit=30, library=str(LOG/"empty"))
    single = read(HERE.parent/"strategy_extraction/results.json")
    multi = read(HERE.parent/"experience/results.json")
    off = read(HERE/"without_history.json")
    jobs = []
    for i,(case,trial) in enumerate(plan):
        arms = dict(none=[], single=single[case]["skills"], off=off[case], multi=multi[case]["skills"])
        for tag in ARMS[i%4:]+ARMS[:i%4]:
            jobs.append((LOG/trial/tag, opts, trial, arms[tag]))
    with ProcessPoolExecutor(6) as pool:
        for _ in pool.map(episode, jobs):
            pass
    runs = {}
    for folder, _, trial, skills in jobs:
        r = audit(folder/"result.json")
        assert r["task_id"] == trial and not r["skill_errors"]
        assert json.loads(r["agent_context"]) == skills and r["status"] in ("success","step_limit","invalid_action_limit")
        runs[trial,folder.name] = r
    assert len({r["model"] for r in runs.values()}) == 1
    fields = ("status","step_count","tokens","retry_tokens")
    rows = [dict(case=c, trial=t, task=runs[t,"none"]["task"],
                 arms={a:{k:runs[t,a][k] for k in fields} for a in ARMS}) for c,t in plan]
    gates = {a:evaluate([(scoring_view(runs[t,a]),scoring_view(runs[t,"multi"])) for _,t in plan])
             for a in ARMS[:-1]}
    for arm in ARMS:
        group = [runs[t,arm] for _,t in plan]
        print(arm, sum(x["success"] for x in group), sum(x["step_count"] for x in group),
              sum(x["tokens"] for x in group), sum(scoring_view(x)["tokens"] for x in group))
    write(HERE/"results.json",dict(model=r["model"],rows=rows,gates=gates))


if __name__ == "__main__":
    main()
