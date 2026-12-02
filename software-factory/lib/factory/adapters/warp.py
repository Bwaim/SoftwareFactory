"""Warp terminal adapter.

Warp has no way to drive a tab from outside on its Stable channel: `warpctrl` is off there, and even when on it cannot send
input or read a pane. So Claude runs in a detached tmux session that the factory owns, on its own tmux socket, and Warp only
shows it: a tab config (a Warp file that opens a tab running commands) attaches a Warp tab to that session. Everything the
factory needs (prompts, screen reads, attach, close) goes through tmux; working or idle comes from the factory's Claude hooks.
"""
import os
import subprocess
import sys
from pathlib import Path

from .. import notifier
from .base import AdapterError
from .tmux_base import SOCKET, TmuxAdapter, clean_env, shell_join  # noqa: F401 (re-exported)

TAB_CONFIG_PREFIX = "captn-"
WARP_APP = "Warp"


def tab_config_dir():
    return Path(os.environ.get("FACTORY_WARP_TAB_CONFIGS") or Path.home() / ".warp" / "tab_configs")


def toml_string(text):
    return '"' + str(text).replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n") + '"'


class WarpAdapter(TmuxAdapter):
    # A Warp tab already open keeps its first name: it cannot be renamed from outside (rename only renames the tmux session).
    name = "warp"
    front_app = WARP_APP

    def check(self):
        if sys.platform != "darwin":
            return False, "The Warp adapter works on macOS only."
        if not self.tmux_path():
            return False, "The `tmux` command is not installed. Install it with `brew install tmux`."
        if subprocess.run(["open", "-Ra", WARP_APP], capture_output=True).returncode != 0:
            return False, "Warp is not installed. Install it from https://www.warp.dev."
        return True, "Warp and tmux are available."

    def write_tab_config(self, handle, cwd):
        name = TAB_CONFIG_PREFIX + handle["agent"]
        folder = tab_config_dir()
        folder.mkdir(parents=True, exist_ok=True)
        # exec: when the tmux session ends, the shell ends too, so Warp closes the tab instead of leaving an empty shell.
        command = "exec " + shell_join(self.attach_argv(handle))
        text = (
            f"name = {toml_string(name)}\n"
            f"title = {toml_string(handle['agent'])}\n\n"
            "[[panes]]\n"
            'id = "main"\n'
            'type = "terminal"\n'
            f"directory = {toml_string(cwd)}\n"
            f"commands = [{toml_string(command)}]\n"
        )
        (folder / f"{name}.toml").write_text(text)
        return name

    def open_tab(self, handle):
        if not handle.get("tab_config"):
            return
        r = subprocess.run(["open", f"warp://tab_config/{handle['tab_config']}"], capture_output=True, text=True)
        if r.returncode != 0:
            raise AdapterError(f"Warp did not open the tab: {(r.stderr or r.stdout).strip()}")

    def show(self, handle, cwd):
        handle["tab_config"] = self.write_tab_config(handle, cwd)
        self.open_tab(handle)

    def remove_tab_config(self, handle):
        if handle.get("tab_config"):
            (tab_config_dir() / f"{handle['tab_config']}.toml").unlink(missing_ok=True)

    def forget_view(self, handle):
        self.remove_tab_config(handle)

    def focus(self, handle):
        """Bring Warp to the front. Without an attached Warp tab (closed by the user), open a new one first."""
        self.require_owned(handle)
        if not self.attached(handle) and handle.get("tab_config"):
            if not (tab_config_dir() / f"{handle['tab_config']}.toml").exists():
                self.write_tab_config(handle, self.pane_folder(handle))
            self.open_tab(handle)
            return
        r = subprocess.run(["open", "-a", WARP_APP], capture_output=True, text=True)
        if r.returncode != 0:
            raise AdapterError(f"Warp could not be brought to the front: {(r.stderr or r.stdout).strip()}")


ADAPTER = WarpAdapter
