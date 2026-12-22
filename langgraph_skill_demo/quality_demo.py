"""Backup demonstrations for transformation tasks, using legal actions only."""
def demonstrator(family, game):
    _, obj, _, target, _ = game.lower().split("-")
    device = {"cool":"fridge", "clean":"sinkbasin", "heat":"microwave"}[family]
    visited = set()
    holding = processed = False
    location = None

    def choose(state):
        nonlocal location, holding, processed
        commands = state["allowed_actions"]

        def find(prefix):
            return next((x for x in commands if x.startswith(prefix+" ")), None)

        if not holding:
            cmd = find("take "+obj)
            if cmd:
                holding = True
            else:
                cmd = find("open "+location) if location else None
                if not cmd:
                    choices = [c for c in commands if c.startswith("go to ") and c not in visited]
                    cmd = min(choices, key=lambda c: not c.startswith(
                        ("go to countertop ", "go to diningtable ", "go to cabinet ")))
                    visited.add(cmd)
        elif not processed:
            cmd = find(family+" "+obj)
            if cmd:
                processed = True
            else:
                cmd = find("go to "+device) if location!=device else find("open "+device)
        else:
            cmd = next((c for c in commands if c.startswith("move "+obj+" ") and
                        " to "+target+" " in c), None)
            if not cmd:
                cmd = find("go to "+target) if location!=target else find("open "+target)
        if not cmd:
            raise ValueError("No supported public command")
        if cmd.startswith("go to "):
            location = cmd.split()[2]
        return {"tool":"execute", "command":cmd}
    return choose
