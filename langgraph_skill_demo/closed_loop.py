"""ALFWorld automatic evolution. All validation branches are read-only."""
import itertools
import json
import os
import time
from pathlib import Path
from concurrent.futures import ProcessPoolExecutor
from contextlib import contextmanager
import llm
from loop_support import (check_cache, deletion_probes, feedback_for, public_skill,
                          record_use, routing_check, routing_score, scoring_view, screen, snapshot)
from core.runner import build_graph
from skill_hooks import SkillHooks
from policies.llm_policy import choose_action_with_deepseek
from policies.reflection import reflect
from environments.alfworld_adapter import ALFWorldAdapter
from multi_extract import extract_skills
from experience import history, induction
from policies.skill_replay import goal, propose, compile_trace
from quality_report import read, write, load_episode
from skill_quality import score_group
from promotion import evaluate
from skill_tools import store
from skill_tools.index import candidates, SAVE_K
from skill_tools.schemas import SkillCandidate
from skill_tools.save_tool import review_duplicates, merged_evidence, skill_conditions
from skill_tools.search_tool import search_skill
from skill_tools.learn_rule import learn_rule


def failure_path(library, source):
    from hashlib import sha256
    key = sha256(str((source.get("split"), source["task_id"])).encode()).hexdigest()
    return library / "failures" / (key + ".json")


def paired_revision(source):
    """Only attribute a correction to one unambiguous, unchanged shared skill."""
    if not source.get("retrieved_skills") or not source.get("task_id"):
        return None
    path = failure_path(store.SKILLS_DIR, source)
    if not path.exists():
        return None
    failed = read(path)
    if failed["task"] != source["task"]:
        return None
    previous = [public_skill(old) for old in failed["retrieved_skills"]]
    shared = [s for s in source["retrieved_skills"] if public_skill(s) in previous]
    if len(shared) != 1:
        return None
    filename = shared[0]["id"] + ".json"
    if not store._FILENAME.fullmatch(filename) or not (store.SKILLS_DIR / filename).is_file():
        return None
    skill = store.Skill.model_validate(read(store.SKILLS_DIR / filename))
    if public_skill(skill.model_dump()) != public_skill(shared[0]):
        return None
    return learn_rule(skill, failed, source)

@contextmanager
def logging_to(folder):
    folder.mkdir(parents=True,exist_ok=True)
    old=os.environ.get("DEEPSEEK_LOG_PATH")
    os.environ["DEEPSEEK_LOG_PATH"]=str(folder/"api.jsonl")
    try:
        with llm.batch_client():
            yield
    finally:
        if old is None:
            os.environ.pop("DEEPSEEK_LOG_PATH",None)
        else:
            os.environ["DEEPSEEK_LOG_PATH"]=old

def episode(job):
    """Only one worker may populate a run directory, including during retries."""
    import fcntl
    folder = job[0]
    folder.mkdir(parents=True, exist_ok=True)
    with (folder / ".episode.lock").open("a") as guard:
        fcntl.flock(guard, fcntl.LOCK_EX)
        return _episode(job)


def _episode(job):
    folder,opts,trial,skills=job
    memory = Path(opts["library"])/"execution.json"
    patterns = read(memory) if skills is None and memory.exists() else {}
    check_cache(folder, [opts,trial,patterns,skills if skills is not None else snapshot(opts["library"]),
                         Path(opts["config"]).read_text()])
    if (folder/"result.json").exists():
        return read(folder/"result.json")
    for i in range(1,4):
        dest=folder/f"run{i}"
        if dest.exists():
            continue
        world=ALFWorldAdapter(opts["config"],opts["data"],opts["split"],trial_id=trial)
        try:
            h=SkillHooks()
            if skills is None:
                store.configure(opts["library"])
                h.search=lambda task: ranked(task,dest,opts.get("quality",True))
            else:
                h.search=lambda task:skills
            replayed = []
            def choose(s):
                parsed = goal(s["task"]) if patterns and opts["memory"] else None
                pattern = patterns.get(parsed[0]) if parsed else None
                cmd = propose(pattern, s)
                if cmd:
                    replayed.append(dict(step=len(s["trace"])+1,command=cmd,source=pattern["source"]))
                    write(dest/"replayed.json",replayed)
                    return {"tool":"execute","command":cmd}
                return choose_action_with_deepseek(dict(s,history_limit=opts["history"],use_memory=opts["memory"]))
            graph=build_graph(world,h,choose,opts["limit"],reflector=reflect)
            start=time.monotonic()
            with logging_to(dest):
                for state in graph.stream({},config={"recursion_limit":opts["limit"]*2+10},stream_mode="values"):
                    if state.get("trace"):
                        write(dest/"checkpoint.json",state)
            state.update(seconds=time.monotonic()-start,model=llm.MODEL_NAME,game=world.game,attempt=i)
            write(dest/"episode.json",state)
            r=load_episode(dest)
            print(folder,r["status"],r["step_count"],r["retrieved_skill_ids"],flush=True)
            if r["status"] in ("environment_error","model_error") or r["skill_errors"] or not r["tokens"]:
                continue
            assert r["task_id"]==trial
            write(folder/"result.json",r)
            return r
        finally:
            world.close()
    raise RuntimeError(folder)

