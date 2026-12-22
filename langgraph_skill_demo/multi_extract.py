"""Optional multi_extract:extract_skills hook for successful trajectories."""
from pydantic import BaseModel, Field
from llm import deepseek_json

class Part(BaseModel):
    name: str = Field(min_length=2)
    description: str = Field(min_length=5)
    steps: list[str] = Field(min_length=1,max_length=4)
    source_steps: list[int] = Field(min_length=1)

class Parts(BaseModel):
    skills: list[Part] = Field(max_length=4)

def extract_skills(task,trace,*,feedback=None):
    events={t["step"]:t for t in trace if t.get("valid") and not t.get("environment_error")
            and t.get("action") and t.get("feedback") and t.get("step")}
    if not events or not task.strip():
        return []
    data=dict(task=task,trace=[[i,t["action"],str(t["feedback"])[:300]] for i,t in events.items()])
    if feedback:
        data["previous_validation"]=feedback
        data["revision_request"]=(
            "Repair weak or rejected rules using valid evidence. Compress redundant actions. "
            "Preserve the name when revising an existing subskill. Never copy scene IDs.")
    result=deepseek_json(
        'Extract distinct reusable subskills from successful agent data. Return JSON '
        '{"skills":[{"name":"...","description":"when applicable","steps":["..."],"source_steps":[1,2]}]}. '
        'Prefer two complementary skills (object search/acquisition and goal-specific action or progress tracking) '
        'when supported. For simple trajectories return one or none. Use English, short conditional rules, '
        'no instance IDs, no invented steps or failed actions. Cite actual supporting step numbers for each.',
        data,Parts,max_tokens=1600)
    out=[]
    seen=set()
    for part in result.skills:
        key=part.name.strip().casefold()
        ids=sorted(set(part.source_steps))
        if not set(ids)<=events.keys():
            raise ValueError("Unknown evidence step")
        if key in seen:
            continue
        seen.add(key)
        out.append(dict(part.model_dump(),source_task=task,evidence=[
            dict(step=i,action=events[i]["action"],feedback=events[i]["feedback"]) for i in ids]))
    return out
