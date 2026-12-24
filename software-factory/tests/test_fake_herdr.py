import json
import subprocess

import pytest


def run(*args):
    return subprocess.run(["herdr", *map(str, args)], capture_output=True, text=True)


def result(*args):
    r = run(*args)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)["result"]


def error_code(*args):
    r = run(*args)
    assert r.returncode == 1
    return json.loads(r.stderr)["error"]["code"]


def workspaces():
    return {w["workspace_id"]: w.get("worktree") for w in result("workspace", "list")["workspaces"]}


def tabs(workspace_id):
    return {t["tab_id"]: t["agent_status"] for t in result("tab", "list", "--workspace", workspace_id)["tabs"]}


def open_worktree(repo, path):
    return result("worktree", "open", "--cwd", repo, "--path", path, "--label", "t1", "--no-focus")


def test_described_workspaces_and_tabs_are_listed(herdr, tmp_path):
    herdr.add_workspace("w5", checkout=tmp_path, tabs=[{"tab_id": "w5:t1", "agent_status": "idle"}])
    herdr.add_tab("w5", "w5:t9")
    assert workspaces()["w5"] == {"checkout_path": str(tmp_path), "is_linked_worktree": False, "repo_root": str(tmp_path)}
    assert tabs("w5") == {"w5:t1": "idle", "w5:t9": "unknown"}


def test_calls_are_recorded(herdr):
    assert herdr.calls() == []
    run("tab", "close", "w1:t1")
    run("workspace", "close", "w1")
    assert herdr.calls() == [["tab", "close", "w1:t1"], ["workspace", "close", "w1"]]
    assert herdr.closed("tab") == ["w1:t1"] and herdr.closed() == ["w1"]


def test_worktree_open_also_opens_the_main_workspace(herdr, tmp_path):
    repo, worktree = tmp_path / "repo", tmp_path / "wt"
    assert open_worktree(repo, worktree)["root_pane"] == {"pane_id": "w9:p1", "workspace_id": "w9", "tab_id": "w9:t1"}
    assert workspaces() == {
        "w1": None,
        "w8": {"checkout_path": str(repo), "is_linked_worktree": False, "repo_root": str(repo)},
        "w9": {"checkout_path": str(worktree), "is_linked_worktree": True, "repo_root": str(repo)},
    }


def test_worktree_open_keeps_the_open_main_workspace(herdr, tmp_path):
    herdr.add_workspace("w5", checkout=tmp_path)
    open_worktree(tmp_path, tmp_path / "wt")
    assert set(workspaces()) == {"w1", "w5", "w9"}


def test_second_worktree_open_finds_the_open_workspace(herdr, tmp_path):
    assert open_worktree(tmp_path, tmp_path / "wt")["already_open"] is False
    again = open_worktree(tmp_path, tmp_path / "wt")
    assert again["already_open"] is True and again["root_pane"]["workspace_id"] == "w9"


def test_worktree_open_turns_a_created_workspace_into_the_main_one(herdr, tmp_path):
    created = result("workspace", "create", "--cwd", tmp_path)["root_pane"]["workspace_id"]
    assert workspaces()[created] is None
    open_worktree(tmp_path, tmp_path / "wt")
    assert workspaces()[created]["is_linked_worktree"] is False
    assert len(workspaces()) == 3


def test_ids_are_not_used_again(herdr, tmp_path):
    open_worktree(tmp_path, tmp_path / "wt")
    result("workspace", "close", "w9")
    assert open_worktree(tmp_path, tmp_path / "wt")["root_pane"]["workspace_id"] != "w9"
    first = result("tab", "create", "--workspace", "w1")["tab"]["tab_id"]
    result("tab", "close", first)
    assert result("tab", "create", "--workspace", "w1")["tab"]["tab_id"] != first


def test_close_of_the_only_tab_closes_the_workspace(herdr):
    herdr.add_workspace("w9")
    herdr.add_tab("w9", "w9:t2")
    result("tab", "close", "w9:t1")
    assert tabs("w9") == {"w9:t2": "unknown"}
    result("tab", "close", "w9:t2")
    assert "w9" not in workspaces()


def test_main_workspace_stays_while_a_linked_one_is_open(herdr, tmp_path):
    herdr.add_workspace("w5", checkout=tmp_path)
    herdr.add_workspace("w6", checkout="/wt2", linked_to=tmp_path)
    assert error_code("workspace", "close", "w5") == "workspace_group_close_required"
    assert error_code("tab", "close", "w5:t1") == "confirmation_required"
    herdr.remove_workspace("w6")
    result("workspace", "close", "w5")
    assert set(workspaces()) == {"w1"}


@pytest.mark.parametrize("args, code", [
    (["tab", "list", "--workspace", "w99"], "workspace_not_found"),
    (["tab", "create", "--workspace", "w99"], "workspace_not_found"),
    (["workspace", "close", "w99"], "workspace_not_found"),
    (["workspace", "rename", "w99", "new"], "workspace_not_found"),
    (["tab", "close", "w99:t1"], "tab_not_found"),
    (["tab", "rename", "w99:t1", "new"], "tab_not_found"),
    (["agent", "start", "t1", "--pane", "w99:p1"], "agent_pane_not_found"),
    (["agent", "get", "nope"], "agent_not_found"),
    (["agent", "prompt", "nope", "hi"], "agent_not_found"),
])
def test_unknown_target_is_an_error(herdr, args, code):
    assert error_code(*args) == code


def test_started_agent_lives_in_its_tab(herdr):
    result("agent", "start", "t1", "--kind", "claude", "--pane", "w1:p1")
    assert result("agent", "get", "t1")["agent"] == {
        "name": "t1", "agent_status": "idle", "tab_id": "w1:t1", "workspace_id": "w1", "focused": False,
    }
    assert tabs("w1") == {"w1:t1": "idle"}
    result("agent", "rename", "t1", "t2")
    assert error_code("agent", "get", "t1") == "agent_not_found"
    result("tab", "close", "w1:t1")
    assert error_code("agent", "get", "t2") == "agent_not_found"


def test_forced_answer_replaces_the_command(herdr):
    herdr.answer("tab list", stdout="not json")
    assert run("tab", "list", "--workspace", "w1").stdout.strip() == "not json"
    herdr.answer("tab close", error="close_failed")
    assert error_code("tab", "close", "w1:t1") == "close_failed"
    herdr.clear_answers()
    assert tabs("w1") == {"w1:t1": "unknown"}


def test_forced_answer_for_some_calls(herdr):
    herdr.answer("workspace list", error="busy", times=2)
    assert [run("workspace", "list").returncode for _ in range(3)] == [1, 1, 0]


def test_forced_answer_for_one_target(herdr):
    herdr.add_workspace("w2")
    herdr.answer("workspace close w2", error="close_failed")
    assert error_code("workspace", "close", "w2") == "close_failed"
    assert run("workspace", "close", "w1").returncode == 0


def test_last_forced_answer_wins(herdr):
    herdr.answer("tab list", stdout="first")
    herdr.answer("tab list", stdout="second")
    assert run("tab", "list", "--workspace", "w1").stdout.strip() == "second"
