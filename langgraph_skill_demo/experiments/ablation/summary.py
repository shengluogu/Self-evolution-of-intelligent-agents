"""Audit actual exposures, then compare the four policies on identical scenes."""
import json
from random import Random
import sys

from run_check import HERE, ARMS, cases, skills, write
from loop_report import audit
from skill_quality import compare
sys.path.insert(0, str(HERE.parent/"six_tasks"))
from analyze import metrics


def check(folder, expected, search):
    r = audit(folder/"result.json")
    assert json.loads(r["agent_context"]) == expected
    calls = (folder/f"run{r['attempt']}"/"api.jsonl").read_text().splitlines()
    prompts = [json.loads(c["request"]["messages"][1]["content"])
               for c in map(json.loads,calls) if c["schema"]=="ActionChoice" and not c["error"]]
    assert ("search" in prompts[0]) == search
    for msg,step in zip(prompts,r["trace"],strict=True):
        assert set(msg["allowed_actions"]) <= set(step["allowed_actions"])
        if "search" in msg:
            assert search and msg["search"]["target"] == r["game"].split("-")[1].lower()
    return r


def marginal(values, field):
    # Average the two possible insertion orders. Positive is always better.
    a,b,c,d = values
    sign = 1 if field=="success" else -1
    return [sign*(b-a+d-c)/2, sign*(c-a+d-b)/2]


def summary(rows):
    rng = Random(421)
    result = dict(n=len(rows))
    fields = ["success","steps","adjusted","wrong"]
    if all(x["success"] for r in rows for x in r["arms"].values()):
        fields.extend(["first","after"])
    for field in fields:
        totals = [sum(r["arms"][k][field] for r in rows) for k in ARMS]
        estimates = marginal(totals, field)
        item = dict(totals=dict(zip(ARMS,totals)),credit=dict(zip(("skill","search"),estimates)))
        if field in ("steps","success"):
            samples = [marginal([r["arms"][k][field] for k in ARMS],field) for r in rows]
            draws = [list(map(sum,zip(*rng.choices(samples,k=len(rows))))) for _ in range(5000)]
            item["paired_interval"] = {k:[sorted(col)[i] for i in (125,4874)]
                                       for k,col in zip(("skill","search"),zip(*draws))}
        result[field] = item
    return result


def main():
    rows = []
    frozen = skills()
    for group,c,t,paths in cases():
        active = bool(frozen[c])
        arms = {}
        for k in ARMS if active else ("base","search"):
            r = check(paths[k], frozen[c] if k in ("skill","both") else [], k in ("search","both"))
            if k=="base":
                ref = r
            compare(ref,r)
            assert r["task_id"]==t
            arms[k] = metrics(r)
        rows.append(dict(group=group,case=c,task=ref["task"],trial=t,arms=arms))
    assert len({r["trial"] for r in rows})==len(rows)==41
    full = [r for r in rows if len(r["arms"])==4]
    assert len(full)==34
    groups = dict(all=full,common=[r for r in full if all(x["success"] for x in r["arms"].values())],
                  fresh=[r for r in full if r["group"]=="fresh"],
                  earlier=[r for r in full if r["group"]=="earlier"])
    write(HERE/"results.json",dict(summary={k:summary(v) for k,v in groups.items()},rows=rows))


if __name__=="__main__":
    main()
