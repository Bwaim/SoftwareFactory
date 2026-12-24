import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path

SF = Path(__file__).resolve().parents[1]
BIN = SF / "bin" / "factory"
PIPELINE_ID = "smoke"
RUN_PREFIX = "smoke-run "
SERVER_START_SECONDS = 20
COMMAND_SECONDS = 120
IN_TAB_DELETE_SECONDS = 60
AGENT_START_SECONDS = 20
CLOSE_SECONDS = 10
POLL_SECONDS = 0.2
STOP_SIGNALS = (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)
INHERITED_PREFIXES = ("HERDR_", "FACTORY_", "CLAUDE", "TMUX")

STAND_IN = f"""#!/bin/sh
touch "$SMOKE_STAND_IN_MARKER"
while true; do
printf '\\n────────────────────\\n❯ \\n────────────────────\\n  ? for shortcuts\\n'
read -r line || exit 0
case "$line" in
"{RUN_PREFIX}"*) sh "${{line#{RUN_PREFIX}}}" ;;
esac
done
"""
STEP = "---\nid: smoke-step\ndescription: Do nothing\ncategory: test\ntype: ai\n---\n\nDo nothing.\n"
PIPELINE = f"id: {PIPELINE_ID}\ndescription: Herdr smoke pipeline\nworktree: true\nsteps:\n  - smoke-step\n"


class SmokeError(Exception):
    pass


def expect(condition, message):
    if not condition:
        raise SmokeError(message)


def wait_until(predicate, seconds):
    deadline = time.monotonic() + seconds
    while not predicate():
        if time.monotonic() >= deadline:
            return False
        time.sleep(POLL_SECONDS)
    return True


def output_of(result):
    return (result.stderr or result.stdout).strip()


