"""Scheduled pipelines.

Definitions live in the repo, in `.factory/schedules.yaml`, and are shared with the team. Whether a schedule
runs on this machine, and when it last ran, lives outside the repo in `schedules.json` in the factory home:
a schedule with no entry there is off.
"""
import re
from datetime import datetime, timedelta

from . import fsio, workspaces
from .errors import FactoryError

DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
DAY_NAMES = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
WEEKDAYS = DAYS[:5]
TIME_RE = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")
MINUTE = "%Y-%m-%dT%H:%M"


def defs_path(ctx):
    return ctx.fdir / "schedules.yaml"


def state_path():
    return workspaces.home() / "schedules.json"


def stamp(moment):
    return moment.strftime(MINUTE)


# --- Definitions ---------------------------------------------------------------------------------------------

def check_when(when):
    if not isinstance(when, dict):
        raise FactoryError("The schedule needs days and a time.")
    days = when.get("days")
    if not isinstance(days, list) or not days or not all(d in DAYS for d in days):
        raise FactoryError(f"The days must be one or more of {', '.join(DAYS)}.")
    at = when.get("at")
    if not isinstance(at, str) or not TIME_RE.match(at):
        raise FactoryError("The time must be HH:MM, from 00:00 to 23:59.")
    return {"days": [d for d in DAYS if d in days], "at": at}


def validate(ctx, entry):
    """A normalised copy of one definition; raises FactoryError with a one-line message."""
    from . import launch
    from .registry import Registry
    if not isinstance(entry, dict):
        raise FactoryError("A schedule must be a map.")
    name = entry.get("name")
    if not isinstance(name, str) or not name.strip():
        raise FactoryError("The schedule needs a name.")
    description, inputs = entry.get("description"), entry.get("inputs") or {}
    launch.check_arguments(description, inputs)
    if not description.strip():
        raise FactoryError("The description is empty.")
    pipeline = Registry.load(ctx).pipeline(entry.get("pipeline"))
    missing = [k for k in pipeline.inputs if not str(inputs.get(k, "")).strip()]
    if missing:
        raise FactoryError(f"Fill in the input{'s' if len(missing) > 1 else ''} {', '.join(missing)}.")
    sid = entry.get("id")
    if sid is not None and (not isinstance(sid, str) or not re.fullmatch(r"[a-z][a-z0-9_-]*", sid)):
        raise FactoryError(f"The schedule id `{sid}` is not valid.")
    return {"id": sid, "name": name.strip(), "pipeline": entry["pipeline"], "description": description,
            "inputs": dict(inputs), "when": check_when(entry.get("when"))}


def raw_entries(ctx):
    data = fsio.read_yaml(defs_path(ctx), {}) or {}
    items = data.get("schedules") if isinstance(data, dict) else None
    return items if isinstance(items, list) else []


def list_defs(ctx):
    """Every definition as written, with "error" set instead of raising when one is not valid."""
    try:
        items = raw_entries(ctx)
    except FactoryError as e:
        # A file that does not parse (a merge conflict, a typo) is one error row: the board and the poll keep working.
        return [{"id": None, "name": defs_path(ctx).name, "error": str(e)}]
    out = []
    for item in items:
        row = dict(item) if isinstance(item, dict) else {"id": None}
        try:
            if not row.get("id"):
                raise FactoryError("The schedule has no id.")
            row.update(validate(ctx, row))
            row["error"] = None
        except FactoryError as e:
            row["error"] = str(e)
        out.append(row)
    return out


def valid_defs(ctx):
    return [d for d in list_defs(ctx) if d["error"] is None]


def unique_id(base, taken):
    sid, n = base, 2
    while sid in taken:
        sid, n = f"{base}-{n}", n + 1
    return sid


def change_defs(ctx, fn):
    def update(data):
        if not isinstance(data.get("schedules"), list):
            data["schedules"] = []
        return fn(data["schedules"])
    return fsio.update_yaml(defs_path(ctx), update, default_factory=lambda: {"schedules": []})


def save(ctx, entry, now):
    """Add a definition, or replace the one with the same id in place. A new schedule is turned on here."""
    from . import launch
    clean = validate(ctx, entry)

    def put(items):
        ids = [i.get("id") for i in items if isinstance(i, dict)]
        if clean["id"] in ids:
            index = ids.index(clean["id"])
            changed[0] = items[index].get("when") != clean["when"]
            items[index] = clean
            return False
        clean["id"] = unique_id(clean["id"] or launch.slugify(clean["name"]), set(ids))
        items.append(clean)
        return True

    changed = [False]
    new = change_defs(ctx, put)
    if new:
        set_enabled(ctx, clean["id"], True, now)
    elif changed[0]:
        # A new rule never fires for the past, like turning a schedule on.
        def bump(here):
            mine = here.get(clean["id"])
            if isinstance(mine, dict) and mine.get("enabled"):
                mine["last_fired"] = max(mine.get("last_fired") or "", stamp(now))
        update_machine_state(ctx, bump)
    return clean


