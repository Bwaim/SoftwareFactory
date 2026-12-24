import json

import pytest

from factory import repo
from factory.adapters import herdr as herdr_module
from factory.adapters.base import AdapterError
from factory.adapters.herdr import HerdrAdapter

TRUST_SCREEN = "Quick safety check: Is this a project you created or one you trust?\n Yes, I trust this folder"


@pytest.fixture
def adapter(herdr, origin_repo):
    return HerdrAdapter(repo.load_ctx(cwd=origin_repo))


def fail_every_close(herdr):
    for command in ("tab close", "workspace close"):
        herdr.answer(command, error="close_failed")


def show_trust_dialog(herdr):
    herdr.answer("agent start", error="agent_not_ready")
    herdr.answer("agent read", stdout=TRUST_SCREEN)


def start_agent_in_tab(herdr, tab_id, **fields):
    herdr.add_workspace(tab_id.split(":")[0], tabs=[{"tab_id": tab_id}])
    herdr.add_agent("t1", tab_id, **fields)


def test_start_in_worktree(adapter, herdr, origin_repo):
    herdr.add_workspace("w5", checkout=origin_repo)
    prompt = 'Run `factory next`. Say "hi" $HOME'
    handle = adapter.start_session("t1", origin_repo / "wt", prompt, ["--name", "t1", "--settings", "/a b/c.json"])
    assert handle == {"agent": "t1", "workspace": "w9", "tab": "w9:t1"}
    c = [call for call in herdr.calls() if call[:2] not in (["workspace", "list"], ["agent", "get"])]
    assert c[0][:2] == ["worktree", "open"] and "--no-focus" in c[0] and "--trust-repository" not in c[0]
    assert c[1][:3] == ["agent", "start", "t1"] and c[1][c[1].index("--pane") + 1] == "w9:p1"
    assert c[1][c[1].index("--") + 1:] == ["--name", "t1", "--settings", "/a b/c.json"]
    assert c[2] == ["agent", "prompt", "t1", prompt]


def test_extra_workspace_recorded_and_closed(adapter, herdr, origin_repo):
    handle = adapter.start_session("t1", origin_repo / "wt", "p", [])
    assert handle == {"agent": "t1", "workspace": "w9", "tab": "w9:t1", "extra_workspaces": ["w8"]}
    adapter.close(handle)
    assert herdr.closed() == ["w9", "w8"]


def test_extra_workspace_with_live_agent_left_open(adapter, herdr, origin_repo):
    handle = adapter.start_session("t1", origin_repo / "wt", "p", [])
    herdr.add_agent("other", "w8:t1")
    adapter.close(handle)
    assert herdr.closed() == ["w9"]


def test_workspace_with_other_tab_only_our_tab_closed(adapter, herdr, origin_repo):
    herdr.add_workspace("w5", checkout=origin_repo)
    handle = adapter.start_session("t1", origin_repo / "wt", "p", [])
    herdr.add_tab("w9", "w9:t9")
    adapter.close(handle)
    assert herdr.closed() == []
    assert herdr.calls()[-1] == ["tab", "close", "w9:t1"]


def test_already_open_worktree_workspace_not_owned(adapter, herdr, origin_repo):
    herdr.add_workspace("w9", checkout=origin_repo / "wt", linked_to=origin_repo)
    handle = adapter.start_session("t1", origin_repo / "wt", "p", [])
    assert handle == {"agent": "t1", "tab": "w9:t2"}
    tab_create = next(c for c in herdr.calls() if c[:2] == ["tab", "create"])
    assert tab_create[tab_create.index("--workspace") + 1] == "w9"
    assert tab_create[tab_create.index("--cwd") + 1] == str(origin_repo / "wt")
    agent_start = next(c for c in herdr.calls() if c[:2] == ["agent", "start"])
    assert agent_start[agent_start.index("--pane") + 1] == "w9:p2"
    adapter.close(handle)
    assert herdr.closed() == []
    assert herdr.calls()[-1] == ["tab", "close", "w9:t2"]


