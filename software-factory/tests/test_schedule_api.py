import pytest

from conftest import write_pipeline, write_step
from serverutil import info, request

WHEN = {"days": ["mon"], "at": "09:00"}


@pytest.fixture
def dash(inited):
    write_step(inited.fdir, "w", {})
    write_pipeline(inited.fdir, {"id": "p", "steps": ["w"]})
    inited.factory("dashboard")
    yield inited, info(inited.fdir)
    inited.factory("server", "stop", check=False)


def body(**over):
    return {"name": "Weekly", "pipeline": "p", "description": "Do it", "inputs": {}, "when": dict(WHEN), **over}


def test_save_list_enable_remove(dash):
    _, i = dash
    status, row = request(i, "POST", "/api/schedules/save", body())
    assert status == 200 and row["id"] == "weekly" and row["enabled"] is True
    assert row["rule"] == "Mondays at 09:00" and row["next_run"]
    status, row = request(i, "POST", "/api/schedules/enable", {"id": "weekly", "enabled": False})
    assert status == 200 and row["enabled"] is False
    status, rows = request(i, "GET", "/api/schedules")
    assert [r["id"] for r in rows] == ["weekly"]
    status, out = request(i, "POST", "/api/schedules/remove", {"id": "weekly"})
    assert status == 200 and out == {"removed": "weekly"}
    assert request(i, "GET", "/api/schedules")[1] == []


def test_save_rejects_bad_time(dash):
    _, i = dash
    status, out = request(i, "POST", "/api/schedules/save", body(when={"days": ["mon"], "at": "9am"}))
    assert status == 400 and "HH:MM" in out["error"]


def test_cli_list_enable_and_run(inited):
    write_step(inited.fdir, "w", {})
    write_pipeline(inited.fdir, {"id": "p", "steps": ["w"], "worktree": False})
    from datetime import datetime
    from factory import repo, schedules
    ctx = repo.load_ctx(cwd=inited.repo)
    schedules.save(ctx, body(), datetime.now())
    assert [r["id"] for r in inited.factory.json("schedule", "list")] == ["weekly"]
    inited.factory("schedule", "disable", "weekly")
    assert inited.factory.json("schedule", "list")[0]["enabled"] is False
    inited.factory("schedule", "enable", "weekly")
    assert inited.factory.json("schedule", "list")[0]["enabled"] is True
    out = inited.factory("schedule", "run", "weekly").stdout
    assert out.startswith("Launched ")
    assert any(t["description"].startswith("Do it (") for t in inited.factory.json("tasks"))
