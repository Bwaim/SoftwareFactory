import shutil
from contextlib import ExitStack
from datetime import datetime
from pathlib import Path

from . import adapters, events, exclusive, fsio, launch, repo, state
from .adapters.base import AdapterError
from .errors import FactoryError


def git_lines(args, cwd, label, errors):
    r = repo.git(args, cwd, check=False)
    if r.returncode != 0:
        errors.append(f"{label}: {(r.stderr or r.stdout).strip()}")
        return []
    return [line for line in r.stdout.splitlines() if line.strip()]


def ref_exists(cwd, ref):
    return repo.git(["rev-parse", "--verify", "--quiet", ref], cwd, check=False).returncode == 0


def is_ancestor(cwd, a, b):
    return repo.git(["merge-base", "--is-ancestor", a, b], cwd, check=False).returncode == 0


def base_ref(ctx, base):
    return f"refs/remotes/origin/{base}" if repo.has_origin(ctx.main) else f"refs/heads/{base}"


def short_ref(ref):
    return ref.removeprefix("refs/remotes/").removeprefix("refs/heads/")


def fetch_origin(ctx):
    if repo.has_origin(ctx.main):
        repo.git(["fetch", "origin", "--prune"], ctx.main, check=False)


def content_merged(ctx, rev, base_name):
    base = base_ref(ctx, base_name)
    if not ref_exists(ctx.main, base):
        return False
    r = repo.git(["merge-tree", "--write-tree", base, rev], ctx.main, check=False)
    if r.returncode != 0 or not r.stdout.strip():
        return False
    base_tree = repo.git(["rev-parse", f"{base}^{{tree}}"], ctx.main, check=False).stdout.strip()
    return r.stdout.splitlines()[0].strip() == base_tree


def current_branch(worktree):
    return repo.git(["symbolic-ref", "--short", "-q", "HEAD"], worktree, check=False).stdout.strip() or None


def task_branch(ctx, task):
    worktree = task.get("worktree")
    branch = current_branch(worktree) if worktree and Path(worktree).exists() else None
    branch = branch or task["state"].get("branch")
    if branch and ref_exists(ctx.main, f"refs/heads/{branch}"):
        return branch
    return None


def tracks_own_branch(ctx, branch):
    r = repo.git(["config", "--get", f"branch.{branch}.merge"], ctx.main, check=False)
    return r.returncode == 0 and r.stdout.strip() == f"refs/heads/{branch}"


def patch_id_merged(ctx, branch, base_name):
    local = f"refs/heads/{branch}"
    base = base_ref(ctx, base_name)
    mb = repo.git(["merge-base", local, base], ctx.main, check=False)
    if mb.returncode != 0 or not mb.stdout.strip():
        return False
    mb = mb.stdout.strip()
    names = repo.git(["diff", "--name-only", "-z", mb, local], ctx.main, check=False)
    files = [f for f in names.stdout.split("\0") if f] if names.returncode == 0 else []
    if not files:
        return False
    d = repo.git(["diff", mb, local], ctx.main, check=False)
    if d.returncode != 0 or not d.stdout.strip():
        return False
    p = repo.git(["patch-id", "--stable"], ctx.main, check=False, input=d.stdout)
    ids = p.stdout.split()
    if p.returncode != 0 or not ids:
        return False
    log = repo.git(["log", "-p", "--no-merges", f"{mb}..{base}", "--", *files], ctx.main, check=False)
    if log.returncode != 0 or not log.stdout.strip():
        return False
    q = repo.git(["patch-id", "--stable"], ctx.main, check=False, input=log.stdout)
    return q.returncode == 0 and ids[0] in {line.split()[0] for line in q.stdout.splitlines() if line.strip()}


def merge_state(ctx, branch, base_name):
    if not branch:
        return True, "no branch", False
    local = f"refs/heads/{branch}"
    base = base_ref(ctx, base_name)
    if ref_exists(ctx.main, local) and ref_exists(ctx.main, base):
        if is_ancestor(ctx.main, local, base):
            return True, f"merged into {short_ref(base)}", True
        if content_merged(ctx, local, base_name) or patch_id_merged(ctx, branch, base_name):
            return True, "merged (squash)", True
    if repo.has_origin(ctx.main) and tracks_own_branch(ctx, branch) and not ref_exists(ctx.main, f"refs/remotes/origin/{branch}"):
        return True, "pushed, and its remote branch was deleted", False
    return False, "not merged", False


def other_branch_user(ctx, branch, worktree):
    path = launch.worktree_branches(ctx).get(branch) if branch else None
    if not path or not Path(path).exists():
        return None
    if worktree and Path(path).resolve() == Path(worktree).resolve():
        return None
    return launch.branch_in_use(ctx, branch)


