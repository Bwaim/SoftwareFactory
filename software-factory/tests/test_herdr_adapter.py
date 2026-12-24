import json
import os
import stat

import pytest

from conftest import SF
from factory import repo
from factory.adapters import herdr
from factory.adapters.base import AdapterError
from factory.adapters.herdr import HerdrAdapter


@pytest.fixture
def herdr_env(tmp_path, monkeypatch, origin_repo):
    bindir = tmp_path / "bin"
    bindir.mkdir()
    exe = bindir / "herdr"
    exe.write_text(f"#!/bin/sh\nexec python3 {SF / 'tests' / 'fake_herdr.py'} \"$@\"\n")
    exe.chmod(exe.stat().st_mode | stat.S_IEXEC)
    log = tmp_path / "herdr.log"
    monkeypatch.setenv("PATH", f"{bindir}:{os.environ['PATH']}")
    monkeypatch.setenv("FAKE_HERDR_LOG", str(log))
    monkeypatch.setenv("FAKE_HERDR_MAIN", str(origin_repo))
    monkeypatch.setenv("HERDR_ENV", "1")
    adapter = HerdrAdapter(repo.load_ctx(cwd=origin_repo))
    return adapter, lambda: [json.loads(line) for line in log.read_text().splitlines()]


def closed(calls):
    return [c[2] for c in calls if c[:2] == ["workspace", "close"]]


def test_start_in_worktree(herdr_env, origin_repo):
    adapter, calls = herdr_env
    prompt = 'Run `factory next`. Say "hi" $HOME'
    handle = adapter.start_session("t1", origin_repo / "wt", prompt, ["--name", "t1", "--settings", "/a b/c.json"])
    assert handle == {"agent": "t1", "workspace": "w9", "tab": "w9:t1"}
    c = [call for call in calls() if call[:2] not in (["workspace", "list"], ["agent", "get"])]
    assert c[0][:2] == ["worktree", "open"] and "--no-focus" in c[0] and "--trust-repository" not in c[0]
    assert c[1][:3] == ["agent", "start", "t1"] and c[1][c[1].index("--pane") + 1] == "w9:p1"
    assert c[1][c[1].index("--") + 1:] == ["--name", "t1", "--settings", "/a b/c.json"]
    assert c[2] == ["agent", "prompt", "t1", prompt]


def test_extra_workspace_recorded_and_closed(herdr_env, origin_repo, monkeypatch):
    adapter, calls = herdr_env
    monkeypatch.setenv("FAKE_HERDR_EXTRA_WS", "1")
    handle = adapter.start_session("t1", origin_repo / "wt", "p", [])
    assert handle == {"agent": "t1", "workspace": "w9", "tab": "w9:t1", "extra_workspaces": ["w8"]}
    adapter.close(handle)
    assert closed(calls()) == ["w9", "w8"]


def test_extra_workspace_with_live_agent_left_open(herdr_env, origin_repo, monkeypatch):
    adapter, calls = herdr_env
    monkeypatch.setenv("FAKE_HERDR_EXTRA_WS", "1")
    monkeypatch.setenv("FAKE_HERDR_W8_STATUS", "idle")
    handle = adapter.start_session("t1", origin_repo / "wt", "p", [])
    adapter.close(handle)
    assert closed(calls()) == ["w9"]


def test_workspace_with_other_tab_only_our_tab_closed(herdr_env, origin_repo, monkeypatch):
    adapter, calls = herdr_env
    handle = adapter.start_session("t1", origin_repo / "wt", "p", [])
    monkeypatch.setenv("FAKE_HERDR_OTHER_TAB", "1")
    adapter.close(handle)
    assert closed(calls()) == []
    assert calls()[-1] == ["tab", "close", "w9:t1"]


def test_already_open_worktree_workspace_not_owned(herdr_env, origin_repo, monkeypatch):
    adapter, calls = herdr_env
    monkeypatch.setenv("FAKE_HERDR_ALREADY_OPEN", "1")
    handle = adapter.start_session("t1", origin_repo / "wt", "p", [])
    assert handle == {"agent": "t1", "tab": "w9:t2"}
    tab_create = next(c for c in calls() if c[:2] == ["tab", "create"])
    assert tab_create[tab_create.index("--workspace") + 1] == "w9"
    assert tab_create[tab_create.index("--cwd") + 1] == str(origin_repo / "wt")
    agent_start = next(c for c in calls() if c[:2] == ["agent", "start"])
    assert agent_start[agent_start.index("--pane") + 1] == "w9:p2"
    adapter.close(handle)
    assert closed(calls()) == []
    assert calls()[-1] == ["tab", "close", "w9:t2"]


