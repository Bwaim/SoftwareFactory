import json

import pytest

from conftest import events, fake_calls, task_from_pipeline, task_json, write_pipeline, write_step
from factory import repo, task_detail

TEXT = {"type": "text", "description": "Value"}
PATHS = {"bug": ["diagnose", "fix-bug"], "feature": ["write-spec", "implement"], "docs": []}


def write_steps(inited, *ids, **manifest):
    for sid in ids:
        write_step(inited.fdir, sid, manifest)


def choice(paths=PATHS, key="kind", **fields):
    return {"choice": key, "paths": paths, **fields}


def runner(inited, tid="t1"):
    return lambda *a, check=True: inited.factory(*a, "--task", tid, check=check)


def start(inited, steps, pid="cp", **fields):
    write_pipeline(inited.fdir, {"id": pid, "worktree": False, "steps": steps})
    task_from_pipeline(inited, pid, **fields)
    return runner(inited)


def triage_task(inited, **choice_fields):
    write_steps(inited, "diagnose", "fix-bug", "write-spec", "implement", "open-pr")
    write_step(inited.fdir, "triage", {"outputs": {"kind": {**TEXT, "optional": True}}})
    return start(inited, ["triage", choice(**choice_fields), "open-pr"])


def finish_step(run, **values):
    run("next")
    for key, value in values.items():
        run("state", "set", key, value)
    return run("done")


def current_id(inited, tid="t1"):
    t = task_json(inited.fdir, tid)
    return t["steps"][t["position"]]["id"] if t["position"] < len(t["steps"]) else None


def of_type(inited, kind, tid="t1"):
    return [e for e in events(inited.fdir, tid) if e["type"] == kind]


def step_states(inited, tid="t1"):
    ctx = repo.load_ctx(cwd=inited.repo)
    return {r["id"]: r["state"] for r in task_detail.detail(ctx, tid)["steps"]}


def check_messages(inited, steps, inputs=None, worktree=False):
    write_pipeline(inited.fdir, {"id": "chk", "worktree": worktree, "inputs": inputs or {}, "steps": steps})
    r = inited.factory("pipeline", "check", "chk", "--json", check=False)
    return [(p["level"], p["message"]) for p in json.loads(r.stdout)]


@pytest.mark.parametrize("kind, visited", [
    ("bug", ["diagnose", "fix-bug", "open-pr"]),
    ("feature", ["write-spec", "implement", "open-pr"]),
    ("docs", ["open-pr"]),
])
def test_the_value_selects_one_path_and_all_paths_join(inited, kind, visited):
    run = triage_task(inited)
    finish_step(run, kind=kind)
    seen = []
    while current_id(inited):
        seen.append(current_id(inited))
        finish_step(run)
    assert seen == visited
    assert task_json(inited.fdir, "t1")["status"] == "finished"


def test_default_path_takes_every_other_value(inited):
    run = triage_task(inited, default="feature")
    finish_step(run, kind="question")
    assert current_id(inited) == "write-spec"


def test_default_path_takes_a_key_that_is_not_set(inited):
    run = triage_task(inited, default="docs")
    finish_step(run)
    assert current_id(inited) == "open-pr"


def test_done_refuses_a_value_without_a_path(inited):
    run = triage_task(inited)
    run("next")
    run("state", "set", "kind", "question")
    r = run("done", check=False)
    assert r.returncode == 1
    for text in ("`kind` is `question`", "`bug`, `feature`, `docs`", "factory state set kind <value>"):
        assert text in r.stderr, text
    assert current_id(inited) == "triage" and not of_type(inited, "step_done")
    run("state", "set", "kind", "bug")
    run("done")
    assert current_id(inited) == "diagnose"


def test_skip_refuses_a_value_without_a_path(inited):
    run = triage_task(inited)
    run("next")
    r = run("skip", check=False)
    assert r.returncode == 1 and "`kind` is not set" in r.stderr and "`bug`, `feature`, `docs`" in r.stderr
    assert not of_type(inited, "step_skipped")
    run("state", "set", "kind", "docs")
    run("skip")
    assert current_id(inited) == "open-pr"


