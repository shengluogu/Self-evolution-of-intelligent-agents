"""Ground a previously successful skill sequence in current ALFWorld observations."""
import re
from core.contracts import public_skill
from policies.alfworld_memory import build_memory, target_search
from policies.reflection import command


def goal(task):
    _, info = target_search(task, build_memory([], []), [], [])
    if not info:
        return None
    dest = task.lower().strip().rstrip(".").split()[-1]
    modes = [verb for verb, terms in {
        "heat": ("hot", "heat", "heated"), "cool": ("cool", "cold", "cooled"),
        "clean": ("clean",), "use": ("examine", "look"), "two": ("two",)
    }.items() if set(task.lower().split()).intersection(terms)]
    if len(modes) == 1:
        return modes[0], info["target"], dest


def compile_trace(run):
    """Only reuse demonstrated pickup/operation/delivery links, never room IDs."""
    if not run.get("success") or not run.get("retrieved_skills") or not run.get("trace"):
        return
    parsed = goal(run["task"])
    if not parsed:
        return
    mode, obj, dest = parsed
    sequence = []
    tool = None
    held = None
    steps = []
    for row in run["trace"]:
        if not row["valid"] or row.get("environment_error") or "nothing happens" in row["feedback"].lower():
            return
        cmd = command(row)
        pickup = re.fullmatch(rf"take ({obj} \d+) from .+", cmd)
        if pickup and not held:
            held = pickup[1]
            sequence.append("take")
        elif held and re.fullmatch(rf"move {held} to {dest} \d+", cmd):
            sequence.append("move")
            held = None
        elif held and mode == "use" and re.fullmatch(rf"use {dest} \d+", cmd):
            sequence.append("use")
        elif held and mode in ("heat","cool","clean"):
            op = re.fullmatch(rf"{mode} {held} with ([a-z]+) \d+", cmd)
            if not op:
                continue
            tool = op[1]
            sequence.append(mode)
        else:
            continue
        steps.append(row["step"])
    expected = {"two":["take","move"]*2, "use":["take","use"]}.get(mode, ["take",mode,"move"])
    if sequence == expected:
        return dict(mode=mode,sequence=sequence,tool=tool,steps=steps,source=run["task_id"],
                    skills=[public_skill(s) for s in run["retrieved_skills"]])


def propose(pattern, state):
    if not pattern or not state["trace"] or not state["trace"][-1]["valid"]:
        return
    parsed = goal(state["task"])
    if not parsed or parsed[0] != pattern["mode"]:
        return
    active = state["retrieved_skills"]
    if not all(s in active for s in pattern["skills"]):
        return
    mode, obj, dest = parsed
    trace, allowed = state["trace"], state["allowed_actions"]
    mem = build_memory(trace, allowed)
    here, held = mem["current_location"], mem["holding"]
    def choose(options):
        for cmd in options:
            if cmd in allowed and not any(command(t)==cmd and
                    (not t["valid"] or "nothing happens" in t["feedback"].lower()) for t in trace):
                return cmd
    if not held:
        if "take" not in pattern["sequence"]:
            return
        _, info = target_search(state["task"],mem,allowed,trace)
        if info:
            return choose(info["pickup"] + ["go to "+p for p in info["known"].values() if p != here])
        return
    if held.split()[0] != obj:
        return
    if "use" in pattern["sequence"]:
        return choose([a for a in allowed if a.startswith("use "+dest+" ")] +
                      ["go to "+p for k,p in mem["known_objects"].items()
                       if k.split()[0]==dest and p!=here])
    if "move" not in pattern["sequence"]:
        return
    if pattern["tool"] and mem["last_operations"].get(held) != mode:
        tool = pattern["tool"]
        return choose([a for a in allowed if a.startswith(f"{mode} {held} with {tool} ")] +
                      [a for a in allowed if a.startswith("go to "+tool+" ") and a[6:]!=here])
    return choose([a for a in allowed if a.startswith(f"move {held} to {dest} ")] +
                  (["open "+here] if here and here.startswith(dest+" ") else []) +
                  [a for a in allowed if a.startswith("go to "+dest+" ") and a[6:]!=here])
