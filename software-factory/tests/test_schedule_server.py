import time
from datetime import datetime
from types import SimpleNamespace

from conftest import write_pipeline, write_step
from factory import repo, schedules, server
from serverutil import alive, info, wait_dead

FAST = {"FACTORY_SERVER_IDLE_SECONDS": "2"}


def test_enabled_schedule_keeps_server_alive(inited):
    write_step(inited.fdir, "work", {})
    write_pipeline(inited.fdir, {"id": "p", "steps": ["work"]})
    ctx = repo.load_ctx(cwd=inited.repo)
    when = {"days": ["mon"], "at": "09:00"}
    sid = schedules.save(ctx, {"name": "Weekly", "pipeline": "p", "description": "Do", "inputs": {}, "when": when}, datetime.now())["id"]
    inited.factory("dashboard", env=FAST)
    pid = info()["pid"]
    time.sleep(6)
    assert alive(pid)
    schedules.set_enabled(ctx, sid, False, datetime.now())
    assert wait_dead(pid, 15)


def test_poll_one_survives_tick_error(inited, monkeypatch, capsys):
    ctx = repo.load_ctx(cwd=inited.repo)

    def broken(*a):
        raise RuntimeError("tick broke")

    monkeypatch.setattr(schedules, "tick", broken)
    monkeypatch.setenv("FACTORY_HOME", str(inited.home))
    server.Server.poll_one(None, SimpleNamespace(id="w", error=None, ctx=ctx))
    assert "poll failed for w: tick broke" in capsys.readouterr().err