def test_exception_after_open_closes_what_was_opened(herdr_env, origin_repo, monkeypatch):
    adapter, calls = herdr_env

    def boom(before, handle):
        raise RuntimeError("boom")

    monkeypatch.setattr(adapter, "find_extra_workspaces", boom)
    with pytest.raises(AdapterError, match="boom"):
        adapter.start_session("t1", origin_repo / "wt", "p", [])
    assert closed(calls()) == ["w9"]


def test_preexisting_workspace_never_closed(herdr_env, origin_repo, monkeypatch):
    adapter, calls = herdr_env
    monkeypatch.setenv("FAKE_HERDR_EXISTING_WS", "1")
    handle = adapter.start_session("t1", origin_repo / "wt", "p", [])
    assert "extra_workspaces" not in handle
    adapter.close(handle)
    assert closed(calls()) == ["w9"]


def test_trust_dialog_reported_and_cleaned(herdr_env, origin_repo, monkeypatch):
    adapter, calls = herdr_env
    monkeypatch.setenv("FAKE_HERDR_MODE", "trust")
    with pytest.raises(AdapterError, match="trust the folder .*wt.*Open Claude once in the main repository"):
        adapter.start_session("t3", origin_repo / "wt", "p", [])
    assert closed(calls()) == ["w9"]


def start_calls(calls):
    return [c for c in calls if c[:2] == ["agent", "start"]]


@pytest.mark.parametrize("stream", ["stdout", "stderr"])
def test_start_retried_until_the_shell_is_ready(herdr_env, origin_repo, monkeypatch, stream):
    adapter, calls = herdr_env
    monkeypatch.setattr(herdr, "SHELL_RETRY_PAUSE_SECONDS", 0.01)
    monkeypatch.setenv("FAKE_HERDR_BUSY_STARTS", "2")
    monkeypatch.setenv("FAKE_HERDR_BUSY_STREAM", stream)
    handle = adapter.start_session("t1", origin_repo / "wt", "p", [])
    assert handle == {"agent": "t1", "workspace": "w9", "tab": "w9:t1"}
    assert len(start_calls(calls())) == 3
    assert calls()[-1] == ["agent", "prompt", "t1", "p"]


def test_start_fails_when_the_shell_stays_busy(herdr_env, origin_repo, monkeypatch):
    adapter, calls = herdr_env
    monkeypatch.setattr(herdr, "SHELL_READY_LIMIT_SECONDS", 1)
    monkeypatch.setattr(herdr, "SHELL_RETRY_PAUSE_SECONDS", 0.01)
    monkeypatch.setenv("FAKE_HERDR_BUSY_STARTS", "50")
    monkeypatch.setenv("FAKE_HERDR_OTHER_TAB", "1")
    with pytest.raises(AdapterError) as error:
        adapter.start_session("t1", origin_repo / "wt", "p", [])
    assert str(error.value) == (
        "The shell in the new Herdr tab was not ready after 1 seconds. "
        "Check that your shell startup files do not wait for input or run a slow command, then launch again."
    )
    assert 1 < len(start_calls(calls())) < 50
    assert calls()[-1] == ["tab", "close", "w9:t1"]


def test_start_not_retried_after_another_error(herdr_env, origin_repo, monkeypatch):
    adapter, calls = herdr_env
    monkeypatch.setenv("FAKE_HERDR_MODE", "trust")
    monkeypatch.setenv("FAKE_HERDR_SCREEN", "ready")
    with pytest.raises(AdapterError, match="herdr agent start failed: .*agent_not_ready"):
        adapter.start_session("t1", origin_repo / "wt", "p", [])
    assert len(start_calls(calls())) == 1


def test_state_gone(herdr_env, monkeypatch):
    adapter, _ = herdr_env
    monkeypatch.setenv("FAKE_HERDR_PRESENT", "1")
    assert adapter.state({"agent": "t1", "tab": "w9:t1"}) == "idle"
    monkeypatch.setenv("FAKE_HERDR_MODE", "gone")
    assert adapter.state({"agent": "t1", "tab": "w9:t1"}) == "gone"


