"""Shared evidence, validation and cache checks for the ALFWorld loop."""
import hashlib
import json
import os
from pathlib import Path

import llm
from quality_report import read, write, review
from skill_quality import assess, actions

def fingerprint(data):
    return hashlib.sha256(json.dumps(data, sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()

def check_cache(folder, inputs):
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "inputs.json"
    root = Path(__file__).resolve().parent
    code = {str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest()
            for pattern in ("llm.py","closed_loop.py","loop_support.py","multi_extract.py","skill_quality.py","quality_report.py","promotion.py","multi_quality.py","evolution.py", "policies/*.py", "skill_tools/*.py", "core/*.py", "environments/*.py")
            for p in root.glob(pattern) if not p.name.startswith("test_")}
    stamp = dict(model=llm.MODEL_NAME, code=fingerprint(code), inputs=fingerprint(inputs))
    if path.exists():
        if read(path) != stamp:
            raise ValueError(f"Changed model, code, skills or inputs. Use a fresh directory: {folder}")
    elif any((folder / n).exists() for n in ("result.json","drafts.json","run1")):
        raise ValueError(f"Unversioned cache: {folder}")
    else:
        write(path, stamp)

def snapshot(library):
    return [read(p) for p in sorted(Path(library).glob("skill-*.json"))]

def public_skill(s):
    return {key:s[key] for key in ("id","name","description","steps")}

def record_use(folder, library, result):
    """Track observed utility separately. Co-use alone does not prove credit."""
    seen = []
    folder.mkdir(parents=True,exist_ok=True)
    if result.get("status") in ("model_error", "environment_error", "no_legal_actions"):
        return
    for s in result.get("retrieved_skills", []):
        path = Path(library) / (s["id"]+".json")
        if not path.exists():
            continue
        item = read(path)
        if public_skill(item) != public_skill(s):
            continue
        stats = item.setdefault("usage", {"n":0,"success":0})
        stats["n"] += 1
        stats["success"] += int(result["success"])
        tmp = path.with_suffix(".tmp")
        write(tmp, item)
        tmp.replace(path)
        seen.append(dict(id=s["id"], **stats))
    write(folder/"usage.json", seen)

def routing_score(skill):
    stats = skill.get("usage", {})
    # Smoothed reliability has a bounded effect; never rewrite causal contribution.
    adjustment = (stats.get("success",0)-.5*stats.get("n",0))/(stats.get("n",0)+5)
    return skill.get("loop_score",0) + .2*adjustment

def deletion_probes(folder, source, opts):
    """Only replay apparent detours. No model calls, no blanket deletion."""
    from evolution import replay
    from environments.alfworld_adapter import ALFWorldAdapter
    diag = actions(source)
    possible = sorted(set(diag["invalid"] + diag["potential_loops"]))
    if len(source["trace"]) >= 12:
        possible.extend(t["step"] for t in source["trace"]
                        if "examine " in str(t["action"]) and t["step"] not in possible)
    if not possible or not opts:
        return []
    # Earlier validation errors cannot be replayed as environment transitions.
    valid = dict(source, trace=[t for t in source["trace"] if t["valid"] and not t.get("environment_error")])
    possible = [i for i in possible if any(t["step"]==i for t in valid["trace"])]
    if not possible:
        return []
    world = ALFWorldAdapter(opts["config"], opts["data"], source.get("split") or opts["split"],
                            trial_id=source["task_id"])
    try:
        control = replay(world, valid)
        probes = [replay(world, valid, i) for i in possible[:3]] if control["success"] else []
        write(folder/"deletion.json", [control, *probes])
        return [p["omit"] for p in probes if p["success"]]
    finally:
        world.close()

def screen(folder, source, drafts):
    reports = []
    for draft in drafts:
        for row in draft["evidence"]:
            row["source_id"] = source["task_id"]
        rubric = review(folder, draft, source, in_loop=True)
        grade = assess(draft, source, rubric)
        reports.append(dict(name=draft["name"], rubric=rubric, **grade))
    write(folder/"screen.json",reports)
    ordered = sorted(zip(drafts,reports), key=lambda x:-x[1]["score"])
    return [d for d,r in ordered if r["score"]>=.60]

def feedback_for(folder, skills, result, trials):
    cases = []
    for t in result["tests"]:
        gate = t["gate"]
        worst = min(gate["evidence"], key=lambda e:(e["outcome"]!="退化",e["saving"]))
        label = "".join(k[-1] for k in t["ids"])
        base = read(folder/worst["id"]/"none/result.json")
        run = read(folder/worst["id"]/label/"result.json")
        diag = actions(run)
        bad = (diag["invalid"] + diag["potential_loops"])[:3]
        trace = [a for a in run["trace"] if a["step"] in bad] or run["trace"][-3:]
        cases.append(dict(ids=t["ids"], status=gate["status"], positive=t["positive"],
                          probability=gate["probability"], wins=gate["wins"], losses=gate["losses"],
                          gain=gate["gain"], worst=dict(task=run["task"], outcome=worst["outcome"],
                          steps=[base["step_count"],run["step_count"]],
                          tokens=[base["tokens"],run["tokens"]],
                          examples=[[a["action"],a["feedback"][:140]] for a in trace])))
    return dict(candidates=skills, quality=result["quality"], samples=len(trials),
                decisions=cases, selected=result["selected"], published=result.get("published",{}),
                reason=result.get("reason"), incumbent=result.get("incumbent",{}).get("status"),
                meaning="Shapley mean: success delta on failures, otherwise relative savings. Pairs are baseline then candidate.")

def scoring_view(run):
    # Retain billed usage in the logs. Remove failed API attempts from skill attribution.
    return dict(run, tokens=max(1, run["tokens"]-run.get("retry_tokens", 0)))

def routing_check(folder, library, source, skills, result):
    """A description-only change cannot win a forced-injection comparison."""
    from closed_loop import logging_to
    from tempfile import TemporaryDirectory
    from skill_tools import store
    from skill_tools.search_tool import search_skill
    drafts = read(folder/"drafts.json")
    for s,draft in zip(skills,drafts):
        key = draft.get("id","")
        if s["id"] not in result["selected"] or not key.startswith("skill-"):
            continue
        old = read(library/(key+".json"))
        if old["steps"] != s["steps"]:
            continue
        with TemporaryDirectory() as tmp, logging_to(folder/"routing_review"/key):
            try:
                store.configure(tmp)
                for row in snapshot(library):
                    store.save(store.Skill(**row))
                # Cross-family control, taken from a build example, never from the test set.
                family = "two" if source["game"].startswith("look_at") else "light"
                negative = read(Path(__file__).resolve().parent / "experiments" / "multi_v1"
                                / family / "source.json")["task"]
                def hits(task):
                    return key in {x["id"] for x in search_skill(task)}
                before = [hits(source["task"]), hits(negative)]
                store.save(store.Skill(**dict(s,id=key)))
                after = [hits(source["task"]), hits(negative)]
            finally:
                store.configure(library)
        result.setdefault("routing", {})[key] = dict(before=before, after=after)
        if not after[0] or after[1] or before == after:
            return False
    return True
