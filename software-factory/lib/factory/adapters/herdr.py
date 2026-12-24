import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

from .. import fsio, notifier
from .base import OPTIONAL, Adapter, AdapterError, herdr_name

TRUST_MARKERS = ("is this a project you created or one you trust", "yes, i trust this folder")
START_TIMEOUT_MS = 60000
SHELL_READY_LIMIT_SECONDS = 15
SHELL_RETRY_PAUSE_SECONDS = 0.5
PANE_BUSY = "agent_pane_busy"
QUESTION_BOX_MARKERS = ("enter to select", "↑/↓ to navigate", "esc to cancel")
SCREEN_BOTTOM_LINES = 15
GROUP_CLOSE_REQUIRED = "workspace_group_close_required"


def failure(args, r):
    return AdapterError(f"herdr {' '.join(args[:2])} failed: {(r.stderr or r.stdout).strip()}")


def run(args, timeout=60, check=True):
    try:
        r = subprocess.run(["herdr", *args], capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        raise AdapterError(f"herdr {' '.join(args[:2])} timed out.")
    except OSError as e:
        raise AdapterError(f"herdr {' '.join(args[:2])} could not run: {e}")
    if check and r.returncode != 0:
        raise failure(args, r)
    return r


def parse(r):
    try:
        return json.loads(r.stdout) if r.stdout.strip() else {}
    except json.JSONDecodeError:
        return {}


def same_folder(a, b):
    return os.path.realpath(a) == os.path.realpath(b)


class HerdrAdapter(Adapter):
    name = "herdr"

    def capabilities(self):
        return set(OPTIONAL)

    def check(self):
        if not shutil.which("herdr"):
            return False, "The `herdr` command is not installed. Install Herdr from https://herdr.dev."
        if os.environ.get("HERDR_ENV") == "1":
            return True, "Herdr is available."
        try:
            reachable = run(["workspace", "list"], timeout=10, check=False).returncode == 0
        except AdapterError:
            reachable = False
        if not reachable:
            return False, "Herdr is not running. Open Herdr, then try again."
        return True, "Herdr is available."

    def workspaces(self, check=True):
        return parse(run(["workspace", "list"], check=check)).get("result", {}).get("workspaces", [])

    def tabs(self, workspace_id, own_tab=None):
        r = run(["tab", "list", "--workspace", workspace_id], check=False)
        if r.returncode != 0:
            return None
        tabs = parse(r).get("result", {}).get("tabs")
        if not isinstance(tabs, list) or not all(isinstance(t, dict) and "tab_id" in t for t in tabs):
            return None
        if own_tab is not None and own_tab not in {t["tab_id"] for t in tabs}:
            return None
        return tabs

    def main_repo_workspace_ids(self, workspaces):
        ids = []
        for workspace in workspaces:
            info = workspace.get("worktree") or {}
            if info.get("checkout_path") and not info.get("is_linked_worktree") and same_folder(info["checkout_path"], self.ctx.main):
                ids.append(workspace["workspace_id"])
        return ids

    def create_tab(self, handle, workspace_id, cwd):
        result = parse(run(["tab", "create", "--workspace", workspace_id, "--cwd", str(cwd), "--label", handle["agent"], "--no-focus"]))["result"]
        handle["tab"] = result["tab"]["tab_id"]
        return result["root_pane"]["pane_id"]

    def open_worktree(self, handle, cwd):
        result = parse(run(["worktree", "open", "--cwd", str(self.ctx.main), "--path", str(cwd), "--label", handle["agent"], "--no-focus"]))["result"]
        pane = result["root_pane"]
        if result.get("already_open"):
            return self.create_tab(handle, pane["workspace_id"], cwd)
        handle["workspace"] = pane["workspace_id"]
        handle["tab"] = pane["tab_id"]
        return pane["pane_id"]

    def open_folder(self, handle, cwd):
        ids = self.main_repo_workspace_ids(self.workspaces()) if self.ctx.git else []
        if ids:
            return self.create_tab(handle, ids[0], cwd)
        result = parse(run(["workspace", "create", "--cwd", str(cwd), "--label", handle["agent"], "--no-focus"]))["result"]
        pane = result["root_pane"]
        handle["tab"] = pane["tab_id"]
        if self.ctx.git:
            handle["extra_workspaces"] = [pane["workspace_id"]]
            self.record_shared(handle["extra_workspaces"])
        else:
            handle["workspace"] = pane["workspace_id"]
        return pane["pane_id"]

    def find_extra_workspaces(self, before, handle):
        after = self.main_repo_workspace_ids(self.workspaces(check=False))
        return [w for w in after if w not in before and w != handle.get("workspace")]

    def shared_record(self):
        return self.ctx.fdir / "herdr-workspaces.json"

    def record_shared(self, ids):
        fsio.update_json(self.shared_record(), lambda record: record.extend(w for w in ids if w not in record), default_factory=list)

    def has_linked_workspaces(self, workspaces):
        for workspace in workspaces:
            info = workspace.get("worktree") or {}
            if info.get("is_linked_worktree") and info.get("repo_root") and same_folder(info["repo_root"], self.ctx.main):
                return True
        return False

    def screen(self, name):
        r = run(["agent", "read", name, "--source", "recent-unwrapped", "--lines", "60"], check=False)
        return r.stdout

    def start_agent(self, name, pane, claude_args):
        args = ["agent", "start", name, "--kind", "claude", "--pane", pane, "--timeout", str(START_TIMEOUT_MS), "--", *claude_args]
        deadline = time.monotonic() + SHELL_READY_LIMIT_SECONDS
        while True:
            r = run(args, timeout=START_TIMEOUT_MS // 1000 + 30, check=False)
            if r.returncode == 0:
                return
            if PANE_BUSY not in f"{r.stdout}{r.stderr}":
                raise failure(args, r)
            if time.monotonic() + SHELL_RETRY_PAUSE_SECONDS >= deadline:
                raise AdapterError(
                    f"The shell in the new Herdr tab was not ready after {SHELL_READY_LIMIT_SECONDS} seconds. "
                    "Check that your shell startup files do not wait for input or run a slow command, then launch again."
                )
            time.sleep(SHELL_RETRY_PAUSE_SECONDS)

    def start_session(self, name, cwd, prompt, claude_args):
        name = herdr_name(name)
        if self.find_agent(name) is not None:
            raise AdapterError(f"A Herdr agent named {name} already exists. Close it or launch with another --id.")
        before = set(self.main_repo_workspace_ids(self.workspaces()))
        handle = {"agent": name}
        agent_started = False
        try:
            folder = Path(cwd).resolve() == Path(self.ctx.main).resolve()
            pane = self.open_folder(handle, cwd) if folder else self.open_worktree(handle, cwd)
            if "workspace" in handle and not folder:
                extra = self.find_extra_workspaces(before, handle)
                if extra:
                    handle["extra_workspaces"] = extra
                    self.record_shared(extra)
            self.start_agent(name, pane, claude_args)
            agent_started = True
            run(["agent", "prompt", name, prompt], timeout=60)
        except Exception as e:
            screen = self.screen(name).lower()
            self.close_quietly(handle, agent_started)
            if any(marker in screen for marker in TRUST_MARKERS):
                raise AdapterError(
                    f"Claude asks to trust the folder {cwd}. "
                    "Open Claude once in the main repository and trust it, then launch again."
                )
            if isinstance(e, AdapterError):
                raise
            raise AdapterError(f"Herdr start failed: {e}")
        return handle

    def close_quietly(self, handle, agent_started):
        try:
            self.close(handle, stop=agent_started)
        except Exception:
            pass

    def find_agent(self, name):
        r = run(["agent", "get", name], check=False)
        if r.returncode != 0:
            return None
        return parse(r).get("result", {}).get("agent") or {}

    def owned_agent(self, handle):
        agent = self.find_agent(handle["agent"])
        if agent is None:
            return None
        same_tab = handle.get("tab") and agent.get("tab_id") == handle["tab"]
        same_workspace = handle.get("workspace") and agent.get("workspace_id") == handle["workspace"]
        return agent if same_tab or same_workspace else None

    def require_owned(self, handle):
        agent = self.owned_agent(handle)
        if agent is None:
            raise AdapterError(f"The Herdr agent {handle['agent']} is gone or does not belong to this task.")
        return agent

    def stop_agent(self, handle):
        if self.owned_agent(handle) is not None:
            run(["agent", "send-keys", handle["agent"], "ctrl+c", "ctrl+c"], check=False)

    def target_state(self, handle):
        workspace_id, tab_id = handle.get("workspace"), handle.get("tab")
        try:
            r = run(["workspace", "list"], check=False)
            if r.returncode != 0:
                return "unknown"
            ids = [w.get("workspace_id") for w in parse(r).get("result", {}).get("workspaces", [])]
            if workspace_id and workspace_id not in ids:
                return "gone"
            if not tab_id:
                return "present"
            for candidate in [workspace_id] if workspace_id else ids:
                r = run(["tab", "list", "--workspace", candidate], check=False)
                if r.returncode != 0:
                    return "unknown"
                if tab_id in {t.get("tab_id") for t in parse(r).get("result", {}).get("tabs", [])}:
                    return "present"
        except (AdapterError, AttributeError):
            return "unknown"
        return "gone"

    def close_own(self, handle):
        workspace_id, tab_id = handle.get("workspace"), handle.get("tab")
        command = None
        if workspace_id:
            tabs = self.tabs(workspace_id, tab_id)
            if tabs is not None and (len(tabs) <= 1 if tab_id is None else all(t["tab_id"] == tab_id for t in tabs)):
                command = ["workspace", "close", workspace_id]
        if command is None and tab_id:
            command = ["tab", "close", tab_id]
        if command is None:
            return
        self.close_target(command, handle)

    def close_target(self, command, target):
        r = run(command, check=False)
        if r.returncode != 0 and self.target_state(target) != "gone":
            raise AdapterError(f"herdr {command[0]} close failed: {(r.stderr or r.stdout).strip()}")

    def close_extra(self, workspace_id):
        tabs = self.tabs(workspace_id)
        if tabs is not None and len(tabs) == 1 and tabs[0].get("agent_status", "unknown") == "unknown":
            r = run(["workspace", "close", workspace_id], check=False)
            if r.returncode == 0:
                return True, None
            output = (r.stderr or r.stdout).strip()
            if GROUP_CLOSE_REQUIRED in f"{r.stdout}{r.stderr}":
                return False, None
            return False, f"The workspace {workspace_id} was not closed: {output}"
        return False, None

    def close_recorded(self, record, old_ids):
        record.extend(w for w in old_ids if w not in record)
        if not record:
            return []
        r = run(["workspace", "list"], check=False)
        workspaces = parse(r).get("result", {}).get("workspaces") if r.returncode == 0 else None
        if not isinstance(workspaces, list):
            workspaces = None
        listed = None if workspaces is None else {w.get("workspace_id") for w in workspaces}
        linked = workspaces is not None and self.has_linked_workspaces(workspaces)
        problems, kept = [], []
        for workspace_id in record:
            if listed is not None and workspace_id not in listed:
                continue
            if linked:
                kept.append(workspace_id)
                continue
            done, problem = self.close_extra(workspace_id)
            if not done:
                kept.append(workspace_id)
            if problem:
                problems.append(problem)
        record[:] = kept
        return problems

    def close_shared(self, old_ids):
        path = self.shared_record()
        if not old_ids and not path.exists():
            return []
        return fsio.update_json(path, lambda record: self.close_recorded(record, old_ids), default_factory=list)

    def close(self, handle, stop=True):
        if not handle:
            return []
        if stop:
            self.stop_agent(handle)
        self.close_own(handle)
        return self.close_shared(handle.get("extra_workspaces", []))

    def task_workspaces(self, worktree):
        workspaces = parse(run(["workspace", "list"])).get("result", {}).get("workspaces")
        if not isinstance(workspaces, list):
            raise AdapterError("The Herdr workspace list cannot be read.")
        found = []
        for workspace in workspaces:
            path = (workspace.get("worktree") or {}).get("checkout_path")
            if path and same_folder(path, worktree) and not same_folder(path, self.ctx.main):
                found.append(workspace)
        return found

    def require_tabs(self, workspace_id):
        tabs = self.tabs(workspace_id)
        if tabs is None:
            raise AdapterError(f"The tab list of the Herdr workspace {workspace_id} cannot be read.")
        return tabs

    def running_agent_handle(self, name, workspace_ids):
        agent = self.find_agent(name)
        if agent is None or agent.get("workspace_id") not in workspace_ids:
            return None
        return {"agent": name, "tab": agent.get("tab_id")}

    def keep_reason(self, workspace_id, tabs, own_tab):
        if any(t["tab_id"] != own_tab and t.get("agent_status", "unknown") != "unknown" for t in tabs):
            return "another agent runs in it"
        if os.environ.get("HERDR_WORKSPACE_ID") == workspace_id:
            return "this command runs in it"
        return None

    def close_task(self, handle, worktree, name):
        if not worktree:
            return super().close_task(handle, worktree, name)
        workspaces = self.task_workspaces(worktree)
        tabs = {w["workspace_id"]: self.require_tabs(w["workspace_id"]) for w in workspaces}
        handle = handle or self.running_agent_handle(herdr_name(name), tabs) or {}
        own_tab = handle.get("tab")
        to_close, left = [], []
        for workspace in workspaces:
            workspace_id = workspace["workspace_id"]
            reason = self.keep_reason(workspace_id, tabs[workspace_id], own_tab)
            if reason:
                left.append(f"The Herdr workspace {workspace_id} ({workspace.get('label')}) was left open: {reason}.")
            else:
                to_close.append(workspace_id)
        command_runs_in_own_tab = own_tab and os.environ.get("HERDR_TAB_ID") == own_tab
        if handle and not command_runs_in_own_tab:
            self.stop_agent(handle)
            closing_tabs = {t["tab_id"] for workspace_id in to_close for t in tabs[workspace_id]}
            if own_tab not in closing_tabs:
                self.close_own(handle)
        for workspace_id in to_close:
            self.close_target(["workspace", "close", workspace_id], {"workspace": workspace_id})
        return left + self.close_shared(handle.get("extra_workspaces", []))

    def send_prompt(self, handle, text):
        self.require_owned(handle)
        run(["agent", "prompt", handle["agent"], text])

    def question_box(self, handle):
        self.require_owned(handle)
        screen = run(["agent", "read", handle["agent"], "--source", "visible"]).stdout
        bottom = [line for line in screen.splitlines() if line.strip()][-SCREEN_BOTTOM_LINES:]
        text = "\n".join(bottom).lower()
        return any(marker in text for marker in QUESTION_BOX_MARKERS)

    def focus(self, handle):
        self.require_owned(handle)
        run(["agent", "focus", handle["agent"]])

    def attach_command(self, handle):
        self.require_owned(handle)
        return ["herdr", "agent", "attach", handle["agent"]]

    def rename(self, handle, name):
        self.require_owned(handle)
        run(["agent", "rename", handle["agent"], name])
        handle = {**handle, "agent": name}
        problems = []
        for kind in ("tab", "workspace"):
            if handle.get(kind):
                try:
                    run([kind, "rename", handle[kind], name])
                except AdapterError as e:
                    problems.append(str(e))
        return handle, problems

    def state(self, handle):
        if not handle:
            return "gone"
        agent = self.owned_agent(handle)
        if agent is None:
            return "gone"
        return agent.get("agent_status") or "unknown"

    def wait_idle(self, handle, timeout_s):
        self.require_owned(handle)
        run(["agent", "wait", handle["agent"], "--timeout", str(int(timeout_s * 1000))], timeout=timeout_s + 30)

    def focused(self, handle):
        return bool(self.require_owned(handle).get("focused"))

    def notify(self, text):
        # Herdr's own popups are in-app toasts by default, hidden for the active tab: on macOS they are easy to miss.
        if sys.platform == "darwin":
            notifier.show(text)
            return
        run(["notification", "show", notifier.TITLE, "--body", text, "--sound", "request"], check=False)


ADAPTER = HerdrAdapter