def test_exception_after_open_closes_what_was_opened(adapter, herdr, origin_repo, monkeypatch):

    def boom(before, handle):
        raise RuntimeError("boom")

    monkeypatch.setattr(adapter, "find_extra_workspaces", boom)
    with pytest.raises(AdapterError, match="boom"):
        adapter.start_session("t1", origin_repo / "wt", "p", [])
    assert herdr.closed() == ["w9"]


def test_preexisting_workspace_never_closed(adapter, herdr, origin_repo):
    herdr.add_workspace("w5", checkout=origin_repo)
    handle = adapter.start_session("t1", origin_repo / "wt", "p", [])
    assert "extra_workspaces" not in handle
    adapter.close(handle)
    assert herdr.closed() == ["w9"]


def test_trust_dialog_reported_and_cleaned(adapter, herdr, origin_repo):
    herdr.add_workspace("w5", checkout=origin_repo)
    show_trust_dialog(herdr)
    with pytest.raises(AdapterError, match="trust the folder .*wt.*Open Claude once in the main repository"):
        adapter.start_session("t3", origin_repo / "wt", "p", [])
    assert herdr.closed() == ["w9"]


def start_calls(calls):
    return [c for c in calls if c[:2] == ["agent", "start"]]


@pytest.mark.parametrize("stream", ["stdout", "stderr"])
def test_start_retried_until_the_shell_is_ready(adapter, herdr, origin_repo, monkeypatch, stream):
    herdr.add_workspace("w5", checkout=origin_repo)
    monkeypatch.setattr(herdr_module, "SHELL_RETRY_PAUSE_SECONDS", 0.01)
    busy = json.dumps({"error": {"code": "agent_pane_busy"}})
    herdr.answer("agent start", **{stream: busy}, exit_code=1, times=2)
    handle = adapter.start_session("t1", origin_repo / "wt", "p", [])
    assert handle == {"agent": "t1", "workspace": "w9", "tab": "w9:t1"}
    assert len(start_calls(herdr.calls())) == 3
    assert herdr.calls()[-1] == ["agent", "prompt", "t1", "p"]


def test_start_fails_when_the_shell_stays_busy(adapter, herdr, origin_repo, monkeypatch):
    herdr.add_workspace("w5", checkout=origin_repo)
    monkeypatch.setattr(herdr_module, "SHELL_READY_LIMIT_SECONDS", 1)
    monkeypatch.setattr(herdr_module, "SHELL_RETRY_PAUSE_SECONDS", 0.01)
    herdr.answer("agent start", error="agent_pane_busy", times=50)
    two_tabs = {"result": {"tabs": [{"tab_id": "w9:t1"}, {"tab_id": "w9:t9"}]}}
    herdr.answer("tab list", stdout=json.dumps(two_tabs))
    with pytest.raises(AdapterError) as error:
        adapter.start_session("t1", origin_repo / "wt", "p", [])
    assert str(error.value) == (
        "The shell in the new Herdr tab was not ready after 1 seconds. "
        "Check that your shell startup files do not wait for input or run a slow command, then launch again."
    )
    assert 1 < len(start_calls(herdr.calls())) < 50
    assert herdr.calls()[-1] == ["tab", "close", "w9:t1"]


def test_start_not_retried_after_another_error(adapter, herdr, origin_repo):
    herdr.answer("agent start", error="agent_not_ready")
    with pytest.raises(AdapterError, match="herdr agent start failed: .*agent_not_ready"):
        adapter.start_session("t1", origin_repo / "wt", "p", [])
    assert len(start_calls(herdr.calls())) == 1


def test_state_gone(adapter, herdr):
    start_agent_in_tab(herdr, "w9:t1")
    assert adapter.state({"agent": "t1", "tab": "w9:t1"}) == "idle"
    herdr.remove_workspace("w9")
    assert adapter.state({"agent": "t1", "tab": "w9:t1"}) == "gone"


