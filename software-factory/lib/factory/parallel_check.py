from . import keys
from .registry import is_choice, is_parallel, normalize_entry, parallel_steps, paths_of

ENTRY_FIELDS = ("parallel", "name", "column")
JUMP_FIELDS = ("loop", "redirect")
MIN_STEPS = 2


def label(entry):
    return f"The parallel entry `{entry['name']}`" if isinstance(entry.get("name"), str) else "The parallel entry"


def parallel_entries(entries):
    found = []
    for entry in entries:
        if is_parallel(entry):
            found.append(entry)
        elif is_choice(entry):
            found += parallel_entries([inner for path in paths_of(entry).values() for inner in path])
    return found


def check_fields(entry, columns, error):
    who = label(entry)
    for field in entry:
        if field in JUMP_FIELDS:
            error(f"{who} cannot have `{field}`. Put it on the next step.")
        elif field not in ENTRY_FIELDS:
            error(f"{who} has an unknown field `{field}`.")
    if entry.get("column") and entry["column"] not in columns:
        error(f"{who} uses the column `{entry['column']}`, which is not in the board columns.")


def check_list(entry, error):
    who, inner = label(entry), entry["parallel"]
    if not isinstance(inner, list):
        error(f"{who}: `parallel` must be a list of steps.")
        return
    if len(inner) < MIN_STEPS:
        error(f"{who} must have at least {MIN_STEPS} steps.")
    if not all(isinstance(e, (str, dict)) for e in inner):
        error(f"{who}: each step must be a step id or a map with an `id`.")
    normalized = [normalize_entry(e) for e in inner if isinstance(e, dict)]
    if any(is_choice(e) or is_parallel(e) for e in normalized):
        error(f"{who} cannot contain a choice or another parallel entry.")


def refusal(step):
    if step.type != "ai":
        return f"is a `{step.type}` step"
    if step.run_in != "subagent":
        return "runs in the session"
    if step.wait_external:
        return "has `wait_external`"
    if step.exclusive:
        return "has `exclusive`"
    return None


def check_step(entry, inner, step, error, warning):
    who, sid = label(entry), inner.get("id")
    for field in JUMP_FIELDS:
        if field in inner:
            error(f"{who}: the step `{sid}` cannot have `{field}`. Put it on the next step after the entry.")
    if step is None:
        return
    reason = refusal(step)
    if reason:
        error(f"{who}: the step `{sid}` {reason}. Only `ai` steps with `run_in: subagent` can run in parallel, "
              "without `wait_external` or `exclusive`.")
    if inner.get("column") or step.column:
        warning(f"{who}: the column of the step `{sid}` has no effect. Set `column` on the parallel entry.")


def check_shared(reg, entry, steps, error):
    who, owners = label(entry), {}
    ids = [inner.get("id") for inner in steps]
    repeated = []
    for inner in steps:
        sid = inner.get("id")
        if ids.count(sid) > 1 and not inner.get("name"):
            keys.add_once(repeated, sid)
        for leaf in keys.entry_leaves(reg, inner):
            for key in keys.outputs_of(leaf):
                owners.setdefault(key, []).append(leaf.id)
    for sid in repeated:
        error(f"{who} uses the step `{sid}` more than once. Give each use its own `name`.")
    for key, users in owners.items():
        if len(users) > 1:
            error(f"{who}: more than one step sets the key `{key}`: " + ", ".join(f"`{u}`" for u in users) + ".")


def check(reg, data, columns):
    problems = []
    error = lambda m: problems.append(("error", m))
    warning = lambda m: problems.append(("warning", m))
    for entry in parallel_entries(keys.pipeline_entries(data)):
        check_fields(entry, columns, error)
        check_list(entry, error)
        steps = parallel_steps(entry)
        for inner in steps:
            sid = inner.get("id")
            check_step(entry, inner, reg.steps.get(sid) if isinstance(sid, str) else None, error, warning)
        check_shared(reg, entry, steps, error)
    return problems
