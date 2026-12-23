"""Recompute measured Shapley values without network or API credentials."""
import json
import sys
from pathlib import Path

root = Path(__file__).resolve().parent
sys.path.insert(0, str(root.parent))
from multi_quality import attribute

data = root / "multi_v1"
scores = json.loads((data / "scores.json").read_text())
for family, expected in scores.items():
    runs = {}
    for arm in ("none", "A", "B", "AB"):
        run = json.loads((data / family / (arm + ".json")).read_text())
        runs[frozenset(run["retrieved_skill_ids"])] = dict(run, skill_errors=[])
    if attribute(runs) != expected:
        raise ValueError(family)
    print(family, "OK")
