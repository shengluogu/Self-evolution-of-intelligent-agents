"""ALFWorld skill assessment. Scores in [0,1], None means not measured."""
from statistics import mean, pstdev
import re

STATIC = dict(evidence=.30, generality=.25, economy=.20, completeness=.15, boundary=.10)
ONLINE = dict(success=.40, efficiency=.20, validity=.15, transfer=.15, stability=.10)


def weighted(values, weights):
    keys = [k for k in weights if values.get(k) is not None]
    coverage = sum(weights[k] for k in keys)
    if not coverage:
        return None, 0
    return sum(weights[k]*values[k] for k in keys)/coverage, coverage


def assess(skill, build, rubric):
    """Validate source provenance; semantic scores are separate reviewer judgments."""
    rows = {t["step"]: t for t in build["trace"] if t["valid"] and not t.get("environment_error")}
    evidence = skill.get("evidence", [])
    refs = [t["step"] for t in evidence]
    if (not build["success"] or not skill["steps"] or len(refs) != len(skill["steps"])
            or refs != sorted(set(refs)) or any(t["step"] not in rows or
                any(rows[t["step"]].get(k) != t.get(k) for k in ("action","feedback"))
                for t in evidence)):
        raise ValueError("Missing or inconsistent source evidence")
    values = {k: rubric[k]/4 for k in STATIC if k != "evidence"}
    if not all(0 <= v <= 1 for v in values.values()):
        raise ValueError("Invalid rubric")
    values["evidence"] = 1.
    return dict(metrics=values, score=weighted(values, STATIC)[0])


def source_warning(skill, game):
    """Flag repeated source-object literals for review, without penalizing useful examples."""
    obj = game.split("-")[1].lower()
    lines = [skill["name"], skill["description"], *skill["steps"]]
    hits = sum(obj in re.findall("[a-z]+", text.lower()) for text in lines)
    return obj if hits >= 2 else None


def actions(run):
    """Exact duplicate transitions flag possible loops, not proven wasted steps."""
    seen, repeats, bad = set(), [], []
    for row in run["trace"]:
        cmd = row["action"]
        if isinstance(cmd, dict):
            cmd = cmd.get("command", str(cmd))
        fb = row["feedback"].strip()
        if not row["valid"] or re.search(r"^nothing happens\b", fb, re.I):
            bad.append(row["step"])
            continue
        key = (row["observation"], cmd, fb, tuple(sorted(row.get("allowed_actions", []))))
        if key in seen:
            repeats.append(row["step"])
        seen.add(key)
    size = len(run["trace"])
    return dict(invalid=bad, potential_loops=repeats,
                validity=1-len(bad)/size if size else None)


def usable(run):
    return run["status"] in {"success","failed","truncated","step_limit"} and not run.get("skill_errors")


def update(static, runs, skill_id, k=5, *, factorial=None):
    """Recompute from independent injected episodes of one exact skill version."""
    valid = [r for r in runs if usable(r) and r["retrieved_skill_ids"] == [skill_id]]
    if len({r["task_id"] for r in valid}) != len(valid):
        raise ValueError("Duplicate task in evaluation set")
    n = len(valid)
    wins = sum(r["success"] for r in valid)
    eff = [min(1, r["reference_steps"]/r["step_count"]) for r in valid
           if r["success"] and r.get("reference_steps",0)>0 and r["step_count"]]
    rates = [actions(r)["validity"] for r in valid if r["trace"]]
    groups = {}
    for r in valid:
        if r.get("transfer_group"):
            groups.setdefault(r["transfer_group"], []).append(int(r["success"]))
    # Do not award the same single observation twice for success and transfer.
    metrics = dict(success=(wins+1)/(n+2) if n else None,
                   efficiency=mean(eff) if eff else None, validity=mean(rates) if rates else None,
                   transfer=mean(mean(g) for g in groups.values()) if len(groups)>=2 else None,
                   stability=1-min(1,2*pstdev(eff)) if len(eff)>=5 else None)
    online, coverage = weighted(metrics, ONLINE)
    raw = (k*static+n*(online or 0))/(k+n)
    # The static rubric is a prior, not five successful trials. Limit it to one.
    # A repeated transition is a warning, so charge half the penalty of an invalid action.
    adjusted = [a["validity"]-.5*len(a["potential_loops"])/len(r["trace"])
                for r in valid if r["trace"] for a in [actions(r)]]
    adjusted_online, _ = weighted(dict(metrics,validity=mean(adjusted) if adjusted else None),ONLINE)
    revised = (static+n*adjusted_online)/(1+n) if n else None
    # Preserve the original estimate but do not promote on an unverified high score.
    status = "trial" if static>=.8 else "review" if static>=.6 else "reextract"
    if n and wins == 0 and status != "reextract":
        status = "review"
    return dict(contribution=score_group(factorial)[skill_id] if factorial is not None else None, n=n, wins=wins, metrics=metrics, online=online, coverage=coverage,
                quality=raw, revised=revised, adjusted_online=adjusted_online, status=status, transfer_groups=groups)


def compare(base, run):
    if not all(usable(r) for r in (base,run)):
        raise ValueError("Infrastructure or hook error")
    if not base["trace"] or not run["trace"] or any(base[k]!=run[k] for k in
            ("task","task_id","split","model","game")) or base["task_id"]=="unknown" or (
            base["trace"][0]["observation"] != run["trace"][0]["observation"]):
        raise ValueError("Mismatched episodes")
    out = {"success_gain":int(run["success"])-int(base["success"])}
    for key in ("step_count","tokens","seconds"):
        out[key+"_saving"] = (1-run[key]/base[key] if base.get(key) and run.get(key) is not None
                              and (key!="step_count" or base["success"] and run["success"]) else None)
    return out


def verdict(pairs, negative_controls=()):
    """Advisory only. No automatic destructive changes to a skill library."""
    regressions = [p for p in negative_controls if p["success_gain"] < 0]
    if regressions or any(p["success_gain"] < 0 for p in pairs):
        return "review"
    if len(pairs)<5 or not negative_controls:
        return "trial"
    if sum(p["success_gain"] for p in pairs)>0:
        return "active_candidate"
    gains = [p["step_count_saving"] for p in pairs if p["step_count_saving"] is not None]
    return "active_candidate" if gains and mean(gains)>0 else "review"



def score_group(factorial):
    """Keep group attribution separate from the single-skill posterior."""
    from multi_quality import attribute
    return attribute(factorial)
