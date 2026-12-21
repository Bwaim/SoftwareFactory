# Scheduled pipelines Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Let a developer schedule a pipeline from the Pipelines tab; CAPTN's local server launches it as a normal task at the due time, catches up once at start, and shows schedules in a Scheduled column on the board.

**Architecture:** A new `lib/factory/schedules.py` owns the definitions file (`.factory/schedules.yaml`, in the repo), the per-machine state (`~/.config/software-factory/schedules.json`), the time-rule maths and the firing logic. The server calls `schedules.tick(ctx, now)` in each workspace poll, polls once at start, and does not idle-stop while a schedule is enabled. API routes, a `factory schedule` CLI and the dashboard sit on top.

**Tech Stack:** Python 3 stdlib + PyYAML (already used), the single-file dashboard (`lib/factory/web/dashboard.html`, vanilla JS), pytest.

**Spec:** `docs/superpowers/specs/2026-12-21-scheduled-pipelines-design.md`

## Global Constraints

- Definitions: `ctx.fdir / "schedules.yaml"`, top-level key `schedules:` holding a list. Entry keys: `id`, `name`, `pipeline`, `description`, `inputs` (map of text to text), `when: {days: [...], at: "HH:MM"}`.
- `days` values are exactly `mon tue wed thu fri sat sun`, stored in that order, no duplicates, at least one. `at` is `HH:MM`, 24 h, local machine time.
- Per-machine state: `workspaces.home() / "schedules.json"`, shape `{"<str(ctx.main)>": {"<id>": {"enabled": bool, "last_fired": "YYYY-MM-DDTHH:MM", "last_task": str|null, "last_result": "launched"|"skipped"|"failed"|null, "last_error": str|null}}}`.
- No entry, or `enabled: false`, means off. Turning on sets `last_fired` to now (minute precision), so it never fires for the past.
- Saving from the dashboard/API writes the file and never runs git. Saving a new schedule enables it on this machine.
- A run's description is `"<description> (<Mon DD>)"`, for example `Work the next ticket of the debt epic (Dec 21)` (`strftime("%b %-d")` style, English month abbreviation).
- A run is skipped (no launch) when `last_task` names a task that still exists and whose status is not `finished`.
- Catch-up launches at most once per schedule per poll, however many due times were missed.
- Server keeps running past `IDLE_SECONDS` while any registered workspace has an enabled schedule that still exists in its `schedules.yaml`.
- Only run the tests linked to each task (`uvx --with pyyaml pytest -q <files>` from `software-factory/`), never the full suite.
- Copy: button label `Schedule`; column title `Scheduled`; switch label `On this Mac`.

## Review Focus

1. A `schedules.yaml` edited by hand with a bad entry (unknown day, `at: "9am"`, missing pipeline): the board and the poll must keep working; that entry shows its error on its card and never fires. Test in Task 1 (`test_bad_entry_is_reported_not_fatal`) and Task 2 (`test_tick_ignores_invalid_entries`).
2. A schedule deleted from the file (colleague removed it, branch switched) while still enabled in `schedules.json`: it must not fire and must not keep the server alive. Test in Task 2 (`test_state_without_definition_is_ignored`).
3. The pipeline of a schedule was renamed or removed: the launch fails, is recorded as `failed` with the message, and the next due time tries again rather than retrying every poll. Test in Task 2 (`test_failed_launch_waits_for_next_due_time`).
4. `last_task` was deleted or cleaned from the board: the next run launches (not skipped forever). Test in Task 2 (`test_deleted_last_task_does_not_block`).
5. A workspace whose `.factory` failed to load (`ws.error`): the scheduler skips it without raising out of the poll loop. Covered by placing `tick` inside `poll_one`'s existing `try`, asserted in Task 2 (`test_poll_one_survives_tick_error`).

---

### Task 1: Schedule definitions, rules and machine state

**Files:**
- Create: `software-factory/lib/factory/schedules.py`
- Test: `software-factory/tests/test_schedules.py`