def review_drafts(drafts):
    """Resolve semantic duplicates before testing. Never edit the active library here."""
    pending = {}
    for raw in drafts:
        if len(pending) >= 2:
            break
        draft = SkillCandidate.model_validate(raw)
        matches = candidates(f"{draft.name} {draft.description}", SAVE_K)
        pool = dict(pending)
        for skill in matches:
            pool.setdefault(skill.id, skill)
        duplicates = []
        if pool:
            verdict, duplicates = review_duplicates(draft, list(pool.values())[:SAVE_K])
        evidence = list(raw.get("evidence", []))
        conditions = skill_conditions(draft.steps, [draft])
        rules = list(raw.get("recovery_rules", []))
        if duplicates:
            # Do not collapse several active IDs without testing all replacements.
            active = [key for key in duplicates if key.startswith("skill-")]
            if len(active) > 1:
                continue
            target = active[0] if active else duplicates[0]
            if not verdict.steps or not all(x.strip() for x in verdict.steps):
                continue
            if not verdict.name.strip() or not verdict.description.strip():
                continue
            if any(pool[key].steps == verdict.steps and pool[key].description == verdict.description for key in active):
                continue
            sources = [draft, *(pool[key] for key in duplicates)]
            evidence = merged_evidence(verdict.steps, sources)
            conditions = skill_conditions(verdict.steps, sources)
            if not evidence:
                # Legacy skills lack provenance. Discard the unsupported merge
                # and test only the fully evidenced, same-name alternative.
                if (len(duplicates) != 1 or not active or getattr(pool[target], "evidence", None)
                        or draft.name.casefold() != pool[target].name.casefold()
                        or draft.steps == pool[target].steps or not raw.get("source_steps")):
                    continue
                evidence = merged_evidence(draft.steps, [draft])
                if not evidence or [row["step"] for row in evidence] != raw["source_steps"]:
                    continue
                verdict = draft
                conditions = skill_conditions(draft.steps, [draft])
            for key in duplicates:
                rules.extend(getattr(pool[key], "recovery_rules", []))
                pending.pop(key, None)
            draft = verdict
        else:
            target = f"draft-{len(pending)+1}"
        pending[target] = store.Skill(id=target, name=draft.name, description=draft.description,
                                      steps=draft.steps, evidence=evidence, **conditions)
        if rules:
            pending[target].recovery_rules = list(dict.fromkeys(rules))
    return [s.model_dump() for s in pending.values()]


def prepare(folder,source,feedback=None,opts=None):
    if not source["success"]:
        return []
    prior = history(store.SKILLS_DIR, source) if source.get("game") else []
    context = induction(prior) if prior else None
    check_cache(folder/"preparation", [source,feedback,opts,snapshot(store.SKILLS_DIR),context])
    if context:
        write(folder/"experience.json", context)
    path=folder/"drafts.json"
    if path.exists() and not (folder/"preparation"/"complete").exists():
        raise ValueError("Unversioned drafts; use fresh directory")
    if not path.exists():
        with logging_to(folder):
            revision = paired_revision(source)
            if revision:
                drafts = [revision.model_dump()]
                write(folder/"revision.json", drafts[0])
            else:
                replay_trace = deletion_probes(folder, source, opts)
                drafts = extract_skills(source["task"], source["trace"], feedback=feedback,
                                        replay_trace=replay_trace, experience=context)
                write(folder/"extracted.json", drafts)
                drafts = review_drafts(screen(folder, source, drafts))
        write(path,drafts)
        (folder/"preparation"/"complete").touch()
    return [dict(public_skill(p), id=f"skill-{i:04}")
            for i,p in enumerate(read(path)[:2],1)]


