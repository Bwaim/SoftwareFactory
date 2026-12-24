import pytest

from conftest import events, fake_calls, task_json, write_step
from test_choices import TEXT, check_messages, choice, current_id, finish_step, of_type, start, step_states, write_steps

BACK = {"when": "verdict", "is": "rewrite", "to": "write-spec", "max": 2}
FORWARD = {"when": "verdict", "is": "trivial", "to": "open-pr"}
LIMIT = "Redirect limit reached on `final-review`: `verdict` is still `rewrite`"


def review_task(inited, rules=(BACK, FORWARD), after=("validate", "open-pr"), **fields):
    write_steps(inited, "write-spec", "implement", "validate", "open-pr")
    write_step(inited.fdir, "review", {"outputs": {"verdict": TEXT}})
    review = {"id": "review", "name": "final-review", "redirect": list(rules)}
    return start(inited, ["write-spec", "implement", review, *after], **fields)


def review_round(run, verdict):
    finish_step(run)
    finish_step(run)
    return finish_step(run, verdict=verdict).stdout


def test_redirect_back_runs_the_steps_again(inited):
    run = review_task(inited)
    out = review_round(run, "rewrite")
    assert current_id(inited) == "write-spec"
    assert "Redirect: `verdict` is `rewrite`. The task goes to `write-spec` (jump 1 of 2). Run `factory next`." in out
    assert set(step_states(inited).values()) == {"current", "todo"}


def test_redirect_forward_passes_over_steps(inited):
    run = review_task(inited)
    review_round(run, "trivial")
    assert current_id(inited) == "open-pr"
    assert step_states(inited)["validate"] == "skipped"
    event = of_type(inited, "redirected")[0]
    assert (event["step"], event["entry"], event["key"], event["value"], event["to"]) == (
        "review", "final-review", "verdict", "trivial", "open-pr")


def test_no_matching_rule_goes_to_the_next_step(inited):
    run = review_task(inited)
    review_round(run, "ok")
    assert current_id(inited) == "validate" and not of_type(inited, "redirected")


def test_the_first_matching_rule_wins(inited):
    run = review_task(inited, rules=[{**FORWARD, "to": "validate"}, FORWARD])
    review_round(run, "trivial")
    assert current_id(inited) == "validate"


def test_the_limit_moves_on_and_blocks(inited):
    run = review_task(inited)
    review_round(run, "rewrite")
    review_round(run, "rewrite")
    out = review_round(run, "rewrite")
    t = task_json(inited.fdir, "t1")
    assert (current_id(inited), t["status"], t["status_reason"]) == ("validate", "blocked", LIMIT)
    assert LIMIT in out and 'factory goto "write-spec"' in out
    assert events(inited.fdir, "t1")[-1]["type"] == "task_blocked"


def test_the_limit_on_the_last_step_finishes_the_task(inited):
    run = review_task(inited, rules=[{**BACK, "max": 1}], after=())
    review_round(run, "rewrite")
    out = review_round(run, "rewrite")
    assert task_json(inited.fdir, "t1")["status"] == "finished"
    assert "the redirect limit was reached on `final-review`: `verdict` is still `rewrite`." in out


def test_two_rules_to_the_same_step_keep_their_own_count(inited):
    other = {**BACK, "is": "extend", "max": 1}
    run = review_task(inited, rules=[{**BACK, "max": 1}, other])
    review_round(run, "rewrite")
    review_round(run, "extend")
    review_round(run, "rewrite")
    assert task_json(inited.fdir, "t1")["status_reason"] == LIMIT


def test_redirects_do_not_count_as_goto(inited):
    run = review_task(inited)
    review_round(run, "rewrite")
    assert task_json(inited.fdir, "t1")["goto_counts"] == {}


def test_a_skipped_step_does_not_redirect(inited):
    run = review_task(inited, state={"verdict": "trivial"})
    finish_step(run)
    finish_step(run)
    run("next")
    run("skip")
    assert current_id(inited) == "validate"


def test_an_external_wait_can_redirect(inited):
    write_steps(inited, "fix", "after")
    write_step(inited.fdir, "ci", {"wait_external": True, "done_when": "CI ends."})
    run = start(inited, ["fix", {"id": "ci", "redirect": [{"when": "ci", "is": "red", "to": "fix", "max": 1}]}, "after"],
                state={"ci": "red"}, terminal_handle={"agent": "t1"})
    finish_step(run)
    run("next")
    run("wait")
    inited.factory("external-done", "t1")
    assert current_id(inited) == "fix"
    assert "The task goes to `fix`" in str(fake_calls(inited.fdir))


def test_a_redirect_in_a_path_can_leave_the_path(inited):
    write_steps(inited, "triage", "a", "b", "after", "last")
    run = start(inited, ["triage", choice({"x": [{"id": "a", "redirect": [{"when": "size", "is": "big", "to": "triage", "max": 1},
                                                                           {"when": "size", "is": "small", "to": "last"}]}],
                                           "y": ["b"]}), "after", "last"], state={"kind": "x", "size": "big"})
    finish_step(run)
    finish_step(run)
    assert current_id(inited) == "triage"
    finish_step(run, size="small")
    finish_step(run)
    assert current_id(inited) == "last"
    assert step_states(inited) == {"triage": "done", "a": "done", "b": "skipped", "after": "skipped", "last": "current"}