def clean_report(ctx):
    fetch_origin(ctx)
    rows = []
    for task in state.list_tasks(ctx):
        if task["status"] != "finished":
            continue
        branch = task_branch(ctx, task)
        merged, reason, _ = merge_state(ctx, branch, task.get("base_ref") or "main")
        selected = merged
        if other_branch_user(ctx, branch, task.get("worktree")):
            plan = build_plan(ctx, task)
            reason, selected = plan["reason"], not plan["needs_confirm"]
        rows.append({"id": task["id"], "description": task["description"], "branch": branch,
                     "merged": merged, "reason": reason, "selected": selected})
    return rows


def upstream(ctx, cwd, branch, base_name):
    if not repo.has_origin(ctx.main):
        return f"refs/heads/{base_name}"
    return f"origin/{branch}" if branch and ref_exists(cwd, f"refs/remotes/origin/{branch}") else f"origin/{base_name}"


def lost_commits(ctx, worktree, branch, base_name, errors):
    if worktree and Path(worktree).exists():
        upstream_ref = upstream(ctx, worktree, branch, base_name)
        return git_lines(["log", "--oneline", f"{upstream_ref}..HEAD"], worktree, "Cannot check unpushed commits", errors)
    if branch:
        upstream_ref = upstream(ctx, ctx.main, branch, base_name)
        return git_lines(["log", "--oneline", f"{upstream_ref}..refs/heads/{branch}"], ctx.main, "Cannot check unpushed commits", errors)
    return []


def folder_plan(task):
    return {
        "task_id": task["id"], "session_id": task.get("session_id"), "terminal_handle": task.get("terminal_handle"),
        "worktree": None, "branch": None, "base_ref": task.get("base_ref") or "main", "merged_into": None,
        "has_origin": False, "uncommitted": [], "unpushed": [], "squash_merged": False, "delete_branch": False,
        "needs_confirm": False, "check_errors": [], "reason": None, "by_content": False, "branch_user": None,
    }


def plan_delete(ctx, tid):
    task = state.load(ctx, tid)
    if task.get("worktree") is None:
        return folder_plan(task)
    fetch_origin(ctx)
    return build_plan(ctx, task)


def build_plan(ctx, task):
    worktree = task.get("worktree")
    base_name = task.get("base_ref") or "main"
    branch = task_branch(ctx, task)
    merged, reason, by_content = merge_state(ctx, branch, base_name)
    branch_user = other_branch_user(ctx, branch, worktree)
    plan = {
        "task_id": task["id"], "session_id": task.get("session_id"), "terminal_handle": task.get("terminal_handle"),
        "worktree": worktree, "branch": branch, "base_ref": base_name, "merged_into": short_ref(base_ref(ctx, base_name)),
        "has_origin": repo.has_origin(ctx.main), "uncommitted": [], "unpushed": [],
        "squash_merged": by_content and reason == "merged (squash)", "delete_branch": False, "needs_confirm": False,
        "check_errors": [], "reason": f"branch used by {branch_user}" if branch_user else reason,
        "by_content": by_content, "branch_user": branch_user,
    }
    errors = plan["check_errors"]
    if worktree and Path(worktree).exists():
        plan["uncommitted"] = git_lines(["status", "--porcelain"], worktree, "Cannot check uncommitted changes", errors)
    detached = bool(worktree) and Path(worktree).exists() and current_branch(worktree) is None
    if by_content or branch_user:
        plan["delete_branch"] = bool(branch) and not branch_user
        if detached:
            plan["unpushed"] = lost_commits(ctx, worktree, branch, base_name, errors)
    else:
        plan["unpushed"] = lost_commits(ctx, worktree, branch, base_name, errors)
        pushed = bool(branch) and ref_exists(ctx.main, f"refs/remotes/origin/{branch}") and is_ancestor(ctx.main, f"refs/heads/{branch}", f"refs/remotes/origin/{branch}")
        plan["delete_branch"] = not errors and not plan["unpushed"] and pushed
    plan["needs_confirm"] = bool(plan["uncommitted"] or plan["unpushed"] or errors)
    return plan


def session_line(plan):
    if plan["session_id"] is None:
        return "- Claude session and its terminal: none"
    return f"- Claude session {plan['session_id']} and its terminal"


def unpushed_title(plan):
    return "Commits not pushed to origin:" if plan["has_origin"] else f"Commits not in {plan['base_ref']}:"


def kept_branch_line(plan):
    return f"- Local branch {plan['branch']} is kept: {plan['branch_user']} uses it"


