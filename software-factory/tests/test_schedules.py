import subprocess
from datetime import datetime

import pytest
import yaml

from conftest import write_pipeline, write_step
from factory import repo, schedules
from factory.errors import FactoryError

NOW = datetime(2026, 12, 20, 12, 0)  # a Sunday
MONDAY = {"days": ["mon"], "at": "09:00"}


@pytest.fixture
def ctx(inited):
    write_step(inited.fdir, "work", {})
    write_pipeline(inited.fdir, {"id": "p", "steps": ["work"]})
    return repo.load_ctx(cwd=inited.repo)


def entry(**over):
    base = {"name": "ADA – debt ticket", "pipeline": "p", "description": "Work it", "inputs": {}, "when": dict(MONDAY)}
    base.update(over)
    return base


def file_entries(ctx):
    return yaml.safe_load(schedules.defs_path(ctx).read_text())["schedules"]


def test_save_writes_the_file_and_enables_here(ctx):
    saved = schedules.save(ctx, entry(), NOW)
    assert saved["id"] == "ada-debt-ticket"
    assert file_entries(ctx)[0]["when"] == {"days": ["mon"], "at": "09:00"}
    here = schedules.machine_state(ctx)["ada-debt-ticket"]
    assert here["enabled"] is True and here["last_fired"] == "2026-12-20T12:00"
    tracked = subprocess.run(["git", "ls-files", ".factory/schedules.yaml"], cwd=ctx.main, capture_output=True, text=True).stdout
    assert tracked == ""  # written, never added or committed


def test_save_replaces_same_id_and_keeps_order(ctx):
    schedules.save(ctx, entry(id="a", name="A"), NOW)
    schedules.save(ctx, entry(id="b", name="B"), NOW)
    schedules.save(ctx, entry(id="a", name="A", description="Changed"), NOW)
    rows = file_entries(ctx)
    assert [r["id"] for r in rows] == ["a", "b"]
    assert rows[0]["description"] == "Changed"


def test_new_ids_are_unique(ctx):
    first = schedules.save(ctx, entry(), NOW)
    second = schedules.save(ctx, entry(), NOW)
    assert (first["id"], second["id"]) == ("ada-debt-ticket", "ada-debt-ticket-2")


@pytest.mark.parametrize("over", [
    {"when": {"days": ["mo"], "at": "09:00"}},
    {"when": {"days": ["mon"], "at": "9am"}},
    {"when": {"days": ["mon"], "at": "24:00"}},
    {"when": {"days": [], "at": "09:00"}},
    {"pipeline": "nope"},
    {"name": "  "},
    {"description": ""},
    {"inputs": {"a": 1}},
])
def test_validation_messages(ctx, over):
    with pytest.raises(FactoryError):
        schedules.save(ctx, entry(**over), NOW)


def test_days_are_normalised(ctx):
    saved = schedules.save(ctx, entry(when={"days": ["fri", "mon", "mon"], "at": "07:30"}), NOW)
    assert saved["when"] == {"days": ["mon", "fri"], "at": "07:30"}


def test_bad_entry_is_reported_not_fatal(ctx):
    schedules.defs_path(ctx).write_text(yaml.safe_dump({"schedules": [
        {"id": "good", **entry()},
        {"id": "bad", **entry(when={"days": ["mon"], "at": "9am"})},
    ]}))
    defs = schedules.list_defs(ctx)
    assert [d["id"] for d in defs] == ["good", "bad"]
    assert defs[0]["error"] is None and defs[1]["error"]
    rows = {r["id"]: r for r in schedules.rows(ctx, NOW)}
    assert rows["bad"]["next_run"] is None and rows["good"]["next_run"] == "2026-12-21T09:00"


def test_due_times():
    before = datetime(2026, 12, 21, 8, 59)
    assert schedules.latest_due(MONDAY, before) == datetime(2026, 12, 14, 9, 0)
    assert schedules.next_due(MONDAY, before) == datetime(2026, 12, 21, 9, 0)
    on_time = datetime(2026, 12, 21, 9, 0)
    assert schedules.latest_due(MONDAY, on_time) == datetime(2026, 12, 21, 9, 0)
    assert schedules.next_due(MONDAY, on_time) == datetime(2026, 12, 28, 9, 0)


