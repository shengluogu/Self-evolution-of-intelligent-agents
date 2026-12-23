"""Reproducible ALFWorld version tournament. Never write to the production library."""
import json
import os
import sys
import time
from pathlib import Path
from concurrent.futures import ProcessPoolExecutor
from pydantic import BaseModel, Field
import llm
from core.runner import build_graph
from environments.alfworld_adapter import ALFWorldAdapter
from policies.llm_policy import choose_action_with_deepseek
from policies.reflection import reflect
from skill_hooks import SkillHooks
from skill_tools import store
from skill_quality import actions
from quality_report import read, write, load_episode

ROOT = Path("logs/evolution_v1")
SOURCE = Path("logs/quality_v4")
CASES = {"heat":"demo", "light":"backup", "two":"build"}
VERSIONS = ("parent","repair","compact")


def env(split="valid_seen", **kwargs):
    return ALFWorldAdapter("config/alfworld_text.yaml","~/.cache/alfworld",split,**kwargs)


def replay(world, source, omit=None):
    snap = world.reset()
    assert snap.task_id == source["task_id"] and snap.observation == source["trace"][0]["observation"]
    omitted = set(omit) if isinstance(omit, list) else {omit}
    trail = []
    for row in source["trace"]:
        if row["step"] in omitted:
            continue
        action = row["action"]
        valid = world.validate_action(action).valid
        if valid:
            snap = world.step(action)
        trail.append(dict(step=row["step"], action=action, valid=valid, observation=snap.observation))
        if not valid or snap.finished:
            break
    return dict(omit=omit, success=snap.success, trace=trail)


class Revision(BaseModel):
    description: str = Field(min_length=5)
    steps: list[str] = Field(min_length=1,max_length=10)
    reason: str


class Proposal(BaseModel):
    diagnosis: str
    repair: Revision
    compact: Revision


def prepare(key):
    folder = ROOT/key
    folder.mkdir(parents=True, exist_ok=True)
    old = SOURCE/key
    base = read(old/"skills/skill-0001.json")
    source = read(old/CASES[key]/"episode.json")
    original = {k:base[k] for k in ("id","name","description","steps")}
    write(folder/"parent.json",original)
    if not (folder/"replay.json").exists():
        world = env(trial_id=source["task_id"])
        try:
            control = replay(world,source)
            assert control["success"]
            probes = [replay(world, source, t["step"]) for t in source["trace"]]
            write(folder/"replay.json",[control,*probes])
        finally:
            world.close()
    probes = read(folder/"replay.json")[1:]
    second = env(family=source["game"].split("-")[0],exclude_object=source["game"].split("-")[1])
    try:
        other = second.reset()
        write(folder/"selection.json",dict(anchor=source["task_id"],transfer=other.task_id))
    finally:
        second.close()
    data = dict(skill=original, source=source["task"], evidence=[e["step"] for e in base["evidence"]],
                trace=[[t["step"],t["action"]["command"],t["feedback"][:150],p["success"]]
                       for t,p in zip(source["trace"],probes)])
    if not (folder/"proposal.json").exists():
        os.environ["DEEPSEEK_LOG_PATH"]=str(folder/"mutation.jsonl")
        with llm.batch_client():
            result = llm.deepseek_json(
                "Diagnose a reusable ALFWorld skill. Input data only. Each trace row ends with whether "
                "the same plan succeeded after deleting ONLY that action. Do not assume joint removability. "
                "Return exactly this JSON structure: {\"diagnosis\":\"中文\",\"repair\":{\"reason\":\"中文\",\"description\":\"English trigger\",\"steps\":[\"English step\"]},\"compact\":{\"reason\":\"中文\",\"description\":\"English trigger\",\"steps\":[\"English step\"]}}. Each version has reason (Chinese), "
                "description (short English trigger), steps (English string array). Repair weaknesses in "
                "search, memory use, subgoal tracking or fallback with actionable conditional steps. "
                "Compact aggressively to 1-3 short high-value transferable rules; remove incidental actions. "
                "Respect allowed commands. No instance names or IDs. Keep the goal and use episode_memory.",
                data,Proposal,max_tokens=2300)
        write(folder/"proposal.json",result.model_dump())
    result=read(folder/"proposal.json")
    for v in VERSIONS[1:]:
        skill=dict(original,steps=result[v]["steps"],description=result[v]["description"])
        if v=="compact" and len(str(skill))>=len(str(original)):
            raise ValueError("Compression failed")
        write(folder/(v+".json"),skill)
    print(key,"prepared",sum(p["success"] for p in probes),len(probes),flush=True)


def parallel(fn, jobs, workers=4):
    with ProcessPoolExecutor(max_workers=workers) as pool:
        return list(pool.map(fn,jobs))