def test_check_outside_herdr_when_herdr_runs(adapter, herdr, monkeypatch):
    monkeypatch.delenv("HERDR_ENV")
    assert adapter.check() == (True, "Herdr is available.")
    assert herdr.calls() == [["workspace", "list"]]


def test_check_outside_herdr_when_herdr_is_not_running(adapter, herdr, monkeypatch):
    monkeypatch.setenv("HERDR_ENV", "0")
    herdr.answer("workspace list", exit_code=1)
    assert adapter.check() == (False, "Herdr is not running. Open Herdr, then try again.")


def test_check_inside_herdr_pane_skips_the_call(adapter, herdr):
    assert adapter.check() == (True, "Herdr is available.")
    assert herdr.calls() == []


def test_check_herdr_missing(adapter, herdr, monkeypatch):
    monkeypatch.setenv("PATH", "/nonexistent")
    ok, message = adapter.check()
    assert not ok and message == "The `herdr` command is not installed. Install Herdr from https://herdr.dev."


@pytest.mark.parametrize("output", ["not json", "{}", '{"result": {}}'])
def test_unreadable_tab_list_closes_only_our_tab(adapter, herdr, origin_repo, output):
    herdr.add_workspace("w5", checkout=origin_repo)
    handle = adapter.start_session("t1", origin_repo / "wt", "p", [])
    herdr.answer("tab list", stdout=output)
    adapter.close(handle)
    assert herdr.closed() == []
    assert herdr.calls()[-1] == ["tab", "close", "w9:t1"]


def test_missing_key_after_open_still_cleans_up(adapter, herdr, origin_repo):
    herdr.add_workspace("w9", checkout=origin_repo / "wt", linked_to=origin_repo)
    without_tab_id = {"result": {"root_pane": {"pane_id": "w9:p1", "workspace_id": "w9"}}}
    herdr.answer("worktree open", stdout=json.dumps(without_tab_id))
    with pytest.raises(AdapterError):
        adapter.start_session("t1", origin_repo / "wt", "p", [])
    assert herdr.closed() == ["w9"]


def test_taken_agent_name_refused_and_untouched(adapter, herdr, origin_repo):
    herdr.add_agent("t1", "w1:t1")
    with pytest.raises(AdapterError, match="A Herdr agent named t1 already exists. Close it or launch with another --id."):
        adapter.start_session("t1", origin_repo / "wt", "p", [])
    verbs = [c[:2] for c in herdr.calls()]
    assert ["agent", "start"] not in verbs
    assert not any(c[:2] in (["agent", "send-keys"], ["workspace", "close"], ["tab", "close"]) for c in herdr.calls())


def test_failed_start_does_not_send_keys_to_agent(adapter, herdr, origin_repo):
    show_trust_dialog(herdr)
    with pytest.raises(AdapterError):
        adapter.start_session("t3", origin_repo / "wt", "p", [])
    assert not any(c[:2] == ["agent", "send-keys"] for c in herdr.calls())


def test_actions_refused_when_agent_in_other_tab(adapter, herdr):
    start_agent_in_tab(herdr, "w3:t4")
    handle = {"agent": "t1", "tab": "w9:t1"}
    for action in (
        lambda: adapter.send_prompt(handle, "hi"),
        lambda: adapter.focus(handle),
        lambda: adapter.wait_idle(handle, 5),
    ):
        with pytest.raises(AdapterError, match="does not belong"):
            action()
    adapter.stop_agent(handle)
    assert not any(c[:2] in (["agent", "prompt"], ["agent", "focus"], ["agent", "wait"], ["agent", "send-keys"]) for c in herdr.calls())


def test_state_gone_when_agent_in_other_tab(adapter, herdr):
    start_agent_in_tab(herdr, "w3:t4")
    assert adapter.state({"agent": "t1", "tab": "w9:t1"}) == "gone"


