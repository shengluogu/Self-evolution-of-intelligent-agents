"""工具① search_skill：LLM 从索引召回的候选中选择相关 skill。"""

from __future__ import annotations

from llm import deepseek_json
from skill_tools.index import candidates, prompt_rows, SEARCH_K, SUMMARY_BYTES
from skill_tools.registry import tool
from skill_tools.schemas import SearchInput, SearchOutput, Skill

_SEARCH_PROMPT = (
    "你是 skill 检索助手。给定一个任务和候选 skill 列表（只有 id/name/description），"
    "挑选出对该任务有参考价值的 skill。按目标语义匹配，允许覆盖明确子任务。区分任务目标与中间执行条件，保留必要约束。宁缺毋滥：没有明显相关的就返回空列表。"
    '只输出 JSON 对象，格式为 {"skill_ids": ["skill-0001", ...]}。'
)


@tool(name="search_skill", description="按任务检索相关 skill",
      input=SearchInput, output=SearchOutput)
def search_skill(task: str) -> list[dict]:
    """任务开始时调用一次。返回完整 skill 记录 list[dict]；库空返回 []（不调 LLM）。"""
    library = candidates(task, SEARCH_K, diversify=True)
    summary = prompt_rows(library, {"id", "name", "description"}, SUMMARY_BYTES)
    if not summary:
        return []
    picked: SearchOutput = deepseek_json(_SEARCH_PROMPT, {"task": task, "skills": summary}, SearchOutput, max_tokens=512)
    wanted = set(picked.skill_ids).intersection(row["id"] for row in summary)
    matched: list[Skill] = [s for s in library if s.id in wanted]
    return [s.model_dump() for s in matched]
