from . import keys
from .registry import CREATE_WORKTREE, apart, find_entries, first_of, is_last, places, spans, step_where

LOOP_FIELDS = ("back_to", "while", "max")
LOOP_MAX = 20
EMPTY_VALUES = ("", "none")


def is_set(value):
    return value is not None and str(value).strip().lower() not in EMPTY_VALUES


def loop_targets(place):
    if place.parallel_entry is None:
        return [place.entry.get("id")]
    return [place.entry.get("id"), place.entry.get("name"), place.parallel_name]


def back_index(found, i, back_to):
    for j in range(i, -1, -1):
        if back_to in loop_targets(found[j]) and found[j].where in ((None, None), found[i].where):
            return first_of(found, j)
    return None


def snapshot(reg, pipeline):
    found = places(pipeline.run_entries)
    ranges = spans(reg, found)
    out = []
    for i, place in enumerate(found):
        loop = place.entry.get("loop")
        if not isinstance(loop, dict):
            continue
        j = back_index(found, i, loop.get("back_to"))
        if j is None:
            continue
        out.append({"entry": place.entry["id"], "back_to": loop["back_to"], "first": ranges[j][0], "last": ranges[i][1],
                    "while": loop.get("while"), "max": loop.get("max"), "jumps": 0})
    return out


def task_loops(task):
    return task.get("loops") or []


def loop_ending_at(task, position):
    return next((loop for loop in task_loops(task) if loop["last"] == position), None)


def counters(task):
    return task_loops(task) + [rule for row in task.get("redirects") or [] for rule in row["rules"]]


def reset_counts(task, target, jumping=None):
    for counter in counters(task):
        inside = jumping is not None and counter["first"] == target and counter["last"] < jumping["last"]
        if counter["first"] > target or inside:
            counter["jumps"] = 0


def holds(task, loop, position):
    if not loop["first"] <= position <= loop["last"]:
        return False
    return not apart(step_where(task["steps"][position]), step_where(task["steps"][loop["last"]]))


def current_loop(task):
    position = task["position"]
    active = [loop for loop in task_loops(task) if holds(task, loop, position) and loop["jumps"] >= 1]
    if not active:
        return None
    loop = min(active, key=lambda l: l["last"] - l["first"])
    return {"n": loop["jumps"], "max": loop["max"], "entry": loop["entry"]}


def controlled_keys(task, step):
    outputs = keys.outputs_of(step)
    found = []
    for loop in task_loops(task):
        if holds(task, loop, task["position"]) and loop["while"] in outputs and loop["while"] not in found:
            found.append(loop["while"])
    return found


def loop_range(found, i):
    loop = found[i].entry.get("loop")
    if not isinstance(loop, dict) or not isinstance(loop.get("back_to"), str) or loop["back_to"] == CREATE_WORKTREE:
        return None
    j = back_index(found, i, loop["back_to"])
    return None if j is None else (j, i)


def redirect_ranges(found, i):
    rules = found[i].entry.get("redirect")
    targets = [rule.get("to") for rule in rules if isinstance(rule, dict)] if isinstance(rules, list) else []
    return [(j, i) for to in targets for j in find_entries(found, to) if j <= i]


def in_range(found, j, i):
    return [k for k in range(j, i + 1) if not apart(found[k].where, found[i].where)]


def together(found, a, b):
    return a != b and found[a].parallel is not None and found[a].parallel == found[b].parallel


def keys_in_ranges(reg, found):
    names_at = {i: set() for i in range(len(found))}
    for i in range(len(found)):
        span = loop_range(found, i)
        for j, _ in ([span] if span else []) + redirect_ranges(found, i):
            inside = in_range(found, j, i)
            names = {k: {name for leaf in keys.entry_leaves(reg, found[k].entry) for name in keys.outputs_of(leaf)} for k in inside}
            for k in inside:
                names_at[k].update(*(names[other] for other in inside if not together(found, k, other)))
    return names_at


def range_outputs(reg, found, j, i, key):
    outputs = []
    for k in in_range(found, j, i):
        for leaf in keys.entry_leaves(reg, found[k].entry):
            out = keys.outputs_of(leaf).get(key)
            if out:
                outputs.append(out)
    return outputs


def in_another_path(found, i, back_to):
    return any(back_to in loop_targets(place) for place in found[:i])


def check_one(reg, found, i, problems, ranges):
    entry = found[i].entry
    sid = entry.get("id")
    if sid not in reg.steps:
        return
    error = lambda m: problems.append(("error", m))
    warning = lambda m: problems.append(("warning", m))
    loop = entry["loop"]
    if not isinstance(loop, dict):
        error(f"Step `{sid}`: `loop` must be a map with `back_to`, `while` and `max`.")
        return
    for name in loop:
        if name not in LOOP_FIELDS:
            error(f"Step `{sid}`: `loop` has an unknown field `{name}`.")
    back_to = loop.get("back_to")
    j = back_index(found, i, back_to) if isinstance(back_to, str) else None
    if back_to == CREATE_WORKTREE:
        error(f"Step `{sid}`: `loop.back_to` cannot be `create-worktree`. It cannot run again.")
        j = None
    elif j is None and in_another_path(found, i, back_to):
        error(f"Step `{sid}`: `loop.back_to` is in another path. Use a step of the main list or of the same path.")
    elif j is None:
        error(f"Step `{sid}`: `loop.back_to` must be this step or an earlier step of the pipeline.")
    limit = loop.get("max")
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= LOOP_MAX:
        error(f"Step `{sid}`: `loop.max` must be an integer from 1 to {LOOP_MAX}.")
    key = loop.get("while")
    if not keys.is_key(key):
        error(f"Step `{sid}`: `loop.while` must be a key name: lowercase letters, digits and `_`, starting with a letter.")
    if j is not None:
        ranges.append((j, i, sid))
        if keys.is_key(key):
            outputs = range_outputs(reg, found, j, i, key)
            if not outputs:
                warning(f"Step `{sid}`: no step inside the loop outputs `{key}`. The loop never ends early.")
            elif all(out["optional"] for out in outputs):
                warning(f"Step `{sid}`: `{key}` is optional in every step that outputs it inside the loop.")
    if is_last(found, i):
        warning(f"Step `{sid}`: the loop is on the last step. At the limit, the task finishes without asking the user. "
                "Add a step after it, for example `user-validation`.")


def overlaps(a, b):
    (s1, e1, _), (s2, e2, _) = a, b
    share = s1 <= e2 and s2 <= e1
    nested = (s1 <= s2 and e2 <= e1) or (s2 <= s1 and e1 <= e2)
    return share and not nested


def check(reg, data):
    found = places(keys.pipeline_entries(data))
    problems, ranges = [], []
    for i, place in enumerate(found):
        if "loop" in place.entry and place.parallel_entry is None:
            check_one(reg, found, i, problems, ranges)
    for a in range(len(ranges)):
        for b in range(a + 1, len(ranges)):
            if overlaps(ranges[a], ranges[b]) and not apart(found[ranges[a][1]].where, found[ranges[b][1]].where):
                problems.append(("error", f"The loops of `{ranges[a][2]}` and `{ranges[b][2]}` overlap. One loop must be inside the other."))
    return problems
