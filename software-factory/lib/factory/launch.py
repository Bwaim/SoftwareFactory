import re
import shutil
import sys
import unicodedata
from pathlib import Path

from . import adapters, config, engine, events, keys, loops, pipeline_check, repo, routes, session, state
from .errors import FactoryError
from .registry import CREATE_WORKTREE, NEEDS_GIT, Registry

TASK_ID_RE = state.TASK_ID_RE
ID_BASE_MAX = 29
TICKET_KEY_RE = re.compile(r"[A-Z][A-Z0-9]+-[0-9]+")


def ticket_key(value):
    match = TICKET_KEY_RE.search(value or "")
    return match.group(0).lower()[:ID_BASE_MAX].rstrip("-") if match else None


def slugify(text):
    ascii_text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()
    slug = re.sub(r"[^a-z0-9]+", "-", ascii_text).strip("-")
    if not slug:
        return "task"
    if not slug[0].isalpha():
        slug = f"task-{slug}"
    return slug[:ID_BASE_MAX].rstrip("-")


def id_taken(ctx, tid):
    if (ctx.fdir / "tasks" / tid).exists() or (ctx.fdir / "tasks" / "archive" / tid).exists():
        return True
    return any(state.display_name(task) == tid for task in state.list_tasks(ctx))


def unique_id(ctx, base):
    if not id_taken(ctx, base):
        return base
    n = 2
    while id_taken(ctx, f"{base}-{n}"):
        n += 1
    return f"{base}-{n}"


def ref_exists(ctx, ref):
    return repo.git(["rev-parse", "--verify", "--quiet", ref], ctx.main, check=False).returncode == 0


def is_ancestor(ctx, a, b):
    return repo.git(["merge-base", "--is-ancestor", a, b], ctx.main, check=False).returncode == 0


def worktree_branches(ctx):
    out = repo.git(["worktree", "list", "--porcelain"], ctx.main).stdout
    result, path = {}, None
    for line in out.splitlines():
        if line.startswith("worktree "):
            path = line.split(" ", 1)[1]
        elif line.startswith("branch refs/heads/"):
            result[line[len("branch refs/heads/"):]] = path
    return result


def branch_in_use(ctx, branch):
    path = worktree_branches(ctx).get(branch)
    if not path:
        return None
    for task in state.list_tasks(ctx):
        if task.get("worktree") and Path(task["worktree"]).resolve() == Path(path).resolve():
            return f"task {task['id']}"
    return f"folder {path}"


def fetch(ctx, ref, report):
    r = repo.git(["fetch", "origin", ref], ctx.main, check=False)
    if r.returncode != 0:
        report["errors"].append(f"`git fetch origin {ref}` failed: {r.stderr.strip()} Check the remote, then try again.")
        return False
    return True


def base_ready(ctx, base, report):
    if repo.has_origin(ctx.main):
        return fetch(ctx, base, report)
    if ref_exists(ctx, f"refs/heads/{base}"):
        return True
    report["errors"].append(f"The branch `{base}` does not exist in this repository.")
    return False


def start_point(ctx, base):
    return f"origin/{base}" if repo.has_origin(ctx.main) else f"refs/heads/{base}"


def remote_has_branch(ctx, branch):
    if not repo.has_origin(ctx.main):
        return False
    r = repo.git(["ls-remote", "--heads", "origin", branch], ctx.main, check=False)
    return r.returncode == 0 and bool(r.stdout.strip())


def plan_branch(ctx, report, branch):
    report["branch"] = branch
    on_remote = remote_has_branch(ctx, branch)
    if on_remote and not fetch(ctx, branch, report):
        return
    local, remote = f"refs/heads/{branch}", f"refs/remotes/origin/{branch}"
    user = branch_in_use(ctx, branch)
    if user:
        report["errors"].append(f"The branch `{branch}` is already checked out by {user}.")
        return
    if ref_exists(ctx, local):
        report["branch_case"] = "existing"
        if on_remote and ref_exists(ctx, remote):
            if is_ancestor(ctx, local, remote):
                report["fast_forward"] = not is_ancestor(ctx, remote, local)
            elif not is_ancestor(ctx, remote, local):
                report["errors"].append(
                    f"The local and remote branches `{branch}` have diverged. Fix it by hand, then launch again."
                )
    elif on_remote:
        report["branch_case"] = "remote"
    else:
        report["branch_case"] = "new"


def check_arguments(description, inputs, task_id=None):
    if task_id is not None and not isinstance(task_id, str):
        raise FactoryError("The task id must be text.")
    if not isinstance(description, str):
        raise FactoryError("The description must be text.")
    if not isinstance(inputs, dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in inputs.items()):
        raise FactoryError("The inputs must be text values.")