class Smoke:
    def __init__(self, root):
        self.root = root
        self.session = f"factory-smoke-{uuid.uuid4().hex[:8]}"
        self.server = None
        self.repo = root / "repo"
        self.fdir = self.repo / ".factory"
        self.bin_dir = root / "bin"
        self.zdotdir = root / "zsh"
        self.stand_in_marker = root / "stand-in-started"
        self.env = self.isolated_env()

    def isolated_env(self):
        env = {k: v for k, v in os.environ.items() if not k.startswith(INHERITED_PREFIXES)}
        return {
            **env,
            "HERDR_SESSION": self.session,
            "PATH": f"{self.bin_dir}{os.pathsep}{env['PATH']}",
            "SMOKE_STAND_IN_MARKER": str(self.stand_in_marker),
            "SHELL": "/bin/zsh",
            "ZDOTDIR": str(self.zdotdir),
            "FACTORY_HOME": str(self.root / "factory-home"),
            "FACTORY_LINK_DIR": str(self.bin_dir),
            "FACTORY_CLAUDE_HOME": str(self.root / "claude-home"),
            "FACTORY_TERMINAL": "herdr",
            "FACTORY_NO_OPEN": "1",
            "FACTORY_NO_UPDATE_CHECK": "1",
            "GIT_AUTHOR_NAME": "Smoke",
            "GIT_AUTHOR_EMAIL": "smoke@example.com",
            "GIT_COMMITTER_NAME": "Smoke",
            "GIT_COMMITTER_EMAIL": "smoke@example.com",
        }

    def run(self, args, check=True):
        args = [str(a) for a in args]
        r = subprocess.run(args, cwd=self.repo if self.repo.exists() else self.root, env=self.env,
                           capture_output=True, text=True, timeout=COMMAND_SECONDS)
        if check and r.returncode != 0:
            raise SmokeError(f"{' '.join(args)} failed: {output_of(r)}")
        return r

    def herdr(self, *args):
        return json.loads(self.run(["herdr", *args]).stdout)["result"]

    def factory(self, *args, check=True):
        return self.run([sys.executable, BIN, *args], check=check)

    def write_shell_files(self):
        self.bin_dir.mkdir()
        self.zdotdir.mkdir()
        stand_in = self.bin_dir / "claude"
        stand_in.write_text(STAND_IN)
        stand_in.chmod(0o755)
        (self.zdotdir / ".zshrc").write_text(f"export PATH='{self.bin_dir}':\"$PATH\"\n")

    def start_server(self):
        log_path = self.root / "server.log"
        with open(log_path, "w") as log:
            self.server = subprocess.Popen(["herdr", "server"], cwd=self.root, env=self.env, start_new_session=True,
                                           stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT)

        def answers_or_exited():
            return self.server.poll() is not None or self.run(["herdr", "workspace", "list"], check=False).returncode == 0

        if not wait_until(answers_or_exited, SERVER_START_SECONDS) or self.server.poll() is not None:
            raise SmokeError(f"The Herdr session {self.session} did not start: {log_path.read_text().strip()}")

    def create_repo(self):
        self.run(["git", "init", "-b", "main", self.repo])
        (self.repo / "README.md").write_text("smoke\n")
        self.run(["git", "add", "-A"])
        self.run(["git", "commit", "-m", "init"])
        library_root = self.root / "libroot"
        self.run(["git", "init", "-b", "main", library_root])
        self.factory("init", "--library", library_root / "factory-library", "--create-library")
        self.factory("config", "set", "create-worktree", "worktree_root", self.root / "worktrees")
        (self.fdir / "steps" / "smoke-step.md").write_text(STEP)
        (self.fdir / "pipelines" / f"{PIPELINE_ID}.yaml").write_text(PIPELINE)

    def set_up(self):
        self.write_shell_files()
        self.start_server()
        self.create_repo()

    def session_action(self, action):
        try:
            self.run(["herdr", "session", action, self.session], check=False)
        except subprocess.TimeoutExpired:
            print(f"herdr session {action} timed out.", file=sys.stderr)

    def wait_for_server_exit(self):
        if self.server is None:
            return
        try:
            self.server.wait(timeout=CLOSE_SECONDS)
        except subprocess.TimeoutExpired:
            self.server.kill()
            self.server.wait()

    def remove_session(self):
        self.session_action("stop")
        self.wait_for_server_exit()
        self.session_action("delete")
        if self.session in self.run(["herdr", "session", "list", "--json"]).stdout:
            raise SmokeError(f"The Herdr session {self.session} was not deleted.")

    def launch(self, tid):
        self.stand_in_marker.unlink(missing_ok=True)
        self.factory("launch", PIPELINE_ID, "--id", tid, "--description", f"Smoke {tid}")
        expect(self.stand_in_marker.exists(), "Herdr did not start the stand-in claude")
        handle = self.handle(tid)
        expect(handle.get("workspace"), f"the launch did not open a new workspace: {handle}")
        return handle

    def handle(self, tid):
        return json.loads((self.fdir / "tasks" / tid / "task.json").read_text())["terminal_handle"]

    def is_archived(self, tid):
        return (self.fdir / "tasks" / "archive" / tid / "task.json").exists()

    def add_tab(self, workspace_id):
        result = self.herdr("tab", "create", "--workspace", workspace_id, "--cwd", str(self.root), "--no-focus")
        return result["tab"]["tab_id"], result["root_pane"]["pane_id"]

    def workspace_is_open(self, workspace_id):
        return workspace_id in {w["workspace_id"] for w in self.herdr("workspace", "list")["workspaces"]}

    def open_tabs(self, workspace_id):
        return {t["tab_id"] for t in self.herdr("tab", "list", "--workspace", workspace_id)["tabs"]}

    def expect_workspace_closed(self, workspace_id, moment):
        closed = wait_until(lambda: not self.workspace_is_open(workspace_id), CLOSE_SECONDS)
        expect(closed, f"the workspace {workspace_id} is open after the {moment}")

    def expect_only_tabs(self, workspace_id, tabs, moment):
        expect(self.workspace_is_open(workspace_id), f"the workspace {workspace_id} is closed after the {moment}")
        same = wait_until(lambda: self.open_tabs(workspace_id) == tabs, CLOSE_SECONDS)
        expect(same, f"the open tabs after the {moment} are {self.open_tabs(workspace_id)}, not {tabs}")

    def delete_closes_workspace(self, tid, workspace_id):
        self.factory("delete", tid)
        self.expect_workspace_closed(workspace_id, "delete")
        expect(self.is_archived(tid), f"the task {tid} is not archived")

    def expect_incomplete_delete(self, tid, workspace_id, exit_code, output, reason):
        expect(exit_code == 1, f"the delete exit code is {exit_code}, not 1: {output}")
        left = output.strip().splitlines()[1:]
        only_the_workspace_is_left = len(left) == 1 and left[0].startswith(f"The Herdr workspace {workspace_id} ") and reason in left[0]
        expect(only_the_workspace_is_left, f"the delete does not give only the reason `{reason}`: {output}")
        expect(self.is_archived(tid), f"the task {tid} is not archived")


def launch_then_delete(smoke):
    workspace_id = smoke.launch("c1")["workspace"]
    smoke.delete_closes_workspace("c1", workspace_id)


def pause_then_delete(smoke):
    workspace_id = smoke.launch("c2")["workspace"]
    smoke.factory("pause", "c2")
    smoke.expect_workspace_closed(workspace_id, "pause")
    smoke.delete_closes_workspace("c2", workspace_id)


def extra_tab_then_delete(smoke):
    workspace_id = smoke.launch("c3")["workspace"]
    extra_tab, _ = smoke.add_tab(workspace_id)
    smoke.factory("pause", "c3")
    smoke.expect_only_tabs(workspace_id, {extra_tab}, "pause")
    smoke.delete_closes_workspace("c3", workspace_id)


