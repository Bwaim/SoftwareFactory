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