def test_check_outside_herdr_when_herdr_runs(herdr_env, monkeypatch):
    adapter, calls = herdr_env
    monkeypatch.delenv("HERDR_ENV")
    assert adapter.check() == (True, "Herdr is available.")
    assert calls() == [["workspace", "list"]]


def test_check_outside_herdr_when_herdr_is_not_running(herdr_env, monkeypatch):
    adapter, _ = herdr_env
    monkeypatch.setenv("HERDR_ENV", "0")
    monkeypatch.setenv("FAKE_HERDR_LIST_FAILS", "1")
    assert adapter.check() == (False, "Herdr is not running. Open Herdr, then try again.")


def test_check_inside_herdr_pane_skips_the_call(herdr_env, tmp_path):
    adapter, _ = herdr_env
    assert adapter.check() == (True, "Herdr is available.")
    assert not (tmp_path / "herdr.log").exists()


def test_check_herdr_missing(herdr_env, monkeypatch):
    adapter, _ = herdr_env
    monkeypatch.setenv("PATH", "/nonexistent")
    ok, message = adapter.check()
    assert not ok and message == "The `herdr` command is not installed. Install Herdr from https://herdr.dev."


@pytest.mark.parametrize("output", ["not json", "{}", '{"result": {}}'])
def test_unreadable_tab_list_closes_only_our_tab(herdr_env, origin_repo, monkeypatch, output):
    adapter, calls = herdr_env
    handle = adapter.start_session("t1", origin_repo / "wt", "p", [])
    monkeypatch.setenv("FAKE_HERDR_TAB_LIST_OUTPUT", output)
    adapter.close(handle)
    assert closed(calls()) == []
    assert calls()[-1] == ["tab", "close", "w9:t1"]


def test_missing_key_after_open_still_cleans_up(herdr_env, origin_repo, monkeypatch):
    adapter, calls = herdr_env
    monkeypatch.setenv("FAKE_HERDR_NO_TAB_ID", "1")
    with pytest.raises(AdapterError):
        adapter.start_session("t1", origin_repo / "wt", "p", [])
    assert closed(calls()) == ["w9"]


def test_taken_agent_name_refused_and_untouched(herdr_env, origin_repo, monkeypatch):
    adapter, calls = herdr_env
    monkeypatch.setenv("FAKE_HERDR_TAKEN", "t1")
    with pytest.raises(AdapterError, match="A Herdr agent named t1 already exists. Close it or launch with another --id."):
        adapter.start_session("t1", origin_repo / "wt", "p", [])
    verbs = [c[:2] for c in calls()]
    assert ["agent", "start"] not in verbs
    assert not any(c[:2] in (["agent", "send-keys"], ["workspace", "close"], ["tab", "close"]) for c in calls())


def test_failed_start_does_not_send_keys_to_agent(herdr_env, origin_repo, monkeypatch):
    adapter, calls = herdr_env
    monkeypatch.setenv("FAKE_HERDR_MODE", "trust")
    with pytest.raises(AdapterError):
        adapter.start_session("t3", origin_repo / "wt", "p", [])
    assert not any(c[:2] == ["agent", "send-keys"] for c in calls())


def test_actions_refused_when_agent_in_other_tab(herdr_env, monkeypatch):
    adapter, calls = herdr_env
    monkeypatch.setenv("FAKE_HERDR_PRESENT", "1")
    monkeypatch.setenv("FAKE_HERDR_AGENT_TAB", "w3:t4")
    handle = {"agent": "t1", "tab": "w9:t1"}
    for action in (
        lambda: adapter.send_prompt(handle, "hi"),
        lambda: adapter.focus(handle),
        lambda: adapter.wait_idle(handle, 5),
    ):
        with pytest.raises(AdapterError, match="does not belong"):
            action()
    adapter.stop_agent(handle)
    assert not any(c[:2] in (["agent", "prompt"], ["agent", "focus"], ["agent", "wait"], ["agent", "send-keys"]) for c in calls())


def test_state_gone_when_agent_in_other_tab(herdr_env, monkeypatch):
    adapter, _ = herdr_env
    monkeypatch.setenv("FAKE_HERDR_PRESENT", "1")
    monkeypatch.setenv("FAKE_HERDR_AGENT_TAB", "w3:t4")
    assert adapter.state({"agent": "t1", "tab": "w9:t1"}) == "gone"


