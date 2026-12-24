"""Check the exported ALFWorld comparison without network calls."""
from pathlib import Path
import csv
import json

root = Path(__file__).resolve().parent

def rows(name):
    with (root / name).open(encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))

def load(name):
    return json.loads((root / name).read_text(encoding="utf-8"))

plan = load("plan.json")
trials = {t for _, t in plan["test"]}
assert len(trials | set(plan["train"]) | set(plan["seed"].values())) == 18
actions = rows("actions.csv")
runs = rows("runs.csv")
assert len(actions) == 410 and len(runs) == 24
for group, expected in {"无技能": (108,211383,0,0), "静态": (141,327315,4,0),
                         "原动态": (86,138471,5,19), "新动态": (75,120755,6,19)}.items():
    batch = [r for r in runs if r["group"] == group]
    assert len(batch) == 6 and {r["trial"] for r in batch} == trials
    for r in batch:
        a = [x for x in actions if x["group"] == group and x["trial"] == r["trial"]]
        assert [int(x["step"]) for x in a] == list(range(1,int(r["steps"])+1))
        assert sum(x["source"] == "local" for x in a) == int(r["local"])
        assert int(r["success"]) == 1 and int(r["tokens"]) >= int(r["adjusted"])
    def total(key):
        return sum(int(x[key]) for x in batch)
    actual = total("steps"),total("adjusted"),sum(bool(r["hits"]) for r in batch),total("local")
    assert actual == expected, (group, actual)
    print(group, actual)
for trial in trials:
    assert len({r["task"] for r in runs if r["trial"] == trial}) == 1
for version,round_id in [("first_v1",7),("first_v2",4)]:
    logs = [d for d in load("learning.json") if d["version"] == version]
    assert [d["trial"] for d in logs] == plan["train"]
    assert [d["round"] for d in logs if d["decision"].get("published")] == [round_id]
    assert not trials.intersection(x["trial"] for d in logs for x in d["validation"])
print("OK")