def resume_in_a_new_tab_then_delete(smoke):
    first = smoke.launch("c4")
    workspace_id = first["workspace"]
    extra_tab, _ = smoke.add_tab(workspace_id)
    smoke.factory("pause", "c4")
    smoke.expect_only_tabs(workspace_id, {extra_tab}, "pause")
    smoke.factory("resume", "c4")
    resumed_tab = smoke.handle("c4")["tab"]
    expect(resumed_tab not in (first["tab"], extra_tab), f"the resumed task runs in the old tab {resumed_tab}")
    smoke.expect_only_tabs(workspace_id, {extra_tab, resumed_tab}, "resume")
    smoke.delete_closes_workspace("c4", workspace_id)


def other_agent_keeps_the_workspace(smoke):
    workspace_id = smoke.launch("c5")["workspace"]
    other_tab, other_pane = smoke.add_tab(workspace_id)
    start_other_agent(smoke, other_pane)
    r = smoke.factory("delete", "c5", check=False)
    smoke.expect_incomplete_delete("c5", workspace_id, r.returncode, output_of(r), "another agent runs in it")
    smoke.expect_only_tabs(workspace_id, {other_tab}, "delete")


def start_other_agent(smoke, pane):
    args = ["herdr", "agent", "start", "other", "--kind", "claude", "--pane", pane]
    started = wait_until(lambda: smoke.run(args, check=False).returncode == 0, AGENT_START_SECONDS)
    expect(started, "the other agent did not start")


def delete_from_the_task_tab(smoke):
    handle = smoke.launch("c6")
    script, output, exit_code = (smoke.root / f"c6.{name}" for name in ("sh", "out", "exit"))
    script.write_text(
        f"cd '{smoke.repo}'\n'{sys.executable}' '{BIN}' delete c6 > '{output}' 2>&1\n"
        f"echo $? > '{exit_code}.tmp'\nmv '{exit_code}.tmp' '{exit_code}'\n"
    )
    smoke.herdr("agent", "prompt", handle["agent"], f"{RUN_PREFIX}{script}")
    finished = wait_until(exit_code.exists, IN_TAB_DELETE_SECONDS)
    expect(finished, "the delete in the task tab did not finish")
    smoke.expect_incomplete_delete("c6", handle["workspace"], int(exit_code.read_text()), output.read_text(), "this command runs in it")
    smoke.expect_only_tabs(handle["workspace"], {handle["tab"]}, "delete")


CASES = [
    ("C1 launch, then delete", launch_then_delete),
    ("C2 launch, pause, then delete", pause_then_delete),
    ("C3 launch, extra tab, pause, then delete", extra_tab_then_delete),
    ("C4 launch, extra tab, pause, resume, then delete", resume_in_a_new_tab_then_delete),
    ("C5 another agent keeps the workspace open", other_agent_keeps_the_workspace),
    ("C6 delete from the task tab keeps the tab open", delete_from_the_task_tab),
]


def run_case(smoke, name, case):
    try:
        case(smoke)
    except Exception as e:
        print(f"FAIL {name}: {e}", flush=True)
        return False
    print(f"PASS {name}", flush=True)
    return True


def stop_on_signal(number, frame):
    raise SystemExit(128 + number)


def clean_up(smoke):
    for number in STOP_SIGNALS:
        signal.signal(number, signal.SIG_IGN)
    problems = []
    try:
        smoke.remove_session()
    except (SmokeError, OSError, subprocess.TimeoutExpired) as e:
        problems.append(f"{e} Run `herdr session stop {smoke.session}`, then `herdr session delete {smoke.session}`.")
    shutil.rmtree(smoke.root, ignore_errors=True)
    if smoke.root.exists():
        problems.append(f"The folder {smoke.root} was not removed.")
    for problem in problems:
        print(f"Error: {problem}", file=sys.stderr)
    return not problems


def main():
    if not shutil.which("herdr"):
        print("Error: The `herdr` command is not installed. Install Herdr from https://herdr.dev.", file=sys.stderr)
        return 1
    for number in STOP_SIGNALS:
        signal.signal(number, stop_on_signal)
    smoke = Smoke(Path(tempfile.mkdtemp(prefix="factory-smoke-")).resolve())
    passed = False
    try:
        print(smoke.run(["herdr", "--version"]).stdout.strip(), flush=True)
        smoke.set_up()
        passed = all([run_case(smoke, name, case) for name, case in CASES])
    except (SmokeError, OSError, subprocess.TimeoutExpired) as e:
        print(f"Error: {e}", file=sys.stderr)
    finally:
        cleaned = clean_up(smoke)
    return 0 if passed and cleaned else 1


if __name__ == "__main__":
    sys.exit(main())
