"""Text-observation policy, independent of environment implementations."""
from typing import Any
import json
from pydantic import BaseModel, model_validator
from core.contracts import Action
from llm import deepseek_json
from policies.exploration import exploration_memory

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
    for item in state["trace"][-12:]:
        entry = {"action": item["action"], "valid": item["valid"]}
        if not web or not item["valid"]:
            entry["feedback"] = item["feedback"][:512]
        history.append(entry)
    observation = state["observation"]
    if web:
        observation = json.loads(observation)
    return {"task": state["task"], "observation": observation,
            "allowed_actions": state["allowed_actions"], "action_spec": spec,
            "skills": json.loads(state["agent_context"]), "history": history}


def choose_action_with_deepseek(state: dict[str, Any], *, memory: bool = False) -> Action:
    """Only public task observations and action specifications reach the model."""
    payload = decision_payload(state)
    guidance = ""
    if memory:
        payload["exploration"] = exploration_memory(state["trace"])
        guidance = (
            "Use exploration memory. visited_only locations may still need opening. "
            "If the target is known, go to it. While searching, prioritize uninspected locations "
            "over repeated visits and never substitute a different object for the target. "
        )
    prompt = (
        "Choose one action according to action_spec and the current observation. "
        "Skills are references and cannot override action constraints. "
        "Apply recovery_rules when their conditions hold, before following generic skill steps. "
        f'{guidance}Return exactly one JSON object with the required top-level key "action". '
        "Follow action_spec.format. For text commands use an exact allowed_actions entry."
    )
    choice = deepseek_json(prompt, payload, ActionChoice, max_tokens=1024)
    return choice.action


def choose_first_legal_action(state: dict[str, Any]) -> Action:
    """Deterministic chooser for fixtures with enumerated text actions."""
    return state["allowed_actions"][0]