def test_actions_allowed_in_own_tab_or_workspace(adapter, herdr):
    start_agent_in_tab(herdr, "w9:t1")
    adapter.send_prompt({"agent": "t1", "tab": "w9:t1"}, "hi")
    herdr.add_tab("w9", "w9:t4")
    herdr.add_agent("t1", "w9:t4")
    adapter.focus({"agent": "t1", "tab": "w9:t1", "workspace": "w9"})
    assert ["agent", "prompt", "t1", "hi"] in herdr.calls() and ["agent", "focus", "t1"] in herdr.calls()


def test_herdr_focused_reads_agent_get(adapter, herdr):
    start_agent_in_tab(herdr, "w9:t1")
    handle = {"agent": "t1", "tab": "w9:t1"}
    assert "focused" in adapter.capabilities()
    assert adapter.focused(handle) is False
    herdr.add_agent("t1", "w9:t1", focused=True)
    assert adapter.focused(handle) is True
    assert ["agent", "get", "t1"] in herdr.calls()


def test_herdr_focused_refused_when_agent_in_other_tab(adapter, herdr):
    start_agent_in_tab(herdr, "w3:t4", focused=True)
    with pytest.raises(AdapterError, match="does not belong"):
        adapter.focused({"agent": "t1", "tab": "w9:t1"})


def test_close_fails_when_tab_stays(adapter, herdr, origin_repo):
    handle = adapter.start_session("t1", origin_repo / "wt", "p", [])
    fail_every_close(herdr)
    with pytest.raises(AdapterError):
        adapter.close(handle)


def test_close_of_gone_tab_is_success(adapter, herdr, origin_repo):
    handle = adapter.start_session("t1", origin_repo / "wt", "p", [])
    herdr.remove_workspace("w9")
    assert adapter.close(handle) == []


def test_close_fails_when_list_fails(adapter, herdr, origin_repo):
    handle = adapter.start_session("t1", origin_repo / "wt", "p", [])
    fail_every_close(herdr)
    for command in ("tab list", "workspace list"):
        herdr.answer(command, exit_code=1)
    with pytest.raises(AdapterError):
        adapter.close(handle)


def recorded(origin_repo):
    path = origin_repo / ".factory" / "herdr-workspaces.json"
    return json.loads(path.read_text()) if path.exists() else []


@pytest.mark.parametrize("linked_workspace_is_listed", [True, False])
def test_close_first_task_while_others_run_has_no_problem(adapter, herdr, origin_repo, linked_workspace_is_listed):
    handle = adapter.start_session("t1", origin_repo / "wt", "p", [])
    assert recorded(origin_repo) == ["w8"]
    if linked_workspace_is_listed:
        herdr.add_workspace("w6", checkout="/wt2", linked_to=origin_repo)
    else:
        herdr.answer("workspace close w8", error="workspace_group_close_required")
    assert adapter.close(handle) == []
    assert recorded(origin_repo) == ["w8"]
    assert not any("--group" in c for c in herdr.calls())


def test_close_last_task_closes_main_workspace(adapter, herdr, origin_repo):
    first = adapter.start_session("t1", origin_repo / "wt", "p", [])
    herdr.add_workspace("w6", checkout="/wt2", linked_to=origin_repo)
    assert adapter.close(first) == []
    assert "w8" not in herdr.closed()
    herdr.remove_workspace("w6")
    assert adapter.close({"agent": "t2", "tab": "w9:t2"}) == []
    assert ["workspace", "close", "w8"] in herdr.calls()
    assert not any("--group" in c for c in herdr.calls())
    assert recorded(origin_repo) == []


def test_existing_main_workspace_is_never_closed(adapter, herdr, origin_repo):
    herdr.add_workspace("w5", checkout=origin_repo)
    handle = adapter.start_session("t1", origin_repo / "wt", "p", [])
    assert adapter.close(handle) == []
    assert "w5" not in herdr.closed()
    assert "w5" not in recorded(origin_repo)