def subsets(skills):
    return [list(x) for n in range(len(skills)+1) for x in itertools.combinations(skills,n)]

def jobs(folder,opts,skills,trials):
    return [(folder/t/("".join(s["id"][-1] for s in group) or "none"),opts,t,group)
            for t in trials for group in subsets(skills)]


def decide(folder,opts,skills,trials):
    if len(set(trials))!=len(trials) or not trials:
        raise ValueError("Need distinct validation scenes")
    groups={frozenset(s["id"] for s in g):[] for g in subsets(skills)}
    for path,_,trial,g in jobs(folder,opts,skills,trials):
        r=read(path/"result.json")
        if r["task_id"]!=trial:
            raise ValueError("Trial mismatch")
        if "agent_context" in r and json.loads(r["agent_context"]) != g:
            raise ValueError("Injected content mismatch")
        groups[frozenset(s["id"] for s in g)].append(scoring_view(r))
    credits=[score_group({key:rows[i] for key,rows in groups.items()}) for i in range(len(trials))]
    base=groups[frozenset()]
    quality={}
    for s in skills:
        key=s["id"]
        effects=[]
        for r,credit in zip(base,credits):
            v=credit[key]
            effects.append(v["success"] if v["steps_saved"] is None else
                           .5*(v["steps_saved"]/r["step_count"]+v["tokens_saved"]/r["tokens"]))
        quality[key]=sum(effects)/len(effects)
    tests=[]
    for g,rows in groups.items():
        if not g:
            continue
        gate=evaluate(list(zip(base,rows)))
        tests.append(dict(ids=sorted(g),gate=gate,positive=all(quality[k]>0 for k in g)))
    valid=[t for t in tests if t["positive"] and t["gate"]["status"]=="晋升"]
    winner=max(valid,key=lambda t:(t["gate"]["wins"],t["gate"]["gain"] or 0),default={})
    result=dict(quality=quality,credits=credits,tests=tests,selected=winner.get("ids",[]))
    write(folder/"decision.json",result)
    return result

def rank(skills):
    return sorted(skills,key=lambda x:-routing_score(x))

def ranked(task,dest,quality=True):
    recalled=search_skill(task)
    ordered=rank(recalled) if quality else recalled
    selected=ordered[:2]
    write(dest/"routing.json",dict(recalled=[s["id"] for s in recalled],
          ranked=[[s["id"],routing_score(s)] for s in ordered],
          selected=[s["id"] for s in selected]))
    return [public_skill(s) for s in selected]

