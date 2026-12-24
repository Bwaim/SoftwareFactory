def span(task, index):
    steps = task["steps"]
    entry = steps[index].get("parallel") if index < len(steps) else None
    if entry is None:
        return range(index, index + 1)
    members = [i for i, step in enumerate(steps) if step.get("parallel") == entry]
    return range(members[0], members[-1] + 1)


def is_member(task, index):
    return index < len(task["steps"]) and task["steps"][index].get("parallel") is not None


def is_current(task):
    return is_member(task, task["position"])


def step_name(step):
    return step.get("name") or step["id"]


def closed(task):
    return set(task.get("closed") or [])


def open_positions(task):
    ended = closed(task) | set(task.get("skipped") or [])
    return [i for i in span(task, task["position"]) if i not in ended]


def close(task, index):
    task["closed"] = sorted(closed(task) | {index})


def label(task, index):
    steps = task["steps"]
    return steps[index].get("parallel_name") or ", ".join(step_name(steps[i]) for i in span(task, index))


def progress(task):
    total = len(span(task, task["position"]))
    return f"{total - len(open_positions(task))} of {total} done"


def open_names(task):
    return ", ".join(f"`{step_name(task['steps'][i])}`" for i in open_positions(task))
