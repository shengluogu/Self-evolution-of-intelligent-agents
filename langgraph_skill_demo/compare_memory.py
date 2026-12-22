"""Offline, three-way comparison. No API calls."""
import csv
import json
from pathlib import Path

from policies.alfworld_memory import build_memory
from compare_failures import NAMES

ROOT = Path("logs/quality_v3")
GROUPS = {"baseline": Path("logs/quality_v2"),
          "history24": ROOT/"history24", "memory24": ROOT/"memory24"}


def read(p):
    return json.loads(p.read_text())


def evaluate(name, case, folder, base):
    run = read(folder/"episode.json")
    for key in ("task_id","task","model","split","game","agent_context","retrieved_skill_ids","max_steps"):
        assert run[key] == base[key], (folder,key)
    steps=run["trace"]
    assert steps[0]["observation"] == base["trace"][0]["observation"]
    assert len(steps)==run["step_count"]<=80
    window=12 if name=="baseline" else 24
    memory=name=="memory24"
    file=folder/f"attempt{run['attempt']}"/"api.jsonl"
    requests=[json.loads(line) for line in file.read_text().splitlines()]
    index=0
    for call in requests:
        if call["schema"]!="ActionChoice":
            continue
        p=json.loads(call["request"]["messages"][1]["content"])
        assert len(p["history"])==min(index,window)
        assert [t["action"] for t in p["history"]]==[t["action"] for t in steps[max(0,index-window):index]]
        assert ("episode_memory" in p)==memory
        if memory:
            assert p["episode_memory"]==build_memory(steps[:index],steps[index]["allowed_actions"])
        if not call["error"]:
            index+=1
    assert index==len(steps)
    last={}
    gaps=[]
    for row in steps:
        key=(row["observation"],row["action"]["command"],row["feedback"],tuple(sorted(row["allowed_actions"])))
        if key in last:
            gaps.append(row["step"]-last[key])
        last[key]=row["step"]
    counts=[((r["response"] or {}).get("usage") or {}).get("total_tokens") for r in requests]
    return dict(case=case,variant=name,trial=run["task_id"],task=run["task"],model=run["model"],
                success=int(run["success"]),steps=index,status=run["status"],repeat=len(gaps),
                outside=sum(g>window for g in gaps),tokens=sum(counts) if None not in counts else None,
                calls=len(requests),seconds=round(run["seconds"],2),attempt=run["attempt"],
                loops=sum(e["type"]=="loop" for e in run["reflections"]),
                skill=run["skill_status"],hit=bool(run["retrieved_skill_ids"]))


def main():
    lines=["# ALFWorld 历史窗口和结构化记忆对照","",
           "同一批最早在 50 步失败的 7 条记录。复用 quality_v2 的 80 步基线，另外两组各复跑一次。",
           "模型 deepseek-flash，每局 80 步，三组均启用相同循环检测和反思。五次生成任务、两次灯光任务，共六个实例。",
           "","|任务|12 步历史|24 步历史|24 步＋记忆|","|---|---|---|---|"]
    rows=[]
    for case,title in NAMES.items():
        base=read(GROUPS["baseline"]/case/"episode.json")
        cells=[]
        for name,root in GROUPS.items():
            folder=root/case
            if not (folder/"episode.json").is_file():
                cells.append("运行中")
                continue
            r=evaluate(name,case,folder,base)
            rows.append(r)
            link=(Path(name)/case/"episode.json").as_posix()
            status=("成功" if r["success"] else "失败")+str(r["steps"])
            cells.append(status if name=="baseline" else f"[{status}]({link})")
        lines.append("|"+title+"|"+"|".join(cells)+"|")
    with (ROOT/"results.csv").open("w",encoding="utf-8-sig",newline="") as f:
        w=csv.DictWriter(f,fieldnames=rows[0]);w.writeheader();w.writerows(rows)
    lines+=["","|组别|成功/完成|总步数|重复转移|重复率|窗口外重复|总 Token|中途反思|",
            "|---|---|---|---|---|---|---|---|"]
    for name in GROUPS:
        g=[r for r in rows if r["variant"]==name]
        if not g:
            continue
        def total(k):
            return sum(r[k] for r in g)
        tokens=total("tokens") if all(r["tokens"] is not None for r in g) else "缺失"
        lines.append(f"|{name}|{total('success')}/{len(g)}|{total('steps')}|{total('repeat')}|"
                     f"{total('repeat')/total('steps'):.1%}|{total('outside')}|{tokens}|{total('loops')}|")
    lines+=["","重复转移按观察、命令、反馈和可用动作都相同计数。比例分母为全部决策步数，包含失败。重复可能是必要的。",
            "Token 包含最终有效尝试中的检索、决策、反思、提炼和内容重试；额外技术性重跑单独留档。",
            "结果文件逐条校验初始观察、任务 ID、技能上下文、请求历史和记忆。每类仅单次试验，不能排除模型波动。",
            "各组按任务分目录保存，attemptN 内有 api.jsonl、events.jsonl、episode.json 和生成的技能（如有）。"]
    (ROOT/"README.md").write_text("\n".join(lines)+"\n")
    print("\n".join(lines[6:18]))


if __name__=="__main__":
    main()
