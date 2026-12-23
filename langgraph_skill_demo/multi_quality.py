"""Exact Shapley attribution for a measured factorial design, not a population estimate."""
from math import factorial

def attribute(rows):
    ids=sorted(set().union(*rows))
    n=len(ids)
    if not n or len(rows)!=2**n or frozenset() not in rows:
        raise ValueError("Incomplete factorial design")
    base=rows[frozenset()]
    for subset,r in rows.items():
        if (r["task_id"],r["trace"][0]["observation"],r["model"])!=(base["task_id"],base["trace"][0]["observation"],base["model"]):
            raise ValueError("Unpaired episodes")
        if set(r["retrieved_skill_ids"])!=subset or r["skill_errors"] or r["status"] in ("model_error","environment_error"):
            raise ValueError("Invalid exposure")
    out={}
    for skill in ids:
        score=dict(success=0.,steps_saved=0.,tokens_saved=0.)
        for s,a in rows.items():
            if skill in s:
                continue
            b=rows[s|{skill}]
            w=factorial(len(s))*factorial(n-len(s)-1)/factorial(n)
            score["success"]+=w*(int(b["success"])-int(a["success"]))
            for name,field in (("steps_saved","step_count"),("tokens_saved","tokens")):
                if not (a["success"] and b["success"]):
                    score[name]=None
                elif score[name] is not None:
                    score[name]+=w*(a[field]-b[field])
        out[skill]=score
    return out