**Interfaces:**
- Produces (all in `factory.schedules`):
  - `DAYS = ("mon","tue","wed","thu","fri","sat","sun")`
  - `defs_path(ctx) -> Path`; `state_path() -> Path`
  - `validate(ctx, entry: dict) -> dict` — normalised copy; raises `FactoryError` with a one-line message. Checks: name non-empty; pipeline exists (`Registry.load(ctx).pipeline(id)`); description non-empty text; inputs via `launch.check_arguments(description, inputs)`; days/at per Global Constraints. Fills `id` from `launch.slugify(name)` when absent, made unique against other ids by `-2`, `-3`…
  - `list_defs(ctx) -> list[dict]` — each entry as written plus `"error": str|None` (validation error, never raised).
  - `save(ctx, entry: dict, now: datetime) -> dict` — add, or replace the entry with the same `id`, keeping file order; a new id is also enabled on this machine.
  - `remove(ctx, sid: str) -> dict` — removes from file and from machine state; unknown id raises `FactoryError("No schedule with id `x`.")`.
  - `set_enabled(ctx, sid: str, enabled: bool, now: datetime) -> dict` — machine state entry.
  - `machine_state(ctx) -> dict[str, dict]`; `update_machine_state(ctx, fn)` — wraps `fsio.update_json(state_path(), ...)` on the `str(ctx.main)` key.
  - `latest_due(when: dict, now: datetime) -> datetime` — the latest `day@at` ≤ now (looks back up to 7 days).
  - `next_due(when: dict, now: datetime) -> datetime` — the earliest `day@at` > now.
  - `describe(when: dict) -> str` — `Every day at 09:00`, `Weekdays at 09:00`, `Mondays at 09:00` (one day: plural full name), else `Mon, Wed, Fri at 09:00`.
  - `rows(ctx, now: datetime) -> list[dict]` — each definition merged with its machine state: keys of the definition, `error`, `enabled`, `rule` (`describe`), `next_run` (ISO minute, `None` when `error`), `last_fired`, `last_task`, `last_result`, `last_error`.

- [ ] **Step 1: Write the failing tests** in `tests/test_schedules.py` (use the `inited` fixture and `write_step`/`write_pipeline` from `conftest`, `ctx = repo.load_ctx(cwd=inited.repo)`; pipeline `p` with step `work`):
  - `test_save_writes_the_file_and_enables_here`: `save(ctx, {"name": "ADA – debt ticket", "pipeline": "p", "description": "Work it", "inputs": {}, "when": {"days": ["mon"], "at": "09:00"}}, now)` returns id `ada-debt-ticket`; `yaml.safe_load(defs_path(ctx).read_text())["schedules"][0]["when"] == {"days": ["mon"], "at": "09:00"}`; `machine_state(ctx)["ada-debt-ticket"]["enabled"] is True` and `last_fired == now.strftime("%Y-%m-%dT%H:%M")`; `git status --porcelain` shows the file untracked (no commit).
  - `test_save_replaces_same_id_and_keeps_order`: save `a`, `b`, then `a` with a new description → ids in file `["a","b"]`, `a`'s description updated.
  - `test_validation_messages` (parametrised): unknown day `["mo"]`, `at: "9am"`, `at: "24:00"`, empty days, unknown pipeline, empty name → `FactoryError`; days given as `["fri","mon","mon"]` normalise to `["mon","fri"]`.
  - `test_bad_entry_is_reported_not_fatal`: hand-write a file with one good and one bad entry → `list_defs` returns two entries, the bad one with a non-empty `error`; `rows` gives it `next_run is None`.
  - `test_due_times`: with `when = {"days": ["mon"], "at": "09:00"}`, now = Mon 2026-12-21 08:59 → `latest_due` = Mon 2026-12-14 09:00, `next_due` = 2026-12-21 09:00; at 09:00 exactly → `latest_due` = 2026-12-21 09:00, `next_due` = 2026-12-28 09:00.
  - `test_describe`: all seven days → `Every day at 09:00`; mon–fri → `Weekdays at 09:00`; `["mon"]` → `Mondays at 09:00`; `["mon","wed"]` → `Mon, Wed at 09:00`.
  - `test_remove_clears_file_and_state` and `test_enable_off_and_on_resets_last_fired`.
