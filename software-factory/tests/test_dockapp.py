import json
import os
import plistlib
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

from factory import dockapp
from factory.errors import FactoryError

real_refresh = dockapp.refresh


@pytest.fixture
def mac(monkeypatch):
    monkeypatch.setattr(sys, "platform", "darwin")


def info(app):
    with open(app / "Contents" / "Info.plist", "rb") as f:
        return plistlib.load(f)


def test_install_builds_the_app(tools, mac, monkeypatch):
    compiles, _ = tools
    monkeypatch.setenv("UV", "/opt/uv/bin/uv")

    app = dockapp.install()

    assert app == dockapp.app_path()
    assert app.name == "CAPTN Dashboard.app"
    assert info(app)["CFBundleIdentifier"] == "com.captn.factory.dashboard"
    assert info(app)["CFBundleName"] == "CAPTN Dashboard"
    assert info(app)["CFBundleExecutable"] == "captn-dashboard"
    assert info(app)["CAPTNUv"] == "/opt/uv/bin/uv"
    assert info(app)["CAPTNFactory"] == str(dockapp.factory_path())
    assert info(app)["NSHighResolutionCapable"] is True
    assert compiles() == 1


def test_install_reuses_a_current_app(tools, mac, monkeypatch):
    compiles, _ = tools
    monkeypatch.setenv("UV", "/opt/uv/bin/uv")

    dockapp.install()
    dockapp.install()

    assert compiles() == 1


def test_new_uv_path_rebuilds(tools, mac, monkeypatch):
    compiles, _ = tools
    monkeypatch.setenv("UV", "/opt/uv/bin/uv")
    dockapp.install()

    monkeypatch.setenv("UV", "/other/uv")
    dockapp.install()

    assert compiles() == 2
    assert info(dockapp.app_path())["CAPTNUv"] == "/other/uv"


def test_symlinked_uv_keeps_link_path(tools, mac, monkeypatch, tmp_path):
    target = tmp_path / "cellar" / "uv"
    target.parent.mkdir()
    target.write_text("#!/bin/sh\n")
    target.chmod(0o755)
    link_dir = tmp_path / "linkbin"
    link_dir.mkdir()
    (link_dir / "uv").symlink_to(target)
    monkeypatch.setenv("PATH", f"{link_dir}:{os.environ['PATH']}")
    monkeypatch.delenv("UV", raising=False)

    dockapp.install()

    assert info(dockapp.app_path())["CAPTNUv"] == str(link_dir / "uv")


def test_install_without_uv_fails(tools, mac, monkeypatch):
    monkeypatch.delenv("UV", raising=False)

    with pytest.raises(FactoryError, match="^Cannot find uv.$"):
        dockapp.install()

    assert not dockapp.app_path().exists()


def test_install_without_swiftc_fails(mac, monkeypatch, tmp_path):
    monkeypatch.setenv("PATH", str(tmp_path))
    monkeypatch.setenv("UV", "/opt/uv/bin/uv")

    with pytest.raises(FactoryError, match="swiftc` and `codesign"):
        dockapp.install()


def test_install_needs_macos(tools, monkeypatch):
    monkeypatch.setattr(sys, "platform", "linux")

    with pytest.raises(FactoryError, match="^The dashboard app needs macOS.$"):
        dockapp.install()


def test_failed_build_shows_the_compiler_output(tools, mac, monkeypatch, capsys):
    monkeypatch.setenv("UV", "/opt/uv/bin/uv")
    monkeypatch.setenv("FAKE_SWIFTC_EXIT", "1")
    monkeypatch.setenv("FAKE_SWIFTC_STDERR", "boom")

    with pytest.raises(FactoryError, match="did not build"):
        dockapp.install()

    assert "boom" in capsys.readouterr().err


def test_refresh_does_nothing_when_not_installed(tools, mac, monkeypatch):
    compiles, _ = tools
    monkeypatch.setenv("UV", "/opt/uv/bin/uv")

    dockapp.refresh()

    assert compiles() == 0


def test_refresh_rebuilds_a_stale_app(tools, mac, monkeypatch):
    compiles, _ = tools
    monkeypatch.setenv("UV", "/opt/uv/bin/uv")
    dockapp.install()

    monkeypatch.setenv("UV", "/other/uv")
    dockapp.refresh()

    assert compiles() == 2