def resolve_inputs(ctx, pipeline, inputs, report):
    resolved = dict(inputs)
    for name, spec in pipeline.inputs.items():
        value = str(inputs.get(name, "")).strip()
        if keys.key_type(spec) != "file" or not value:
            continue
        path = (ctx.main / Path(value).expanduser()).resolve()
        if not path.exists():
            report["errors"].append(f"The input `{name}` is a path that does not exist: {path}.")
        resolved[name] = str(path)
    return resolved


def plan_launch(ctx, pipeline_id, description, inputs, task_id=None, from_backlog=None):
    report = {
        "ok": False, "errors": [], "task_id": None, "pipeline": pipeline_id, "description": description,
        "worktree": None, "base_ref": None, "start_point": None, "branch": None, "branch_case": "none", "fast_forward": False,
        "missing_inputs": [], "missing_config": [], "summary": None, "inputs": {},
    }
    check_arguments(description, inputs, task_id)
    reg = Registry.load(ctx)
    pipeline = reg.pipeline(pipeline_id)
    for problem in pipeline_check.errors(pipeline_check.check(reg, pipeline.data, ctx.columns(), pipeline.level)):
        report["errors"].append(problem.message)
    if from_backlog:
        from . import backlog
        entry = backlog.get(ctx, from_backlog)
        report["description"] = description or entry.title
        report["summary"] = entry.summary
    if not (report["description"] or "").strip():
        report["errors"].append("The description is empty.")
    report["missing_inputs"] = [k for k in pipeline.inputs if not str(inputs.get(k, "")).strip()]
    report["inputs"] = resolve_inputs(ctx, pipeline, inputs, report)
    if task_id:
        if not TASK_ID_RE.fullmatch(task_id):
            report["errors"].append(f"The id `{task_id}` must match [a-z][a-z0-9_-]{{0,31}}.")
        elif id_taken(ctx, task_id):
            report["errors"].append(f"The id `{task_id}` is already used.")
        report["task_id"] = task_id
    else:
        base = ticket_key(str(inputs.get("ticket", ""))) or slugify(report["description"] or "task")
        report["task_id"] = unique_id(ctx, base)
    if pipeline.worktree is True and not ctx.git:
        report["errors"].append(NEEDS_GIT.format(id=pipeline.id))
    elif pipeline.worktree is True:
        plan_worktree(ctx, reg, pipeline, report, inputs)
    if not report["errors"] and not report["missing_inputs"]:
        plan_first_step(reg, pipeline, report)
    report["ok"] = not report["errors"] and not report["missing_inputs"] and not report["missing_config"]
    return report


def first_step(steps, choices, task_state):
    start = 1 if steps and steps[0]["id"] == CREATE_WORKTREE else 0
    return routes.enter(choices, task_state, start)


def plan_first_step(reg, pipeline, report):
    steps, choices = reg.expand(pipeline), routes.snapshot(reg, pipeline)["choices"]
    try:
        position, _ = first_step(steps, choices, report["inputs"])
    except routes.NoPath as e:
        report["errors"].append(str(e))
        return
    if choices and position >= len(steps):
        report["errors"].append("With these inputs, the pipeline has no step to run.")


def plan_worktree(ctx, reg, pipeline, report, inputs):
    entries = pipeline.entries
    entry_with = entries[0].get("with", {}) if entries and entries[0].get("id") == CREATE_WORKTREE else {}
    step = reg.step(CREATE_WORKTREE)
    values, missing = config.resolve(ctx, step, entry_with)
    values = {k: v for k, v in values.items() if str(v).strip()}
    missing += [k for k in ("worktree_root",) if k not in values and k not in missing]
    report["missing_config"] = [
        {"step": CREATE_WORKTREE, "key": k, "description": step.config_spec.get(k, {}).get("description", "")}
        for k in missing
    ]
    base_ref = values.get("base_ref", "main")
    report["base_ref"] = base_ref
    report["start_point"] = start_point(ctx, base_ref)
    if "worktree_root" in values:
        wt = Path(str(values["worktree_root"])).expanduser().resolve() / report["task_id"]
        report["worktree"] = str(wt)
        if wt.exists():
            report["errors"].append(f"The folder {wt} already exists.")
    if not base_ready(ctx, base_ref, report):
        return
    if "branch" in pipeline.inputs:
        if str(inputs.get("branch", "")).strip():
            plan_branch(ctx, report, inputs["branch"].strip())
    else:
        report["branch_case"] = "detached"


