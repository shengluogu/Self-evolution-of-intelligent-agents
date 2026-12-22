"""Validate logged exposures and export aggregate results without API payloads."""
import csv
import json
from validate_loop import ROOT
from closed_loop import read, write
from policies.alfworld_memory import build_memory

def audit(path):
    r=read(path)
    folder=path.parent/f"run{r['attempt']}"
    calls=[json.loads(line) for line in (folder/"api.jsonl").read_text().splitlines()]
    i=0
    for c in calls:
        if c["schema"]!="ActionChoice":
            continue
        msg=json.loads(c["request"]["messages"][1]["content"])
        assert msg["skills"]==json.loads(r["agent_context"])
        assert [s["id"] for s in msg["skills"]]==r["retrieved_skill_ids"]
        assert len(msg["history"])==min(24,i)
        assert msg["episode_memory"]==build_memory(r["trace"][:i],msg["allowed_actions"])
        i+=int(not c["error"])
    assert i==r["step_count"]==len(r["trace"])<=80
    assert sum(c["schema"]=="SearchOutput" and not c["error"] for c in calls)<=1
    assert sum(c["response"]["usage"]["total_tokens"] for c in calls)==r["tokens"]
    return r

def generate():
    rows=[]
    summary={}
    report=["# ALFWorld 闭环验证","",
            "三类历史成功轨迹各提炼两条技能，每类五个场景做全子集对照。先测三例，再追加两例。原复测场景曾用于历史实验，未参与本轮评分。表中均为本轮新运行。每格为步数 / Token。",
            "","|任务|无技能|原检索|排序 3 例|正式 3 例|排序 5 例|正式 5 例|","|---|---|---|---|---|---|---|"]
    arms=["baseline","raw_test","ranked","active","ranked5","active5"]
    for k in ("heat","light","two"):
        folder=ROOT/k
        plan=read(folder/"plan.json")
        summary[k]={stage:read(folder/f"stage{stage}.json") for stage in (3,5)}
        found={}
        for path in sorted(folder.rglob("result.json")):
            r=audit(path)
            arm=path.parent.name
            if arm in arms:
                assert r["task_id"] not in plan["trials"]+[plan["source"]]
                found[arm]=r
            rows.append(dict(family=k,arm=arm,**{key:r[key] for key in
                    ("task_id","success","status","step_count","seconds","tokens","retrieved_skill_ids","attempt")}))
        assert len({(r["task_id"],r["trace"][0]["observation"]) for r in found.values()})==1
        report.append("|"+k+"|"+"|".join(f'{found[a]["step_count"]} / {found[a]["tokens"]}' for a in arms)+"|")
    assert len(rows)==78
    for a in arms:
        subset=[r for r in rows if r["arm"]==a]
        print(a,*(sum(r[x] for r in subset) for x in ("success","step_count","tokens")))
    report+=["","正式库仅接受所有成员贡献为正且通过概率及成本门槛的组合。排序组使用全部候选的隔离库，DeepSeek 每次独立检索。相同输入也可能出现不同轨迹，不能归因于排序一项。未经晋升的正式空库相当于重新运行无技能。",
             "","详见 runs.csv 和 decisions.json。原始请求响应仅本地保存。"]
    with (ROOT/"runs.csv").open("w",newline="") as fp:
        w=csv.DictWriter(fp,rows[0].keys(),lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    write(ROOT/"decisions.json",summary)
    (ROOT/"README.md").write_text("\n".join(report)+"\n")
    print("all",len(rows),sum(r["success"] for r in rows),sum(r["tokens"] for r in rows))

if __name__=="__main__":
    generate()
