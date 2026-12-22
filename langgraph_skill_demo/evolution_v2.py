"""Run from langgraph_skill_demo. Old and new rules share frozen candidates."""
import random
import evolution as e
from evolution import read,write,CASES,os,Path
from promotion import evaluate

OLD=Path("logs/evolution_v1")
ROOT=Path("logs/evolution_v2")
PHASES=["extra1","extra2","extra3","extra4","extra5"]

def lock(path,data):
    if path.exists():
        if read(path)!=data:
            raise ValueError(f"Changed inputs: {path}")
    else:
        write(path,data)

def prepare(k):
    src=OLD/k
    f=ROOT/k
    f.mkdir(exist_ok=True,parents=True)
    old=read(src/"decision2.json")
    rows={v:[read(src/p/v/"episode.json") for p in ("anchor","transfer")] for v in old["profiles"]}
    assert e.choose(rows)==old
    lock(f/"baseline.json",old)
    eligible=[v for v,d in old["profiles"].items() if v!="parent" and d["hits"]==2
              and all(not a["success"] or b["success"] for a,b in zip(rows["parent"],rows[v]))]
    candidate=min(eligible,key=lambda v:(-old["profiles"][v]["wins"],old["profiles"][v]["cost_ratio"]))
    for v in rows:
        lock(f/(v+".json"),read(src/(v+".json")))
    family=rows["parent"][0]["game"].split("-")[0]
    paths=sorted(Path("~/.cache/alfworld/json_2.1.1/valid_seen").expanduser().glob(family+"-*/*/game.tw-pddl"))
    random.Random(42).shuffle(paths)
    used={r["game"].split("-")[1] for r in rows["parent"]}
    trials=[]
    for p in paths:
        obj=p.parent.parent.name.split("-")[1]
        if obj in used:
            continue
        used.add(obj)
        trials.append(p.parent.name)
        if len(trials)==5:
            break
    assert len(trials)==5
    lock(f/"selection.json",dict(zip(PHASES,trials)))
    lock(f/"plan.json",dict(candidate=candidate,old=old["winner"],initial=read(src/"selection.json")))
    return candidate

def progress(msg):
    print(msg,flush=True)
    (ROOT/"README.md").write_text("# ALFWorld 技能晋升验证\n\n"+msg+"\n\n沿用 evolution_v1 候选与两例初筛。新增每类 3–5 对，选版冻结后复测。详见 run.log。\n")

def main():
    e.ROOT=ROOT
    candidates={k:prepare(k) for k in CASES}
    pending=list(CASES)
    for start,end in [(0,3),(3,5)]:
        if not pending:
            break
        progress(f"验证中 {pending} 第 {start+1}–{end} 对")
        jobs=[(k,p,v) for p in PHASES[start:end] for k in pending for v in ("parent",candidates[k])]
        e.parallel(e.execute,jobs,6)
        for k in pending.copy():
            f=ROOT/k
            c=candidates[k]
            result=evaluate([(read(f/p/"parent/episode.json"),read(f/p/c/"episode.json")) for p in PHASES[:end]])
            lock(f/f"stage{end}.json",result)
            print(k,result,flush=True)
            if result["status"]!="补测":
                winner=c if result["status"]=="晋升" else "parent"
                lock(f/"decision.json",dict(result,winner=winner))
                lock(f/"active.json",read(f/(winner+".json")))
                pending.remove(k)
    assert not pending
    jobs=[]
    for k,c in candidates.items():
        f=ROOT/k
        for v in dict.fromkeys(("parent",c,read(f/"plan.json")["old"],read(f/"decision.json")["winner"])):
            jobs.append((k,"test",v))
    progress("选拔已冻结，复测三项原任务及对照版本")
    e.parallel(e.execute,jobs,6)
    progress("实验执行完成，待汇总")

if __name__=="__main__":
    os.umask(0o077)
    main()
