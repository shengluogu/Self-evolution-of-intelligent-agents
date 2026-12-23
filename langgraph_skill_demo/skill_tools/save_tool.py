"""工具③ save_skill：查重与合并/新建写在一个函数里，一次 LLM 调用产出最终 skill。"""

from __future__ import annotations

from pydantic import ValidationError

from llm import deepseek_json
from skill_tools import store
from skill_tools.index import candidates, prompt_rows, SAVE_K, SAVE_BYTES
from skill_tools.registry import tool
from skill_tools.schemas import SaveInput, SaveOutput, Skill, SkillCandidate

_SAVE_PROMPT = (
    "你是 skill 库管理员。给定一个新提取的 skill 候选和现有 skill 库（含 id/name/description/steps）。"
    "判断候选是否与某条现有 skill 重复（解决同一类任务、策略相同）：\n"
    "- 无重复：duplicate_ids 返回 []，并输出候选本身的 name/description/steps（可润色但不扩写）。\n"
    "- 有重复：duplicate_ids 返回重复的 id 列表，再综合候选与这些 skill 的内容输出一条合并后的 skill"
    "（保留仍有价值的步骤，去重去杂）。\n"
    '只输出 JSON 对象，格式为 {"duplicate_ids": [...], "name": ..., "description": ..., "steps": [...]}。'
)


def review_duplicates(draft, library):
    rows = prompt_rows(library, {"id", "name", "description", "steps"}, SAVE_BYTES)
    if not rows:
        raise ValueError("所有查重候选都超过技能预算，已停止写入以避免未经查重的新建")
    verdict: SaveOutput = deepseek_json(
        _SAVE_PROMPT,
        {"candidate": draft.model_dump(include={"name", "description", "steps"}),
         "skills": rows},
        SaveOutput, max_tokens=1024,
    )
    known = {row["id"] for row in rows}
    return verdict, list(dict.fromkeys(i for i in verdict.duplicate_ids if i in known))


@tool(name="save_skill", description="查重后合并或新建 skill 入库",
      input=SaveInput, output=SaveOutput)
def save_skill(candidate: dict) -> dict:
    """任务成功且 extract 给出候选后调用。返回 {"action": "created"|"merged", "id": ...}。"""
    try:
        draft = SkillCandidate.model_validate(candidate)
    except ValidationError as exc:
        raise ValueError(f"candidate 不符合 SkillCandidate 结构: {exc}") from exc

    library = candidates(f"{draft.name} {draft.description}", SAVE_K)
    if not library:
        saved = store.save(Skill(id=store.next_id(), **draft.model_dump()))
        return {"action": "created", "id": saved.stem}

    verdict, duplicates = review_duplicates(draft, library)
    candidate_metadata = dict(draft.model_extra or {})
    for key in ("id", "name", "description", "steps"):
        candidate_metadata.pop(key, None)
    if not duplicates:
        saved = store.save(Skill(id=store.next_id(), name=verdict.name,
                                 description=verdict.description, steps=verdict.steps, **candidate_metadata))
        return {"action": "created", "id": saved.stem}

    keep_id = duplicates[0]
    corrections = candidate_metadata.get("recovery_rules", [])
    content = verdict
    if corrections:
        # 局部纠错只补充执行条件，避免把某次探索的绕路写回通用步骤。
        duplicates = [keep_id]
        content = next(skill for skill in library if skill.id == keep_id)
    metadata = {}
    evidence = []
    rules = []
    for existing in library:
        if existing.id in duplicates:
            metadata.update(existing.model_extra or {})
            rules.extend((existing.model_extra or {}).get("recovery_rules", []))
            evidence.extend((existing.model_extra or {}).get("evidence", []))
    metadata.update(candidate_metadata)
    rules.extend(corrections)
    if rules:
        metadata["recovery_rules"] = list(dict.fromkeys(rules))
    evidence.extend(candidate_metadata.get("evidence", []))
    if evidence:
        metadata["evidence"] = [item for index, item in enumerate(evidence) if item not in evidence[:index]]
    store.save(Skill(id=keep_id, name=content.name,
                     description=content.description, steps=content.steps, **metadata))
    for extra in duplicates[1:]:
        store.delete(extra)
    return {"action": "merged", "id": keep_id}
