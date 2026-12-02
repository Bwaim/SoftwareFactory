"""iTerm terminal adapter.

Like Warp, Claude runs in a detached tmux session that the factory owns (on its own tmux socket), and iTerm only shows it:
an AppleScript opens an iTerm tab whose command attaches to that session. Everything the factory needs (prompts, screen
reads, attach, close) goes through tmux. Every value handed to AppleScript (names, commands, ids) goes through
`on run argv`, never into the script text.
"""
import subprocess
import sys

from .base import AdapterError
from .tmux_base import TmuxAdapter, shell_join

ITERM_APP = "iTerm"
AUTOMATION_HINT = (
    "macOS may ask once to allow controlling iTerm (System Settings › Privacy & Security › Automation)."
)

OPEN_TAB = """on run argv
    tell application "iTerm"
        if (count of windows) = 0 then
            set newWindow to (create window with default profile command (item 1 of argv))
            set newTab to current tab of newWindow
        else
            tell current window to set newTab to (create tab with default profile command (item 1 of argv))
        end if
        set name of current session of newTab to (item 2 of argv)
        return id of current session of newTab
    end tell
end run
"""

FOCUS = """on run argv
    tell application "iTerm"
        set ttys to {}
        repeat with i from 3 to (count of argv)
            set end of ttys to (item i of argv)
        end repeat
        repeat with w in windows
            repeat with t in tabs of w
                repeat with s in sessions of t
                    if id of s is (item 1 of argv) then
                        select w
                        select t
                        select s
                        activate
                        return "found"
                    end if
                end repeat
            end repeat
        end repeat
        repeat with w in windows
            repeat with t in tabs of w
                repeat with s in sessions of t
                    if ttys contains (tty of s) then
                        select w
                        select t
                        select s
                        activate
                        return "found"
                    end if
                end repeat
            end repeat
        end repeat
        repeat with w in windows
            repeat with t in tabs of w
                repeat with s in sessions of t
                    if name of s is (item 2 of argv) then
                        select w
                        select t
                        select s
                        activate
                        return "found"
                    end if
                end repeat
            end repeat
        end repeat
        return "missing"
    end tell
end run
"""

RENAME = """on run argv
    tell application "iTerm"
        set ttys to {}
        repeat with i from 4 to (count of argv)
            set end of ttys to (item i of argv)
        end repeat
        repeat with w in windows
            repeat with t in tabs of w
                repeat with s in sessions of t
                    if id of s is (item 1 of argv) then
                        set name of s to (item 3 of argv)
                        return "found"
                    end if
                end repeat
            end repeat
        end repeat
        repeat with w in windows
            repeat with t in tabs of w
                repeat with s in sessions of t
                    if ttys contains (tty of s) then
                        set name of s to (item 3 of argv)
                        return "found"
                    end if
                end repeat
            end repeat
        end repeat
        repeat with w in windows
            repeat with t in tabs of w
                repeat with s in sessions of t
                    if name of s is (item 2 of argv) then
                        set name of s to (item 3 of argv)
                        return "found"
                    end if
                end repeat
            end repeat
        end repeat
        return "missing"
    end tell
end run
"""


class ItermAdapter(TmuxAdapter):
    name = "iterm"
    front_app = ITERM_APP

    def check(self):
        if sys.platform != "darwin":
            return False, "The iTerm adapter works on macOS only."
        if not self.tmux_path():
            return False, "The `tmux` command is not installed. Install it with `brew install tmux`."
        if subprocess.run(["open", "-Ra", ITERM_APP], capture_output=True).returncode != 0:
            return False, "iTerm is not installed. Install it from https://iterm2.com."
        return True, "iTerm and tmux are available."

    def osascript(self, script, *argv):
        try:
            r = subprocess.run(["osascript", "-e", script, *argv], capture_output=True, text=True, timeout=30)
        except subprocess.TimeoutExpired:
            raise AdapterError("osascript timed out.")
        except OSError as e:
            raise AdapterError(f"osascript could not run: {e}")
        if r.returncode != 0:
            raise AdapterError((r.stderr or r.stdout).strip() or "osascript failed")
        return r.stdout.strip()

    def client_ttys(self, handle):
        """The ttys of the tmux clients on the session: the iTerm tab shows up as one of them. The dashboard's own client is on a pty no iTerm session has."""
        r = self.tmux("list-clients", "-t", self.target(handle), "-F", "#{client_tty}", check=False)
        if r.returncode != 0:
            return []
        return [line.strip() for line in r.stdout.splitlines() if line.strip()]

    def open_tab(self, handle):
        try:
            return self.osascript(OPEN_TAB, shell_join(self.attach_argv(handle)), handle["agent"])
        except AdapterError as e:
            raise AdapterError(
                f"iTerm did not open the tab: {str(e).rstrip('.')}. {AUTOMATION_HINT}"
            )

    def show(self, handle, cwd):
        try:
            # iTerm titles a tab after its job, "tmux" for every task. tmux sends the session name as the title instead,
            # and sends the new one after a rename.
            self.tmux("set-option", "-t", self.target(handle), "set-titles", "on")
            self.tmux("set-option", "-t", self.target(handle), "set-titles-string", "#S")
            handle["iterm_session"] = self.open_tab(handle)
        except AdapterError:
            try:
                self.close(handle, stop=False)
            except AdapterError:
                pass
            raise

    def focus(self, handle):
        """Select the iTerm tab of the session. If the user closed it, open a new one; the tmux session is never ended here."""
        self.require_owned(handle)
        try:
            found = self.osascript(FOCUS, handle.get("iterm_session") or "", handle["agent"], *self.client_ttys(handle))
        except AdapterError as e:
            raise AdapterError(f"iTerm did not focus the tab: {str(e).rstrip('.')}. {AUTOMATION_HINT}")
        if found != "found":
            self.open_tab(handle)
            subprocess.run(["open", "-a", ITERM_APP], capture_output=True)

    def rename(self, handle, name):
        new, extra = super().rename(handle, name)
        try:
            self.osascript(RENAME, handle.get("iterm_session") or "", handle["agent"], name,
                           *self.client_ttys(new))
        except AdapterError:
            pass
        return new, extra


ADAPTER = ItermAdapter
