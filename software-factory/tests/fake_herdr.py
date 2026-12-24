#!/usr/bin/env python3
import json
import os
import sys
from contextlib import contextmanager
from pathlib import Path

FOLDER_VARIABLE = "FAKE_HERDR_DIR"
WORKTREE_ID = "w9"
MAIN_ID = "w8"
CREATED_ID = "w7"
FIRST_SPARE_NUMBER = 10


class HerdrError(Exception):
    def __init__(self, code):
        super().__init__(code)
        self.code = code


def same_folder(a, b):
    return os.path.realpath(a) == os.path.realpath(b)


def tab_number(tab_id):
    return int(tab_id.rsplit(":t", 1)[1])


def error_text(code):
    return json.dumps({"error": {"code": code, "message": code}})


class State:
    def __init__(self):
        self.workspaces = []
        self.agents = {}
        self.answers = []
        self.used_ids = []
        self.add_workspace("w1", label="other")

    def new_workspace_id(self, preferred):
        if preferred not in self.used_ids:
            return preferred
        number = FIRST_SPARE_NUMBER
        while f"w{number}" in self.used_ids:
            number += 1
        return f"w{number}"

    def add_workspace(self, workspace_id, label=None, cwd=None, worktree=None, tabs=None):
        workspace = {"workspace_id": workspace_id, "label": label or workspace_id, "cwd": cwd, "worktree": worktree, "tabs": [], "last_tab": 0}
        self.workspaces.append(workspace)
        self.used_ids.append(workspace_id)
        for tab in tabs or [{"tab_id": f"{workspace_id}:t1"}]:
            self.add_tab(workspace, **tab)
        return workspace

    def add_tab(self, workspace, tab_id=None, agent_status="unknown"):
        tab_id = tab_id or f"{workspace['workspace_id']}:t{workspace['last_tab'] + 1}"
        workspace["last_tab"] = max(workspace["last_tab"], tab_number(tab_id))
        tab = {"tab_id": tab_id, "workspace_id": workspace["workspace_id"], "agent_status": agent_status}
        workspace["tabs"].append(tab)
        return tab

    def add_agent(self, name, tab_id, status="idle", focused=False):
        _, tab = self.find_tab(tab_id)
        tab["agent_status"] = status
        self.agents[name] = {"tab_id": tab_id, "focused": focused}

    def find_workspace(self, workspace_id):
        for workspace in self.workspaces:
            if workspace["workspace_id"] == workspace_id:
                return workspace
        raise HerdrError("workspace_not_found")

    def find_tab(self, tab_id):
        for workspace in self.workspaces:
            for tab in workspace["tabs"]:
                if tab["tab_id"] == tab_id:
                    return workspace, tab
        raise HerdrError("tab_not_found")

    def find_agent(self, name):
        if name not in self.agents:
            raise HerdrError("agent_not_found")
        return self.agents[name]

    def find_checkout(self, path):
        return next((w for w in self.workspaces if w["worktree"] and same_folder(w["worktree"]["checkout_path"], path)), None)

    def has_linked_workspaces(self, workspace):
        main = workspace["worktree"]
        if not main or main["is_linked_worktree"]:
            return False
        worktrees = [w["worktree"] for w in self.workspaces if w["worktree"]]
        return any(w["is_linked_worktree"] and same_folder(w["repo_root"], main["repo_root"]) for w in worktrees)

    def remove_workspace(self, workspace):
        for tab in workspace["tabs"]:
            self.forget_agents(tab["tab_id"])
        self.workspaces.remove(workspace)

    def forget_agents(self, tab_id):
        self.agents = {name: agent for name, agent in self.agents.items() if agent["tab_id"] != tab_id}

    def open_main_workspace(self, repo):
        if self.find_checkout(repo):
            return
        worktree = worktree_data(repo, repo)
        for workspace in self.workspaces:
            if workspace["cwd"] and same_folder(workspace["cwd"], repo):
                workspace["worktree"] = worktree
                return
        self.add_workspace(self.new_workspace_id(MAIN_ID), label="main", worktree=worktree)

    def add_answer(self, command, stdout, stderr, exit_code, times):
        self.answers.insert(0, {"command": command, "stdout": stdout, "stderr": stderr, "exit_code": exit_code, "times": times})

    def take_answer(self, args):
        for answer in self.answers:
            words = answer["command"].split()
            if args[:len(words)] != words:
                continue
            if answer["times"] is not None:
                answer["times"] -= 1
                if answer["times"] == 0:
                    self.answers.remove(answer)
            return answer
        return None


def worktree_data(checkout, repo):
    return {"checkout_path": str(checkout), "is_linked_worktree": not same_folder(checkout, repo), "repo_root": str(repo)}


def state_path(folder):
    return Path(folder) / "state.json"


def calls_path(folder):
    return Path(folder) / "calls.jsonl"


def read_calls(folder):
    path = calls_path(folder)
    return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []


@contextmanager
def open_state(folder):
    path = state_path(folder)
    state = State()
    if path.exists():
        vars(state).update(json.loads(path.read_text()))
    yield state
    path.write_text(json.dumps(vars(state)))