def remove(ctx, sid):
    def drop(items):
        for i, item in enumerate(items):
            if isinstance(item, dict) and item.get("id") == sid:
                return items.pop(i)
        raise FactoryError(f"No schedule with id `{sid}`.")

    removed = change_defs(ctx, drop)
    update_machine_state(ctx, lambda here: here.pop(sid, None))
    return removed


# --- Machine state -------------------------------------------------------------------------------------------

def key(ctx):
    return str(ctx.main)


def machine_state(ctx):
    data = fsio.read_json(state_path(), {}) or {}
    here = data.get(key(ctx))
    return here if isinstance(here, dict) else {}


def update_machine_state(ctx, fn):
    def update(data):
        here = data.setdefault(key(ctx), {})
        return fn(here)
    return fsio.update_json(state_path(), update)


def set_enabled(ctx, sid, enabled, now):
    def update(here):
        entry = here.setdefault(sid, {"last_task": None, "last_result": None, "last_error": None})
        entry["enabled"] = bool(enabled)
        if enabled:
            entry["last_fired"] = stamp(now)
        return dict(entry)
    return update_machine_state(ctx, update)


# --- Time rules ----------------------------------------------------------------------------------------------

def at_on(day, at):
    hour, minute = (int(x) for x in at.split(":"))
    return datetime(day.year, day.month, day.day, hour, minute)


def latest_due(when, now):
    """The latest day@at at or before now."""
    for back in range(8):
        day = now - timedelta(days=back)
        moment = at_on(day, when["at"])
        if DAYS[day.weekday()] in when["days"] and moment <= now:
            return moment
    return None


def next_due(when, now):
    """The earliest day@at after now."""
    for ahead in range(8):
        day = now + timedelta(days=ahead)
        moment = at_on(day, when["at"])
        if DAYS[day.weekday()] in when["days"] and moment > now:
            return moment
    return None


def describe(when):
    days, at = when["days"], when["at"]
    if list(days) == list(DAYS):
        return f"Every day at {at}"
    if list(days) == list(WEEKDAYS):
        return f"Weekdays at {at}"
    if len(days) == 1:
        return f"{DAY_NAMES[DAYS.index(days[0])]}s at {at}"
    return ", ".join(d.capitalize() for d in days) + f" at {at}"


def rows(ctx, now):
    """Each definition merged with this machine's state, for the board."""
    here = machine_state(ctx)
    out = []
    for d in list_defs(ctx):
        mine = here.get(d.get("id")) or {}
        ok = d["error"] is None
        out.append({**d, "enabled": bool(mine.get("enabled")) and ok,
                    "rule": describe(d["when"]) if ok else None,
                    "next_run": stamp(next_due(d["when"], now)) if ok else None,
                    "last_fired": mine.get("last_fired"), "last_task": mine.get("last_task"),
                    "last_result": mine.get("last_result"), "last_error": mine.get("last_error")})
    return out


# --- Firing --------------------------------------------------------------------------------------------------

def run_description(description, day):
    return f"{description} ({day.strftime('%b')} {day.day})"


def still_open(ctx, tid):
    from . import state
    if not tid:
        return False
    try:
        return state.load(ctx, tid).get("status") != "finished"
    except FactoryError:
        return False


def find_def(ctx, sid):
    for d in valid_defs(ctx):
        if d["id"] == sid:
            return d
    raise FactoryError(f"No valid schedule with id `{sid}`.")


def fire(ctx, sid, now, force=False):
    """Launch one schedule if it is due (or now, with force) and record the result on this machine."""
    from . import launch
    definition = find_def(ctx, sid)
    mine = machine_state(ctx).get(sid) or {}
    due = now if force else latest_due(definition["when"], now)
    if not force:
        if not mine.get("enabled") or due is None or stamp(due) <= (mine.get("last_fired") or ""):
            return dict(mine)
    result = {"last_fired": stamp(due), "last_error": None}
    if still_open(ctx, mine.get("last_task")):
        result["last_result"] = "skipped"
    else:
        try:
            task = launch.launch(ctx, definition["pipeline"], run_description(definition["description"], due), definition["inputs"])
            result.update(last_result="launched", last_task=task["id"])
        except Exception as e:
            result.update(last_result="failed", last_error=str(e))

    def record(here):
        entry = here.setdefault(sid, {"enabled": False, "last_task": None})
        entry.update(result)
        return dict(entry)
    return update_machine_state(ctx, record)


def tick(ctx, now):
    """Fire every enabled, valid schedule of one workspace that is due."""
    here = machine_state(ctx)
    return [fire(ctx, d["id"], now) for d in valid_defs(ctx) if (here.get(d["id"]) or {}).get("enabled")]


def any_enabled():
    """True when a registered workspace has a schedule turned on here that is still a valid definition."""
    from . import runtime
    data = fsio.read_json(state_path(), {}) or {}
    for w in workspaces.list_all():
        try:
            ctx = runtime.load(w["path"])
            on = {sid for sid, s in (data.get(key(ctx)) or {}).items() if isinstance(s, dict) and s.get("enabled")}
            if on and any(d["id"] in on for d in valid_defs(ctx)):
                return True
        except Exception:
            continue
    return False
