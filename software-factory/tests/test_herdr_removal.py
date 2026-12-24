import os

import pytest
import yaml

from conftest import write_pipeline, write_step
from factory import delete, launch, repo, session, state


def fail(herdr, *commands):
    for command in commands:
        herdr.answer(command, error="server_unavailable")


def herdr_does_not_answer(herdr):
    fail(herdr, "tab list", "workspace list", "tab close", "workspace close")


def tab_list_is_unreadable(herdr):
    herdr.answer("tab list", stdout="not json")


def every_close_fails(herdr):
    fail(herdr, "tab close", "workspace close")


HERDR_FAILURES = [herdr_does_not_answer, tab_list_is_unreadable, every_close_fails]


@pytest.fixture
def task(inited, herdr):
    herdr.add_workspace("w5", checkout=inited.repo)
    settings = inited.fdir / "factory.yaml"
    settings.write_text(yaml.safe_dump({**yaml.safe_load(settings.read_text()), "terminal": "herdr"}))
    write_step(inited.fdir, "work", {})
    write_pipeline(inited.fdir, {"id": "branchy", "inputs": {"branch": {"description": "b"}}, "steps": ["work"]})
    ctx = repo.load_ctx(cwd=inited.repo)
    return ctx, launch.launch(ctx, "branchy", "Del me", {"branch": "feat/del"})["id"]


def archived(ctx, tid):
    return (ctx.fdir / "tasks" / "archive" / tid / "task.json").exists()


def pause_with_workspace_left_open(herdr, ctx, tid):
    herdr.add_tab("w9", "w9:t9")
    session.pause(ctx, tid)
    assert state.load(ctx, tid)["terminal_handle"] is None


@pytest.mark.parametrize("remove", [delete.delete, delete.cancel])
def test_resumed_task_closes_the_workspace_with_its_old_tab(herdr, task, remove):
    ctx, tid = task
    pause_with_workspace_left_open(herdr, ctx, tid)
    session.resume(ctx, tid)
    assert "workspace" not in state.load(ctx, tid)["terminal_handle"]
    remove(ctx, tid)
    assert herdr.closed() == ["w9"]
    assert archived(ctx, tid)


@pytest.mark.parametrize("remove", [delete.delete, delete.cancel])
def test_paused_task_closes_the_workspace(herdr, task, remove):
    ctx, tid = task
    pause_with_workspace_left_open(herdr, ctx, tid)
    assert herdr.closed() == []
    remove(ctx, tid)
    assert herdr.closed() == ["w9"]
    assert archived(ctx, tid)


def test_extra_tab_without_agent_closes_with_the_workspace(herdr, task):
    ctx, tid = task
    herdr.add_tab("w9", "w9:t9")
    delete.delete(ctx, tid)
    assert herdr.closed() == ["w9"]
    assert archived(ctx, tid)


def test_other_agent_keeps_the_workspace_open(herdr, task):
    ctx, tid = task
    herdr.add_tab("w9", "w9:t9", agent_status="idle")
    with pytest.raises(delete.RemovalIncomplete, match="workspace w9 .* another agent"):
        delete.delete(ctx, tid)
    assert herdr.closed() == []
    assert herdr.closed("tab") == ["w9:t1"]
    assert archived(ctx, tid)


def test_command_run_inside_the_workspace_keeps_it_open(herdr, task, monkeypatch):
    ctx, tid = task
    herdr.add_tab("w9", "w9:t9")
    monkeypatch.setenv("HERDR_WORKSPACE_ID", "w9")
    with pytest.raises(delete.RemovalIncomplete, match="workspace w9 .* this command runs in it"):
        delete.delete(ctx, tid)
    assert herdr.closed() == []
    assert herdr.closed("tab") == ["w9:t1"]
    assert archived(ctx, tid)


@pytest.mark.parametrize("remove", [delete.delete, delete.cancel])
def test_command_run_in_the_tab_of_the_task_keeps_that_tab_open(herdr, task, monkeypatch, remove):
    ctx, tid = task
    monkeypatch.setenv("HERDR_WORKSPACE_ID", "w9")
    monkeypatch.setenv("HERDR_TAB_ID", "w9:t1")
    with pytest.raises(delete.RemovalIncomplete, match="workspace w9 .* this command runs in it"):
        remove(ctx, tid)
    assert herdr.closed() == []
    assert herdr.closed("tab") == []
    assert archived(ctx, tid)


def test_paused_task_whose_agent_still_runs_closes_the_workspace(herdr, task):
    ctx, tid = task
    every_close_fails(herdr)
    session.pause(ctx, tid)
    herdr.clear_answers()
    before = len(herdr.closed())
    delete.delete(ctx, tid)
    assert herdr.closed()[before:] == ["w9"]
    assert archived(ctx, tid)


def test_paused_task_with_an_agent_of_another_name_keeps_the_workspace(herdr, task):
    ctx, tid = task
    pause_with_workspace_left_open(herdr, ctx, tid)
    herdr.add_agent("other", "w9:t9", status="working")
    with pytest.raises(delete.RemovalIncomplete, match="workspace w9 .* another agent"):
        delete.delete(ctx, tid)
    assert herdr.closed() == []
    assert archived(ctx, tid)


@pytest.mark.parametrize("failure", HERDR_FAILURES)
def test_failure_with_a_saved_terminal_changes_nothing(herdr, task, failure):
    ctx, tid = task
    before = state.load(ctx, tid)
    failure(herdr)
    with pytest.raises(delete.FactoryError, match="nothing was changed"):
        delete.delete(ctx, tid)
    assert state.load(ctx, tid) == before
    assert os.path.isdir(before["worktree"])


@pytest.mark.parametrize("failure", HERDR_FAILURES)
def test_failure_without_a_saved_terminal_continues(herdr, task, failure):
    ctx, tid = task
    worktree = state.load(ctx, tid)["worktree"]
    pause_with_workspace_left_open(herdr, ctx, tid)
    failure(herdr)
    with pytest.raises(delete.RemovalIncomplete, match="workspace of the task was possibly left open"):
        delete.delete(ctx, tid)
    assert archived(ctx, tid)
    assert not os.path.exists(worktree)


def test_main_repository_workspace_stays_open(herdr, task):
    ctx, tid = task
    delete.delete(ctx, tid)
    assert herdr.closed() == ["w9"]
