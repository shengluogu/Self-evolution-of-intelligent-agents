"""Compact ALFWorld evidence, separate from skill text and validation outcomes."""
import hashlib
import json
import re
from collections import defaultdict
from pathlib import Path

from policies.alfworld_memory import build_memory
from policies.reflection import command


def summarize(run):
    """Only explicit action feedback counts. Episode failure alone is not a counterexample."""
    facts = []
    for i, row in enumerate(run["trace"]):
        if row.get("environment_error") or not row.get("feedback"):
            continue
        cmd = command(row).lower()
        match = re.fullmatch(r"(heat|cool|clean|take|move|use) ([a-z]+ \d+)(?: (?:with|from|to) ([a-z]+ \d+))?", cmd)
        if not match:
            continue
        verb, item, target = match.groups()
        feedback = row["feedback"].lower()
        prefix = {"take":"pick up", "use":"turn on"}.get(verb, verb)
        if row.get("valid") and re.match(rf"you {prefix} the {item}\b", feedback):
            result = "confirmed"
        elif feedback.startswith("nothing happens"):
            result = "rejected"
        else:
            continue
        before = build_memory(run["trace"][:i], [])
        place = target or item
        held = before["holding"]
        load = "empty" if not held else "same" if held == item else "other"
        door = ("closed" if place in before["closed_not_inspected"] else
                "open" if place in before["open_now"] else "unknown")
        local = before["known_objects"].get(item) if verb == "use" else place
        context = f"{verb} {place.split()[0]} held={load} local={local is not None and local==before['current_location']} door={door}"
        facts.append(dict(step=row["step"], context=context, result=result,
                          command=cmd, feedback=row["feedback"][:140]))
    return dict(task_id=run["task_id"], task=run["task"], status=run["status"],
                facts=facts, inspected=len(build_memory(run["trace"], [])["inspected"]))


def history(library, run, *, record=False):
    """One file per split/family. Called under the daily writer lock, never by validation."""
    key = (run.get("split"), run["game"].split("-")[0])
    path = Path(library)/"experience"/(hashlib.sha256(repr(key).encode()).hexdigest()+".json")
    rows = json.loads(path.read_text(encoding="utf8")) if path.exists() else []
    if (record and run.get("task_id") not in (None, "", "unknown")
            and run.get("status") in {"success","failed","step_limit","invalid_action_limit"}
            and not run.get("skill_errors")):
        entry = summarize(run)
        if entry not in rows:
            rows.append(entry)
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(".tmp")
            tmp.write_text(json.dumps(rows, ensure_ascii=False), encoding="utf8")
            tmp.replace(path)
    return [r for r in rows if r["task_id"] != run["task_id"]]


def action_path(row):
    """Abstract object IDs while retaining whether two pickups share a source."""
    places = {}
    path = []
    for fact in row["facts"]:
        if fact["result"] != "confirmed":
            continue
        verb = fact["command"].split()[0]
        if verb == "take":
            place = fact["command"].split(" from ")[-1]
            verb += f"@source{places.setdefault(place, len(places)+1)}"
        path.append(verb)
    return " ".join(path)


def induction(rows):
    """Count distinct scenes per action context; bound the context sent to the LLM."""
    counts = defaultdict(lambda: defaultdict(set))
    examples = {}
    paths = defaultdict(set)
    for row in rows:
        if row["status"] == "success" and row["facts"]:
            paths[action_path(row)].add(row["task_id"])
        for fact in row["facts"]:
            counts[fact["context"]][fact["result"]].add(row["task_id"])
        examples[row["task_id"]] = row
    patterns = []
    for key, groups in counts.items():
        yes, no = groups["confirmed"], groups["rejected"]
        if len(yes) >= 2 or no:
            patterns.append(dict(context=key, confirmed=len(yes), rejected=len(no),
                                 possible_conflict=bool(yes and no)))
    patterns.sort(key=lambda p: (not p["possible_conflict"], -p["confirmed"], -p["rejected"]))
    recent = list(reversed(list(examples.values())))
    sample = []
    for success in (True, False):
        selected = [r for r in recent if (r["status"]=="success")==success][:2]
        for row in selected:
            sample.append(dict(row, facts=row["facts"][-6:]))
    sequences = sorted(paths, key=lambda p: -len(paths[p]))
    return dict(patterns=patterns[:10], examples=sample,
                successful_paths={p:len(paths[p]) for p in sequences[:6]})