def test_refresh_rebuilds_a_stale_stamp(tools, mac, monkeypatch):
    compiles, _ = tools
    monkeypatch.setenv("UV", "/opt/uv/bin/uv")
    app = dockapp.install()
    plist = app / "Contents" / "Info.plist"
    data = info(app)
    data["CAPTNBuildStamp"] = "old"
    with open(plist, "wb") as f:
        plistlib.dump(data, f)

    dockapp.refresh()

    assert compiles() == 2
    assert info(app)["CAPTNFactory"] == str(dockapp.factory_path())


def test_shell_environment_change_changes_the_stamp(monkeypatch, tmp_path):
    copies = [Path(shutil.copy(source, tmp_path)) for source in dockapp.SOURCES]
    monkeypatch.setattr(dockapp, "SOURCES", copies)
    before = dockapp.stamp("/opt/uv/bin/uv")

    with open(tmp_path / "ShellEnvironment.swift", "a") as f:
        f.write("\n")

    assert dockapp.stamp("/opt/uv/bin/uv") != before


def test_refresh_leaves_an_app_of_another_factory(tools, mac, monkeypatch, tmp_path):
    compiles, _ = tools
    monkeypatch.setenv("UV", "/opt/uv/bin/uv")
    app = dockapp.install()
    monkeypatch.setattr(dockapp, "factory_path", lambda: tmp_path / "other" / "bin" / "factory")

    dockapp.refresh()

    assert compiles() == 1
    assert info(app)["CAPTNFactory"] != str(tmp_path / "other" / "bin" / "factory")


@pytest.mark.skipif(sys.platform != "darwin", reason="macOS only")
def test_app_install_command_prints_path(factory, tools):
    fake = {k: os.environ[k] for k in ("PATH", "FAKE_PYTHON", "FAKE_TOOLS_LOG", "FAKE_APP_LOG")}

    r = factory("app", "install", env={"UV": "/opt/uv/bin/uv", **fake})

    assert f"Dashboard app: {dockapp.app_path()}" in r.stdout
    assert "Drag it to the Dock to keep it there." in r.stdout


@pytest.fixture
def dash(monkeypatch):
    from factory import commands, server
    calls = []
    monkeypatch.delenv("FACTORY_NO_OPEN", raising=False)
    monkeypatch.delenv("FACTORY_DOCK_APP", raising=False)
    monkeypatch.setattr(commands, "current_workspace", lambda: {})
    monkeypatch.setattr(server, "ensure_server", lambda: {"port": 1})
    monkeypatch.setattr(server, "page_url", lambda info, page, **ws: "http://127.0.0.1:1/dashboard")
    monkeypatch.setattr(server, "open_page", lambda url: calls.append(("page", url)))
    monkeypatch.setattr(dockapp, "refresh", lambda: calls.append(("refresh",)))
    monkeypatch.setattr(dockapp, "installed", lambda: True)
    monkeypatch.setattr(dockapp, "open_url", lambda url: calls.append(("app", url)))
    return commands.dashboard_cmd, calls


def test_dashboard_opens_the_app_when_installed(dash, capsys):
    run, calls = dash

    run(None)

    assert calls == [("refresh",), ("app", "http://127.0.0.1:1/dashboard")]
    assert "Dashboard: http://127.0.0.1:1/dashboard" in capsys.readouterr().out


def test_dashboard_opens_the_browser_without_the_app(dash, monkeypatch):
    run, calls = dash
    monkeypatch.setattr(dockapp, "installed", lambda: False)

    run(None)

    assert calls == [("refresh",), ("page", "http://127.0.0.1:1/dashboard")]


@pytest.mark.parametrize("name", ["FACTORY_NO_OPEN", "FACTORY_DOCK_APP"])
def test_dashboard_quiet_skips_rebuild_and_open(dash, monkeypatch, capsys, name):
    run, calls = dash
    monkeypatch.setenv(name, "1")

    run(None)

    assert calls == []
    assert "Dashboard: " in capsys.readouterr().out


def test_dashboard_opens_app_when_rebuild_fails(dash, monkeypatch):
    run, calls = dash
    monkeypatch.setattr(dockapp, "refresh", real_refresh)

    def fail():
        calls.append(("install",))
        raise FactoryError("no")

    monkeypatch.setattr(dockapp, "uv_path", lambda: "/opt/uv/bin/uv")
    monkeypatch.setattr(dockapp, "current", lambda uv: False)
    monkeypatch.setattr(dockapp, "ours", lambda: True)
    monkeypatch.setattr(dockapp, "install", fail)

    run(None)

    assert calls.count(("install",)) == 1
    assert calls == [("install",), ("app", "http://127.0.0.1:1/dashboard")]