def waiting_task(inited):
    write_steps(inited, "a", "b", "after")
    write_step(inited.fdir, "merge", {"wait_external": True, "done_when": "The PR is merged."})
    run = start(inited, ["merge", choice({"yes": ["a"], "later": ["b"]}, key="ship"), "after"],
                terminal_handle={"agent": "t1"})
    run("next")
    run("wait")
    return run


def test_external_wait_without_a_valid_value_blocks_on_the_step(inited):
    run = waiting_task(inited)
    inited.factory("external-done", "t1")
    t = task_json(inited.fdir, "t1")
    assert (current_id(inited), t["status"]) == ("merge", "blocked")
    assert "`ship` is not set" in t["status_reason"] and "`yes`, `later`" in t["status_reason"]
    assert [e["type"] for e in events(inited.fdir, "t1")[-3:]].count("task_blocked") == 1
    assert "`yes`, `later`" in json.dumps(fake_calls(inited.fdir))
    run("state", "set", "ship", "later")
    run("unblock")
    run("done")
    assert current_id(inited) == "b"


def test_external_wait_with_a_valid_value_takes_the_path(inited):
    run = waiting_task(inited)
    run("state", "set", "ship", "yes")
    inited.factory("external-done", "t1")
    assert current_id(inited) == "a"


def test_choice_taken_is_in_the_timeline(inited):
    run = triage_task(inited, default="feature")
    finish_step(run, kind="question")
    event = of_type(inited, "choice_taken")[0]
    assert (event["step"], event["key"], event["value"], event["path"]) == ("triage", "kind", "question", "feature")


def test_steps_of_the_other_paths_are_skipped_in_the_task_detail(inited):
    run = triage_task(inited)
    assert set(step_states(inited).values()) == {"current", "todo"}
    finish_step(run, kind="feature")
    assert step_states(inited) == {"triage": "done", "diagnose": "skipped", "fix-bug": "skipped",
                                   "write-spec": "current", "implement": "todo", "open-pr": "todo"}
    finish_step(run)
    finish_step(run)
    finish_step(run)
    assert step_states(inited) == {"triage": "done", "diagnose": "skipped", "fix-bug": "skipped",
                                   "write-spec": "done", "implement": "done", "open-pr": "done"}


def test_a_skipped_step_is_skipped_in_the_task_detail(inited):
    write_steps(inited, "a", "b")
    run = start(inited, ["a", "b"])
    run("next")
    run("skip")
    assert step_states(inited) == {"a": "skipped", "b": "current"}


def test_the_key_is_read_again_when_the_task_comes_back(inited):
    run = triage_task(inited)
    finish_step(run, kind="feature")
    run("goto", "triage", "--reason", "wrong kind")
    assert set(step_states(inited).values()) == {"current", "todo"}
    finish_step(run, kind="bug")
    assert current_id(inited) == "diagnose"
    assert step_states(inited)["write-spec"] == "skipped"


def test_a_path_can_hold_a_group_and_a_loop(inited):
    write_steps(inited, "triage", "a", "b", "other", "after")
    write_step(inited.fdir, "g", {"type": "group", "steps": ["a", "b"]}, body="")
    write_step(inited.fdir, "review", {"outputs": {"findings": TEXT}})
    loop = {"back_to": "g", "while": "findings", "max": 2}
    run = start(inited, ["triage", choice({"x": ["other"], "y": ["g", {"id": "review", "loop": loop}]}), "after"],
                state={"kind": "y"})
    finish_step(run)
    finish_step(run)
    finish_step(run)
    finish_step(run, findings="bugs")
    assert current_id(inited) == "a"
    finish_step(run)
    finish_step(run)
    finish_step(run, findings="none")
    assert current_id(inited) == "after"


