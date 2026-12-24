from . import board, events, parallel, routes, state

EVENT_LIMIT = 200


def step_rows(task):
    """Every step of the task's pipeline with done, skipped, current or todo, from task.json."""
    pos = task["position"]
    finished = task["status"] == "finished"
    skipped = routes.skipped(task)
    current = parallel.span(task, pos)
    closed = parallel.closed(task)
    rows = []
    for i, entry in enumerate(task["steps"]):
        if i in skipped:
            where = "skipped"
        elif i < pos or finished or i in closed:
            where = "done"
        elif i in current:
            where = "current"
        else:
            where = "todo"
        row = {"index": i, "id": entry["id"], "path": entry["path"], "state": where}
        if parallel.is_member(task, i):
            row.update(name=parallel.step_name(entry), parallel=entry["parallel"], parallel_label=parallel.label(task, i))
        rows.append(row)
    return rows


def detail(ctx, tid, next_poll=None):
    task = state.load(ctx, tid)
    return {
        "row": board.task_row(ctx, task, next_poll=next_poll),
        "steps": step_rows(task),
        "info": {
            "branch": task["state"].get("branch"),
            "worktree": task.get("worktree"),
            "base_ref": task.get("base_ref"),
            "created_at": task.get("created_at"),
            "updated_at": task.get("updated_at"),
        },
        "values": task["state"],
        "events": events.read(ctx, tid)[-EVENT_LIMIT:],
    }