def publish(folder,library,skills,result,trial=False):
    library = Path(library)
    store.configure(library)
    drafts = read(folder/"drafts.json") if (folder/"drafts.json").exists() else []
    active = {s["id"]:s for s in snapshot(library)}
    names = {s["name"].casefold():key for key,s in active.items()}
    next_id = 1+max([int(k.split("-")[1]) for k in active] or [0])
    pending = {}
    reason = None
    for i, skill in enumerate(skills):
        sid = skill["id"]
        if not trial and sid not in result["selected"]:
            continue
        draft = drafts[i] if drafts else {}
        target = draft.get("id","")
        name = skill["name"].casefold()
        score = result["quality"][sid]
        if trial or not target.startswith("skill-"):
            target = names.get(name) if trial else None
            if not target:
                target = f"skill-{next_id:04}"
                next_id += 1
        if name in names and names[name]!=target:
            reason = "name conflict"
            break
        if (target in active and not trial and target not in result.get("routing", {})
                and not result.get("incumbent", {}).get("status") == "晋升"
                and score <= active[target].get("loop_score", 0)):
            reason = "historical contribution not exceeded"
            break
        names[name] = target
        item = dict(skill, id=target, loop_score=score)
        if draft.get("evidence"):
            item["evidence"] = draft["evidence"]
        store.Skill(**item)
        pending[sid] = item
    if not trial and set(pending) != set(result["selected"]):
        reason = reason or "missing group member"
    if reason:
        pending.clear()
    library.mkdir(parents=True,exist_ok=True)
    written = []
    try:
        for item in pending.values():
            key = item["id"]
            tmp = library/(key+".tmp")
            write(tmp,item)
            tmp.replace(library/(key+".json"))
            written.append(key)
    except Exception:
        for key in written:
            path = library/(key+".json")
            if key in active:
                write(path,active[key])
            else:
                path.unlink()
        if not trial:
            result.update(selected=[], published={}, reason="write failed; rollback")
            write(folder/"decision.json", result)
        raise
    if not trial:
        result["nominated"] = result.get("nominated", result["selected"])
        result["selected"] = list(pending)
        result["published"] = {key:s["id"] for key,s in pending.items()}
        if reason:
            result["reason"] = reason
        write(folder/"decision.json",result)
    published = list(pending.values())
    write(folder/("sandbox.json" if trial else "published.json"),published)
    return published

def validation_ids(opts,source,exclude=()):
    path=Path(opts["data"]).expanduser()/"json_2.1.1"/"valid_seen"
    paths=sorted(path.glob(source["game"].split("-")[0]+"-*/*/game.tw-pddl"))
    import random
    random.Random(42).shuffle(paths)
    used={source["game"].split("-")[1]}
    trials=[]
    for p in paths:
        obj=p.parent.parent.name.split("-")[1]
        if obj not in used and p.parent.name not in exclude and p.parent.name!=source["task_id"]:
            trials.append(p.parent.name)
            used.add(obj)
            if len(trials) == 3:
                break
    return trials

def can_promote(result, count):
    return any(t["gate"]["wins"] == count for t in result["tests"])


def learn(folder,opts,source,workers=4,*,validation=None,fixed_budget=False,prepared=None):
    library=Path(opts["library"])
    library.mkdir(parents=True,exist_ok=True)
    store.configure(library)
    family=source["game"].split("-")[0]
    feedback=library/("feedback-"+family+".json")
    skills=prepared if prepared is not None else prepare(folder,source,read(feedback) if feedback.exists() else None,opts)
    if not skills:
        write(folder/"decision.json",dict(selected=[],published={},reason="no supported candidate"))
        if (folder/"screen.json").exists() and read(folder/"screen.json"):
            write(feedback,dict(reason="static or merge rejection",screen=read(folder/"screen.json")))
        return []
    used = {r["task_id"] for r in history(library, source)} | {source["task_id"]}
    trials=validation_ids(opts,source,exclude=used) if validation is None else validation
    if used.intersection(trials):
        raise ValueError("Source in validation set (including prior experience)")
    opts=dict(opts,split="valid_seen")
    if len(trials)<3:
        raise ValueError("Too few distinct validation objects")
    # With Beta(1,1) and three scenes only three wins can clear 90%.
    counts = (3, 5) if fixed_budget else (1, 2, 3)
    for count in counts:
        batch=trials[:count]
        write(folder/"plan.json",dict(skills=skills,opts=opts,trials=batch,source=source["task_id"]))
        with ProcessPoolExecutor(workers) as pool:
            list(pool.map(episode,jobs(folder,opts,skills,batch if fixed_budget else batch[-1:])))
        result=decide(folder,opts,skills,batch)
        if not fixed_budget and (count == 3 or not can_promote(result, count)):
            for test in result["tests"]:
                if test["gate"]["status"] == "补测":
                    test["gate"]["status"] = "暂缓"
            write(folder/"decision.json", result)
        write(folder/f"stage{count}.json",result)
        if len(trials)<=count or (not fixed_budget and not can_promote(result, count)):
            break
    # A candidate must also beat the previously injected policy before replacing it.
    previous=[public_skill(s) for s in source.get("retrieved_skills",[])]
    result["nominated"] = result["selected"]
    # Include a semantic replacement even if routing missed the old skill.
    if result["selected"]:
        drafts = read(folder/"drafts.json")
        for i, skill in enumerate(skills):
            target = drafts[i].get("id", "")
            if (skill["id"] in result["selected"] and target.startswith("skill-")
                    and target not in {s["id"] for s in previous}):
                old = read(library/(target+".json"))
                previous = [public_skill(old)] + previous[:1]
    if result["selected"] and not routing_check(folder, library, source, skills, result):
        result.update(selected=[], reason="trigger validation failed")
    if previous and result["selected"] and len(result.get("routing",{})) != len(result["selected"]):
        label="".join(s["id"][-1] for s in skills if s["id"] in result["selected"])
        controls=[(folder/t/"incumbent",opts,t,previous) for t in batch]
        with ProcessPoolExecutor(workers) as pool:
            old=list(pool.map(episode,controls))
        new=[read(folder/t/label/"result.json") for t in batch]
        result["incumbent"]=evaluate([(scoring_view(a), scoring_view(b)) for a,b in zip(old,new)])
        if result["incumbent"]["status"]!="晋升":
            result.update(selected=[], reason="incumbent comparison inconclusive or worse")
        write(folder/"decision.json",result)
    saved = publish(folder,library,skills,result)
    write(feedback,feedback_for(folder, skills, result, batch))
    return saved

