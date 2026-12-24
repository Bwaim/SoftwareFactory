from conftest import events, task_from_pipeline, task_json, write_pipeline, write_step
from test_choices import choice, current_id, finish_step, start, step_states, write_steps


def setup(inited):
    for sid in ("a", "rebase", "commit", "b"):
        write_step(inited.fdir, sid, {"outputs": {f"{sid}_out": {"type": "text", "description": "o", "optional": True}}})
    write_step(inited.fdir, "rebase-and-commit", {"type": "group", "steps": ["rebase", "commit"]}, body="")
    write_pipeline(inited.fdir, {"id": "g", "steps": ["a", "rebase-and-commit", "b"]})
    task_from_pipeline(inited, "g")
    run = lambda *x, check=True: inited.factory(*x, "--task", "t1", check=check)
    for _ in range(3):
        run("next"); run("done")
    run("state", "set", "a_out", "kept")
    return run


def test_goto_back_into_composite(inited):
    run = setup(inited)
    run("goto", "rebase-and-commit > commit", "--reason", "fix commit")
    t = task_json(inited.fdir, "t1")
    assert t["position"] == 3 and t["state"]["a_out"] == "kept"
    goto = [e for e in events(inited.fdir, "t1") if e["type"] == "step_goto"][0]
    assert (goto["from"], goto["to"], goto["reason"]) == ("b", "rebase-and-commit > commit", "fix commit")


def test_goto_forward_marks_the_passed_steps_as_skipped(inited):
    run = setup(inited)
    run("goto", "a", "--reason", "x")
    out = run("goto", "b", "--reason", "x").stdout
    assert "Moved forward to b" in out
    assert task_json(inited.fdir, "t1")["position"] == 4
    assert step_states(inited) == {"create-worktree": "done", "a": "skipped", "rebase": "skipped", "commit": "skipped", "b": "current"}


def refused(run, target):
    r = run("goto", target, "--reason", "x", check=False)
    assert r.returncode == 1
    return r.stderr


def test_goto_forward_cannot_pass_a_required_step(inited):
    write_steps(inited, "a", "b", "c")
    write_step(inited.fdir, "check", {"required": True})
    run = start(inited, ["a", "check", "b", "c"])
    assert "`check` is required" in refused(run, "b")
    run("goto", "check", "--reason", "x")
    assert "`check` is required" in refused(run, "b")


def test_goto_accepts_a_name_and_a_position(inited):
    write_steps(inited, "a", "b", "c")
    run = start(inited, ["a", {"id": "b", "name": "middle"}, "c"])
    run("goto", "middle", "--reason", "x")
    assert current_id(inited) == "b"
    run("goto", "3", "--reason", "x")
    assert current_id(inited) == "c"
    assert "between 1 and 3" in refused(run, "4")
    assert "already on this step" in refused(run, "c")


def test_goto_lists_the_positions_of_an_ambiguous_target(inited):
    write_steps(inited, "a", "b", "review")
    run = start(inited, ["review", "a", choice({"x": ["review"], "y": ["b"]}), "b"], state={"kind": "x"})
    message = refused(run, "review")
    assert "`review` matches 2 steps" in message
    assert "- 1: `review`" in message and "- 3: `review`, in the path `x` of the choice on `kind`" in message


def test_goto_enters_only_the_path_that_the_task_took(inited):
    write_steps(inited, "start", "a1", "a2", "b1", "after")
    run = start(inited, ["start", choice({"x": ["a1", "a2"], "y": ["b1"]}), "after"], state={"kind": "x"})
    assert "did not take the path `x`" in refused(run, "a1")
    finish_step(run)
    assert "did not take the path `y`" in refused(run, "b1")
    run("goto", "after", "--reason", "x")
    run("goto", "a2", "--reason", "x")
    assert step_states(inited) == {"start": "done", "a1": "skipped", "a2": "current", "b1": "skipped", "after": "todo"}


def test_goto_ignores_the_required_steps_of_the_other_paths(inited):
    write_steps(inited, "start", "a", "after")
    write_step(inited.fdir, "must", {"required": True})
    run = start(inited, ["start", choice({"x": ["a"], "y": ["must"]}), "after"], state={"kind": "x"})
    assert "`must` is required" in refused(run, "after")
    finish_step(run)
    run("goto", "after", "--reason", "x")
    assert current_id(inited) == "after"


def test_three_forward_jumps_to_a_step_block_the_task(inited):
    write_steps(inited, "a", "b")
    run = start(inited, ["a", "b"])
    for _ in range(2):
        run("goto", "b", "--reason", "x")
        run("goto", "a", "--reason", "x")
    run("goto", "b", "--reason", "x")
    assert task_json(inited.fdir, "t1")["status_reason"] == "loop on b"


def test_third_jump_blocks(inited):
    run = setup(inited)
    for i in range(3):
        run("goto", "a", "--reason", f"try {i}")
        for _ in range(3):
            if task_json(inited.fdir, "t1")["status"] == "blocked":
                break
            run("next"); run("done")
    t = task_json(inited.fdir, "t1")
    assert t["status"] == "blocked" and t["status_reason"] == "loop on a"


def test_a_jump_back_before_the_choice_closes_the_path(inited):
    write_steps(inited, "start", "a", "b", "after")
    run = start(inited, ["start", choice({"x": ["a"], "y": ["b"]}), "after"], state={"kind": "x"})
    finish_step(run)
    run("goto", "start", "--reason", "x")
    run("state", "set", "kind", "y")
    assert "did not take the path `x`" in refused(run, "a")
