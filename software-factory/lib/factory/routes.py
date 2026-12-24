from . import keys, parallel
from .errors import FactoryError
from .loops import LOOP_MAX, reset_counts
from .registry import (CREATE_WORKTREE, apart, entry_steps, find_entries, is_choice, is_last, is_valid_id, normalize_entry, paths_of,
                       places, spans, step_where)

CHOICE_FIELDS = ("choice", "paths", "default")
RULE_FIELDS = ("when", "is", "to", "max")
KEY_RULE = "must be a key name: lowercase letters, digits and `_`, starting with a letter."


class NoPath(FactoryError):
    def __init__(self, key, message):
        super().__init__(message)
        self.key = key


def text(value):
    return "" if value is None else str(value).strip()


def names(items):
    return ", ".join(f"`{item}`" for item in items)


def choice_rows(reg, entries):
    size = lambda entry: sum(len(reg.leaves(step["id"])) for step in entry_steps(entry))
    rows, position = [], 0
    for entry in entries:
        if not is_choice(entry):
            position += size(entry)
            continue
        first, ranges = position, {}
        for name, inner in paths_of(entry).items():
            end = position + sum(size(e) for e in inner)
            ranges[name] = [position, end]
            position = end
        rows.append({"key": entry["choice"], "paths": ranges, "default": entry.get("default"),
                     "first": first, "join": position, "taken": None})
    return rows


def redirect_rows(reg, entries):
    found = places(entries)
    ranges = spans(reg, found)
    rows = []
    for i, place in enumerate(found):
        rules = []
        for rule in place.entry.get("redirect") or []:
            target, last = ranges[find_entries(found, rule["to"])[0]][0], ranges[i][1]
            rules.append({"when": rule["when"], "is": rule["is"], "target": target, "max": rule.get("max"),
                          "first": min(target, last), "last": last, "jumps": 0})
        if rules:
            rows.append({"entry": place.entry.get("name") or place.entry["id"], "last": ranges[i][1], "rules": rules})
    return rows


def snapshot(reg, pipeline):
    entries = pipeline.run_entries
    return {"choices": choice_rows(reg, entries), "redirects": redirect_rows(reg, entries), "skipped": []}


def task_choices(task):
    return task.get("choices") or []


def select(choice, values):
    value = text(values.get(choice["key"]))
    if value in choice["paths"]:
        return value
    if choice["default"] is not None:
        return choice["default"]
    now = f"is `{value}`, which has no path" if value else "is not set"
    raise NoPath(choice["key"], f"The next entry is a choice, and `{choice['key']}` {now}. Allowed values: {names(choice['paths'])}.")


def enter(choices, values, position, start=0):
    taken = []
    for index in range(start, len(choices)):
        choice = choices[index]
        if choice["first"] != position:
            continue
        name = select(choice, values)
        first, end = choice["paths"][name]
        taken.append({"index": index, "key": choice["key"], "value": text(values.get(choice["key"])), "path": name})
        if end > first:
            return first, taken
        position = choice["join"]
    return position, taken


def after(task, values):
    choices, step = task_choices(task), task["steps"][task["position"]]
    position, index = parallel.span(task, task["position"]).stop, step.get("choice")
    if index is None:
        return enter(choices, values, position)
    if position == choices[index]["paths"][step["choice_path"]][1]:
        position = choices[index]["join"]
    return enter(choices, values, position, index + 1)


def skipped(task):
    return set(task.get("skipped") or [])


def other_paths(choice):
    return {i for name, (first, end) in choice["paths"].items() if name != choice["taken"] for i in range(first, end)}


def take(task, taken):
    marked = skipped(task)
    for item in taken:
        choice = task["choices"][item["index"]]
        choice["taken"] = item["path"]
        marked -= set(range(choice["first"], choice["join"]))
        marked |= other_paths(choice)
    task["skipped"] = sorted(marked)


def mark_skipped(task, index):
    task["skipped"] = sorted(skipped(task) | {index})