def test_a_loop_range_can_hold_a_choice(inited):
    write_steps(inited, "triage", "a", "b", "after")
    write_step(inited.fdir, "review", {"outputs": {"findings": TEXT}})
    loop = {"back_to": "triage", "while": "findings", "max": 2}
    run = start(inited, ["triage", choice({"x": ["a"], "y": ["b"]}), {"id": "review", "loop": loop}, "after"], state={"kind": "x"})
    finish_step(run)
    finish_step(run)
    finish_step(run, findings="bugs")
    finish_step(run, kind="y")
    assert current_id(inited) == "b"


def test_two_choices_in_a_row(inited):
    write_steps(inited, "start", "a", "b", "after")
    run = start(inited, ["start", choice({"x": ["a"], "none": []}), choice({"y": ["b"], "none": []}, key="size"), "after"],
                state={"kind": "none", "size": "y"})
    finish_step(run)
    assert current_id(inited) == "b"
    assert [e["key"] for e in of_type(inited, "choice_taken")] == ["kind", "size"]


def test_a_choice_at_the_end_can_finish_the_task(inited):
    write_steps(inited, "start", "a")
    run = start(inited, ["start", choice({"x": ["a"], "none": []})], state={"kind": "none"})
    finish_step(run)
    assert task_json(inited.fdir, "t1")["status"] == "finished"
    assert step_states(inited) == {"start": "done", "a": "skipped"}


def launchable(inited, steps, inputs=("kind",)):
    write_steps(inited, "a", "b", "after")
    write_pipeline(inited.fdir, {"id": "first", "worktree": False, "inputs": {name: TEXT for name in inputs}, "steps": steps})
    return lambda kind, check=True: inited.factory("launch", "first", "--description", "Do it", "--id", "t1", "--input", f"kind={kind}", check=check)


def test_launch_takes_the_path_of_a_first_choice(inited):
    launch = launchable(inited, [choice({"x": ["a"], "y": ["b"]}), "after"])
    launch("y")
    assert current_id(inited) == "b" and step_states(inited)["a"] == "skipped"
    assert of_type(inited, "choice_taken")[0]["path"] == "y"


def test_launch_fails_when_the_value_has_no_path(inited):
    launch = launchable(inited, [choice({"x": ["a"], "y": ["b"]}), "after"])
    r = launch("z", check=False)
    assert r.returncode == 1 and "`kind` is `z`" in r.stderr and "`x`, `y`" in r.stderr
    assert not (inited.fdir / "tasks" / "t1").exists()


def test_launch_fails_when_no_step_would_run(inited):
    launch = launchable(inited, [choice({"x": ["a"], "y": []})])
    r = launch("y", check=False)
    assert r.returncode == 1 and "no step to run" in r.stderr


def test_check_accepts_a_valid_choice(inited):
    write_steps(inited, "diagnose", "fix-bug", "write-spec", "implement", "open-pr")
    write_step(inited.fdir, "triage", {"outputs": {"kind": TEXT}})
    assert check_messages(inited, ["triage", choice(default="feature"), "open-pr"]) == []


@pytest.mark.parametrize("entry, message", [
    ({"choice": "Bad-Key", "paths": {"x": ["a"]}}, "Choice: `choice` must be a key name: lowercase letters, digits and `_`, starting with a letter."),
    ({"choice": "kind"}, "The choice on `kind`: `paths` must be a map of path names to lists of steps."),
    ({"choice": "kind", "paths": {"x": "a"}}, "The choice on `kind`: the path `x` must be a list of steps."),
    ({"choice": "kind", "paths": {True: ["a"]}}, "The choice on `kind`: the path name `True` must be text. Put it in quotes."),
    ({"choice": "kind", "paths": {"x": ["a"]}, "default": "z"}, "The choice on `kind`: `default` must be the name of a path."),
    ({"choice": "kind", "paths": {"x": ["a"]}, "id": "a"}, "The choice on `kind` has an unknown field `id`."),
    ({"choice": "kind", "paths": {"x": [{"choice": "kind", "paths": {"y": ["a"]}}]}},
     "The choice on `kind`: the path `x` cannot contain another choice."),
    ({"choice": "kind", "paths": {"x": ["gone"]}}, "The step `gone` does not exist."),
    ({"choice": "kind", "paths": {"x": ["create-worktree"]}}, "`create-worktree` is listed, but not as the first step."),
])
def test_check_refuses_a_bad_choice(inited, entry, message):
    write_step(inited.fdir, "a", {"outputs": {"kind": TEXT}})
    assert ("error", message) in check_messages(inited, ["a", entry, "a"], worktree=True)


