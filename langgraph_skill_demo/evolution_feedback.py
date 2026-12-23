"""One feedback-driven generation. Reads selection data only; test results are sealed."""
from evolution import (ROOT, CASES, VERSIONS, parallel, execute, read, write, choose, llm, os, Revision)


def second(key):
    f=ROOT/key
    if (f/"hybrid.json").exists():
        return
    rows={v:[read(f/p/v/"episode.json") for p in ("anchor","transfer")] for v in VERSIONS}
    decision=choose(rows)
    write(f/"round1.json",decision)
    if decision["winner"]!="parent":
        return
    parent=read(f/"parent.json")
    profiles=decision["profiles"]
    best=min(VERSIONS[1:],key=lambda v:profiles[v]["cost_ratio"])
    candidate=read(f/(best+".json"))
    if profiles[best]["hits"]<2:
        new=dict(candidate,description=parent["description"])
        reason="召回不足，恢复原触发描述，沿用低成本版本的执行步骤。"
    else:
        failures=[]
        for v in VERSIONS[1:]:
            for r in rows[v]:
                if r["diagnostics"]["potential_loops"] or not r["success"]:
                    failures.append([v,r["task"],[t["action"]["command"] for t in r["trace"][-10:]]])
        os.environ["DEEPSEEK_LOG_PATH"]=str(f/"feedback.jsonl")
        with llm.batch_client():
            rev=llm.deepseek_json(
                'All revisions failed selection. Return JSON exactly {"reason":"中文","description":"English trigger","steps":["English rule"]}. '
                'Keep only the highest-value exceptional knowledge in 1-2 short English rules under 45 words total. '
                'Omit standard search instructions. Preserve direct actions and preconditions. Do not script memory writes. '
                'Use exact legal commands for state changes. Do not assume a particular instance. '
                'If looping, ban the observed loop and give a recovery action. The trigger will stay unchanged.',
                dict(original=parent,failed_revision=candidate,metrics=profiles,loops=failures),Revision,max_tokens=1500)
        new=dict(parent,steps=rev.steps)
        reason=rev.reason
    write(f/"hybrid_reason.json",dict(parent=best,reason=reason))
    write(f/"hybrid.json",new)


def prepare_second():
    parallel(second,CASES,3)
    parallel(execute,[(k,p,"hybrid") for k in CASES if (ROOT/k/"hybrid.json").exists()
                      for p in ("anchor","transfer")],6)


def choose_second():
    jobs=[]
    for key in CASES:
        f=ROOT/key
        versions=VERSIONS+(("hybrid",) if (f/"hybrid.json").exists() else ())
        rows={v:[read(f/p/v/"episode.json") for p in ("anchor","transfer")] for v in versions}
        decision=choose(rows)
        write(f/"decision2.json",decision)
        write(f/"active.json",read(f/(decision["winner"]+".json")))
        if "hybrid" in versions:
            jobs.append((key,"test","hybrid"))
    parallel(execute,jobs,3)


if __name__=="__main__":
    os.umask(0o077)
    prepare_second()
    choose_second()
