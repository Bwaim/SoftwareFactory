import json
import os
import stat

import pytest
import yaml

from conftest import SF, write_pipeline, write_step
from factory import delete, launch, repo, session, state

HERDR_FAILURES = [("FAKE_HERDR_LIST_FAILS", "1"), ("FAKE_HERDR_TAB_LIST_OUTPUT", "not json"), ("FAKE_HERDR_CLOSE_FAILS", "1")]


@pytest.fixture
def herdr(inited, tmp_path, monkeypatch):
    bindir = tmp_path / "herdr-bin"
    bindir.mkdir()
    exe = bindir / "herdr"
    exe.write_text(f"#!/bin/sh\nexec python3 {SF / 'tests' / 'fake_herdr.py'} \"$@\"\n")
    exe.chmod(exe.stat().st_mode | stat.S_IEXEC)
    log = tmp_path / "herdr.log"
    monkeypatch.setenv("PATH", f"{bindir}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("FAKE_HERDR_LOG", str(log))
    monkeypatch.setenv("FAKE_HERDR_MAIN", str(inited.repo))
    monkeypatch.setenv("HERDR_ENV", "1")
    monkeypatch.delenv("HERDR_WORKSPACE_ID", raising=False)
    monkeypatch.delenv("HERDR_TAB_ID", raising=False)
    settings = inited.fdir / "factory.yaml"
    settings.write_text(yaml.safe_dump({**yaml.safe_load(settings.read_text()), "terminal": "herdr"}))
    write_step(inited.fdir, "work", {})
    write_pipeline(inited.fdir, {"id": "branchy", "inputs": {"branch": {"description": "b"}}, "steps": ["work"]})
    ctx = repo.load_ctx(cwd=inited.repo)

    def start():
        return launch.launch(ctx, "branchy", "Del me", {"branch": "feat/del"})["id"]

    def closed(kind="workspace"):
        calls = [json.loads(line) for line in log.read_text().splitlines()]
        return [c[2] for c in calls if c[:2] == [kind, "close"]]

    return ctx, start, closed


def archived(ctx, tid):
    return (ctx.fdir / "tasks" / "archive" / tid / "task.json").exists()


@pytest.mark.parametrize("remove", [delete.delete, delete.cancel])
def test_resumed_task_closes_the_workspace_with_its_old_tab(herdr, monkeypatch, remove):
    ctx, start, closed = herdr
    monkeypatch.setenv("FAKE_HERDR_ALREADY_OPEN", "1")
    monkeypatch.setenv("FAKE_HERDR_FIRST_TAB_STATUS", "unknown")
    tid = start()
    assert "workspace" not in state.load(ctx, tid)["terminal_handle"]
    remove(ctx, tid)
    assert closed() == ["w9"]
    assert archived(ctx, tid)


def pause_with_workspace_left_open(ctx, tid, monkeypatch):
    monkeypatch.setenv("FAKE_HERDR_OTHER_TAB", "1")
    session.pause(ctx, tid)
    assert state.load(ctx, tid)["terminal_handle"] is None


@pytest.mark.parametrize("remove", [delete.delete, delete.cancel])
def test_paused_task_closes_the_workspace(herdr, monkeypatch, remove):
    ctx, start, closed = herdr
    tid = start()
    pause_with_workspace_left_open(ctx, tid, monkeypatch)
    assert closed() == []
    remove(ctx, tid)
    assert closed() == ["w9"]
    assert archived(ctx, tid)


def test_extra_tab_without_agent_closes_with_the_workspace(herdr, monkeypatch):
    ctx, start, closed = herdr
    tid = start()
    monkeypatch.setenv("FAKE_HERDR_OTHER_TAB", "1")
    delete.delete(ctx, tid)
    assert closed() == ["w9"]
    assert archived(ctx, tid)


def test_other_agent_keeps_the_workspace_open(herdr, monkeypatch):
    ctx, start, closed = herdr
    tid = start()
    monkeypatch.setenv("FAKE_HERDR_OTHER_TAB", "1")
    monkeypatch.setenv("FAKE_HERDR_OTHER_TAB_STATUS", "idle")
    with pytest.raises(delete.RemovalIncomplete, match="workspace w9 .* another agent"):
        delete.delete(ctx, tid)
    assert closed() == []
    assert closed("tab") == ["w9:t1"]
    assert archived(ctx, tid)


def test_command_run_inside_the_workspace_keeps_it_open(herdr, monkeypatch):
    ctx, start, closed = herdr
    tid = start()
    monkeypatch.setenv("FAKE_HERDR_OTHER_TAB", "1")
    monkeypatch.setenv("HERDR_WORKSPACE_ID", "w9")
    with pytest.raises(delete.RemovalIncomplete, match="workspace w9 .* this command runs in it"):
        delete.delete(ctx, tid)
    assert closed() == []
    assert closed("tab") == ["w9:t1"]
    assert archived(ctx, tid)


@pytest.mark.parametrize("remove", [delete.delete, delete.cancel])
def test_command_run_in_the_tab_of_the_task_keeps_that_tab_open(herdr, monkeypatch, remove):
    ctx, start, closed = herdr
    tid = start()
    monkeypatch.setenv("HERDR_WORKSPACE_ID", "w9")
    monkeypatch.setenv("HERDR_TAB_ID", "w9:t1")
    with pytest.raises(delete.RemovalIncomplete, match="workspace w9 .* this command runs in it"):
        remove(ctx, tid)
    assert closed() == []
    assert closed("tab") == []
    assert archived(ctx, tid)


def test_paused_task_whose_agent_still_runs_closes_the_workspace(herdr, monkeypatch):
    ctx, start, closed = herdr
    tid = start()
    monkeypatch.setenv("FAKE_HERDR_CLOSE_FAILS", "1")
    session.pause(ctx, tid)
    monkeypatch.delenv("FAKE_HERDR_CLOSE_FAILS")
    before = len(closed())
    delete.delete(ctx, tid)
    assert closed()[before:] == ["w9"]
    assert archived(ctx, tid)


def test_paused_task_with_an_agent_of_another_name_keeps_the_workspace(herdr, monkeypatch):
    ctx, start, closed = herdr
    tid = start()
    pause_with_workspace_left_open(ctx, tid, monkeypatch)
    monkeypatch.setenv("FAKE_HERDR_OTHER_TAB_STATUS", "working")
    with pytest.raises(delete.RemovalIncomplete, match="workspace w9 .* another agent"):
        delete.delete(ctx, tid)
    assert closed() == []
    assert archived(ctx, tid)


@pytest.mark.parametrize("failure", HERDR_FAILURES)
def test_failure_with_a_saved_terminal_changes_nothing(herdr, monkeypatch, failure):
    ctx, start, _ = herdr
    tid = start()
    before = state.load(ctx, tid)
    monkeypatch.setenv(*failure)
    with pytest.raises(delete.FactoryError, match="nothing was changed"):
        delete.delete(ctx, tid)
    assert state.load(ctx, tid) == before
    assert os.path.isdir(before["worktree"])


@pytest.mark.parametrize("failure", HERDR_FAILURES)
def test_failure_without_a_saved_terminal_continues(herdr, monkeypatch, failure):
    ctx, start, _ = herdr
    tid = start()
    worktree = state.load(ctx, tid)["worktree"]
    pause_with_workspace_left_open(ctx, tid, monkeypatch)
    monkeypatch.setenv(*failure)
    with pytest.raises(delete.RemovalIncomplete, match="workspace of the task was possibly left open"):
        delete.delete(ctx, tid)
    assert archived(ctx, tid)
    assert not os.path.exists(worktree)


def test_main_repository_workspace_stays_open(herdr, monkeypatch):
    ctx, start, closed = herdr
    monkeypatch.setenv("FAKE_HERDR_EXISTING_WS", "1")
    tid = start()
    delete.delete(ctx, tid)
    assert closed() == ["w9"]