def test_check_wants_an_input_for_a_first_choice(inited):
    write_steps(inited, "a")
    message = ("error", "The choice on `kind` is the first entry. `kind` must be an input of the pipeline.")
    steps = [choice({"x": ["a"]}), "a"]
    assert message in check_messages(inited, steps)
    assert message in check_messages(inited, ["create-worktree"] + steps, worktree=True)
    assert check_messages(inited, steps, inputs={"kind": TEXT}) == []


def test_check_warns_when_nothing_sets_the_key_of_a_choice(inited):
    write_steps(inited, "a")
    assert check_messages(inited, ["a", choice({"x": ["a"]})]) == [
        ("warning", "The choice on `kind`: no input, earlier step or factory key sets `kind`.")]


def test_a_key_of_one_path_is_not_available_in_another_path(inited):
    write_step(inited.fdir, "triage", {"outputs": {"kind": TEXT}})
    write_step(inited.fdir, "sets", {"outputs": {"plan": TEXT}})
    write_step(inited.fdir, "uses", {}, body="Read {{plan}}.\n")
    warning = ("warning", "Step `uses` uses `plan`, which no input, earlier step or factory key sets.")
    assert check_messages(inited, ["triage", choice({"x": ["sets"], "y": ["uses"]})]) == [warning]
    assert check_messages(inited, ["triage", choice({"x": ["sets", "uses"], "y": []}), "uses"]) == []


def test_available_keys_after_a_choice(inited):
    write_step(inited.fdir, "triage", {"outputs": {"kind": TEXT}})
    write_step(inited.fdir, "one", {"outputs": {"both": TEXT, "only_one": TEXT}})
    write_step(inited.fdir, "two", {"outputs": {"both": TEXT}})
    write_pipeline(inited.fdir, {"id": "k", "worktree": False, "steps": ["triage", choice({"x": ["one"], "y": ["two"]}), "triage"]})
    rows = {r["name"]: r["set"] for r in inited.factory.json("pipeline", "keys", "k", "--at", "3")}
    assert (rows["kind"], rows["both"], rows["only_one"]) == ("always", "always", "maybe")


def test_a_loop_cannot_go_back_into_another_path(inited):
    write_step(inited.fdir, "triage", {"outputs": {"kind": TEXT}})
    write_steps(inited, "a", "after")
    write_step(inited.fdir, "review", {"outputs": {"findings": TEXT}})
    loop = {"back_to": "a", "while": "findings", "max": 2}
    steps = ["triage", choice({"x": ["a"], "y": [{"id": "review", "loop": loop}]}), "after"]
    assert ("error", "Step `review`: `loop.back_to` is in another path. Use a step of the main list or of the same path.") in check_messages(inited, steps)


@pytest.mark.parametrize("bad", [1, None, ["a"]])
def test_check_refuses_an_entry_of_a_path_that_is_not_a_step(inited, bad):
    write_step(inited.fdir, "a", {"outputs": {"kind": TEXT}})
    assert ("error", "The choice on `kind`: each entry of the path `x` must be a step id or a map with an `id`.") in check_messages(
        inited, ["a", choice({"x": ["a", bad]}), "a"])