def in_other_path(a, b):
    return apart(step_where(a), step_where(b))


def passed(task, start, target):
    steps = task["steps"]
    return [i for i in range(start, target)
            if i not in parallel.closed(task) and not in_other_path(steps[i], steps[target]) and not in_other_path(steps[i], steps[task["position"]])]


def jump(task, target, start, counter=None):
    marked = skipped(task)
    if target > task["position"]:
        marked |= set(range(start, target)) - parallel.closed(task)
    else:
        marked = {i for i in marked if i < target}
        reset_counts(task, target, counter)
        for choice in task_choices(task):
            if choice["first"] > target:
                choice["taken"] = None
    index = task["steps"][target].get("choice")
    if index is not None:
        marked |= other_paths(task["choices"][index])
    task["skipped"] = sorted(marked - {target})
    task["position"] = target


def not_taken(task, target):
    step = task["steps"][target]
    if step.get("choice") is None:
        return None
    choice = task["choices"][step["choice"]]
    return choice["key"] if choice["taken"] != step["choice_path"] else None


def matching_rule(task, values):
    for row in task.get("redirects") or []:
        if row["last"] == task["position"]:
            rule = next((r for r in row["rules"] if text(values.get(r["when"])) == r["is"]), None)
            return row, rule
    return None, None


def leading_choices(entries):
    start = 1 if entries and entries[0].get("id") == CREATE_WORKTREE else 0
    found = []
    for i in range(start, len(entries)):
        if not is_choice(entries[i]):
            break
        found.append(i)
        if all(paths_of(entries[i]).values()):
            break
    return found


def label(entry):
    return f"The choice on `{entry['choice']}`" if keys.is_key(entry.get("choice")) else "Choice"


def check_choice(entry, error):
    if not keys.is_key(entry.get("choice")):
        error(f"Choice: `choice` {KEY_RULE}")
    who = label(entry)
    for field in entry:
        if field not in CHOICE_FIELDS:
            error(f"{who} has an unknown field `{field}`.")
    paths = entry.get("paths")
    if not isinstance(paths, dict) or not paths:
        error(f"{who}: `paths` must be a map of path names to lists of steps.")
        return
    for name, inner in paths.items():
        if not isinstance(name, str) or not name.strip():
            error(f"{who}: the path name `{name}` must be text. Put it in quotes.")
        elif name != name.strip():
            error(f"{who}: the path name `{name}` must not start or end with a space.")
        if not isinstance(inner, list):
            error(f"{who}: the path `{name}` must be a list of steps.")
        elif not all(isinstance(e, (str, dict)) for e in inner):
            error(f"{who}: each entry of the path `{name}` must be a step id or a map with an `id`.")
        elif any(is_choice(normalize_entry(e)) for e in inner if isinstance(e, dict)):
            error(f"{who}: the path `{name}` cannot contain another choice.")
    if "default" in entry and entry["default"] not in list(paths):
        error(f"{who}: `default` must be the name of a path.")


def check_names(reg, found, error):
    used = set()
    ids = set(reg.steps) | {place.entry.get("id") for place in found}

    def check_name(who, name):
        if not is_valid_id(name):
            error(f"{who}: the name `{name}` must be lowercase: letters, digits, `-` or `_`, starting with a letter.")
        elif name in ids:
            error(f"{who}: the name `{name}` is the id of a step. Use another name.")
        elif name in used:
            error(f"Two steps use the name `{name}`. Each name must be unique in the pipeline.")
        else:
            used.add(name)

    for place in found:
        if place.parallel_entry and place.is_first and "name" in place.parallel_entry:
            check_name("The parallel entry", place.parallel_entry["name"])
        if "name" in place.entry:
            check_name(f"Step `{place.entry.get('id')}`", place.entry["name"])


