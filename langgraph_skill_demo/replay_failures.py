"""Replay only failed ALFWorld runs, preserving the original skill inputs."""
import json
import os
import shutil
import time
import traceback
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import llm
from core.runner import build_graph
from environments.alfworld_adapter import ALFWorldAdapter
from policies.llm_policy import choose_action_with_deepseek
from policies.reflection import reflect
from skill_hooks import SkillHooks
from skill_tools import store

OLD = Path("logs/quality_v1")
VARIANT = os.getenv("ALF_REPLAY", "baseline")
LIMIT, MEMORY = {"baseline":(12,False), "history24":(24,False), "memory24":(24,True)}[VARIANT]
ROOT = Path("logs/quality_v2") if VARIANT=="baseline" else Path("logs/quality_v3")/VARIANT


def decide(state):
    return choose_action_with_deepseek(dict(state,history_limit=LIMIT,use_memory=MEMORY))


def load(path):
    return json.loads(path.read_text())


def save(path, obj):
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2))


def replay(file):
    old = load(file)
    family,stage = file.relative_to(OLD).parts[:2]
    case = ROOT/family/stage
    if (case/"episode.json").exists():
        return
    assert old["model"] == llm.MODEL_NAME and not old["success"]
    case.mkdir(parents=True,exist_ok=True)
    print("start", family,stage,old["task"],flush=True)
    for idx in range(1,4):
        dest = case/f"attempt{idx}"
        if dest.exists():
            continue
        dest.mkdir()
        os.environ["DEEPSEEK_LOG_PATH"] = str(dest/"api.jsonl")
        store.configure(dest/"skills")
        if stage == "with":
            shutil.copytree(OLD/family/"skills",dest/"skills")
        hooks = (SkillHooks("a_module:search_skill","a_module:extract_skill","a_module:save_skill")
                 if stage in ("build","backup") else SkillHooks("a_module:search_skill")
                 if stage == "with" else SkillHooks())
        env = ALFWorldAdapter("config/alfworld_text.yaml","~/.cache/alfworld",old["split"],
                              trial_id=old["task_id"])
        try:
            assert env.game==old["game"]
            graph=build_graph(env,hooks,decide,80,reflector=reflect)
            start=time.monotonic()
            with llm.batch_client():
                for state in graph.stream({},config={"recursion_limit":170},stream_mode="values"):
                    if "step_count" in state:
                        with (dest/"events.jsonl").open("a") as out:
                            print(json.dumps({k:state.get(k) for k in ("step_count","status","stall_warning","reflections","proposed_action")}),file=out)
            assert state["trace"][0]["observation"] == old["trace"][0]["observation"]
            state.update(game=env.game,model=llm.MODEL_NAME,seconds=time.monotonic()-start,
                         source=str(file),attempt=idx,max_steps=80,history_limit=LIMIT,use_memory=MEMORY)
            save(dest/"episode.json",state)
            print(family,stage,idx,state["status"],state["step_count"],state["skill_status"],flush=True)
            if state["status"] in ("environment_error","model_error") or (stage=="with" and state["skill_errors"]):
                continue
            save(case/"episode.json",state)
            for event in state.get("reflections",[]):
                if event["type"]=="failure":
                    save(case/"failure.json",event)
            return
        finally:
            env.close()


def guarded(file):
    try:
        replay(file)
    except Exception:
        traceback.print_exc()
        return str(file)


if __name__=="__main__":
    os.umask(0o077)
    ROOT.mkdir(parents=True,exist_ok=True)
    files=[p for p in sorted(OLD.glob("*/*/episode.json")) if not load(p)["success"]]
    save(ROOT/"manifest.json",[str(p) for p in files])
    with ProcessPoolExecutor(max_workers=4) as pool:
        print("exceptions",list(filter(None,pool.map(guarded,files))))
