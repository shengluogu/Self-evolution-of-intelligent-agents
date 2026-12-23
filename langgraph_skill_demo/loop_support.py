"""Shared evidence, validation and cache checks for the ALFWorld loop."""
import hashlib
import json
import os
from pathlib import Path

import llm
from core.contracts import public_skill
from quality_report import read, write, review
from skill_quality import assess, actions

def fingerprint(data):
    return hashlib.sha256(json.dumps(data, sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()

def check_cache(folder, inputs):
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "inputs.json"
    root = Path(__file__).resolve().parent
    code = {str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest()
            for pattern in ("llm.py","closed_loop.py","loop_support.py","multi_extract.py","experience.py","skill_quality.py","quality_report.py","promotion.py","multi_quality.py","evolution.py", "policies/*.py", "skill_tools/*.py", "core/*.py", "environments/*.py")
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
    """Greedily remove detours only after replaying the entire accumulated edit."""
    from evolution import replay
    from environments.alfworld_adapter import ALFWorldAdapter
    from policies.reflection import command
    trace = source["trace"]
    if not opts or not trace:
        return trace
    diag = actions(source)
    suspect = set(diag["invalid"] + diag["potential_loops"])
    rows = [t for t in trace if t["valid"] and not t.get("environment_error")]
    # Try skipping complete search segments before the last approach to a target.
    proposals = []
    # A deposit followed by retrieving the very same item may be pure backtracking.
    # Probe the whole interval together; never drop it on syntax alone.
    for i, row in enumerate(rows):
        cmd = command(row)
        if cmd.startswith("move ") and " to " in cmd:
            item, place = cmd[5:].split(" to ", 1)
            for j in range(i + 1, len(rows)):
                if command(rows[j]) == f"take {item} from {place}":
                    proposals.append([r["step"] for r in rows[i:j+1]])
                    break
    start = last_go = 0
    for i, row in enumerate(rows):
        cmd = command(row)
        if cmd.startswith("go to "):
            last_go = i
        if cmd.startswith(("take ", "use ", "heat ", "cool ", "clean ", "move ")):
            if last_go > start:
                proposals.append([r["step"] for r in rows[start:last_go]])
            start = i + 1
    proposals.extend([r["step"]] for r in rows if r["step"] in suspect
                     or command(r).startswith(("examine ", "inventory", "look")))
    if not proposals:
        return trace
    valid = dict(source, trace=rows)
    world = ALFWorldAdapter(opts["config"], opts["data"], source.get("split") or opts["split"],
                            trial_id=source["task_id"])
    try:
        control = replay(world, valid)
        if not control["success"]:
            write(folder/"deletion.json", [control])
            return trace
        removed = set()
        probes = []
        kept = rows
        for group in proposals:
            if len(probes) >= 6:
                break
            if removed.issuperset(group):
                continue
            omit = sorted(removed.union(group))
            probe = replay(world, valid, omit)
            probes.append(probe)
            if probe["success"]:
                removed.update(group)
                # Keep original step IDs for auditing, but use actual replay observations.
                observations = [trace[0]["observation"]] + [r["observation"] for r in probe["trace"]]
                by_id = {r["step"]: r for r in rows}
                kept = [dict(by_id[r["step"]], observation=observations[i], feedback=r["observation"])
                        for i,r in enumerate(probe["trace"])]
        write(folder/"deletion.json", [control, *probes])
        return kept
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
    eligible = [d for d,r in ordered if r["score"]>=.60]
    # Reserve one of the two slots for a demonstrated property change (heat, cool, light...).
    for index, draft in enumerate(eligible):
        if any(row.get("changes", {}).get("last_operations") for row in draft["evidence"]):
            eligible.insert(0, eligible.pop(index))
            break
    return eligible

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
        if any(old.get(k) != s.get(k) for k in ("steps","recovery_rules","preconditions","effects","success_criteria")):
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