def test_describe():
    assert schedules.describe({"days": list(schedules.DAYS), "at": "09:00"}) == "Every day at 09:00"
    assert schedules.describe({"days": ["mon", "tue", "wed", "thu", "fri"], "at": "09:00"}) == "Weekdays at 09:00"
    assert schedules.describe(MONDAY) == "Mondays at 09:00"
    assert schedules.describe({"days": ["mon", "wed"], "at": "09:00"}) == "Mon, Wed at 09:00"


def test_remove_clears_file_and_state(ctx):
    saved = schedules.save(ctx, entry(), NOW)
    schedules.remove(ctx, saved["id"])
    assert file_entries(ctx) == [] and saved["id"] not in schedules.machine_state(ctx)
    with pytest.raises(FactoryError, match="No schedule with id"):
        schedules.remove(ctx, saved["id"])


def test_enable_off_and_on_resets_last_fired(ctx):
    sid = schedules.save(ctx, entry(), NOW)["id"]
    assert schedules.set_enabled(ctx, sid, False, NOW)["enabled"] is False
    later = datetime(2026, 12, 22, 10, 15)
    here = schedules.set_enabled(ctx, sid, True, later)
    assert here["enabled"] is True and here["last_fired"] == "2026-12-22T10:15"


def test_rows_merge_definition_and_machine_state(ctx):
    sid = schedules.save(ctx, entry(), NOW)["id"]
    row = schedules.rows(ctx, NOW)[0]
    assert row["id"] == sid and row["enabled"] is True and row["rule"] == "Mondays at 09:00"
    assert row["last_result"] is None and row["error"] is None


# --- Firing ---------------------------------------------------------------------------------------------------

MON_0901 = datetime(2026, 12, 21, 9, 1)


@pytest.fixture
def launches(ctx, monkeypatch):
    from factory import launch
    calls = []

    def fake(c, pipeline, description, inputs, *rest, **kw):
        calls.append((pipeline, description, dict(inputs)))
        return {"id": f"t-{len(calls)}"}

    monkeypatch.setattr(launch, "launch", fake)
    return calls


def here(ctx, sid):
    return schedules.machine_state(ctx)[sid]


def test_tick_launches_when_due(ctx, launches):
    sid = schedules.save(ctx, entry(), NOW)["id"]
    schedules.tick(ctx, MON_0901)
    assert launches == [("p", "Work it (Dec 21)", {})]
    s = here(ctx, sid)
    assert (s["last_result"], s["last_task"], s["last_fired"]) == ("launched", "t-1", "2026-12-21T09:00")
    schedules.tick(ctx, datetime(2026, 12, 21, 9, 5))
    assert len(launches) == 1


def test_catch_up_launches_once(ctx, launches):
    schedules.save(ctx, entry(), datetime(2026, 11, 30, 12, 0))
    schedules.tick(ctx, datetime(2026, 12, 21, 10, 0))
    assert len(launches) == 1


def test_enabling_never_fires_for_the_past(ctx, launches):
    schedules.save(ctx, entry(), datetime(2026, 12, 21, 10, 0))
    schedules.tick(ctx, datetime(2026, 12, 21, 10, 1))
    assert launches == []


def test_disabled_schedule_does_not_fire(ctx, launches):
    sid = schedules.save(ctx, entry(), NOW)["id"]
    schedules.set_enabled(ctx, sid, False, NOW)
    schedules.tick(ctx, MON_0901)
    assert launches == []


def test_open_last_task_skips(ctx, launches):
    from conftest import make_task
    sid = schedules.save(ctx, entry(), NOW)["id"]
    make_task(ctx, "old-run", status="active")
    schedules.update_machine_state(ctx, lambda h: h[sid].update(last_task="old-run"))
    schedules.tick(ctx, MON_0901)
    s = here(ctx, sid)
    assert launches == [] and s["last_result"] == "skipped" and s["last_fired"] == "2026-12-21T09:00"


def test_finished_last_task_does_not_block(ctx, launches):
    from conftest import make_task
    sid = schedules.save(ctx, entry(), NOW)["id"]
    make_task(ctx, "old-run", status="finished")
    schedules.update_machine_state(ctx, lambda h: h[sid].update(last_task="old-run"))
    schedules.tick(ctx, MON_0901)
    assert len(launches) == 1


