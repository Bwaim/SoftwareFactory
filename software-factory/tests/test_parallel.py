import json

import pytest

from conftest import task_json, write_step
from factory import board, repo, task_detail
from test_choices import TEXT, choice, current_id, finish_step, of_type, start, write_steps

SUB = {"run_in": "subagent"}
REVIEWS = {"parallel": ["standards", {"id": "spec", "model": "opus"}], "name": "reviews"}


@pytest.fixture
def steps(inited):
    write_step(inited.fdir, "standards", {"outputs": {"one": TEXT}, **SUB}, "Read the standards.\n")
    write_step(inited.fdir, "spec", {"outputs": {"two": TEXT}, **SUB}, "Read the spec.\n")
    write_steps(inited, "build", "ship")
    return inited


def reviewing(inited, entries=("build", REVIEWS, "ship"), **fields):
    run = start(inited, list(entries), **fields)
    finish_step(run)
    return run


def close(run, step, key, value="none"):
    run("state", "set", key, value)
    return run("done", step)


def error_of(run, *args):
    r = run(*args, check=False)
    assert r.returncode == 1, r.stdout
    return r.stderr


def row(inited):
    ctx = repo.load_ctx(cwd=inited.repo)
    return task_detail.detail(ctx, "t1")


def states(inited):
    return {s.get("name") or s["id"]: s["state"] for s in row(inited)["steps"]}


def test_next_prints_one_subagent_prompt_for_each_step(steps):
    run = reviewing(steps)
    out = run("next").stdout
    assert out.count("Call the Agent tool with:") == 2
    for text in ("Read the standards.", "Read the spec.", "- model: opus", "in one message", "`factory done standards`",
                 "`factory done spec`", "Step 2 of 4: standards", "Step 3 of 4: spec", "factory state set two"):
        assert text in out, text
    assert [e["step"] for e in of_type(steps, "step_started")] == ["build", "standards", "spec"]


def test_the_last_closed_step_moves_the_task_on(steps):
    run = reviewing(steps)
    run("next")
    out = close(run, "spec", "two").stdout
    assert "Open steps of `reviews`: `standards`" in out
    assert task_json(steps.fdir, "t1")["position"] == 1
    assert "Run `factory next`" in close(run, "standards", "one").stdout
    assert current_id(steps) == "ship"
    assert [e["step"] for e in of_type(steps, "step_done")] == ["build", "spec", "standards"]
    finish_step(run)
    assert task_json(steps.fdir, "t1")["status"] == "finished"


def test_done_needs_an_open_step_of_the_entry(steps):
    run = reviewing(steps)
    assert "has not started" in error_of(run, "done", "spec")
    run("next")
    assert "Open steps: `standards`, `spec`" in error_of(run, "done")
    assert "has no step `ship`" in error_of(run, "done", "ship")
    close(run, "spec", "two")
    assert "already closed" in error_of(run, "done", "spec")
    assert "Open steps: `standards`." in error_of(run, "skip")


def test_done_with_a_step_outside_a_parallel_entry(steps):
    run = start(steps, ["build", "ship"])
    run("next")
    assert "`ship` is not the current step. The current step is `build`" in error_of(run, "done", "ship")
    run("done", "build")
    assert current_id(steps) == "ship"


def test_outputs_and_the_done_check_are_tested_for_one_step(steps):
    write_step(steps.fdir, "spec", {"done_check": "test -f ok", **SUB})
    run = reviewing(steps)
    run("next")
    assert "The done check failed" in error_of(run, "done", "spec")
    assert "`one` is not set" in error_of(run, "done", "standards")
    close(run, "standards", "one")
    assert states(steps) == {"build": "done", "standards": "done", "spec": "current", "ship": "todo"}
    assert {e["step"] for e in of_type(steps, "done_check_failed")} == {"spec", "standards"}


def test_next_prints_only_the_open_steps(steps):
    run = reviewing(steps)
    run("next")
    close(run, "standards", "one")
    out = run("next").stdout
    assert "Read the spec." in out and "Read the standards." not in out
    assert len(of_type(steps, "step_started")) == 3


def test_a_blocked_task_stays_blocked_while_other_steps_close(steps):
    run = reviewing(steps)
    run("next")
    run("block", "Which spec?")
    close(run, "standards", "one")
    t = task_json(steps.fdir, "t1")
    assert (t["status"], t["status_reason"]) == ("blocked", "Which spec?")
    assert not of_type(steps, "task_unblocked")
    run("unblock")
    close(run, "spec", "two")
    assert current_id(steps) == "ship"


def test_skip_closes_one_step(steps):
    run = reviewing(steps)
    run("next")
    run("skip", "spec")
    assert states(steps)["spec"] == "skipped"
    close(run, "standards", "one")
    assert current_id(steps) == "ship"
    assert states(steps) == {"build": "done", "standards": "done", "spec": "skipped", "ship": "current"}


def test_a_required_parallel_step_cannot_be_skipped(steps):
    write_step(steps.fdir, "spec", {"required": True, **SUB})
    run = reviewing(steps)
    run("next")
    assert "`spec` is required" in error_of(run, "skip", "spec")
    assert "`spec` is required" in error_of(run, "goto", "ship", "--reason", "r")
    close(run, "spec", "two")
    run("goto", "ship", "--reason", "r")
    assert states(steps) == {"build": "done", "standards": "skipped", "spec": "done", "ship": "current"}


