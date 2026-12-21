# Scheduled pipelines

## Intent

Some work repeats: ADA, the Automatic Debt Agent, works one debt ticket every Monday. Today someone has to open the dashboard and press Launch, or keep a Claude session alive that does the scheduling. A schedule lets a developer save a launch with a time rule, and CAPTN starts it by itself, with no intervention.

This is a first, local step. Pipelines will later run on CI, so the schedule definitions live in the repo in a form a CI job can read.

## Goals

- Schedule a pipeline from the Pipelines tab: description, inputs and a time rule.
- CAPTN launches it as a normal task at the due time while CAPTN (its local server) is running.
- Runs missed while CAPTN was closed are caught up once when it starts.
- The definitions are shared with the repo; each developer chooses whether a schedule runs on their machine.

## Non-goals

- Running when CAPTN is not running (no launchd job). Running on CI.
- Cron expressions, intervals shorter than a day, time zones other than the machine's.
- Making a pipeline unattended: a scheduled task that reaches a step waiting for a person waits, as any task does.

## Anti-goals

- A schedule committed by one developer must never launch on a colleague's machine unless that colleague turns it on.
- A stuck run must not pile up copies of itself.
- Catching up after a long absence must not launch a burst of runs.

## Approaches

The user chose where the scheduler runs and where schedules are stored.

- **Where it runs.** (a) In the local server's poll loop, firing only while CAPTN runs, catching up at start. (b) A macOS launchd job that fires even when CAPTN is closed. Chosen: (a). It is simple and needs nothing installed; launchd can come later, and CI will replace it for unattended runs.
- **Where schedules live.** (1) In the repo's `.factory/`, on for everyone; risks duplicate launches across the team. (2) On the machine only; simple but must move into the repo for CI. (3) In the repo, off by default, turned on per machine. Chosen: (3).

## Design

### Definitions, in the repo

`.factory/schedules.yaml` in the workspace, committed. One entry per schedule:

```yaml
schedules:
  - id: ada-weekly            # unique in the file, slug of the name by default
    name: ADA – debt ticket   # shown on the schedule's card
    pipeline: ada
    description: Work the next ticket of the debt epic
    inputs: {epic: HT-1200}   # same shape as launch inputs
    when: {days: [mon], at: "09:00"}
```

`when.days` is a list of `mon`…`sun`; "every day" and "weekdays" are shorthands the prompt writes as the full list. `at` is local time, `HH:MM`. The file holds definitions only: nothing about which machine runs them or when they last ran.

### Per-machine state, outside the repo

`~/.config/software-factory/schedules.json`, keyed by the workspace's main path and the schedule id:

```json
{"<workspace path>": {"ada-weekly": {"enabled": true, "last_fired": "2026-12-21T09:00", "last_task": "ada-debt-ticket-dec-21", "last_result": "launched"}}}
```

A schedule with no entry is off. Turning it on records the current time as `last_fired`, so turning a schedule on never fires a catch-up run for the past.

### The scheduler

It runs in the server, in `poll_one` for each workspace, after the engine poll. For each enabled schedule it computes the latest due time at or before now (the most recent day in `days` at `at`). If that is after `last_fired`:

- If `last_task` still exists and is not finished, it does not launch: it sets `last_result: skipped` and `last_fired` to the due time. The card says the run was skipped because the last one is still open.
- Otherwise it launches with `launch.launch(ctx, pipeline, description_with_date, inputs)` and records `last_fired`, `last_task` and `last_result: launched`. On a launch error it records `last_result: failed` with the message, and the card shows it.

Catching up comes for free: only the latest due time is compared, so after three missed Mondays it launches once. The server polls once right after it starts (today `poll_loop` waits one interval first), so catch-up is immediate. Firing is at most one poll interval late (the poll interval set in Settings).

**Keeping the server alive (user decision).** The server stops itself after 30 minutes without requests (`IDLE_SECONDS`, `should_stop()` in `server.py`). While at least one schedule is enabled on this machine, in any registered workspace, the server does not stop for idleness, so a 09:00 run fires as long as the Mac is awake. An explicit `factory server stop`, an update or quitting the Dock app still stop it.

**Inputs that cannot repeat (builder's call, approved by default).** The same inputs are reused on every run. A fixed `branch` input fails when last week's run still holds that branch; the run is recorded as `failed` with the launch error and the card shows it. The Schedule prompt warns when the pipeline has a `branch` input.

A task has one description, which is also its title on the board. A run's description is the schedule's description with the date, for example *Work the next ticket of the debt epic (Dec 21)*, and the task id follows the usual unique-id rule. The schedule's name is shown on its card.

### Dashboard

**Pipelines tab.** Each pipeline row gets a **Schedule** button in the primary colour, just before **Export**. It opens a prompt like Launch, for that pipeline: name, description, the pipeline's inputs, days (with Every day and Weekdays shortcuts) and a time. Saving writes the entry to `.factory/schedules.yaml` in the workspace's main checkout and turns it on for this machine (the person scheduling it wants it to run), then shows it on the board.

**Saving only writes the file (user decision).** Save, edit and delete write `.factory/schedules.yaml` and never commit. The developer commits it with their other changes, as with the backlog. The manual says so.

**Board.** A **Scheduled** column on the far left of the Tasks board, which the toolbar can hide like any column. One card per schedule: name, the rule in words (*Mondays at 09:00*), the next run, the last result (launched, with a link to the task; skipped; failed, with the message), an **On this Mac** switch and an Edit/Delete menu. Edit reopens the prompt; Delete removes the entry from the file and the machine state. The column shows when the workspace has at least one schedule.

### Server API

- `GET /api/schedules`: definitions merged with this machine's state and the next run.
- `POST /api/schedules/save`: add or replace one definition (validated: known pipeline, days, time, inputs per launch rules).
- `POST /api/schedules/remove`, `POST /api/schedules/enable` (`{id, enabled}`).

### CLI

`factory schedule list|enable|disable|run <id>`. `run` launches now as the scheduler would, for testing.

## Left to the builder

- Module layout (a `schedules.py` beside `backlog.py` is the natural fit), validation messages and the exact prompt layout, following the dashboard's existing modals.
- Editing `schedules.yaml` must keep comments and ordering where practical, like the backlog file.
