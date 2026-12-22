"""Reconstruct episode-local ALFWorld memory from public feedback only."""
import re

ITEM = r"[a-z]+ \d+"


def build_memory(trace, allowed):
    locations = set()
    visited, inspected, opened, closed = set(), set(), set(), set()
    known, properties = {}, {}
    here = holding = None
    for row in trace:
        locations.update(a[6:] for a in row.get("allowed_actions", []) if a.startswith("go to "))
        if not row["valid"] or row.get("environment_error"):
            continue
        text = row["feedback"].lower()
        if "nothing happens" in text:
            continue
        arrival = re.search(rf"(?:you arrive at|you are facing the) ({ITEM})", text)
        if arrival:
            here = arrival[1]
            visited.add(here)
        door = re.search(rf"the ({ITEM}) is (open|closed)\b", text)
        if door:
            (opened if door[2]=="open" else closed).add(door[1])
            (closed if door[2]=="open" else opened).discard(door[1])
        shut = re.match(rf"you close the ({ITEM})", text)
        if shut:
            closed.add(shut[1])
            opened.discard(shut[1])
        if here and "you see " in text and (arrival or door or text.startswith("you open")):
            place = door[1] if door else here
            inspected.add(place)
            for item in re.findall(ITEM, text.split("you see ",1)[1]):
                known[item] = place
        take = re.match(rf"you pick up the ({ITEM})", text)
        move = re.match(rf"you move the ({ITEM}) to the ({ITEM})", text)
        if take:
            holding = take[1]
            known.pop(holding,None)
        if move:
            known[move[1]] = move[2]
            if holding == move[1]:
                holding = None
        effect = re.match(rf"you (heat|cool|clean|turn on|turn off) the ({ITEM})", text)
        if effect:
            properties[effect[2]] = effect[1]
    locations.update(a[6:] for a in allowed if a.startswith("go to "))
    return {"current_location":here, "holding":holding,
            "visited_locations":sorted(visited), "inspected":sorted(inspected),
            "open_now":sorted(opened), "closed_not_inspected":sorted(closed-inspected),
            "unvisited":sorted(locations-visited), "known_objects":known,
            "last_operations":properties}
