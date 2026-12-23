"""Offline report with trace links and paired policy accounting."""
import csv
import json
from evolution_v2 import ROOT,OLD,PHASES,CASES,read,write,Path
from evolution_report import audit,labels,NAMES
from promotion import evaluate

def generate():
    data={}
    rows=[]
    summary=[]
    for k in CASES:
        f=ROOT/k
        plan=read(f/"plan.json")
        c=plan["candidate"]
        decision=read(f/"decision.json")
        old,new=plan["old"],decision["winner"]
        trials=read(f/"selection.json")
        phases=PHASES[:len(decision["evidence"])]
        pairs=[]
        stats=[]
        for p in phases+["test"]:
            runs={}
            for v in dict.fromkeys(["parent",c,old,new]):
                path=f/p/v
                r=read(path/"episode.json")
                audit(path,r,read(f/(v+".json")))
                if p!="test":
                    assert r["task_id"]==trials[p]
                else:
                    assert r["task_id"]==read(OLD/k/"test/parent/episode.json")["task_id"]
                rec=dict(family=k,phase=p,version=v,hit=bool(r["retrieved_skill_ids"]),
                         **{x:r[x] for x in ("task_id","task","model","success","status","step_count","tokens","seconds","attempt")},
                         log=str(path.relative_to(ROOT)/("run"+str(r["attempt"]))))
                rows.append(rec)
                runs[v]=r
                stats.append(dict(**rec,actions=[t["action"]["command"] for t in r["trace"]]))
            pair=runs["parent"],runs[c]
            if p!="test":
                pairs.append(pair)
            else:
                evaluate([pair])
                for strategy,v in [("旧规则",old),("新规则",new)]:
                    r=runs[v]
                    summary.append(dict(strategy=strategy,family=k,version=v,success=r["success"],steps=r["step_count"],
                                        tokens=r["tokens"],seconds=round(r["seconds"],2),hit=bool(r["retrieved_skill_ids"])))
        assert evaluate(pairs)=={a:b for a,b in decision.items() if a!="winner"}
        assert len({a["task_id"] for a,b in pairs}|set(plan["initial"].values())|{r["task_id"]})==len(pairs)+3
        data[k]=dict(name=NAMES[k],old=old,new=new,candidate=c,decision=decision,first=read(f/"stage3.json"),
                     stats=stats,skills={v:read(f/(v+".json")) for v in ("parent",c)})
    totals={}
    for strategy in ("旧规则","新规则"):
        totals[strategy]={x:sum(r[x] for r in summary if r["strategy"]==strategy) for x in ("success","steps","tokens","seconds","hit")}
    for name,items in [("runs",rows),("comparison",summary)]:
        with (ROOT/(name+".csv")).open("w",encoding="utf-8-sig",newline="") as file:
            writer=csv.DictWriter(file,fieldnames=list(items[0]))
            writer.writeheader()
            writer.writerows(items)
    val=[r for r in rows if r["phase"]!="test"]
    cost=sum(r["tokens"] for r in val)
    result=dict(data=data,totals=totals,extra=cost,count=len(val)//2,labels=labels)
    write(ROOT/"report.json",result)
    html=Path("promotion_view.html").read_text().replace("__PAYLOAD__",json.dumps(result,ensure_ascii=False).replace("<",r"\u003c"))
    (ROOT/"index.html").write_text(html)
    doc=["# ALFWorld 技能晋升验证","","[分析页](index.html) · [逐次结果](runs.csv) · [规则对比](comparison.csv) · [报告数据](report.json)",
         "",f"本轮 {len(rows)} 次有效执行，新增 {len(val)//2} 对验证，额外验证消耗 {cost:,} Token。最终任务两版本各跑一次。旧规则沿用 v1 两例初筛，新规则在初筛基础上追加验证。相同选择共享本轮同一轨迹。未修改正式库。",
         "","|任务|新增对数|胜/负/中性|后验概率|结论|旧 → 新|步数|Token|","|---|---:|---|---:|---|---|---|---|"]
    for k,d in data.items():
        a,b=[r for r in summary if r["family"]==k]
        q=d["decision"]
        n=len(q["evidence"])
        doc.append(f'|{d["name"]}|{n}|{q["wins"]}/{q["losses"]}/{n-q["wins"]-q["losses"]}|{q["probability"]:.1%}|{q["status"]}|{labels[a["version"]]} → {labels[b["version"]]}|{a["steps"]} → {b["steps"]}|{a["tokens"]:,} → {b["tokens"]:,}|')
    for s,t in totals.items():
        doc+=["",f'{s}成功 {t["success"]}/3，命中 {t["hit"]}/3，{t["steps"]} 步，{t["tokens"]:,} Token，累计 {t["seconds"]:.1f} 秒。']
    doc+=["","## 方法和限制","","deepseek-flash，历史 24 步，结构化记忆，80 步上限，循环检测和反思。每类从 v1 全命中且无退化的挑战者中按成功数、综合成本选一名。valid_seen 按种子 42 打乱，排除初筛物品，每个新物品只取一例。新增 3 对，有疑问再加 2 对。原 valid_unseen 三例已在上轮使用，未参与本轮计算。每个版本仅测一次，存在模型波动。新旧同时改变规则及预算，无法单独归因。",
          "","配对成功时按步数和 Token 相对节省各占 50%，±5% 以内视为平局，达到边界计胜负。挽救算胜，均失败中性，未召回或成功转失败直接否决。仅新增非中性样本更新 Beta(1+胜,1+负)，显示真实胜率超过一半的后验概率，不是任务成功率。至少 3 对且概率 ≥90%，并有挽救或共同成功总成本节省 ≥5% 才晋升。≤10% 保留，预算耗尽仍不确定则暂缓。",
          "","各任务目录中的 plan、selection、stage3、可选 stage5、decision、active 分别为初筛、样本名单、分阶段证据、最终决策与隔离技能。每个场景的版本目录保留 episode.json 和 run*/ 下的原始 API 请求响应、检查点及执行状态。初筛原始日志见 ../evolution_v1。复现命令见仓库 EVOLUTION.md。"]
    (ROOT/"README.md").write_text("\n".join(doc)+"\n")
    print("\n".join(doc[:15]))

if __name__=="__main__":
    generate()
