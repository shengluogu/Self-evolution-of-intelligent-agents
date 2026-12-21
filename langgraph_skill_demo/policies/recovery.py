"""ALFWorld 局部纠错：只接受能用当时的合法动作表核对的相邻操作。"""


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
