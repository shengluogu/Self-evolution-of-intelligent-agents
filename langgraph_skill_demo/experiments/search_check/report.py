"""Offline comparison; keep object-type labels out of the policy."""
import json
import sys
from compare import HERE, ROOT, Path, read, skills, write
from loop_report import audit
sys.path.insert(0, str(HERE.parent/"six_tasks"))
from analyze import metrics


def main():
    plan = read(HERE/"plan.json")
    frozen = skills()
    rows = []
    for group, trials in plan.items():
        for case, trial in trials:
            old = ROOT/trial/"old"
            if group=="earlier":
                old = (Path("logs/paired_check")/trial if case in ("heat","light","two")
                       else Path("logs/six_tasks")/case/trial)/"multi"
            new = ROOT/trial/"new"
            a,b = [audit(p/"result.json") for p in (old,new)]
            assert a["task_id"]==b["task_id"]==trial and a["task"]==b["task"]
            assert a["trace"][0]["observation"]==b["trace"][0]["observation"]
            assert a["model"]==b["model"] and not (a["skill_errors"] or b["skill_errors"])
            assert json.loads(a["agent_context"])==json.loads(b["agent_context"])==frozen[case]
            target = b["game"].split("-")[1].lower()
            calls = (new/f"run{b['attempt']}"/"api.jsonl").read_text().splitlines()
            messages = [json.loads(x["request"]["messages"][1]["content"])
                        for x in map(json.loads,calls) if x["schema"]=="ActionChoice" and not x["error"]]
            assert "search" in messages[0]
            assert all(m["search"]["target"]==target for m in messages if "search" in m)
            assert all(set(m["allowed_actions"])<=set(row["allowed_actions"])
                       for m,row in zip(messages,b["trace"],strict=True))
            rows.append(dict(group=group,case=case,trial=trial,task=b["task"],old=metrics(a),new=metrics(b),
                             matched="search" in messages[0]))
    assert len({r["trial"] for r in rows})==len(rows)
    write(HERE/"results.json",rows)


if __name__=="__main__":
    main()
