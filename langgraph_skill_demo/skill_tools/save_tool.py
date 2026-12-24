"""工具③ save_skill：查重与合并/新建写在一个函数里，一次 LLM 调用产出最终 skill。"""

from __future__ import annotations

from pydantic import ValidationError

from llm import deepseek_json
from skill_tools import store
from skill_tools.index import candidates, prompt_rows, SAVE_K, SAVE_BYTES
from skill_tools.registry import tool
from skill_tools.schemas import SaveInput, SaveOutput, Skill, SkillCandidate

_SAVE_PROMPT = (
    "合并描述保留必要操作约束，围绕任务目标表达适用条件，不将偶然出现的物品或存放地点写成限制或例子。"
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


def skill_conditions(steps, sources):
    """Reuse conditions only for intact sequences or a complete ordered concatenation."""
    for source in sources:
        if source.steps == steps:
            fields = source.model_dump(include={"preconditions", "effects", "success_criteria"})
            if fields:
                return fields
    for first in sources:
        for last in sources:
            if first is last or first.steps + last.steps != steps:
                continue
            if (getattr(first, "preconditions", "") and getattr(last, "effects", "")
                    and getattr(last, "success_criteria", "")):
                return dict(preconditions=first.preconditions, effects=last.effects,
                            success_criteria=last.success_criteria)
    return {}


def merged_evidence(steps, sources):
    """Only verbatim, supported rules may survive a merge."""
    by_rule = {}
    references = {}
    for source in sources:
        rows = getattr(source, "evidence", [])
        for i, row in enumerate(rows):
            rule = row.get("rule")
            if not rule and len(rows)==len(source.steps):
                rule = source.steps[i]
            if rule and row.get("step") and row.get("action") and row.get("feedback"):
                # Keep a single primary row for the scorer, but retain independent
                # scene references for the exact same rule across repeated merges.
                refs = references.setdefault(rule, {})
                if row.get("source_id"):
                    refs.setdefault(row["source_id"], row["step"])
                for ref in row.get("supporting_steps", []):
                    refs.setdefault(ref["source_id"], ref["step"])
                by_rule.setdefault(rule, dict(row, rule=rule, source_id=row.get("source_id")
                                               or getattr(source, "source_task", None)
                                               or getattr(source, "id", "candidate")))
    if not steps or any(rule not in by_rule for rule in steps):
        return None
    for rule, refs in references.items():
        if len(refs) > 1:
            by_rule[rule]["supporting_steps"] = [
                dict(source_id=scene, step=step) for scene, step in refs.items()]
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
    for key in ("preconditions", "effects", "success_criteria"):
        metadata.pop(key, None)
    metadata.update(skill_conditions(content.steps, [content, draft, *(s for s in library if s.id in duplicates)]))
    rules.extend(corrections)
    if rules:
        metadata["recovery_rules"] = list(dict.fromkeys(rules))
    evidence.extend(candidate_metadata.get("evidence", []))
    if evidence:
        metadata["evidence"] = [item for index, item in enumerate(evidence) if item not in evidence[:index]]
    if not corrections and any("rule" in e or "action" in e for e in evidence):
        refs = merged_evidence(verdict.steps, [draft, *(s for s in library if s.id in duplicates)])
        if not refs:
            raise ValueError("Unverified merged steps")
        metadata["evidence"] = refs
        metadata.pop("source_steps", None)
        metadata.pop("source_task", None)
    store.save(Skill(id=keep_id, name=content.name,
                     description=content.description, steps=content.steps, **metadata))
    for extra in duplicates[1:]:
        store.delete(extra)
    return {"action": "merged", "id": keep_id}
