"""Offline benchmark. Run before and after indexing with the same fixtures."""
import json
import tempfile
from pathlib import Path
from time import perf_counter
from unittest.mock import patch

from skill_tools import store
from skill_tools.schemas import Skill, SearchOutput
from skill_tools.search_tool import search_skill
from skill_tools.extract_tool import extract_skill
from skill_tools.schemas import ExtractOutput
from skill_tools.save_tool import save_skill

CASES = [
    ("put item in basket", "place an object into a container", "把苹果放进篮子"),
    ("heat food", "warm a meal using the microwave", "用微波炉加热食物"),
    ("clean object", "wash a dirty item in the sink", "在水槽洗杯子"),
    ("book flight", "reserve airline tickets", "订一张飞机票"),
    ("click checkbox", "select the requested check box", "勾选复选框"),
    ("sort table", "order rows by column value", "按价格给表格排序"),
    ("delete email", "move a message to trash", "把邮件移到垃圾箱"),
    ("choose date", "pick a day in the calendar", "在日历上选择日期"),
]


def run(size):
    for i in range(size):
        name, desc = CASES[i][:2] if i < len(CASES) else (
            f"edit field {i}", f"enter text into form input number {i}")
        store.save(Skill(id=f"skill-{i+1:04}", name=name, description=desc,
                         steps=[f"Identify target for {name}", desc]))
    for mode in ("search", "extract", "save"):
        sizes, hits, times = [], [], []

        def fake(prompt, payload, schema, **kwargs):
            sizes.append(len(json.dumps(payload, ensure_ascii=False)))
            hits.append(any(s.get("id") == target or s["name"] == CASES[i][0] for s in payload["skills"]))
            if mode == "search":
                return SearchOutput(skill_ids=[])
            if mode == "extract":
                return ExtractOutput(is_new=False)
            # Stop before writing a verdict so both paths use an identical library.
            raise StopIteration

        with patch(f"skill_tools.{mode}_tool.deepseek_json", fake):
            for i in [0, *range(len(CASES))]:
                target = f"skill-{i+1:04}"
                query = CASES[i][2]
                start = perf_counter()
                try:
                    if mode == "extract":
                        extract_skill(query, [dict(step=1, valid=True, action=query, feedback="ok")])
                    elif mode == "search":
                        search_skill(query)
                    else:
                        save_skill(dict(name=query, description=query, steps=[query]))
                except StopIteration:
                    pass
                times.append((perf_counter()-start)*1000)
        print(f"{size} {mode} first={times[0]:.2f}ms mean={sum(times[1:])/8:.2f}ms "
              f"chars={sum(sizes[1:])/8:.0f} hits={sum(hits[1:])}/8")


if __name__ == "__main__":
    for n in (100, 1000):
        with tempfile.TemporaryDirectory() as tmp:
            store.configure(Path(tmp))
            run(n)