def test_actions_allowed_in_own_tab_or_workspace(herdr_env, monkeypatch):
    adapter, calls = herdr_env
    monkeypatch.setenv("FAKE_HERDR_PRESENT", "1")
    adapter.send_prompt({"agent": "t1", "tab": "w9:t1"}, "hi")
    monkeypatch.setenv("FAKE_HERDR_AGENT_TAB", "w9:t4")
    adapter.focus({"agent": "t1", "tab": "w9:t1", "workspace": "w9"})
    assert ["agent", "prompt", "t1", "hi"] in calls() and ["agent", "focus", "t1"] in calls()


def test_herdr_focused_reads_agent_get(herdr_env, monkeypatch):
    adapter, calls = herdr_env
    monkeypatch.setenv("FAKE_HERDR_PRESENT", "1")
    handle = {"agent": "t1", "tab": "w9:t1"}
    assert "focused" in adapter.capabilities()
    assert adapter.focused(handle) is False
    monkeypatch.setenv("FAKE_HERDR_FOCUSED", "1")
    assert adapter.focused(handle) is True
    assert ["agent", "get", "t1"] in calls()


def test_herdr_focused_refused_when_agent_in_other_tab(herdr_env, monkeypatch):
    adapter, _ = herdr_env
    monkeypatch.setenv("FAKE_HERDR_PRESENT", "1")
    monkeypatch.setenv("FAKE_HERDR_FOCUSED", "1")
    monkeypatch.setenv("FAKE_HERDR_AGENT_TAB", "w3:t4")
    with pytest.raises(AdapterError, match="does not belong"):
        adapter.focused({"agent": "t1", "tab": "w9:t1"})


def test_close_fails_when_tab_stays(herdr_env, origin_repo, monkeypatch):
    adapter, calls = herdr_env
    handle = adapter.start_session("t1", origin_repo / "wt", "p", [])
    monkeypatch.setenv("FAKE_HERDR_CLOSE_FAILS", "1")
    with pytest.raises(AdapterError):
        adapter.close(handle)


def test_close_of_gone_tab_is_success(herdr_env, origin_repo, monkeypatch):
    adapter, calls = herdr_env
    handle = adapter.start_session("t1", origin_repo / "wt", "p", [])
    monkeypatch.setenv("FAKE_HERDR_GONE", "1")
    assert adapter.close(handle) == []


def test_close_fails_when_list_fails(herdr_env, origin_repo, monkeypatch):
    adapter, calls = herdr_env
    handle = adapter.start_session("t1", origin_repo / "wt", "p", [])
    monkeypatch.setenv("FAKE_HERDR_LIST_FAILS", "1")
    with pytest.raises(AdapterError):
        adapter.close(handle)


def recorded(origin_repo):
    path = origin_repo / ".factory" / "herdr-workspaces.json"
    return json.loads(path.read_text()) if path.exists() else []


@pytest.mark.parametrize("signal", ["FAKE_HERDR_LINKED_WS", "FAKE_HERDR_GROUP_CLOSE"])
def test_close_first_task_while_others_run_has_no_problem(herdr_env, origin_repo, monkeypatch, signal):
    adapter, calls = herdr_env
    monkeypatch.setenv("FAKE_HERDR_EXTRA_WS", "1")
    handle = adapter.start_session("t1", origin_repo / "wt", "p", [])
    assert recorded(origin_repo) == ["w8"]
    monkeypatch.setenv(signal, "1")
    assert adapter.close(handle) == []
    assert recorded(origin_repo) == ["w8"]
    assert not any("--group" in c for c in calls())


def test_close_last_task_closes_main_workspace(herdr_env, origin_repo, monkeypatch):
    adapter, calls = herdr_env
    monkeypatch.setenv("FAKE_HERDR_EXTRA_WS", "1")
    first = adapter.start_session("t1", origin_repo / "wt", "p", [])
    monkeypatch.setenv("FAKE_HERDR_LINKED_WS", "1")
    assert adapter.close(first) == []
    assert "w8" not in closed(calls())
    monkeypatch.delenv("FAKE_HERDR_LINKED_WS")
    assert adapter.close({"agent": "t2", "tab": "w9:t2"}) == []
    assert ["workspace", "close", "w8"] in calls()
    assert not any("--group" in c for c in calls())
    assert recorded(origin_repo) == []


def test_existing_main_workspace_is_never_closed(herdr_env, origin_repo, monkeypatch):
    adapter, calls = herdr_env
    monkeypatch.setenv("FAKE_HERDR_EXISTING_WS", "1")
    handle = adapter.start_session("t1", origin_repo / "wt", "p", [])
    assert adapter.close(handle) == []
    assert "w5" not in closed(calls())
    assert "w5" not in recorded(origin_repo)


