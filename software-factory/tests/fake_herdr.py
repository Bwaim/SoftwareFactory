#!/usr/bin/env python3
import json
import os
import sys

log = os.environ["FAKE_HERDR_LOG"]
with open(log, "a") as f:
    f.write(json.dumps(sys.argv[1:]) + "\n")
args = sys.argv[1:]
mode = os.environ.get("FAKE_HERDR_MODE", "ok")
main = os.environ.get("FAKE_HERDR_MAIN", "")
closed_log = log + ".closed"
pane = {"pane_id": "w9:p1", "workspace_id": "w9", "tab_id": "w9:t1"}


def option(name):
    return args[args.index(name) + 1] if name in args else None


def logged():
    with open(log) as f:
        return [json.loads(line) for line in f]


def closed_ids():
    if not os.path.exists(closed_log):
        return set()
    with open(closed_log) as f:
        return set(f.read().split())


def main_workspace(workspace_id, linked=False):
    return {
        "workspace_id": workspace_id,
        "label": "main",
        "worktree": {"checkout_path": main, "is_linked_worktree": linked, "repo_root": main},
    }


def workspace_list():
    workspaces = [{"workspace_id": "w1", "label": "other"}]
    if os.environ.get("FAKE_HERDR_EXISTING_WS") == "1":
        workspaces.append(main_workspace("w5"))
    opened = [call for call in logged() if call[:2] == ["worktree", "open"]]
    if opened:
        checkout = opened[-1][opened[-1].index("--path") + 1]
        workspaces.append({"workspace_id": "w9", "label": "wt", "worktree": {"checkout_path": checkout, "is_linked_worktree": True, "repo_root": main}})
        if os.environ.get("FAKE_HERDR_EXTRA_WS") == "1":
            workspaces.append(main_workspace("w8"))
    if os.environ.get("FAKE_HERDR_LINKED_WS") == "1":
        workspaces.append({"workspace_id": "w6", "label": "wt2", "worktree": {"checkout_path": "/wt2", "is_linked_worktree": True, "repo_root": main}})
    gone = closed_ids()
    return [w for w in workspaces if w["workspace_id"] not in gone]


if args[:2] in (["tab", "close"], ["workspace", "close"]) and (os.environ.get("FAKE_HERDR_CLOSE_FAILS") == "1" or os.environ.get("FAKE_HERDR_GONE") == "1" or os.environ.get("FAKE_HERDR_LIST_FAILS") == "1"):
    print(json.dumps({"error": {"code": "close_failed"}}))
    sys.exit(1)
elif args[:2] == ["workspace", "close"] and os.environ.get("FAKE_HERDR_GROUP_CLOSE") == "1" and args[2] in ("w5", "w8"):
    print(json.dumps({"error": {"code": "workspace_group_close_required", "message": "workspace has linked worktree workspaces; use --group"}}))
    sys.exit(1)
elif args[:2] in (["tab", "list"], ["workspace", "list"]) and os.environ.get("FAKE_HERDR_LIST_FAILS") == "1":
    sys.exit(1)
elif args[:2] in (["tab", "list"], ["workspace", "list"]) and os.environ.get("FAKE_HERDR_GONE") == "1":
    print(json.dumps({"result": {"type": "tab_list" if args[0] == "tab" else "workspace_list", "tabs" if args[0] == "tab" else "workspaces": []}}))
elif args[:2] == ["worktree", "open"]:
    if os.environ.get("FAKE_HERDR_NO_TAB_ID") == "1":
        del pane["tab_id"]
    already_open = os.environ.get("FAKE_HERDR_ALREADY_OPEN") == "1"
    print(json.dumps({"result": {"already_open": already_open, "type": "worktree_opened", "workspace": {"workspace_id": "w9"}, "tab": {"tab_id": "w9:t1"}, "root_pane": pane}}))
