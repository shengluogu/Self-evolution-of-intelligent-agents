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
    replay_file = folder/"replayed.json"
    replay = {x["step"]:x["command"] for x in read(replay_file)} if replay_file.exists() else {}
    i=0
    for c in calls:
        if c["schema"]!="ActionChoice":
            continue
        while i+1 in replay:
            i+=1
        msg=json.loads(c["request"]["messages"][1]["content"])
        assert msg["skills"]==json.loads(r["agent_context"])
        assert [s["id"] for s in msg["skills"]]==r["retrieved_skill_ids"]
        assert len(msg["history"])==min(24,i)
        assert msg["episode_memory"]==build_memory(r["trace"][:i],msg["allowed_actions"])
        if msg["history"] and "feedback" in msg["history"][-1]:
            assert msg["history"][-1]["feedback"] != msg["observation"]
        i+=int(not c["error"])
    for step,cmd in replay.items():
        row=r["trace"][step-1]
        assert row["action"]["command"]==cmd and cmd in row["allowed_actions"]
    while i+1 in replay:
        i+=1
    assert i==r["step_count"]==len(r["trace"])<=80
    assert sum(c["schema"]=="SearchOutput" and not c["error"] for c in calls)<=1
    assert sum(c["response"]["usage"]["total_tokens"] for c in calls)==r["tokens"]
    return r


def usage(root):
    groups={}
    for path in root.rglob("api.jsonl"):
        for line in path.read_text().splitlines():
            c=json.loads(line)
            row=groups.setdefault(c["schema"],dict(requests=0,tokens=0,errors=0,truncated=0,
                                                    truncated_tokens=0,retry_tokens=0,unknown_usage=0))
            counts=(c.get("response") or {}).get("usage") or {}
            n=counts.get("total_tokens")
            row["requests"]+=1
            row["unknown_usage"]+=int(n is None)
            row["tokens"]+=n or 0
            row["errors"]+=int(bool(c["error"]))
            if c.get("truncated"):
                row["truncated"]+=1
                row["truncated_tokens"]+=n or 0
            if c.get("attempt",1)>1:
                row["retry_tokens"]+=n or 0
    return groups


def generate(root=ROOT):
    rows=[]
    summary={}
    excluded=[]
    doc=["# ALFWorld 闭环复测","",
         "复用三条历史成功来源，按当前代码重新提炼。可用时加载旧验证的失败和成本摘要，排除其验证样本。逐场景全子集验证，最多三例。每个最终任务各版本仅跑一次。表中为步数 / Token，失败单独标注。",
         "","|任务|候选数|验证场景|无技能|候选库自动检索|正式库|发布数量|",
         "|---|---:|---:|---|---|---|---:|"]
    for k in ("heat","light","two"):
        folder=root/k
        plan=read(folder/"experiment.json")
        d=read(folder/"decision.json")
        summary[k]=d
        skills=plan["skills"]
        trials=read(folder/"plan.json")["trials"] if skills else []
        expected={s for s in ("baseline","ranked","active")
                  if s=="baseline" or (s=="ranked" and skills) or (s=="active" and d["selected"])}
        tests={}
        for path in sorted(folder.rglob("result.json")):
            r=audit(path)
            for alternate in path.parent.glob("run*/api.jsonl"):
                if alternate.parent.name != f'run{r["attempt"]}':
                    other = usage(alternate.parent)
                    excluded.append(dict(path=str(alternate.relative_to(root)),
                                         tokens=sum(x["tokens"] for x in other.values()),
                                         complete=(alternate.parent/"episode.json").exists()))
            arm=path.parent.name
            if arm in expected:
                assert r["task_id"]==plan["test"] and r["task_id"] not in trials+[plan["source"]]
                tests[arm]=r
            else:
                assert r["task_id"] in trials
            rows.append(dict(family=k,arm=arm,**{key:r[key] for key in
                        ("task_id","success","status","step_count","seconds","tokens","truncated_tokens",
                         "retry_tokens","retrieved_skill_ids","attempt")}))
        assert set(tests)==expected
        assert len({r["trace"][0]["observation"] for r in tests.values()})==1
        assert sum(a["family"]==k for a in rows)==len(tests)+len(trials)*2**len(skills)
        def cell(a):
            if a not in tests:
                return "无候选" if a=="ranked" else "空库，未另跑"
            r=tests[a]
            return f'{r["step_count"]} / {r["tokens"]}' + ("" if r["success"] else " 失败")
        doc.append(f'|{k}|{len(skills)}|{len(trials)}|{cell("baseline")}|{cell("ranked")}|{cell("active")}|{len(d["selected"])}|')
    costs=usage(root)
    doc.extend(["","## 全部 API 记录","","|调用|请求|记录 Token|截断次数|截断请求 Token|重试请求 Token|",
                "|---|---:|---:|---:|---:|---:|"])
    for name,v in sorted(costs.items()):
        doc.append(f'|{name}|{v["requests"]}|{v["tokens"]}|{v["truncated"]}|{v["truncated_tokens"]}|{v["retry_tokens"]}|')
    total={k:sum(v[k] for v in costs.values()) for k in next(iter(costs.values()))}
    doc.extend(["",f'合计 {len(rows)} 次计分与复测运行，成功 {sum(r["success"] for r in rows)} 次。{total["requests"]} 次请求，共 {total["tokens"]:,} Token，截断消耗 {total["truncated_tokens"]:,}，重试请求消耗 {total["retry_tokens"]:,}。用量缺失 {total["unknown_usage"]} 条。',
                "","总量含准备、提炼、复核、合并、反思检查及重试。截断与重试是不同口径，可能重叠。runs.csv 中 retry_tokens 为失败尝试消耗，评分扣除此项，实际用量仍包含。候选库仅用于诊断，并非正式晋升。任务数量少，不能作稳定收益推断。"])
    if excluded:
        other=sum(x["tokens"] for x in excluded)
        doc+=["",f'另有 {len(excluded)} 次非计分执行尝试，完整 {sum(x["complete"] for x in excluded)} 次，日志已记录 {other:,} Token，包含在上方总数中。未返回用量的中断请求不在统计内。']
    if (root/"audit.md").exists():
        doc.extend(["", (root/"audit.md").read_text().strip()])
    write(root/"excluded.json",excluded)
    with (root/"runs.csv").open("w",newline="") as fp:
        w=csv.DictWriter(fp,rows[0].keys(),lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    write(root/"decisions.json",summary)
    write(root/"usage.json",costs)
    (root/"README.md").write_text("\n".join(doc)+"\n")
    print("\n".join(doc))

if __name__=="__main__":
    generate()