def redirect_messages(inited, rules, **fields):
    write_steps(inited, "a", "b", "after")
    write_step(inited.fdir, "must", {"required": True})
    write_step(inited.fdir, "r", {"outputs": {"verdict": TEXT, "kind": TEXT}})
    entry = {"id": "r", "redirect": rules, **fields}
    return check_messages(inited, ["a", entry, choice({"x": ["b"]}), "must", "after", {"id": "a", "name": "again"}])


def test_check_accepts_a_valid_redirect(inited):
    assert redirect_messages(inited, [{"when": "verdict", "is": "x", "to": "r", "max": 20}, {"when": "verdict", "is": "y", "to": "must"}]) == []


@pytest.mark.parametrize("rule, message", [
    ("a", "must be a map with `when`, `is`, `to` and `max`."),
    ({"goto": "a"}, "has an unknown field `goto`."),
    ({"when": "Bad-Key"}, ": `when` must be a key name: lowercase letters, digits and `_`, starting with a letter."),
    ({"is": True}, ": `is` must be text. Put the value in quotes."),
    ({"to": "gone"}, ": `to` must be the id or the name of a step of the pipeline."),
    ({"to": "a"}, ": `a` matches 2 steps. Give a `name` to the target step and use it in `to`."),
    ({"to": "b"}, ": `b` is in another path. Use a step of the main list or of the same path."),
    ({"to": "r"}, " goes back to `r`. A jump back needs `max`."),
    ({"to": "after", "max": 0}, ": `max` must be an integer from 1 to 20."),
])
def test_check_refuses_a_bad_rule(inited, rule, message):
    full = {"when": "verdict", "is": "x", "to": "after", **rule} if isinstance(rule, dict) else rule
    assert ("error", "Step `r`: `redirect` rule 1" + (message if message[0] in ": " else " " + message)) in redirect_messages(inited, [full])


def test_check_refuses_a_redirect_with_a_loop(inited):
    messages = redirect_messages(inited, [{"when": "verdict", "is": "x", "to": "must"}], loop={"back_to": "r", "while": "verdict", "max": 2})
    assert ("error", "Step `r` has `loop` and `redirect`. Use only one of them.") in messages


def test_check_warns_when_a_redirect_passes_over_a_required_step(inited):
    assert redirect_messages(inited, [{"when": "verdict", "is": "x", "to": "after"}]) == [
        ("warning", "Step `r`: `redirect` rule 1 passes over the required step `must`.")]


def test_check_warns_when_nothing_sets_the_key(inited):
    assert redirect_messages(inited, [{"when": "size", "is": "x", "to": "must"}]) == [
        ("warning", "Step `r`: no input, earlier step or factory key sets `size`, the key of `redirect`.")]


@pytest.mark.parametrize("first, second, message", [
    ("Bad Name", "ok", "Step `a`: the name `Bad Name` must be lowercase: letters, digits, `-` or `_`, starting with a letter."),
    ("b", "ok", "Step `a`: the name `b` is the id of a step. Use another name."),
    ("same", "same", "Two steps use the name `same`. Each name must be unique in the pipeline."),
])
def test_check_refuses_a_bad_name(inited, first, second, message):
    write_steps(inited, "a", "b")
    assert ("error", message) in check_messages(inited, [{"id": "a", "name": first}, {"id": "a", "name": second}])


def test_a_key_set_later_in_a_redirect_range_is_available(inited):
    write_step(inited.fdir, "write", {}, body="Fix {{verdict}}.\n")
    write_step(inited.fdir, "review", {"outputs": {"verdict": TEXT}})
    write_steps(inited, "after")
    rule = {"when": "verdict", "is": "bad", "to": "write", "max": 2}
    assert check_messages(inited, ["write", {"id": "review", "redirect": [rule]}, "after"]) == []


def test_check_refuses_a_redirect_to_the_name_of_create_worktree(inited):
    write_step(inited.fdir, "r", {"outputs": {"verdict": TEXT}})
    write_steps(inited, "after")
    rule = {"when": "verdict", "is": "x", "to": "tree", "max": 2}
    messages = check_messages(inited, [{"id": "create-worktree", "name": "tree"}, {"id": "r", "redirect": [rule]}, "after"], worktree=True)
    assert ("error", "Step `r`: `redirect` rule 1: `to` cannot be `create-worktree`. It cannot run again.") in messages


def test_the_limit_message_gives_a_target_that_goto_accepts(inited):
    write_steps(inited, "write", "after")
    write_step(inited.fdir, "g", {"type": "group", "steps": ["write"]}, body="")
    write_step(inited.fdir, "r", {"outputs": {"verdict": TEXT}})
    rule = {"when": "verdict", "is": "bad", "to": "write", "max": 1}
    run = start(inited, ["write", {"id": "r", "redirect": [rule]}, "g", "after"], state={"verdict": "bad"})
    for _ in range(3):
        finish_step(run)
    assert 'factory goto "1"' in finish_step(run).stdout
    run("goto", "1", "--reason", "again")
    assert current_id(inited) == "write"
