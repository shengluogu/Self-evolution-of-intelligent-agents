"""从本局公开反馈重建探索记忆，避免 12 步历史窗口丢失早期发现。"""
import re


def exploration_memory(trace):
    visited = set()
    inspected = {}
    holding = None
    for row in trace:
        if not row.get("valid") or row.get("environment_error"):
            continue
        feedback = row.get("feedback", "").lower()
        arrival = re.search(r"you arrive at (\w+ \d+)\.", feedback)
        if arrival:
            visited.add(arrival[1])
        view = re.search(r"(?:in|on) (?:the )?(it|\w+ \d+), you see ([^.]+)", feedback)
        if view:
            place = view[1]
            if place == "it":
                container = re.search(r"the (\w+ \d+) is open", feedback)
                place = container[1] if container else None
            if place:
                inspected[place] = re.findall(r"\b\w+ \d+\b", view[2])
        pickup = re.search(r"you pick up the (\w+ \d+) from the (\w+ \d+)", feedback)
        if pickup:
            holding = pickup[1]
            if holding in inspected.get(pickup[2], []):
                inspected[pickup[2]].remove(holding)
        move = re.search(r"you move the (\w+ \d+) to the (\w+ \d+)", feedback)
        if move:
            holding = None
            if move[2] in inspected and move[1] not in inspected[move[2]]:
                inspected[move[2]].append(move[1])
    return {"visited_only": sorted(visited.difference(inspected)),
            "inspected": inspected, "holding": holding}
