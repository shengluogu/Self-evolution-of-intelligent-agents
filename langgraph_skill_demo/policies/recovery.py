"""ALFWorld 局部纠错：只接受能用当时的合法动作表核对的相邻操作。"""
import re


def command(row):
    action = row.get("action")
    if isinstance(action, dict) and action.get("tool") == "execute":
        action = action.get("command")
    return action if isinstance(action, str) else ""


def blocked(row):
    return bool(command(row) and not row.get("environment_error") and (
        row.get("valid") is False or row.get("feedback", "").strip().lower() == "nothing happens."
    ))


def _executed(row):
    return (row.get("valid") is True and bool(command(row)) and not row.get("environment_error")
            and bool(row.get("feedback")) and not blocked(row)
            and command(row) in row.get("allowed_actions", []))


def temperature_correction(state, proposal):
    """仅拦截与明确温度目标相冲突的合法操作。返回可核查的替代动作。"""
    task = state["task"].lower()
    goals = re.findall(r"\b(hot|heated|heat|cold|cooled|cool)\s+(?:(?:a|an|some|the)\s+)?(\w+)", task)
    if len(goals) != 1:
        return None
    word, target = goals[0]
    action = command({"action": proposal})
    allowed = state["allowed_actions"]
    match = re.fullmatch(r"(move|put|heat|cool) (\w+) (\d+) (?:to|in/on|with) .+", action)
    if not match or match[2] != target or action not in allowed:
        return None
    item = f"{target} {match[3]}"
    operation, appliance = ("heat", "microwave") if word in {"hot", "heated", "heat"} else ("cool", "fridge")
    # 同类物品可同时存在。只认同一个编号最近一次得到环境确认的温度变化。
    confirmed = None
    for row in reversed(state["trace"]):
        if not _executed(row):
            continue
        verb = command(row).split()[0]
        if (verb in {"heat", "cool"} and command(row).startswith(f"{verb} {item} with ")
                and row["feedback"].startswith(f"You {verb} the {item} ")):
            confirmed = verb
            break
    if confirmed == operation:
        if match[1] in {"move", "put"}:
            return None
        destination = re.search(r"\b(?:in|on|to|in/on) (?:the |a |an )?(\w+)[. ]*$", task)
        if not destination:
            return None
        place = destination[1]
        prefixes = (f"move {item} to {place} ", f"put {item} in/on {place} ",
                    f"go to {place} ", f"open {place} ")
        reason = "temperature_already_confirmed"
    else:
        if match[1] == operation:
            return None
        prefixes = (f"{operation} {item} with {appliance} ", f"go to {appliance} ")
        reason = "temperature_required_before_placement"
    for prefix in prefixes:
        for alternative in allowed:
            if alternative.startswith(prefix):
                return {"proposal": proposal, "reason": reason, "required": operation,
                        "item": item, "replacement": alternative}
    return None


def recoveries(trace):
    """保留失败、纠正和结果的原始步号。合法只说明可执行，仍需检查实际反馈。"""
    events = []
    for index, failed in enumerate(trace[:-1]):
        attempt = command(failed)
        allowed = failed.get("allowed_actions", [])
        fix = trace[index + 1]
        if failed.get("valid") is not False or not blocked(failed) or not allowed or attempt in allowed or not _executed(fix):
            continue
        correction = command(fix)
        if correction not in allowed:
            continue
        end = fix
        if attempt.startswith("go to ") and correction.split()[0] in {
            "open", "take", "heat", "cool", "clean", "move", "put"
        } and correction.endswith(" " + attempt[6:]):
            rule = "If the intended interaction is already admissible, perform it directly without navigating again."
            kind = "skip_navigation"
        elif (index + 2 < len(trace) and correction.startswith("open ")
              and attempt.startswith(("take ", "move ", "put "))):
            end = trace[index + 2]
            if (not attempt.endswith(" " + correction[5:]) or not _executed(end)
                    or command(end) != attempt):
                continue
            rule = "If the target container is closed and the interaction is unavailable, open it and recheck admissible commands before retrying."
            kind = "open_then_retry"
        else:
            continue
        events.append(dict(kind=kind, rule=rule, failed_step=failed["step"],
                           rejected=attempt, feedback=failed["feedback"],
                           correction_step=fix["step"], correction=correction,
                           result_step=end["step"], result=end["feedback"]))
    return events


def learning_trace(trace, events):
    """只压缩供提取的副本，原始轨迹保留在日志中。"""
    by_step = {event["correction_step"]: event for event in events}
    rows = []
    for row in trace:
        if blocked(row):
            continue
        if rows and _executed(row) and command(row).split()[0] in {"look", "inventory", "examine"}:
            previous = rows[-1]
            if (_executed(previous) and command(previous) == command(row)
                    and previous["feedback"] == row["feedback"]
                    and previous["allowed_actions"] == row["allowed_actions"]):
                continue
        if row["step"] in by_step:
            row = dict(row, recovery=by_step[row["step"]])
        rows.append(row)
    return rows