def option(args, name, default=None):
    return args[args.index(name) + 1] if name in args else default


def opened(workspace, tab):
    pane = {"pane_id": tab["tab_id"].replace(":t", ":p"), "workspace_id": workspace["workspace_id"], "tab_id": tab["tab_id"]}
    return {"workspace": {"workspace_id": workspace["workspace_id"]}, "tab": {"tab_id": tab["tab_id"]}, "root_pane": pane}


def workspace_list(state, args):
    listed = []
    for workspace in state.workspaces:
        row = {"workspace_id": workspace["workspace_id"], "label": workspace["label"]}
        if workspace["worktree"]:
            row["worktree"] = workspace["worktree"]
        listed.append(row)
    return {"type": "workspace_list", "workspaces": listed}


def workspace_create(state, args):
    workspace = state.add_workspace(state.new_workspace_id(CREATED_ID), label=option(args, "--label"), cwd=option(args, "--cwd"))
    return opened(workspace, workspace["tabs"][0])


def workspace_close(state, args):
    workspace = state.find_workspace(args[2])
    if state.has_linked_workspaces(workspace):
        raise HerdrError("workspace_group_close_required")
    state.remove_workspace(workspace)
    return {"type": "ok"}


def workspace_rename(state, args):
    state.find_workspace(args[2])["label"] = args[3]
    return {"type": "workspace_info"}


def worktree_open(state, args):
    repo, checkout = option(args, "--cwd"), option(args, "--path")
    workspace = state.find_checkout(checkout)
    already_open = workspace is not None
    if not already_open:
        state.open_main_workspace(repo)
        workspace = state.add_workspace(state.new_workspace_id(WORKTREE_ID), label=option(args, "--label"), worktree=worktree_data(checkout, repo))
    return {"type": "worktree_opened", "already_open": already_open, **opened(workspace, workspace["tabs"][0])}


def tab_list(state, args):
    return {"type": "tab_list", "tabs": state.find_workspace(option(args, "--workspace"))["tabs"]}


def tab_create(state, args):
    workspace = state.find_workspace(option(args, "--workspace"))
    return opened(workspace, state.add_tab(workspace))


def tab_close(state, args):
    workspace, tab = state.find_tab(args[2])
    if len(workspace["tabs"]) > 1:
        workspace["tabs"].remove(tab)
        state.forget_agents(tab["tab_id"])
        return {"type": "ok"}
    if state.has_linked_workspaces(workspace):
        raise HerdrError("confirmation_required")
    state.remove_workspace(workspace)
    return {"type": "ok"}


def tab_rename(state, args):
    state.find_tab(args[2])
    return {"type": "tab_info"}


def agent_start(state, args):
    try:
        state.add_agent(args[2], option(args, "--pane").replace(":p", ":t"))
    except HerdrError:
        raise HerdrError("agent_pane_not_found")
    return {"type": "ok"}


def agent_get(state, args):
    agent = state.find_agent(args[2])
    workspace, tab = state.find_tab(agent["tab_id"])
    return {"agent": {
        "name": args[2], "agent_status": tab["agent_status"], "tab_id": tab["tab_id"],
        "workspace_id": workspace["workspace_id"], "focused": agent["focused"],
    }}


def agent_rename(state, args):
    state.agents[args[3]] = state.find_agent(args[2])
    del state.agents[args[2]]
    return {"type": "ok"}


def agent_read(state, args):
    state.find_agent(args[2])
    return "ready"


def agent_action(state, args):
    state.find_agent(args[2])
    return {"type": "ok"}


def notification_show(state, args):
    return {"type": "ok"}


COMMANDS = {
    "workspace list": workspace_list,
    "workspace create": workspace_create,
    "workspace close": workspace_close,
    "workspace rename": workspace_rename,
    "worktree open": worktree_open,
    "tab list": tab_list,
    "tab create": tab_create,
    "tab close": tab_close,
    "tab rename": tab_rename,
    "agent start": agent_start,
    "agent get": agent_get,
    "agent rename": agent_rename,
    "agent read": agent_read,
    "agent prompt": agent_action,
    "agent focus": agent_action,
    "agent send-keys": agent_action,
    "agent wait": agent_action,
    "notification show": notification_show,
}


def execute(state, args):
    forced = state.take_answer(args)
    if forced:
        return forced["stdout"], forced["stderr"], forced["exit_code"]
    try:
        result = COMMANDS[" ".join(args[:2])](state, args)
    except HerdrError as e:
        return "", error_text(e.code), 1
    return result if isinstance(result, str) else json.dumps({"result": result}), "", 0


def main():
    folder = os.environ[FOLDER_VARIABLE]
    args = sys.argv[1:]
    with open(calls_path(folder), "a") as f:
        f.write(json.dumps(args) + "\n")
    with open_state(folder) as state:
        stdout, stderr, exit_code = execute(state, args)
    if stdout:
        print(stdout)
    if stderr:
        print(stderr, file=sys.stderr)
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