def remember_execution(library, run):
    pattern = compile_trace(run)
    if not pattern:
        return
    # Refuse to store a shortcut that disagrees with its own source transcript.
    from policies.reflection import command
    matches = 0
    for i,row in enumerate(run["trace"]):
        state = dict(run, trace=run["trace"][:i], allowed_actions=row["allowed_actions"],
                     retrieved_skills=pattern["skills"])
        cmd = propose(pattern, state)
        if cmd and cmd != command(row):
            return
        matches += int(bool(cmd))
    if not matches:
        return
    pattern["verified_actions"] = matches
    path = Path(library)/"execution.json"
    patterns = read(path) if path.exists() else {}
    patterns[pattern["mode"]] = pattern
    tmp = path.with_suffix(".tmp")
    write(tmp, patterns)
    tmp.replace(path)


def daily(args):
    import uuid
    import fcntl
    library=Path(args.skills_dir or Path("data")/"evolving-skills").resolve()
    library.mkdir(parents=True,exist_ok=True)
    opts=dict(config=args.alfworld_config,data=args.alfworld_data,split=args.split,
              history=args.alf_history,memory=not args.no_alf_memory,limit=args.max_steps,
              library=str(library))
    stream=None
    if not args.trial_id:
        stream=ALFWorldAdapter(opts["config"],opts["data"],opts["split"])
    try:
        with (library/".loop.lock").open("a") as lock:
            fcntl.flock(lock,fcntl.LOCK_EX | fcntl.LOCK_NB)
            for _ in range(args.episodes):
                folder=args.log_dir/"loop"/uuid.uuid4().hex
                trial=args.trial_id or stream.reset().task_id
                print("Log:",folder,flush=True)
                r=episode((folder/"task",opts,trial,None))
                record_use(folder,library,r)
                remember_execution(library,r)
                history(library, r, record=True)
                if r["success"]:
                    learn(folder,opts,r)
                elif r.get("status") != "no_legal_actions":
                    if r.get("retrieved_skills") and r.get("status") in {"failed","step_limit","invalid_action_limit"}:
                        path = failure_path(library, r)
                        path.parent.mkdir(exist_ok=True)
                        tmp = path.with_suffix(".tmp")
                        write(tmp, {k:r[k] for k in ("task","task_id","split","status","success",
                                                     "retrieved_skills","retrieved_skill_ids","trace")})
                        tmp.replace(path)
                    # Failure is evidence for revision, never a positive skill.
                    family=r["game"].split("-")[0]
                    feedback=library/("feedback-"+family+".json")
                    context=read(feedback) if feedback.exists() else {}
                    context["last_failure"]=dict(task=r["task"],reflections=[e for e in r.get("reflections",[]) if "lessons" in e and "error" not in e][-1:],
                                                 actions=[t["action"] for t in r["trace"][-5:]])
                    write(feedback,context)
    finally:
        if stream is not None:
            stream.close()
