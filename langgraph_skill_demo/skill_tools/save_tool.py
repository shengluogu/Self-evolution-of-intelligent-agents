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
    "（只选取原有步骤，逐字保留，不可改写或增加步骤）。\n"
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


def merged_evidence(steps, sources):
    """Only verbatim, supported rules may survive a merge."""
    by_rule = {}
    for source in sources:
        rows = getattr(source, "evidence", [])
        for i, row in enumerate(rows):
            rule = row.get("rule")
            if not rule and len(rows)==len(source.steps):
                rule = source.steps[i]
            if rule and row.get("step") and row.get("action") and row.get("feedback"):
                by_rule.setdefault(rule, dict(row, rule=rule, source_id=row.get("source_id")
                                               or getattr(source, "source_task", None)
                                               or getattr(source, "id", "candidate")))
    if not steps or any(rule not in by_rule for rule in steps):
        return None
    return [by_rule[rule] for rule in steps]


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
        saved = store.save(Skill(id=store.next_id(), name=draft.name,
                                 description=draft.description, steps=draft.steps, **candidate_metadata))
        return {"action": "created", "id": saved.stem}

    keep_id = duplicates[0]
    metadata = {}
    evidence = []
    for existing in library:
        if existing.id in duplicates:
            metadata.update(existing.model_extra or {})
            evidence.extend((existing.model_extra or {}).get("evidence", []))
    metadata.update(candidate_metadata)
    evidence.extend(candidate_metadata.get("evidence", []))
    if evidence:
        metadata["evidence"] = [item for index, item in enumerate(evidence) if item not in evidence[:index]]
    if any("rule" in e or "action" in e for e in evidence):
        refs = merged_evidence(verdict.steps, [draft, *(s for s in library if s.id in duplicates)])
        if not refs:
            raise ValueError("Unverified merged steps")
        metadata["evidence"] = refs
        metadata.pop("source_steps", None)
        metadata.pop("source_task", None)
    store.save(Skill(id=keep_id, name=verdict.name,
                     description=verdict.description, steps=verdict.steps, **metadata))
    for extra in duplicates[1:]:
        store.delete(extra)
    return {"action": "merged", "id": keep_id}