- [ ] **Step 2: Run them and see them fail.** Run: `uvx --with pyyaml pytest -q tests/test_schedules.py` — Expected: FAIL, `ModuleNotFoundError: factory.schedules`.
- [ ] **Step 3: Implement `schedules.py`** per the Interfaces. Read/write the YAML with `fsio.update_yaml(defs_path(ctx), fn, default_factory=lambda: {"schedules": []})` (PyYAML drops comments; keeping order is enough — builder's call recorded in the spec's "where practical").
- [ ] **Step 4: Run the tests.** Same command — Expected: all pass.
- [ ] **Step 5: Commit** `feat: schedule definitions and per-machine state`.

### Task 2: The scheduler in the server

**Files:**
- Modify: `software-factory/lib/factory/schedules.py` (add firing)
- Modify: `software-factory/lib/factory/server.py` (`poll_one` ~230, `poll_loop` ~180, `should_stop` ~163)
- Test: `software-factory/tests/test_schedules.py`, `software-factory/tests/test_schedule_server.py`

**Interfaces:**
- Consumes: Task 1's `list_defs`, `machine_state`, `update_machine_state`, `latest_due`.
- Produces:
  - `fire(ctx, sid: str, now: datetime, force: bool = False) -> dict` — the updated machine-state entry. Without `force` it does nothing unless enabled and `latest_due > last_fired`. Skip rule and failure recording per Global Constraints; launch with `launch.launch(ctx, pipeline, run_description(desc, due), inputs)`; on `FactoryError`/any exception record `failed` + `last_error = str(e)`. In every case where it acted, `last_fired` = the due time (with `force`: now).
  - `run_description(description: str, day: datetime) -> str`.
  - `tick(ctx, now: datetime) -> list[dict]` — `fire` for every enabled, valid definition.
  - `any_enabled() -> bool` — over `workspaces.list_all()`, true when some enabled state id is a valid definition in that workspace's file.

- [ ] **Step 1: Write the failing tests.** In `test_schedules.py`, with `launch.launch` monkeypatched to record calls and return `{"id": "t-1"}`, plus real `state.list_tasks` data via `conftest.task_json`/`make_task` where a task must exist:
  - `test_tick_launches_when_due`: saved Mon 09:00, enabled at Sun 12:00; `tick(ctx, Mon 09:01)` → one launch with description `Work it (Dec 21)`; state `last_result == "launched"`, `last_task == "t-1"`, `last_fired == "2026-12-21T09:00"`; a second `tick` at 09:05 launches nothing.
  - `test_catch_up_launches_once`: enabled 2026-11-30, `tick` at 2026-12-21 10:00 → exactly one launch.
  - `test_enabling_never_fires_for_the_past`: enable at Mon 10:00 → `tick` at Mon 10:01 launches nothing.
  - `test_open_last_task_skips`: `last_task` exists with status `active` → no launch, `last_result == "skipped"`, `last_fired` moved to the due time.
  - `test_deleted_last_task_does_not_block`: `last_task` names a missing task → launches.
  - `test_failed_launch_waits_for_next_due_time`: `launch.launch` raises `FactoryError("boom")` → `failed`, `last_error == "boom"`; another `tick` the same day does not call launch.
  - `test_tick_ignores_invalid_entries` and `test_state_without_definition_is_ignored` (state enabled for an id not in the file → no launch, `any_enabled()` is False).
  - `test_force_runs_now`: `fire(ctx, sid, now, force=True)` launches even if not due.
  In `test_schedule_server.py` (pattern from `tests/test_background_poll.py`, env `FACTORY_SERVER_IDLE_SECONDS=2`):
  - `test_enabled_schedule_keeps_server_alive`: save+enable a schedule, start the server (`inited.factory("dashboard")`), sleep 6 s → pid alive; disable it via `factory schedule disable` (Task 3) or `schedules.set_enabled` → server exits within 15 s.
  - `test_poll_one_survives_tick_error`: monkeypatch `schedules.tick` to raise; call `Server.poll_one(ws)` → no exception, log line written.