def create_worktree(ctx, report):
    wt, base, branch, case = report["worktree"], report["start_point"], report["branch"], report["branch_case"]
    Path(wt).parent.mkdir(parents=True, exist_ok=True)
    if case == "new":
        repo.git(["worktree", "add", "-b", branch, wt, base], ctx.main)
        return True
    if case == "existing":
        if report["fast_forward"]:
            repo.git(["fetch", "origin", f"{branch}:{branch}"], ctx.main)
        repo.git(["worktree", "add", wt, branch], ctx.main)
        return False
    if case == "remote":
        repo.git(["worktree", "add", "--track", "-b", branch, wt, f"origin/{branch}"], ctx.main)
        return True
    repo.git(["worktree", "add", "--detach", wt, base], ctx.main)
    return False


def new_task(ctx, reg, report, inputs):
    pipeline = reg.pipeline(report["pipeline"])
    steps = reg.expand(pipeline)
    columns = ctx.columns()
    task_state = dict(report["inputs"])
    if report["summary"]:
        task_state["summary"] = report["summary"]
    if report["branch"]:
        task_state["branch"] = report["branch"]
    now = state.now()
    moves = routes.snapshot(reg, pipeline)
    position, taken = first_step(steps, moves["choices"], task_state)
    routes.take(moves, taken)
    task = {
        "id": report["task_id"], "description": report["description"], "pipeline": pipeline.id,
        "steps": steps, "position": position, "started": None,
        "status": "active", "status_reason": None, "status_since": now, "saved_status": None,
        "column": pipeline.start_column or columns[0],
        "worktree": report["worktree"], "base_ref": report["base_ref"],
        "session_id": session.new_session_id(), "terminal_handle": None,
        "goto_counts": {}, "loops": loops.snapshot(reg, pipeline), **moves, "approval": None, "claude": pipeline.claude,
        "state": task_state, "created_at": now, "updated_at": now,
    }
    return task, taken


def rollback(undo):
    for action in reversed(undo):
        try:
            action()
        except Exception as e:
            print(f"Rollback step failed: {e}", file=sys.stderr)


def add_worktree(ctx, report, undo):
    if create_worktree(ctx, report):
        undo.append(lambda: repo.git(["branch", "-D", report["branch"]], ctx.main))
    undo.append(lambda: repo.git(["worktree", "remove", "--force", report["worktree"]], ctx.main))


def launch(ctx, pipeline_id, description, inputs, task_id=None, from_backlog=None):
    report = plan_launch(ctx, pipeline_id, description, inputs, task_id, from_backlog)
    if not report["ok"]:
        raise FactoryError(render_report(report))
    reg = Registry.load(ctx)
    undo = []
    try:
        if report["worktree"] is not None:
            add_worktree(ctx, report, undo)
        task, taken = new_task(ctx, reg, report, inputs)
        state.create(ctx, task)
        undo.append(lambda: shutil.rmtree(state.task_dir(ctx, task["id"]), ignore_errors=True))
        handle = session.start(ctx, task, session.first_prompt(task))
        undo.append(lambda: adapters.get_adapter(ctx).close(handle))
        task = state.update(ctx, task["id"], lambda t: t.__setitem__("terminal_handle", handle))
    except Exception:
        rollback(undo)
        raise
    events.log(ctx, task["id"], "task_created", None, pipeline=task["pipeline"], description=task["description"])
    if task["steps"][0]["id"] == CREATE_WORKTREE:
        events.log(ctx, task["id"], "step_started", CREATE_WORKTREE, run_in="factory", model=None, effort=None)
        events.log(ctx, task["id"], "step_done", CREATE_WORKTREE)
    engine.log_choices(ctx, task["id"], None, taken)
    if from_backlog:
        from . import backlog
        backlog.remove(ctx, from_backlog)
    return task


def render_report(report):
    lines = [f"Task id: {report['task_id']}", f"Pipeline: {report['pipeline']}"]
    if report["worktree"]:
        lines.append(f"Worktree: {report['worktree']}")
    if report["branch"]:
        ff = " (fast-forward)" if report["fast_forward"] else ""
        lines.append(f"Branch: {report['branch']} ({report['branch_case']}){ff}")
    elif report["branch_case"] == "detached":
        lines.append(f"Branch: none, detached HEAD on {report['start_point'].removeprefix('refs/heads/')}")
    for key in report["missing_inputs"]:
        lines.append(f"Missing input: {key}")
    for item in report["missing_config"]:
        lines.append(f"Missing config: {item['step']}.{item['key']} ({item['description']})")
    for error in report["errors"]:
        lines.append(f"Error: {error}")
    return "\n".join(lines)