elif args[:2] == ["tab", "list"]:
    ws = option("--workspace")
    tabs = []
    if ws == "w8":
        tabs.append({"tab_id": "w8:t1", "workspace_id": ws, "agent_status": os.environ.get("FAKE_HERDR_W8_STATUS", "unknown")})
    else:
        if ws in ("w9", "w7"):
            tabs.append({"tab_id": f"{ws}:t1", "workspace_id": ws, "agent_status": os.environ.get("FAKE_HERDR_FIRST_TAB_STATUS", "idle")})
        if any(c[:2] == ["tab", "create"] and c[c.index("--workspace") + 1] == ws for c in logged()):
            tabs.append({"tab_id": f"{ws}:t2", "workspace_id": ws, "agent_status": "idle"})
        if os.environ.get("FAKE_HERDR_OTHER_TAB") == "1":
            tabs.append({"tab_id": f"{ws}:t9", "workspace_id": ws, "agent_status": os.environ.get("FAKE_HERDR_OTHER_TAB_STATUS", "unknown")})
    gone = closed_ids()
    tabs = [t for t in tabs if t["tab_id"] not in gone]
    forced = os.environ.get("FAKE_HERDR_TAB_LIST_OUTPUT")
    print(forced if forced else json.dumps({"result": {"type": "tab_list", "tabs": tabs}}))
elif args[:2] == ["workspace", "list"]:
    print(json.dumps({"result": {"type": "workspace_list", "workspaces": workspace_list()}}))
elif args[:2] == ["workspace", "create"]:
    created = {"pane_id": "w7:p1", "workspace_id": "w7", "tab_id": "w7:t1"}
    print(json.dumps({"result": {"workspace": {"workspace_id": "w7"}, "tab": {"tab_id": "w7:t1"}, "root_pane": created}}))
elif args[:2] == ["tab", "create"]:
    workspace_id = option("--workspace") or "w0"
    tab_pane = {"pane_id": f"{workspace_id}:p2", "workspace_id": workspace_id, "tab_id": f"{workspace_id}:t2"}
    print(json.dumps({"result": {"tab": {"tab_id": f"{workspace_id}:t2"}, "root_pane": tab_pane}}))
elif args[:2] == ["agent", "start"] and len([c for c in logged() if c[:2] == ["agent", "start"]]) <= int(os.environ.get("FAKE_HERDR_BUSY_STARTS", "0")):
    busy = {"error": {"code": "agent_pane_busy", "message": "agent target pane is not an available shell"}}
    print(json.dumps(busy), file=getattr(sys, os.environ.get("FAKE_HERDR_BUSY_STREAM", "stderr")))
    sys.exit(1)
elif args[:2] == ["agent", "start"] and mode == "trust":
    print(json.dumps({"error": {"code": "agent_not_ready"}}))
    sys.exit(1)
elif args[:2] == ["agent", "read"]:
    screen = os.environ.get("FAKE_HERDR_SCREEN")
    print(screen if screen else "Quick safety check: Is this a project you created or one you trust?\n Yes, I trust this folder" if mode == "trust" else "ready")
elif args[:2] == ["agent", "get"]:
    name = args[2]
    started = [c for c in logged() if c[:3] == ["agent", "start", name]]
    present = bool(started) or name in os.environ.get("FAKE_HERDR_TAKEN", "").split(",") or os.environ.get("FAKE_HERDR_PRESENT") == "1"
    if mode == "gone" or not present:
        print(json.dumps({"error": {"code": "agent_not_found"}}))
        sys.exit(1)
    tab_id = os.environ.get("FAKE_HERDR_AGENT_TAB")
    if not tab_id:
        pane_id = started[-1][started[-1].index("--pane") + 1] if started else "w9:p1"
        tab_id = pane_id.replace(":p", ":t")
    print(json.dumps({"result": {"agent": {"name": name, "agent_status": "idle", "tab_id": tab_id, "workspace_id": tab_id.split(":")[0], "focused": os.environ.get("FAKE_HERDR_FOCUSED") == "1"}}}))
else:
    if args[:2] in (["workspace", "close"], ["tab", "close"]):
        with open(closed_log, "a") as f:
            f.write(args[2] + "\n")
    print(json.dumps({"result": {"type": "ok"}}))
