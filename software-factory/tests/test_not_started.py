import pytest

from conftest import events, fake_config, task_from_pipeline, task_json, write_pipeline, write_step

NOT_STARTED = "The step `{}` has not started. Run `factory next` and follow its instructions."
WAITS = {"wait_external": True, "done_when": "QA is done."}


def task_on(inited, sid, manifest, body="Do the step.\n", **fields):
    write_step(inited.fdir, sid, manifest, body=body)
    write_step(inited.fdir, "after", {})
    write_pipeline(inited.fdir, {"id": "p", "steps": [sid, "after"]})
    task_from_pipeline(inited, "p", worktree=str(inited.repo), terminal_handle={"agent": "t1"}, **fields)
    (inited.fdir / "tasks" / "t1" / "events.jsonl").touch()


def assert_refused(inited, command, sid):
    before, logged = task_json(inited.fdir, "t1"), events(inited.fdir, "t1")
    r = inited.factory(command, "--task", "t1", check=False)
    assert r.returncode == 1
    assert NOT_STARTED.format(sid) in r.stderr
    assert task_json(inited.fdir, "t1") == before
    assert events(inited.fdir, "t1") == logged


def test_done_refuses_a_step_that_never_started(inited):
    ran = inited.work / "check-ran"
    task_on(inited, "retro", {"done_check": f"touch {ran}", "outputs": {"notes": {"type": "text", "description": "Notes"}}})
    assert_refused(inited, "done", "retro")
    assert not ran.exists()
    inited.factory("next", "--task", "t1")
    inited.factory("state", "set", "notes", "n", "--task", "t1")
    inited.factory("done", "--task", "t1")
    assert task_json(inited.fdir, "t1")["position"] == 2
    assert_refused(inited, "done", "after")


def test_done_refuses_a_slash_step_that_was_not_typed(inited):
    task_on(inited, "grill", {}, body="/demo:grill {{ticket}}\n", state={"ticket": "ABC-1"})
    fake_config(inited.fdir, send_prompt_fails=True)
    assert inited.factory("next", "--task", "t1", check=False).returncode == 1
    assert_refused(inited, "done", "grill")
    fake_config(inited.fdir)
    inited.factory("next", "--task", "t1")
    inited.factory("done", "--task", "t1")
    assert task_json(inited.fdir, "t1")["position"] == 2


def test_wait_refuses_a_step_that_never_started(inited):
    task_on(inited, "qa", WAITS)
    assert_refused(inited, "wait", "qa")
    inited.factory("next", "--task", "t1")
    inited.factory("wait", "--task", "t1")
    assert task_json(inited.fdir, "t1")["status"] == "waiting_external"


def test_wait_refuses_a_slash_step_that_was_not_typed(inited):
    task_on(inited, "qa", WAITS, body="/demo:qa\n")
    fake_config(inited.fdir, send_prompt_fails=True)
    inited.factory("next", "--task", "t1", check=False)
    assert_refused(inited, "wait", "qa")


def test_run_command_refuses_a_step_that_never_started(inited):
    ran = inited.work / "command-ran"
    task_on(inited, "build", {"type": "command"}, body=f"touch {ran}\n")
    assert_refused(inited, "run-command", "build")
    assert not ran.exists()
    inited.factory("next", "--task", "t1")
    inited.factory("run-command", "--task", "t1")
    assert ran.exists()


@pytest.mark.parametrize("command", ["done", "wait", "run-command"])
def test_queued_task_keeps_its_own_refusal(inited, command):
    write_step(inited.fdir, "qa", {**WAITS, "exclusive": "device"})
    write_pipeline(inited.fdir, {"id": "p", "steps": ["qa"]})
    for tid in ("t1", "t2"):
        task_from_pipeline(inited, "p", tid=tid, worktree=str(inited.repo), terminal_handle={"agent": tid})
        inited.factory("next", "--task", tid)
    before = task_json(inited.fdir, "t2")
    r = inited.factory(command, "--task", "t2", check=False)
    assert r.returncode == 1 and "The step waits for `device`." in r.stderr
    assert task_json(inited.fdir, "t2") == before


def test_done_accepts_a_plain_step_when_a_value_becomes_a_slash_command(inited):
    task_on(inited, "pick", {"outputs": {"choice": {"type": "text", "description": "Choice"}}}, body="{{choice}}\n")
    inited.factory("next", "--task", "t1")
    inited.factory("state", "set", "choice", "/demo:grill now", "--task", "t1")
    inited.factory("done", "--task", "t1")
    assert task_json(inited.fdir, "t1")["position"] == 2


def test_next_starts_a_step_that_is_no_longer_a_slash_command(inited):
    task_on(inited, "pick", {}, body="{{choice}}\n", state={"choice": "/demo:grill now"})
    fake_config(inited.fdir, send_prompt_fails=True)
    inited.factory("next", "--task", "t1", check=False)
    inited.factory("state", "set", "choice", "Plain text", "--task", "t1")
    assert_refused(inited, "done", "pick")
    inited.factory("next", "--task", "t1")
    inited.factory("done", "--task", "t1")
    assert task_json(inited.fdir, "t1")["position"] == 2