def test_deleted_last_task_does_not_block(ctx, launches):
    sid = schedules.save(ctx, entry(), NOW)["id"]
    schedules.update_machine_state(ctx, lambda h: h[sid].update(last_task="gone"))
    schedules.tick(ctx, MON_0901)
    assert len(launches) == 1


def test_failed_launch_waits_for_next_due_time(ctx, monkeypatch):
    from factory import launch
    calls = []

    def boom(*a, **k):
        calls.append(1)
        raise FactoryError("boom")

    monkeypatch.setattr(launch, "launch", boom)
    sid = schedules.save(ctx, entry(), NOW)["id"]
    schedules.tick(ctx, MON_0901)
    s = here(ctx, sid)
    assert (s["last_result"], s["last_error"]) == ("failed", "boom")
    schedules.tick(ctx, datetime(2026, 12, 21, 15, 0))
    assert len(calls) == 1


def test_tick_ignores_invalid_entries(ctx, launches):
    schedules.defs_path(ctx).write_text(yaml.safe_dump({"schedules": [{"id": "bad", **entry(when={"days": ["xx"], "at": "09:00"})}]}))
    schedules.update_machine_state(ctx, lambda h: h.update(bad={"enabled": True, "last_fired": "2026-12-01T00:00"}))
    schedules.tick(ctx, MON_0901)
    assert launches == []


def test_state_without_definition_is_ignored(ctx, launches):
    schedules.update_machine_state(ctx, lambda h: h.update(ghost={"enabled": True, "last_fired": "2026-12-01T00:00"}))
    schedules.tick(ctx, MON_0901)
    assert launches == [] and schedules.any_enabled() is False


def test_any_enabled_sees_registered_workspaces(ctx, launches):
    from factory import workspaces
    workspaces.register(ctx.main)
    sid = schedules.save(ctx, entry(), NOW)["id"]
    assert schedules.any_enabled() is True
    schedules.set_enabled(ctx, sid, False, NOW)
    assert schedules.any_enabled() is False


def test_force_runs_now(ctx, launches):
    sid = schedules.save(ctx, entry(), NOW)["id"]
    s = schedules.fire(ctx, sid, NOW, force=True)
    assert launches == [("p", "Work it (Dec 20)", {})] and s["last_fired"] == "2026-12-20T12:00"


def test_run_description():
    assert schedules.run_description("Work it", datetime(2026, 1, 5)) == "Work it (Jan 5)"


# --- Final review fixes ---------------------------------------------------------------------------------------

def test_unreadable_file_is_one_error_row(ctx, launches):
    schedules.defs_path(ctx).write_text("schedules:\n<<<<<<< HEAD\n  - id: a\n")
    rows = schedules.rows(ctx, MON_0901)
    assert len(rows) == 1 and rows[0]["id"] is None and rows[0]["error"] and rows[0]["next_run"] is None
    assert schedules.tick(ctx, MON_0901) == [] and launches == []


def test_any_enabled_survives_an_unreadable_workspace(ctx, inited, launches):
    from factory import workspaces
    workspaces.register(ctx.main)
    schedules.save(ctx, entry(), NOW)
    schedules.defs_path(ctx).write_text("schedules: [\n")
    assert schedules.any_enabled() is False


def test_missing_required_input_is_refused(ctx, inited):
    write_pipeline(inited.fdir, {"id": "needs", "inputs": {"epic": {"description": "Epic"}}, "steps": ["work"]})
    with pytest.raises(FactoryError, match="epic"):
        schedules.save(ctx, entry(pipeline="needs", inputs={}), NOW)
    assert schedules.save(ctx, entry(pipeline="needs", inputs={"epic": "HT-1"}), NOW)["inputs"] == {"epic": "HT-1"}


def test_editing_the_rule_never_fires_for_the_past(ctx, launches):
    saved = schedules.save(ctx, entry(), NOW)
    schedules.tick(ctx, MON_0901)
    assert len(launches) == 1
    wednesday = datetime(2026, 12, 23, 14, 0)
    schedules.save(ctx, {**saved, "when": {"days": ["mon", "wed"], "at": "09:00"}}, wednesday)
    schedules.tick(ctx, datetime(2026, 12, 23, 14, 1))
    assert len(launches) == 1