def test_server_does_not_inherit_the_environment_of_its_starter(factory_home, monkeypatch):
    from factory import server
    factory_home.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("FACTORY_DOCK_APP", "1")
    monkeypatch.setenv("HERDR_WORKSPACE_ID", "w9")
    monkeypatch.setenv("HERDR_TAB_ID", "w9:t1")
    envs = []

    class Exited:
        pid = -1

        def poll(self):
            return 1

    def popen(argv, **kwargs):
        envs.append(kwargs.get("env"))
        return Exited()

    monkeypatch.setattr(server.subprocess, "Popen", popen)

    with pytest.raises(FactoryError, match="did not start"):
        server.ensure_server()

    assert envs and envs[0] is not None
    assert "FACTORY_DOCK_APP" not in envs[0]
    assert "HERDR_WORKSPACE_ID" not in envs[0]
    assert "HERDR_TAB_ID" not in envs[0]
    assert envs[0]["FACTORY_HOME"] == str(factory_home)


def swift_source():
    return "\n".join(source.read_text() for source in dockapp.SOURCES)


def swiftc_found():
    try:
        return subprocess.run(["xcrun", "--find", "swiftc"], capture_output=True).returncode == 0
    except OSError:
        return False


@pytest.mark.skipif(not swiftc_found(), reason="needs swiftc")
def test_swift_source_compiles():
    r = subprocess.run(["xcrun", "swiftc", "-typecheck", *map(str, dockapp.SOURCES)], capture_output=True, text=True)

    assert r.returncode == 0, r.stderr


SHELL_ENVIRONMENT_MAIN = """import Foundation

let values = LoginEnvironment.load(timeout: Double(CommandLine.arguments[1])!)
FileHandle.standardOutput.write(try! JSONSerialization.data(withJSONObject: values))
"""

NOISY_SHELL = """#!/bin/sh
export ATTEMPT="$1 $2"
export SPECIAL='a=b
c=d'
printf 'NOISE=before\\0'
eval "$4"
printf 'NOISE=after\\0'
"""

INTERACTIVE_HANGS_SHELL = """#!/bin/sh
if [ "$2" = -i ]; then
  trap '' TERM
  echo $$ >> "$PIDS"
  exec sleep 30
fi
export ATTEMPT="$1"
eval "$3"
"""

INTERACTIVE_WITHOUT_PATH_SHELL = """#!/bin/sh
if [ "$2" = -i ]; then
  export ATTEMPT="$1 $2"
  env() { /usr/bin/env -u PATH "$@"; }
  eval "$4"
else
  export ATTEMPT="$1"
  eval "$3"
fi
"""

HANGING_SHELL = """#!/bin/sh
trap '' TERM
echo $$ >> "$PIDS"
exec sleep 30
"""