@pytest.mark.parametrize("target", ["reviews", "standards", "spec", "3"])
def test_goto_starts_the_whole_entry_again(steps, target):
    run = reviewing(steps)
    run("next")
    close(run, "spec", "two")
    run("skip", "standards")
    out = run("goto", target, "--reason", "again").stdout
    assert "Moved back to reviews" in out
    assert states(steps) == {"build": "done", "standards": "current", "spec": "current", "ship": "todo"}
    assert run("next").stdout.count("Call the Agent tool with:") == 2


def test_goto_restarts_the_current_entry(steps):
    run = reviewing(steps)
    run("next")
    close(run, "spec", "two")
    run("goto", "spec", "--reason", "again")
    assert states(steps)["spec"] == "current"


@pytest.mark.parametrize("target", ["reviews", "spec"])
@pytest.mark.parametrize("kind", ["loop", "redirect"])
def test_a_jump_back_starts_every_step_again(steps, kind, target):
    write_step(steps.fdir, "fix", {"outputs": {"verdict": TEXT}})
    jump = {"loop": {"back_to": target, "while": "verdict", "max": 2},
            "redirect": [{"when": "verdict", "is": "bad", "to": target, "max": 2}]}
    run = reviewing(steps, ["build", REVIEWS, {"id": "fix", kind: jump[kind]}, "ship"])
    run("next")
    close(run, "spec", "two")
    close(run, "standards", "one")
    out = finish_step(run, verdict="bad").stdout
    assert "`reviews`" in out
    assert states(steps)["standards"] == states(steps)["spec"] == "current"
    run("next")
    close(run, "standards", "one")
    close(run, "spec", "two")
    finish_step(run, verdict="none")
    assert current_id(steps) == "ship"


def test_a_parallel_entry_inside_a_path(steps):
    paths = choice({"yes": [REVIEWS], "no": ["build"]})
    run = start(steps, [paths, "ship"], state={"kind": "yes"})
    run("next")
    close(run, "standards", "one")
    close(run, "spec", "two")
    assert current_id(steps) == "ship"


def test_the_last_step_refuses_a_choice_without_a_path(steps):
    run = reviewing(steps, ["build", REVIEWS, choice({"yes": ["ship"]})])
    run("next")
    close(run, "standards", "one")
    run("state", "set", "two", "none")
    assert "`kind` is not set" in error_of(run, "done", "spec")
    assert states(steps)["spec"] == "current"


def test_the_same_step_twice_closes_by_name(steps):
    write_step(steps.fdir, "spec", SUB, "Read.\n")
    twice = {"parallel": [{"id": "spec", "name": "first"}, {"id": "spec", "name": "second"}]}
    run = reviewing(steps, ["build", twice, "ship"])
    assert "`factory done second`" in run("next").stdout
    assert "matches 2 steps" in error_of(run, "done", "spec")
    run("done", "second")
    assert states(steps) == {"build": "done", "first": "current", "second": "done", "ship": "todo"}
    run("done", "first")
    assert current_id(steps) == "ship"


def test_a_file_output_of_any_open_step_becomes_an_absolute_path(steps):
    write_step(steps.fdir, "spec", {"outputs": {"report": {"type": "file", "description": "Report"}}, **SUB})
    run = reviewing(steps)
    run("next")
    assert "The path does not exist" in error_of(run, "state", "set", "report", "missing.md")
    run("state", "set", "report", "README.md")
    assert task_json(steps.fdir, "t1")["state"]["report"] == str(steps.repo / "README.md")


def test_missing_config_of_every_step_is_asked_first(steps):
    for sid in ("standards", "spec"):
        write_step(steps.fdir, sid, {"config": {f"{sid}_url": {"description": "Url."}}, **SUB}, f"{{{{config.{sid}_url}}}}\n")
    run = reviewing(steps)
    out = run("next").stdout
    assert "factory config set standards standards_url" in out and "factory config set spec spec_url" in out
    assert "Agent tool" not in out and task_json(steps.fdir, "t1")["started"] is None


def test_only_the_entry_sets_the_column(steps):
    write_step(steps.fdir, "standards", {"column": "Test", **SUB})
    entry = {**REVIEWS, "column": "Plan"}
    run = reviewing(steps, ["build", entry, "ship"])
    run("next")
    assert task_json(steps.fdir, "t1")["column"] == "Plan"


@pytest.mark.parametrize("entry, label", [(REVIEWS, "reviews"), ({"parallel": REVIEWS["parallel"]}, "standards, spec")])
def test_the_card_and_the_status_show_the_progress(steps, entry, label):
    run = reviewing(steps, ["build", entry, "ship"])
    run("next")
    close(run, "spec", "two")
    assert row(steps)["row"]["step"] == f"{label} (1 of 2 done)"
    assert f"Step: {label} (1 of 2 done)" in run("status").stdout


def test_the_detail_keeps_the_steps_together_of_the_entry(steps):
    reviewing(steps)
    found = [(s["id"], s.get("parallel_label")) for s in row(steps)["steps"]]
    assert found == [("build", None), ("standards", "reviews"), ("spec", "reviews"), ("ship", None)]


def test_a_skip_before_the_start_points_to_next(steps):
    run = reviewing(steps)
    out = run("skip", "spec").stdout
    assert "Run `factory next` to start the open steps: `standards`" in out