def render_plan(plan):
    lines = [f"Delete task {plan['task_id']}:", session_line(plan)]
    if plan["worktree"]:
        lines.append(f"- Worktree {plan['worktree']}")
    if plan["branch"]:
        if plan["delete_branch"]:
            lines.append(f"- Local branch {plan['branch']}")
        elif plan["branch_user"]:
            lines.append(kept_branch_line(plan))
        else:
            lines.append(f"- Local branch {plan['branch']} is kept: it is not pushed or merged")
    lines.append("- The task folder moves to .factory/tasks/archive/")
    if plan.get("squash_merged"):
        lines.append(f"The branch is merged into {plan['merged_into']} (squash merge). Its commits are not lost.")
    if plan["uncommitted"]:
        lines += ["Uncommitted changes:"] + [f"  {line}" for line in plan["uncommitted"]]
    if plan["unpushed"]:
        lines += [unpushed_title(plan)] + [f"  {line}" for line in plan["unpushed"]]
    if plan["check_errors"]:
        lines += ["Checks that failed, so the work may not be safe to delete:"] + [f"  {error}" for error in plan["check_errors"]]
    return "\n".join(lines)


def archive_target(ctx, tid):
    target = ctx.fdir / "tasks" / "archive" / tid
    if target.exists():
        target = target.with_name(f"{tid}-{datetime.now().strftime('%Y%m%d-%H%M%S')}")
    return target


class RemovalIncomplete(FactoryError):
    def __init__(self, left, extra=None, lines=(), head=None):
        super().__init__("\n".join([*([head] if head else []), *lines, *left]))
        self.details = {"archived": True, "left": list(left), **(extra or {})}


def close_terminal(ctx, tid):
    task = state.load(ctx, tid)
    handle, worktree = task.get("terminal_handle"), task.get("worktree")
    if not handle and not worktree:
        return []
    try:
        return adapters.get_adapter(ctx).close_task(handle, worktree, state.display_name(task)) or []
    except AdapterError as e:
        if not handle:
            return [f"The terminal workspace of the task was possibly left open: {e}"]
        raise FactoryError(f"The terminal failed to close, so nothing was changed: {e}")


REFUSAL = "The task is finished. Use Clean or `factory delete <id>`."
REMOTE_WARNING = "The remote branch and the merge request stay open. Close them by hand."


def branch_head(ctx, branch):
    if not branch:
        return None
    r = repo.git(["rev-parse", f"refs/heads/{branch}"], ctx.main, check=False)
    return r.stdout.strip() if r.returncode == 0 else None


def detached_head(worktree):
    if not worktree or not Path(worktree).exists() or current_branch(worktree) is not None:
        return None
    r = repo.git(["rev-parse", "HEAD"], worktree, check=False)
    return r.stdout.strip() if r.returncode == 0 else None


def detached_line(commit):
    return f"The detached HEAD was at {commit}: `git branch <name> {commit}` restores it."


def plan_cancel(ctx, tid):
    task = state.load(ctx, tid)
    if task["status"] == "finished":
        raise FactoryError(REFUSAL)
    base = plan_delete(ctx, tid)
    keys = ("task_id", "session_id", "terminal_handle", "worktree", "branch", "base_ref", "uncommitted",
            "unpushed", "check_errors", "by_content", "reason", "branch_user")
    plan = {k: base[k] for k in keys}
    plan["mr_url"] = task["state"].get("mr_url")
    if plan["worktree"] is None:
        return {**plan, "branch_commit": None, "detached_commit": None, "remote_branch": False}
    branch = plan["branch"]
    plan["branch_commit"] = branch_head(ctx, branch)
    plan["detached_commit"] = detached_head(plan["worktree"])
    plan["remote_branch"] = bool(branch) and ref_exists(ctx.main, f"refs/remotes/origin/{branch}")
    return plan


def render_cancel_plan(plan):
    lines = [f"Cancel task {plan['task_id']}:", session_line(plan)]
    if plan["worktree"]:
        lines.append(f"- Worktree {plan['worktree']}")
    if plan["branch"]:
        lines.append(kept_branch_line(plan) if plan["branch_user"] else f"- Local branch {plan['branch']}")
    lines.append("- The task folder moves to .factory/tasks/archive/")
    if plan["uncommitted"]:
        lines += ["Uncommitted changes (saved as a commit you can restore):"] + [f"  {line}" for line in plan["uncommitted"]]
    if plan["unpushed"]:
        lines += ["Lost work:"] + [f"  {line}" for line in plan["unpushed"]]
        if plan["branch"] and plan["branch_commit"] and not plan["branch_user"]:
            lines.append(f"Restore the branch with `git branch {plan['branch']} {plan['branch_commit']}`.")
        if plan["detached_commit"]:
            lines.append(detached_line(plan["detached_commit"]))
    if plan["check_errors"]:
        lines += ["Checks that failed, so the work may not be safe to cancel:"] + [f"  {error}" for error in plan["check_errors"]]
    if plan["remote_branch"] or plan["mr_url"]:
        lines.append(REMOTE_WARNING)
        if plan["mr_url"]:
            lines.append(f"  {plan['mr_url']}")
    return "\n".join(lines)