def test_herdr_attach_command_attaches_to_the_agent(herdr_env, monkeypatch):
    adapter, _ = herdr_env
    monkeypatch.setenv("FAKE_HERDR_PRESENT", "1")
    assert "attach" in adapter.capabilities()
    assert adapter.attach_command({"agent": "t1", "tab": "w9:t1"}) == ["herdr", "agent", "attach", "t1"]


def test_herdr_attach_refused_when_agent_in_other_tab(herdr_env, monkeypatch):
    adapter, _ = herdr_env
    monkeypatch.setenv("FAKE_HERDR_PRESENT", "1")
    monkeypatch.setenv("FAKE_HERDR_AGENT_TAB", "w3:t4")
    with pytest.raises(AdapterError, match="does not belong"):
        adapter.attach_command({"agent": "t1", "tab": "w9:t1"})


def test_folder_task_tab_in_main_workspace(herdr_env, origin_repo, monkeypatch):
    adapter, calls = herdr_env
    monkeypatch.setenv("FAKE_HERDR_EXISTING_WS", "1")
    handle = adapter.start_session("t1", origin_repo, "p", [])
    assert handle == {"agent": "t1", "tab": "w5:t2"}
    assert not [c for c in calls() if c[:2] == ["worktree", "open"]]
    tab_create = next(c for c in calls() if c[:2] == ["tab", "create"])
    assert tab_create[tab_create.index("--workspace") + 1] == "w5"
    assert tab_create[tab_create.index("--cwd") + 1] == str(origin_repo)


def test_folder_task_closes_only_tab(herdr_env, origin_repo, monkeypatch):
    adapter, calls = herdr_env
    monkeypatch.setenv("FAKE_HERDR_EXISTING_WS", "1")
    handle = adapter.start_session("t1", origin_repo, "p", [])
    adapter.close(handle)
    assert calls()[-1] == ["tab", "close", "w5:t2"]
    assert closed(calls()) == []


def test_folder_task_plain_creates_workspace(herdr_env, plain):
    _, calls = herdr_env
    adapter = HerdrAdapter(repo.load_ctx(cwd=plain))
    handle = adapter.start_session("t1", plain, "p", [])
    assert handle == {"agent": "t1", "workspace": "w7", "tab": "w7:t1"}
    create = next(c for c in calls() if c[:2] == ["workspace", "create"])
    assert create[create.index("--cwd") + 1] == str(plain)
    assert "--no-focus" in create
    assert not [c for c in calls() if c[:2] in (["worktree", "open"], ["tab", "create"])]


def test_folder_task_git_without_main_workspace_shares_new_workspace(herdr_env, origin_repo):
    adapter, calls = herdr_env
    handle = adapter.start_session("t1", origin_repo, "p", [])
    assert handle == {"agent": "t1", "tab": "w7:t1", "extra_workspaces": ["w7"]}
    assert json.loads(adapter.shared_record().read_text()) == ["w7"]
    adapter.close(handle)
    assert ["tab", "close", "w7:t1"] in calls()
    assert closed(calls()) == []


def test_folder_task_plain_closes_its_workspace(herdr_env, plain):
    _, calls = herdr_env
    adapter = HerdrAdapter(repo.load_ctx(cwd=plain))
    adapter.close(adapter.start_session("t1", plain, "p", []))
    assert closed(calls()) == ["w7"]


def test_notify_on_macos_goes_to_notification_center(herdr_env, monkeypatch):
    adapter, _ = herdr_env
    shown = []
    monkeypatch.setattr("factory.adapters.herdr.sys.platform", "darwin")
    monkeypatch.setattr("factory.adapters.herdr.notifier.show", shown.append)
    monkeypatch.setattr("factory.adapters.herdr.run", lambda *a, **k: pytest.fail("herdr was called"))
    adapter.notify('Task "t1" is blocked')
    assert shown == ['Task "t1" is blocked']


def test_notify_elsewhere_uses_the_herdr_toast(herdr_env, monkeypatch):
    adapter, calls = herdr_env
    monkeypatch.setattr("factory.adapters.herdr.sys.platform", "linux")
    adapter.notify("hi")
    assert ["notification", "show", "CAPTN Factory", "--body", "hi", "--sound", "request"] in calls()
