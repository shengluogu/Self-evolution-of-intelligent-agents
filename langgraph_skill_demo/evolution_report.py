"""Build a self-contained presentation using only observed logs."""
import csv
import json
from pathlib import Path
from evolution import ROOT, SOURCE, CASES, VERSIONS, read, write
from policies.alfworld_memory import build_memory

NAMES={"heat":"加热杯子","light":"灯下检查书","two":"搬运两张 CD"}
labels={"parent":"原版","repair":"修复版","compact":"压缩版","hybrid":"反馈版"}
PHASES=("anchor","transfer","test")


def audit(folder,run,skill):
    calls=folder/("run"+str(run["attempt"]))/"api.jsonl"
    i=0
    for line in calls.read_text().splitlines():
        c=json.loads(line)
        if c["schema"]!="ActionChoice":
            continue
        p=json.loads(c["request"]["messages"][1]["content"])
        assert p["skills"]==([skill] if run["retrieved_skill_ids"] else [])
        assert len(p["history"])==min(i,24)
        assert p["episode_memory"]==build_memory(run["trace"][:i],p["allowed_actions"])
        if not c["error"]:
            i+=1
    assert i==len(run["trace"])==run["step_count"]<=80


def generate():
    data={}
    table=[]
    doc=["# SkillEvo · 技能竞争实验","",
         "打开 [演示台](index.html) 查看版本差异、删除重放和实际动作。查看 [运行汇总](runs.csv) 与 [分版本画像](profiles.json)。",
         "", "模型 deepseek-flash，80 步，24 步历史和局内记忆，启用循环检测与反思。每次独立检索单条技能，未召回保留在策略结果中。", "",
         "## 原任务复测","", "|任务|试用选择|原版|选中方案|原版 Token|选中方案 Token|","|---|---|---|---|---|---|"]
    for k in CASES:
        f=ROOT/k
        if not (f/"decision2.json").exists():
            continue
        decision=read(f/"decision2.json")
        d=data[k]=dict(name=NAMES[k],decision=decision,proposal=read(f/"proposal.json"),skills={},runs={})
        if "hybrid" in decision["profiles"]:
            d["proposal"]["hybrid"]=read(f/"hybrid_reason.json")
        d["probes"]=[dict(step=p["omit"],success=p["success"],action=t["action"]["command"])
                     for p,t in zip(read(f/"replay.json")[1:],read(f/"replay.json")[0]["trace"],strict=True)]
        for v in decision["profiles"]:
            d["skills"][v]=read(f/(v+".json"))
        for phase in PHASES:
            g=d["runs"][phase]={}
            for v in decision["profiles"]:
                folder=f/phase/v
                if not (folder/"episode.json").exists():
                    continue
                r=read(folder/"episode.json")
                audit(folder,r,d["skills"][v])
                if phase=="test":
                    old=read(SOURCE/k/"with/episode.json")
                    assert r["task_id"]==old["task_id"] and r["trace"][0]["observation"]==old["trace"][0]["observation"]
                    assert r["split"]=="valid_unseen"
                else:
                    assert r["split"]=="valid_seen"
                obj={key:r[key] for key in ("task","task_id","split","status","step_count","tokens","seconds","calls","attempt","model")}
                obj.update(family=k,phase=phase,version=v,hit=int(bool(r["retrieved_skill_ids"])),
                           invalid=len(r["diagnostics"]["invalid"]),repeat=len(r["diagnostics"]["potential_loops"]),
                           reflections=len(r["reflections"]))
                table.append(obj)
                g[v]=dict(obj,actions=[t["action"]["command"] for t in r["trace"]])
        test=d["runs"]["test"]
        if len(test)>=2:
            v=decision["winner"]
            a,b=test["parent"],test[v]
            def fmt(r):
                return ("成功" if r["status"]=="success" else "失败")+str(r["step_count"])
            doc.append(f"|{NAMES[k]}|{labels[v]}|{fmt(a)}|{fmt(b)}|{a['tokens']}|{b['tokens']}|")
            print(k,decision["winner"],decision["challenger"],[(v,r["status"],r["step_count"],r["tokens"]) for v,r in test.items()])
    if not table:
        return
    with (ROOT/"runs.csv").open("w",encoding="utf-8-sig",newline="") as f:
        w=csv.DictWriter(f,fieldnames=table[0]);w.writeheader();w.writerows(table)
    doc.extend(["","## 第二轮反馈与反例",""])
    for k,d in data.items():
        reason=d["proposal"].get("hybrid",{}).get("reason","第一轮已经通过")
        doc.append("**"+NAMES[k]+"**　"+reason)
        for v,r in d["runs"]["test"].items():
            doc.append(f"- {labels[v]}　{r['status']}，{r['step_count']} 步，{r['tokens']} Token，命中 {r['hit']}")
    if len(data)==3 and all("hybrid" in d["runs"]["test"] for d in data.values()):
        doc.extend(["","## 区分候选收益与选择收益","","|策略|成功|总步数|总 Token|","|---|---|---|---|"])
        for v,title in [("parent","原版"),("hybrid","统一使用反馈版（诊断）"),(None,"冻结规则实际选用")]:
            selected=[d["runs"]["test"][v or d["decision"]["winner"]] for d in data.values()]
            doc.append(f"|{title}|{sum(r['status']=='success' for r in selected)}/3|{sum(r['step_count'] for r in selected)}|{sum(r['tokens'] for r in selected)}|")
    write(ROOT/"profiles.json",{k:x["decision"] for k,x in data.items()})
    doc+=["","## 判定规则","",
          "每类只使用生成轨迹做逐动作删除重放。删去一步仍成功只说明该步在这条固定路径中可省，不能推出可以一起删。候选版本由 DeepSeek 根据证据改写。",
          "先在 valid_seen 的生成场景和另一物体场景跑三个版本。原来通过的场景不能退化，必须两次命中。先比成功数，成功数相同要求总步数比和总 Token 比的等权均值不超过原版的 95%。",
          "冻结选择后才复测上一轮三个 valid_unseen 实例。若原版胜出，另跑首轮挑战者和反馈版作诊断，选中方案列复用原版数据。选中只在本轮隔离目录生效。",
          "画像包含正例命中、命中后成功、相对成本、迁移结果、有效且非重复转移比例。没有负样本和多技能样本，路由精度及组合性不打分。每场一次，结果受随机性影响。",
          "每类目录的 proposal.json 为诊断，replay.json 为删除实验，decision.json 为第一轮选择，decision2.json 为第二轮选择，active.json 为隔离试用版本。anchor、transfer、test 分别保存来源、迁移和原任务测试。runN 保存请求响应和完整轨迹。",
          "Token 按各有效局统计，含技能检索和反思，不含候选生成和其他局。加热来源为规则示范，另两类为原有自主成功轨迹。"]
    (ROOT/"README.md").write_text("\n".join(doc)+"\n")
    template=Path("evolution_view.html").read_text()
    (ROOT/"index.html").write_text(template.replace("__DATA__",json.dumps(data,ensure_ascii=False).replace("</","<\\/")))


if __name__=="__main__":
    generate()