def check_target(found, i, to, who, error):
    matches = find_entries(found, to)
    if to == CREATE_WORKTREE or any(found[j].entry.get("id") == CREATE_WORKTREE for j in matches):
        error(f"{who}: `to` cannot be `create-worktree`. It cannot run again.")
        return None
    if not matches:
        error(f"{who}: `to` must be the id or the name of a step of the pipeline.")
    elif len(matches) > 1:
        error(f"{who}: `{to}` matches {len(matches)} steps. Give a `name` to the target step and use it in `to`.")
    elif found[matches[0]].choice is not None and found[matches[0]].where != found[i].where:
        error(f"{who}: `{to}` is in another path. Use a step of the main list or of the same path.")
    else:
        return matches[0]
    return None


def required_between(reg, found, i, target):
    out = []
    for place in found[i + 1:target]:
        if apart(place.where, found[i].where) or apart(place.where, found[target].where):
            continue
        sid = place.entry.get("id")
        for leaf in ([sid] if sid in reg.steps else []) + [leaf.id for leaf in keys.entry_leaves(reg, place.entry)]:
            if reg.steps[leaf].required:
                keys.add_once(out, leaf)
    return out


def check_rule(reg, found, i, number, rule, error, warning):
    sid = found[i].entry.get("id")
    who = f"Step `{sid}`: `redirect` rule {number}"
    if not isinstance(rule, dict):
        error(f"{who} must be a map with `when`, `is`, `to` and `max`.")
        return
    for field in rule:
        if field not in RULE_FIELDS:
            error(f"{who} has an unknown field `{field}`.")
    if not keys.is_key(rule.get("when")):
        error(f"{who}: `when` {KEY_RULE}")
    value = rule.get("is")
    if not isinstance(value, str) or not value.strip():
        error(f"{who}: `is` must be text. Put the value in quotes.")
    elif value != value.strip():
        error(f"{who}: `is` must not start or end with a space.")
    limit = rule.get("max")
    if "max" in rule and (isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= LOOP_MAX):
        error(f"{who}: `max` must be an integer from 1 to {LOOP_MAX}.")
    target = check_target(found, i, rule.get("to"), who, error)
    if target is None:
        return
    if target <= i and "max" not in rule:
        error(f"{who} goes back to `{rule['to']}`. A jump back needs `max`.")
    if "max" in rule and is_last(found, i):
        warning(f"{who} is on the last step. At the limit, the task finishes without asking the user. "
                "Add a step after it, for example `user-validation`.")
    for leaf in required_between(reg, found, i, target):
        warning(f"{who} passes over the required step `{leaf}`.")


def check_redirect(reg, found, i, error, warning):
    entry = found[i].entry
    if "loop" in entry:
        error(f"Step `{entry.get('id')}` has `loop` and `redirect`. Use only one of them.")
    rules = entry["redirect"]
    if not isinstance(rules, list) or not rules:
        error(f"Step `{entry.get('id')}`: `redirect` must be a list of rules with `when`, `is`, `to` and `max`.")
        return
    for number, rule in enumerate(rules, 1):
        check_rule(reg, found, i, number, rule, error, warning)


def check(reg, data):
    entries = keys.pipeline_entries(data)
    problems = []
    error = lambda m: problems.append(("error", m))
    warning = lambda m: problems.append(("warning", m))
    for entry in entries:
        if is_choice(entry):
            check_choice(entry, error)
    inputs = data.get("inputs") or {}
    for i in leading_choices(entries):
        key = entries[i].get("choice")
        if keys.is_key(key) and key not in inputs:
            error(f"{label(entries[i])} is the first entry. `{key}` must be an input of the pipeline.")
    found = places(entries)
    check_names(reg, found, error)
    for i, place in enumerate(found):
        if "redirect" in place.entry and place.parallel_entry is None:
            check_redirect(reg, found, i, error, warning)
    return problems


def when_keys(entry):
    rules = entry.get("redirect")
    found = []
    for rule in rules if isinstance(rules, list) else []:
        if isinstance(rule, dict) and keys.is_key(rule.get("when")):
            keys.add_once(found, rule["when"])
    return found
