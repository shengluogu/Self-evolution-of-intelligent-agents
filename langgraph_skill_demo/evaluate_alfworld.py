"""Run one family per process. Existing episodes are never overwritten."""
import json
import os
import sys
import time
from pathlib import Path

import llm
from core.runner import build_graph
from environments.alfworld_adapter import ALFWorldAdapter
from policies.llm_policy import choose_action_with_deepseek
from policies.reflection import reflect
from skill_hooks import SkillHooks
from skill_tools import store

FAMILIES = dict(heat="pick_heat_then_place_in_recep", cool="pick_cool_then_place_in_recep",
                pick="pick_and_place_simple", light="look_at_obj_in_light",
                clean="pick_clean_then_place_in_recep", two="pick_two_obj_and_place")


BACKUP = dict(clean="Cloth", heat="Mug", cool="Bowl", light="CD")


def run(root, family, live=False):
    folder = root / family
    store.configure(folder / "skills")
    source = None
    for name in ("build", "without", "backup", "demo", "with"):
        if name == "demo" and (family not in ("clean","cool","heat") or store.load_all()):
            continue
        if name == "backup" and (family not in BACKUP or store.load_all()):
            continue
        stage = "build" if name in {"backup","demo"} else name
        path = folder / name
        output = path / "episode.json"
        if output.exists():
            info = json.loads(output.read_text())
            if name == "build":
                source = info["game"].split("-")[1]
            continue
        if live and stage == "with" and store.load_all():
            from quality_report import evaluate, write
            metrics = evaluate(folder, True)
            write(folder / "metrics.json", metrics)
            if metrics["static"]["score"] < .60:
                print("Candidate needs re-extraction")
                break
        if stage == "with" and not store.load_all():
            print("No candidate", family)
            break
        path.mkdir(parents=True, exist_ok=False)
        os.environ["DEEPSEEK_LOG_PATH"] = str(path / "api.jsonl")
        split = "valid_seen" if stage == "build" else "valid_unseen"
        env = ALFWorldAdapter("config/alfworld_text.yaml", "~/.cache/alfworld", split,
                             family=FAMILIES[family] + ("-"+BACKUP[family] if name in {"backup","demo"} else ""),
                             exclude_object=source)
        if name == "build":
            source = env.game.split("-")[1]
        hooks = {"build": SkillHooks("a_module:search_skill", "a_module:extract_skill", "a_module:save_skill"),
                 "without": SkillHooks(), "with": SkillHooks("a_module:search_skill")}[stage]
        start = time.monotonic()
        print(stage, env.game, flush=True)
        try:
            chooser = choose_action_with_deepseek
            if name == "demo":
                from quality_demo import demonstrator
                chooser = demonstrator(family, env.game)
            graph = build_graph(env, hooks, chooser, 80, reflector=None if name == 'demo' else reflect)
            result = graph.invoke({}, config={"recursion_limit": 170})
            result.update(policy="legal_action_demo" if name=="demo" else "deepseek", game=env.game, model=llm.MODEL_NAME, seconds=time.monotonic()-start)
            output.write_text(json.dumps(result, ensure_ascii=False, indent=2))
            print(stage, result["task"], result["status"], result["step_count"],
                  result["skill_status"], result["retrieved_skill_ids"], flush=True)
            if stage != "build" and result["status"] in ("model_error", "environment_error"):
                break
        finally:
            env.close()
    if live:
        from quality_report import evaluate, write
        write(folder / "metrics.json", evaluate(folder, True))


if __name__ == "__main__":
    with llm.batch_client():
        run(Path(sys.argv[1]), sys.argv[2], "--live" in sys.argv)