def test_herdr_attach_command_attaches_to_the_agent(adapter, herdr):
    start_agent_in_tab(herdr, "w9:t1")
    assert "attach" in adapter.capabilities()
    assert adapter.attach_command({"agent": "t1", "tab": "w9:t1"}) == ["herdr", "agent", "attach", "t1"]


def test_herdr_attach_refused_when_agent_in_other_tab(adapter, herdr):
    start_agent_in_tab(herdr, "w3:t4")
    with pytest.raises(AdapterError, match="does not belong"):
        adapter.attach_command({"agent": "t1", "tab": "w9:t1"})


def test_folder_task_tab_in_main_workspace(adapter, herdr, origin_repo):
    herdr.add_workspace("w5", checkout=origin_repo)
    handle = adapter.start_session("t1", origin_repo, "p", [])
    assert handle == {"agent": "t1", "tab": "w5:t2"}
    assert not [c for c in herdr.calls() if c[:2] == ["worktree", "open"]]
    tab_create = next(c for c in herdr.calls() if c[:2] == ["tab", "create"])
    assert tab_create[tab_create.index("--workspace") + 1] == "w5"
    assert tab_create[tab_create.index("--cwd") + 1] == str(origin_repo)


def test_folder_task_closes_only_tab(adapter, herdr, origin_repo):
    herdr.add_workspace("w5", checkout=origin_repo)
    handle = adapter.start_session("t1", origin_repo, "p", [])
    adapter.close(handle)
    assert herdr.calls()[-1] == ["tab", "close", "w5:t2"]
    assert herdr.closed() == []


def test_folder_task_plain_creates_workspace(adapter, herdr, plain):
    adapter = HerdrAdapter(repo.load_ctx(cwd=plain))
    handle = adapter.start_session("t1", plain, "p", [])
    assert handle == {"agent": "t1", "workspace": "w7", "tab": "w7:t1"}
    create = next(c for c in herdr.calls() if c[:2] == ["workspace", "create"])
    assert create[create.index("--cwd") + 1] == str(plain)
    assert "--no-focus" in create
    assert not [c for c in herdr.calls() if c[:2] in (["worktree", "open"], ["tab", "create"])]


def test_folder_task_git_without_main_workspace_shares_new_workspace(adapter, herdr, origin_repo):
    handle = adapter.start_session("t1", origin_repo, "p", [])
    assert handle == {"agent": "t1", "tab": "w7:t1", "extra_workspaces": ["w7"]}
    assert json.loads(adapter.shared_record().read_text()) == ["w7"]
    adapter.close(handle)
    assert ["tab", "close", "w7:t1"] in herdr.calls()
    assert herdr.closed() == []


def test_folder_task_plain_closes_its_workspace(adapter, herdr, plain):
    adapter = HerdrAdapter(repo.load_ctx(cwd=plain))
    adapter.close(adapter.start_session("t1", plain, "p", []))
    assert herdr.closed() == ["w7"]


def test_notify_on_macos_goes_to_notification_center(adapter, herdr, monkeypatch):
    shown = []
    monkeypatch.setattr("factory.adapters.herdr.sys.platform", "darwin")
    monkeypatch.setattr("factory.adapters.herdr.notifier.show", shown.append)
    monkeypatch.setattr("factory.adapters.herdr.run", lambda *a, **k: pytest.fail("herdr was called"))
    adapter.notify('Task "t1" is blocked')
    assert shown == ['Task "t1" is blocked']


def test_notify_elsewhere_uses_the_herdr_toast(adapter, herdr, monkeypatch):
    monkeypatch.setattr("factory.adapters.herdr.sys.platform", "linux")
    adapter.notify("hi")
    assert ["notification", "show", "CAPTN Factory", "--body", "hi", "--sound", "request"] in herdr.calls()