- [ ] **Step 2: Run them and see them fail.** Run: `uvx --with pyyaml pytest -q tests/test_schedules.py tests/test_schedule_server.py` — Expected: FAIL on missing `tick`/`fire`.
- [ ] **Step 3: Implement** `fire`, `run_description`, `tick`, `any_enabled`. In `server.py`: call `schedules.tick(ws.ctx, datetime.now())` in `poll_one` after `rename.apply_all_pending`, inside the same `try`; in `poll_loop` run `self.poll_all()` once before the first wait; in `should_stop` the idle clause becomes `... and not self.waiting() and not schedules.any_enabled()` (errors in `any_enabled` count as False and are logged).
- [ ] **Step 4: Run the tests.** Same command, plus `tests/test_background_poll.py tests/test_poll_loop_rename.py` to check the poll changes — Expected: all pass.
- [ ] **Step 5: Commit** `feat: the server launches due schedules`.

### Task 3: API and CLI

**Files:**
- Modify: `software-factory/lib/factory/api.py` (beside the backlog routes ~562)
- Modify: `software-factory/lib/factory/commands.py` (parser ~95, handlers beside `backlog_*` ~656)
- Test: `software-factory/tests/test_schedule_api.py`

**Interfaces:**
- Consumes: Task 1 `rows`, `save`, `remove`, `set_enabled`; Task 2 `fire`.
- Produces (workspace-scoped routes, body/returns JSON):
  - `GET /api/schedules` → `schedules.rows(ctx, now)`.
  - `POST /api/schedules/save` `{id?, name, pipeline, description, inputs, when}` → the saved row (from `rows`).
  - `POST /api/schedules/remove` `{id}` → `{"removed": id}`.
  - `POST /api/schedules/enable` `{id, enabled}` → the row.
  - CLI: `factory schedule list [--json]`, `factory schedule enable <id>`, `factory schedule disable <id>`, `factory schedule run <id>` (`fire(..., force=True)`, prints `Launched <task id>.` or the error). Each save/enable/remove route calls `server.reschedule()` so the poll runs right away.

- [ ] **Step 1: Write the failing tests** (fixture like `dash` in `tests/test_dashboard_api.py`):
  - `test_save_list_enable_remove`: save → 200, row has `enabled: true`, `rule: "Mondays at 09:00"`, a `next_run`; enable false → `enabled: false`; remove → list empty.
  - `test_save_rejects_bad_time`: `at: "9am"` → 400 with the validation message.
  - `test_cli_list_and_run`: `inited.factory.json("schedule", "list")` returns the schedule; `inited.factory("schedule", "run", "<id>")` output starts with `Launched ` and a task appears in `factory tasks --json`.
- [ ] **Step 2: Run them and see them fail.** Run: `uvx --with pyyaml pytest -q tests/test_schedule_api.py` — Expected: 404 / unknown command.
- [ ] **Step 3: Implement** the routes and commands per the Interfaces, following the backlog ones.
- [ ] **Step 4: Run the tests.** Same command — Expected: pass.
- [ ] **Step 5: Commit** `feat: schedules API and factory schedule command`.

### Task 4: Dashboard — Schedule button, prompt and Scheduled column

**Files:**
- Modify: `software-factory/lib/factory/web/dashboard.html` (`shareRow` ~1574, `tasksView` ~1104, `loadBoard` ~715, state ~485)
- Test: `software-factory/tests/test_dashboard_page.py`, `software-factory/tests/test_schedule_api.py`