def restore_lines(result):
    lines = []
    if result["branch"] and result["branch_commit"]:
        lines.append(f"Restore it with `git branch {result['branch']} {result['branch_commit']}`.")
    if result["detached_commit"]:
        lines.append(detached_line(result["detached_commit"]))
    if result["saved_commit"]:
        c = result["saved_commit"]
        lines.append(f"Uncommitted changes saved in {c}: `git stash apply {c}`.")
    return lines


def render_cancel_result(result):
    return "\n".join([f"Task {result['task_id']} cancelled and archived.", *restore_lines(result)])


def worktree_exists(plan):
    return bool(plan["worktree"]) and Path(plan["worktree"]).exists()


def save_changes(tid, worktree):
    for args in (["add", "-A"], ["stash", "create", f"factory cancel {tid}"]):
        r = repo.git(args, worktree, check=False)
        if r.returncode != 0:
            raise FactoryError(f"The uncommitted changes were not saved, so the worktree, the branch and the task are kept: {(r.stderr or r.stdout).strip()}")
    return r.stdout.strip() or None


def remove_worktree(ctx, plan, left):
    if worktree_exists(plan):
        r = repo.git(["worktree", "remove", "--force", plan["worktree"]], ctx.main, check=False)
        if r.returncode != 0:
            left.append(f"The worktree {plan['worktree']} was not removed: {(r.stderr or r.stdout).strip()}")
    repo.git(["worktree", "prune"], ctx.main, check=False)


def delete_branch(ctx, branch, left):
    r = repo.git(["branch", "-D", branch], ctx.main, check=False)
    if r.returncode != 0:
        left.append(f"The branch {branch} was not deleted: {(r.stderr or r.stdout).strip()}")


def archive(ctx, tid):
    target = archive_target(ctx, tid)
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(state.task_dir(ctx, tid)), str(target))


def remove_delete(ctx, tid, confirm_unpushed):
    plan = plan_delete(ctx, tid)
    if plan["needs_confirm"] and not confirm_unpushed:
        raise FactoryError(render_plan(plan) + "\nRun again with --confirm-unpushed after the user approves.")
    left = close_terminal(ctx, tid)
    if plan["worktree"] is not None:
        remove_worktree(ctx, plan, left)
    if plan["branch"] and plan["delete_branch"]:
        delete_branch(ctx, plan["branch"], left)
    events.log(ctx, tid, "task_deleted", None)
    archive(ctx, tid)
    return plan, left, {}, []


def remove_cancel(ctx, tid):
    plan = plan_cancel(ctx, tid)
    left = close_terminal(ctx, tid)
    detached_commit = detached_head(plan["worktree"])
    saved = save_changes(tid, plan["worktree"]) if worktree_exists(plan) else None
    if plan["worktree"] is not None:
        remove_worktree(ctx, plan, left)
    deleted_branch = None if plan["branch_user"] else plan["branch"]
    branch_commit = branch_head(ctx, deleted_branch)
    if deleted_branch:
        delete_branch(ctx, deleted_branch, left)
    state.update(ctx, tid, lambda t: state.set_status(t, "cancelled"))
    events.log(ctx, tid, "task_cancelled", None)
    archive(ctx, tid)
    extra = {"branch": deleted_branch, "branch_commit": branch_commit, "detached_commit": detached_commit, "saved_commit": saved}
    return {"task_id": tid, **extra, "left": list(left)}, left, extra, restore_lines(extra)


def remove(ctx, tid, mode, confirm_unpushed=False):
    if mode not in ("delete", "cancel"):
        raise FactoryError(f"Unknown removal mode {mode}.")
    with ExitStack() as stack:
        try:
            stack.enter_context(fsio.locked(state.task_dir(ctx, tid) / "check", create=False))
        except FileNotFoundError:
            raise FactoryError(f"Unknown task {tid}.")
        result, left, extra, lines = remove_cancel(ctx, tid) if mode == "cancel" else remove_delete(ctx, tid, confirm_unpushed)
    try:
        exclusive.forget(ctx, tid)
    except Exception as e:
        left.append(f"The exclusive resources of {tid} were not released: {e}")
    if left:
        verb = "cancelled" if mode == "cancel" else "deleted"
        raise RemovalIncomplete(left, extra, lines, f"Task {tid} {verb} and archived, but some parts are left:")
    return result


def delete(ctx, tid, confirm_unpushed=False):
    return remove(ctx, tid, "delete", confirm_unpushed)


def cancel(ctx, tid):
    return remove(ctx, tid, "cancel")
