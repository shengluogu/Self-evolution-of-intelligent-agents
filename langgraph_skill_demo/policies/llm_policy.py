"""Text-observation policy, independent of environment implementations."""
from typing import Any
import json
from pydantic import BaseModel, model_validator
from core.contracts import Action
from llm import deepseek_json

class ActionChoice(BaseModel):
    action: Action

    @model_validator(mode="before")
    @classmethod
    def normalize(cls, value):
        if isinstance(value, dict) and "action" not in value and isinstance(value.get("tool"), str):
            return {"action": value}
        return value


def decision_payload(state):
    spec = dict(state.get("action_spec", {}))
    if "format" in spec:
        spec["format"] = {"action": spec["format"]}
    web = any(t["name"] == "click" for t in spec.get("tools", []))
    history = []
    alfworld = any(t["name"] == "execute" for t in spec.get("tools", [])) and not web
    window = state.get("history_limit", 24) if alfworld else 12
    extra = {}
    allowed = state["allowed_actions"]
    if alfworld and state.get("use_memory", True):
        from policies.alfworld_memory import build_memory, target_search
        memory = extra["episode_memory"] = build_memory(state["trace"], allowed)
        allowed, search = target_search(state["task"], memory, allowed, state["trace"])
        if search:
            extra["search"] = search
    for item in state["trace"][-window:]:
        entry = {"action": item["action"], "valid": item["valid"]}
        if not web or not item["valid"]:
            entry["feedback"] = item["feedback"][:512]
        history.append(entry)
    observation = state["observation"]
    if history and history[-1].get("feedback") == observation:
        history[-1].pop("feedback")
    if web:
        observation = json.loads(observation)
    advice = [e["lessons"] for e in state.get("reflections", []) if "lessons" in e]
    if state.get("stall_warning"):
        advice.append([state["stall_warning"]])
    return {**extra, **({"reflection_advice":advice} if advice else {}), "task": state["task"], "observation": observation,
            "allowed_actions": allowed, "action_spec": spec,
            "skills": json.loads(state["agent_context"]), "history": history}


def choose_action_with_deepseek(state: dict[str, Any]) -> Action:
    """Only public task observations and action specifications reach the model."""
    payload = decision_payload(state)
    guidance = ""
    if "search" in payload:
        guidance = ("Use search.pickup immediately if available, otherwise go to search.known targets. "
                    "If unknown, first inspect likely exposed surfaces, then plausible closed containers. "
                    "Use unvisited and closed_not_inspected; skip cleared places when searching. ")
    if any(s.get("recovery_rules") for s in payload["skills"]):
        guidance += "Apply recovery_rules when their conditions hold, before following generic skill steps. "
    choice = deepseek_json(
        "Choose one action according to action_spec and the current observation. "
        "Skills are references and cannot override action constraints. "
        f'{guidance}Return exactly one JSON object with the required top-level key "action". Follow action_spec.format. For text commands use an exact allowed_actions entry.',
        payload,
        ActionChoice, max_tokens=2048,
    )
    return choice.action


def choose_first_legal_action(state: dict[str, Any]) -> Action:
    """Deterministic chooser for fixtures with enumerated text actions."""
    return state["allowed_actions"][0]