@pytest.fixture(scope="module")
def shell_environment_program(tmp_path_factory):
    if not swiftc_found():
        pytest.skip("needs swiftc")
    folder = tmp_path_factory.mktemp("shell-environment")
    main = folder / "main.swift"
    main.write_text(SHELL_ENVIRONMENT_MAIN)
    program = folder / "shell-environment"
    source = Path(dockapp.__file__).parent / "ShellEnvironment.swift"
    r = subprocess.run(["xcrun", "swiftc", str(source), str(main), "-o", str(program)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return program


@pytest.fixture
def load_environment(shell_environment_program, tmp_path):
    pids = tmp_path / "pids"

    def load(shell_text, timeout):
        shell = tmp_path / "fake-shell"
        shell.write_text(shell_text)
        shell.chmod(0o755)
        env = {"SHELL": str(shell), "PATH": "/usr/bin:/bin", "HOME": str(tmp_path), "PIDS": str(pids), "ATTEMPT": "none"}
        r = subprocess.run([str(shell_environment_program), str(timeout)], env=env, capture_output=True, text=True, timeout=25)
        assert r.returncode == 0, r.stderr
        return json.loads(r.stdout), [int(pid) for pid in pids.read_text().split()] if pids.exists() else []

    return load


def is_dead(pid):
    for _ in range(50):
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return True
        time.sleep(0.1)
    return False


def test_shell_environment_ignores_noise_around_the_markers(load_environment):
    values, _ = load_environment(NOISY_SHELL, timeout=10)

    assert values["ATTEMPT"] == "-l -i"
    assert values["PATH"] == "/usr/bin:/bin"
    assert values["SPECIAL"] == "a=b\nc=d"
    assert "NOISE" not in values


def test_shell_environment_kills_a_hanging_interactive_shell(load_environment):
    values, pids = load_environment(INTERACTIVE_HANGS_SHELL, timeout=3)

    assert values["ATTEMPT"] == "-l"
    assert len(pids) == 1
    assert is_dead(pids[0])


def test_shell_environment_without_path_uses_the_login_shell(load_environment):
    values, _ = load_environment(INTERACTIVE_WITHOUT_PATH_SHELL, timeout=10)

    assert values["ATTEMPT"] == "-l"
    assert values["PATH"] == "/usr/bin:/bin"


def test_shell_environment_falls_back_to_the_current_environment(load_environment):
    values, pids = load_environment(HANGING_SHELL, timeout=1)

    assert values["ATTEMPT"] == "none"
    assert values["PATH"] == "/usr/bin:/bin"
    assert all(is_dead(pid) for pid in pids)


APP_TEXTS = [
    "Starting the factory…",
    '"Server stopped"',
    '"Start"',
    '"Try again"',
    '"Quitting CAPTN Dashboard stops the factory server."',
    '"Quit"',
    '"Cancel"',
    '"Don\'t show again"',
    '"Tasks wait on a done check: \\(ids). Quitting stops their done checks."',
    'joined(separator: ", ")',
    '"Cannot list the waiting tasks."',
    '"Stop"',
    '"Keep server running"',
    '"captn"',
    '"unreachable"',
    '"skipQuitWarning"',
    '"FACTORY_DOCK_APP"',
    '"Dashboard: "',
    '"X-Factory-Token"',
    '"CAPTNUv"',
    '"CAPTNFactory"',
    '"/opt/homebrew/bin", "/usr/local/bin", NSHomeDirectory() + "/.local/bin"',
    "var environment = LoginEnvironment.values",
    "isElementFullscreenEnabled = true",
    'evaluateJavaScript("showServerStopped()")',
]


@pytest.mark.parametrize("text", APP_TEXTS)
def test_swift_texts(text):
    assert text in swift_source()


def test_swift_callbacks_avoid_the_main_dispatch_queue():
    source = swift_source()

    assert "DispatchQueue.main" not in source
    assert "RunLoop.main.perform(inModes: [.common, .modalPanel]" in source


def test_swift_navigate_checks_factory_page():
    src = swift_source()
    assert 'hasPrefix("navigate:")' in src
    block = src.split('hasPrefix("navigate:")')[1].split("\n    }\n")[0]
    assert "ServerAddress.isFactoryPage(" in block and "loadDashboard(" in block and "reload(base:" in block
    assert "base = ServerAddress.withoutNotice(url)" in block
    assert block.index("loadDashboard(url)") < block.index("base = ServerAddress.withoutNotice(url)")
    helper = src.split("static func withoutNotice(")[1].split("\n    }\n")[0]
    assert '["updated", "warn"]' in helper


def test_swift_saves_files_and_opens_files_for_the_page():
    src = swift_source()
    assert "WKScriptMessageHandlerWithReply" in src
    assert "addScriptMessageHandler(relay, contentWorld: .page, name: messageHandlerName)" in src
    assert 'request["type"] as? String == "save-file"' in src and "message.frameInfo.securityOrigin.host == localHost" in src
    assert "NSSavePanel()" in src and "panel.nameFieldStringValue = (filename as NSString).lastPathComponent" in src
    assert "try Data(text.utf8).write(to: url, options: .atomic)" in src
    assert "runOpenPanelWith parameters: WKOpenPanelParameters" in src and "NSOpenPanel()" in src
    assert "panel.allowsMultipleSelection = parameters.allowsMultipleSelection" in src
    assert "completionHandler(response == .OK ? panel.urls : nil)" in src
    policy = src.split("decidePolicyFor action: WKNavigationAction")[1].split("\n    }\n")[0]
    assert 'action.shouldPerformDownload || action.request.url?.scheme == "blob"' in policy
    assert policy.index("decisionHandler(.cancel)") < policy.index("staysInApp")