**Interfaces:**
- Consumes: Task 3 routes.
- Produces: `state.schedules` (array of rows), JS functions `openSchedule(pipelineId, existing)`, `scheduledColumn()`, `scheduleCard(row)`.

- [ ] **Step 1: Write the failing page tests** (string checks, the style of `test_help_link_follows_the_updated_time`):
  - `test_schedule_button_comes_before_export`: in `shareRow`, `button("Schedule"` appears before `button("Export"`, has `cls: "primary"`, and only for `kind === "pipeline"`.
  - `test_scheduled_column_is_first_and_hideable`: `tasksView` builds the `Scheduled` column before the `allColumns()` loop, the toolbar toggle uses the same `toggleColumn("Scheduled")`, and the column is skipped when `state.schedules` is empty.
  - `test_board_with_only_schedules_is_not_empty`: the empty-board branch requires both no tasks and no schedules.
  - `test_schedule_card_parts`: `scheduleCard` renders `row.rule`, `row.next_run`, the last result, a `switchRow`/switch labelled `On this Mac` posting to `/api/schedules/enable`, and Edit/Delete calling `openSchedule` and `/api/schedules/remove`.
  - `test_schedule_prompt_fields`: `openSchedule` has Name, Description, the pipeline's inputs, seven day toggles with `Every day` and `Weekdays` shortcuts, an `<input type="time">`, and a warning when the pipeline has a `branch` input.
- [ ] **Step 2: Run them and see them fail.** Run: `uvx --with pyyaml pytest -q tests/test_dashboard_page.py -k schedule` — Expected: FAIL.
- [ ] **Step 3: Implement.** `loadBoard` also loads `/api/schedules` (quiet, like backlog). The prompt follows `openLaunch`'s modal pattern and reuses its inputs rendering from `/api/pipelines` for the one pipeline; Save posts `/api/schedules/save`, closes, `refresh(true)`, `setView("tasks")`. Card: name in bold, `rule`, `Next: <local date/time>` (or the error in `.warning`), last result line (`Launched` + link that opens the task's details, `Skipped: the last run is still open`, `Failed: <last_error>`), the switch, Edit/Delete (Delete confirms in a modal like backlog delete).
- [ ] **Step 4: Run tests.** `uvx --with pyyaml pytest -q tests/test_dashboard_page.py tests/test_schedule_api.py` — Expected: pass. Then patch the install (`cp` the changed files into `~/.local/share/software-factory/lib/factory/...`, `factory server stop && factory dashboard`) and check in the browser: schedule a pipeline, see the card, toggle it, delete it.
- [ ] **Step 5: Commit** `feat: schedule pipelines from the dashboard`.

### Task 5: Docs

**Files:**
- Modify: `software-factory/README.md` (Dashboard section), `software-factory/lib/factory/web/manual/index.html` (Create pipelines page: a "Schedule a pipeline" section), `GLOSSARY.md` (add **Schedule**)
- Test: `software-factory/tests/test_help_manual.py`

- [ ] **Step 1: Write the failing test** `test_manual_explains_schedules`: the manual contains `Schedule a pipeline`, `.factory/schedules.yaml`, `On this Mac`, and a sentence that saving does not commit the file.
- [ ] **Step 2: Run it.** `uvx --with pyyaml pytest -q tests/test_help_manual.py` — Expected: FAIL.
- [ ] **Step 3: Write the docs:** what a schedule is; off by default and on per machine; only while CAPTN runs, which stays running while a schedule is on; one catch-up run at start; skipped while the last run is open; commit `.factory/schedules.yaml` yourself; `factory schedule` commands. Glossary: "**Schedule**: a saved launch of a pipeline with days and a time, stored in `.factory/schedules.yaml`; it runs only on machines where it is turned on."
- [ ] **Step 4: Run it.** Same command — Expected: pass.
- [ ] **Step 5: Commit** `docs: schedules`.