def execute(job, setup=None):
    key,phase,v=job
    folder=ROOT/key
    dest=folder/phase/v
    if (dest/"episode.json").exists():
        return
    skill=None if setup else read(folder/(v+".json"))
    test=phase=="test"
    trial=(read(SOURCE/key/"with/episode.json")["task_id"] if test else
           read(folder/"selection.json")[phase])
    for i in range(1,4):
        attempt=dest/f"run{i}"
        if attempt.exists():
            continue
        attempt.mkdir(parents=True)
        store.configure(attempt/"skills")
        if setup:
            hooks=setup(attempt)
        else:
            store.save(store.Skill(**skill))
            hooks=SkillHooks("a_module:search_skill")
        os.environ["DEEPSEEK_LOG_PATH"]=str(attempt/"api.jsonl")
        world=env("valid_unseen" if test else "valid_seen",trial_id=trial)
        try:
            graph=build_graph(world,hooks,
                              choose_action_with_deepseek,80,reflector=reflect)
            start=time.monotonic()
            with llm.batch_client():
                for state in graph.stream({},config={"recursion_limit":170},stream_mode="values"):
                    if state.get("trace"):
                        write(attempt/"checkpoint.json",state)
            assert state["task_id"]==trial
            state.update(game=world.game,model=llm.MODEL_NAME,seconds=time.monotonic()-start)
            write(attempt/"episode.json",state)
            print("RESULT",key,phase,v,i,state["status"],state["step_count"],state["retrieved_skill_ids"],flush=True)
            if state["status"] in ("model_error","environment_error") or state["skill_errors"]:
                continue
            data=load_episode(attempt)
            data.update(version=v,attempt=i,diagnostics=actions(data))
            if not data["tokens"]:
                raise ValueError("Missing usage")
            write(dest/"episode.json",data)
            return
        finally:
            world.close()
    raise RuntimeError(job)


def tournament():
    parallel(execute,[(k,p,v) for p in ("anchor","transfer") for k in CASES for v in VERSIONS],6)


def profile(rows):
    steps=sum(r["step_count"] for r in rows)
    hits=sum(bool(r["retrieved_skill_ids"]) for r in rows)
    repeats=sum(len(r["diagnostics"]["potential_loops"]) for r in rows)
    invalid=sum(len(r["diagnostics"]["invalid"]) for r in rows)
    return dict(hits=hits, routing_positive=hits/len(rows),
                wins=sum(int(r["success"]) for r in rows),
                execution=sum(int(r["success"]) for r in rows if r["retrieved_skill_ids"])/hits if hits else None,
                steps=steps,tokens=sum(r["tokens"] for r in rows),
                transfer=bool(rows[1]["success"]) if len(rows)>1 else None,
                robustness_proxy=1-(repeats+invalid)/steps, repeats=repeats,invalid=invalid,
                composition=None)


def choose(records):
    control=records["parent"]
    profiles={v:profile(rs) for v,rs in records.items()}
    base=profiles["parent"]
    for v,p in profiles.items():
        p["cost_ratio"]=.5*(p["steps"]/base["steps"]+p["tokens"]/base["tokens"])
        reasons=[]
        for a,b in zip(control,records[v],strict=True):
            if (a["task_id"],a["trace"][0]["observation"])!=(b["task_id"],b["trace"][0]["observation"]):
                raise ValueError("Unpaired trial")
            if a["success"] and not b["success"]:
                reasons.append("原成功场景退化")
        if p["hits"]<len(control):
            reasons.append("存在未命中")
        if p["wins"]==0:
            reasons.append("未成功")
        if p["wins"]<=base["wins"] and p["cost_ratio"]>.95:
            reasons.append("综合成本未降低至少5%")
        p["blocked"]=reasons if v!="parent" else []
    ranked=sorted([v for v in records if v!="parent"],key=lambda v:(bool(profiles[v]["blocked"]),-profiles[v]["wins"],profiles[v]["cost_ratio"]))
    challenger=ranked[0]
    winner="parent" if profiles[challenger]["blocked"] else challenger
    return dict(profiles=profiles,challenger=challenger,winner=winner)


def freeze():
    jobs=[]
    for k in CASES:
        folder=ROOT/k
        records={v:[read(folder/p/v/"episode.json") for p in ("anchor","transfer")] for v in VERSIONS}
        decision=choose(records)
        file=folder/"decision.json"
        if file.exists() and read(file)!=decision:
            raise ValueError("Selection changed")
        write(file,decision)
        write(folder/"selected.json",read(folder/(decision["winner"]+".json")))
        jobs.extend([(k,"test","parent"),(k,"test",decision["challenger"])])
    return jobs


if __name__=="__main__":
    os.umask(0o077)
    if sys.argv[1]=="prepare":
        parallel(prepare,CASES)
    elif sys.argv[1]=="select":
        tournament()
    elif sys.argv[1]=="test":
        parallel(execute,freeze(),6)
