"""Paired, sequential validation of the best eligible tournament challenger."""
from math import comb

def evaluate(pairs):
    wins = losses = 0
    evidence = []
    for a,b in pairs:
        if (a["task_id"],a["trace"][0]["observation"]) != (b["task_id"],b["trace"][0]["observation"]):
            raise ValueError("Unpaired trial")
        if a["task_id"] in [x["id"] for x in evidence]:
            raise ValueError("Repeated trial")
        saving = 1 - .5*(b["step_count"]/a["step_count"] + b["tokens"]/a["tokens"])
        if not b["retrieved_skill_ids"]:
            outcome = "未召回"
        elif a["success"] and not b["success"]:
            outcome = "退化"
        elif not a["success"] and b["success"]:
            outcome = "挽救"
        elif not a["success"]:
            outcome = "均失败"
        elif saving >= .05-1e-10:
            outcome = "节省"
        elif saving <= -.05+1e-10:
            outcome = "增耗"
        else:
            outcome = "持平"
        wins += outcome in ("挽救","节省")
        losses += outcome in ("增耗","退化","未召回")
        evidence.append(dict(id=a["task_id"],saving=saving,outcome=outcome))
    # Beta(1+w,1+l) upper tail at 0.5 via binomial identity.
    n = wins+losses+1
    prob = sum(comb(n,i) for i in range(wins+1))/2**n
    common = [(a,b) for a,b in pairs if a["success"] and b["success"]]
    gain = (1-.5*sum(sum(b[f] for a,b in common)/sum(a[f] for a,b in common)
                     for f in ("step_count","tokens"))) if common else None
    if any(x["outcome"] in ("退化","未召回") for x in evidence):
        status = "否决"
    elif len(pairs)>=3 and prob>=.90 and (any(x["outcome"]=="挽救" for x in evidence)
                                         or (gain is not None and gain>=.05-1e-10)):
        status = "晋升"
    elif len(pairs)>=3 and prob<=.10:
        status = "保留"
    elif len(pairs)>=5:
        status = "暂缓"
    else:
        status = "补测"
    return dict(probability=prob,wins=wins,losses=losses,status=status,gain=gain,evidence=evidence)
