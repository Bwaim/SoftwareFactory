import json
import os
import stat

import pytest

from conftest import SF
from factory import adapters, repo
from factory.adapters import iterm
from factory.adapters.base import AdapterError
from factory.adapters.iterm import ItermAdapter

SID = "0c9692af-40ed-4797-82ef-59fde82c86ca"
ARGS = ["--name", "t1", "--session-id", SID, "--add-dir", "/a b/artifacts"]


@pytest.fixture
def iterm_env(tmp_path, monkeypatch, origin_repo):
    bindir = tmp_path / "bin"
    bindir.mkdir()
    for tool in ("tmux", "open", "osascript"):
        exe = bindir / tool
        exe.write_text(f"#!/bin/sh\nexec python3 {SF / 'tests' / 'fake_tmux.py'} {tool} \"$@\"\n")
        exe.chmod(exe.stat().st_mode | stat.S_IEXEC)
    log = tmp_path / "tmux.log"
    monkeypatch.setenv("PATH", f"{bindir}:{os.environ['PATH']}")
    monkeypatch.setenv("FAKE_TMUX_LOG", str(log))
    monkeypatch.setattr(ItermAdapter, "START_WAIT_SECONDS", 0.3)
    monkeypatch.setattr(ItermAdapter, "START_POLL_SECONDS", 0.05)
    monkeypatch.setattr(ItermAdapter, "PASTE_SETTLE_SECONDS", 0)
    monkeypatch.setattr(ItermAdapter, "WAIT_POLL_SECONDS", 0.05)
    adapter = ItermAdapter(repo.load_ctx(cwd=origin_repo))
    calls = lambda: [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []
    return adapter, calls


def tmux_calls(calls, command):
    return [c[3:] for c in calls() if c[0] == "tmux" and c[3] == command]


def osa_calls(calls):
    return [c for c in calls() if c[0] == "osascript"]


def test_capabilities_match_warp(iterm_env):
    adapter, _ = iterm_env
    assert adapter.capabilities() == {"send_prompt", "focus", "state", "wait_idle", "notify", "rename", "attach"}
    assert adapter.name == "iterm" and adapter.front_app == "iTerm"


def test_check_needs_tmux_and_iterm(iterm_env, monkeypatch):
    adapter, _ = iterm_env
    monkeypatch.setattr(iterm.sys, "platform", "darwin")
    assert adapter.check() == (True, "iTerm and tmux are available.")
    monkeypatch.setenv("FAKE_OPEN_EXIT", "1")
    assert adapter.check() == (False, "iTerm is not installed. Install it from https://iterm2.com.")
    monkeypatch.delenv("FAKE_OPEN_EXIT")
    monkeypatch.setattr(ItermAdapter, "tmux_path", lambda self: None)
    ok, message = adapter.check()
    assert not ok and message.endswith("brew install tmux`.")
    monkeypatch.setattr(iterm.sys, "platform", "linux")
    assert adapter.check() == (False, "The iTerm adapter works on macOS only.")


def test_start_opens_an_iterm_tab_attached_to_tmux(iterm_env, origin_repo):
    adapter, calls = iterm_env
    handle = adapter.start_session("T1 task", origin_repo / "a b", "p", ARGS)
    assert handle == {"agent": "t1-task", "session_id": SID, "iterm_session": "w0t1p0:ABC"}
    osa = osa_calls(calls)[-1]
    script, argv = osa[2], osa[3:]
    assert "create tab with default profile command" in script and "t1-task" not in script
    assert argv[1] == "t1-task" and not argv[0].startswith("exec ")
    assert "-L captn attach-session -t '=t1-task:'" in argv[0]


def test_tab_title_follows_the_tmux_session_name(iterm_env, origin_repo):
    """iTerm titles a tab after its job ("tmux"); tmux sends the session name as the title, renames included."""
    adapter, calls = iterm_env
    adapter.start_session("t1", origin_repo, "p", ARGS)
    assert tmux_calls(calls, "set-option") == [
        ["set-option", "-t", "=t1:", "set-titles", "on"],
        ["set-option", "-t", "=t1:", "set-titles-string", "#S"],
    ]
    order = [c[0] if c[0] == "osascript" else c[3] for c in calls()]
    assert order.index("set-option") < order.index("osascript")


def test_start_cleans_up_when_the_tab_does_not_open(iterm_env, origin_repo, monkeypatch):
    adapter, calls = iterm_env
    monkeypatch.setenv("FAKE_ITERM_CREATE_EXIT", "1")
    with pytest.raises(AdapterError, match="Automation"):
        adapter.start_session("t1", origin_repo, "p", ARGS)
    assert tmux_calls(calls, "kill-session") and not adapter.exists({"agent": "t1"})


def test_focus_selects_the_existing_tab(iterm_env, origin_repo):
    adapter, calls = iterm_env
    handle = adapter.start_session("t1", origin_repo, "p", ARGS)
    adapter.focus(handle)
    osa = osa_calls(calls)
    assert osa[-1][3:] == ["w0t1p0:ABC", "t1"] and len(osa) == 2
    assert "create tab" not in osa[-1][2]
    assert ["open", "-a", "iTerm"] not in calls()


def test_focus_passes_the_client_ttys(iterm_env, origin_repo, monkeypatch):
    adapter, calls = iterm_env
    handle = adapter.start_session("t1", origin_repo, "p", ARGS)
    monkeypatch.setenv("FAKE_TMUX_CLIENT_TTYS", "/dev/ttys004\n/dev/ttys009\n")
    adapter.focus(handle)
    assert osa_calls(calls)[-1][3:] == ["w0t1p0:ABC", "t1", "/dev/ttys004", "/dev/ttys009"]
    assert "tty of s" in osa_calls(calls)[-1][2]
    assert any("#{client_tty}" in c for c in tmux_calls(calls, "list-clients"))


def test_focus_failure_carries_the_automation_hint(iterm_env, origin_repo, monkeypatch):
    adapter, _ = iterm_env
    handle = adapter.start_session("t1", origin_repo, "p", ARGS)
    monkeypatch.setenv("FAKE_OSASCRIPT_EXIT", "1")
    with pytest.raises(AdapterError, match="Automation"):
        adapter.focus(handle)


def test_osascript_timeout_and_oserror_become_adapter_errors(iterm_env, monkeypatch):
    adapter, _ = iterm_env

    def run(exc):
        def fake(*a, **k):
            assert k["timeout"] == 30
            raise exc
        return fake
    monkeypatch.setattr(iterm.subprocess, "run", run(iterm.subprocess.TimeoutExpired("osascript", 30)))
    with pytest.raises(AdapterError, match="osascript timed out."):
        adapter.osascript("x")
    monkeypatch.setattr(iterm.subprocess, "run", run(OSError("nope")))
    with pytest.raises(AdapterError, match="osascript could not run: nope"):
        adapter.osascript("x")


def test_show_still_raises_the_tab_error_when_cleanup_fails(iterm_env, origin_repo, monkeypatch):
    adapter, _ = iterm_env
    handle = adapter.start_session("t1", origin_repo, "p", ARGS)
    monkeypatch.setattr(ItermAdapter, "open_tab", lambda self, h: (_ for _ in ()).throw(AdapterError("tab error")))

    def boom(self, h, stop=True):
        raise AdapterError("close error")
    monkeypatch.setattr(ItermAdapter, "close", boom)
    with pytest.raises(AdapterError, match="tab error"):
        adapter.show(handle, origin_repo)


def test_focus_reopens_a_closed_tab(iterm_env, origin_repo, monkeypatch):
    adapter, calls = iterm_env
    handle = adapter.start_session("t1", origin_repo, "p", ARGS)
    monkeypatch.setenv("FAKE_ITERM_FOCUS", "missing")
    adapter.focus(handle)
    assert len([c for c in osa_calls(calls) if "create tab" in c[2]]) == 2
    assert adapter.exists(handle) and ["open", "-a", "iTerm"] in calls()


def test_focus_that_cannot_reopen_keeps_claude_running(iterm_env, origin_repo, monkeypatch):
    adapter, calls = iterm_env
    handle = adapter.start_session("t1", origin_repo, "p", ARGS)
    before = len(tmux_calls(calls, "kill-session"))
    monkeypatch.setenv("FAKE_ITERM_FOCUS", "missing")
    monkeypatch.setenv("FAKE_ITERM_CREATE_EXIT", "1")
    with pytest.raises(AdapterError):
        adapter.focus(handle)
    assert len(tmux_calls(calls, "kill-session")) == before and adapter.exists(handle)


def test_close_ends_the_tmux_session(iterm_env, origin_repo):
    adapter, calls = iterm_env
    handle = adapter.start_session("t1", origin_repo, "p", ARGS)
    n = len(osa_calls(calls))
    adapter.close(handle)
    assert tmux_calls(calls, "kill-session") and not adapter.exists(handle)
    assert len(osa_calls(calls)) == n


def test_rename_renames_tmux_and_the_iterm_session(iterm_env, origin_repo, monkeypatch):
    adapter, calls = iterm_env
    handle = adapter.start_session("t1", origin_repo, "p", ARGS)
    new, extra = adapter.rename(handle, "t2")
    assert (new, extra) == ({**handle, "agent": "t2"}, [])
    assert osa_calls(calls)[-1][3:] == ["w0t1p0:ABC", "t1", "t2"]
    monkeypatch.setenv("FAKE_TMUX_CLIENT_TTYS", "/dev/ttys004\n")
    adapter.rename(new, "t2b")
    assert osa_calls(calls)[-1][3:] == ["w0t1p0:ABC", "t2", "t2b", "/dev/ttys004"]
    new = {**new, "agent": "t2b"}
    monkeypatch.setenv("FAKE_OSASCRIPT_EXIT", "1")
    assert adapter.rename(new, "t3")[0]["agent"] == "t3"


def test_get_adapter_finds_iterm(inited):
    ctx = repo.load_ctx(cwd=inited.repo)
    assert isinstance(adapters.get_adapter(ctx, "iterm"), ItermAdapter)
