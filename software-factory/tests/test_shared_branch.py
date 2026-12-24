import pytest

from conftest import commit_all, git, write_pipeline, write_step
from factory import delete, launch, repo, state

BRANCH = "feat/shared"


@pytest.fixture
def shared(inited):
    write_step(inited.fdir, "work", {})
    write_pipeline(inited.fdir, {"id": "branchy", "inputs": {"branch": {"description": "b"}}, "steps": ["work"]})
    ctx = repo.load_ctx(cwd=inited.repo)
    first = launch.launch(ctx, "branchy", "First", {"branch": BRANCH})
    (inited.worktrees / first["id"] / "docs.txt").write_text("docs")
    commit_all(inited.worktrees / first["id"], "docs")
    git("switch", "--detach", "origin/main", cwd=first["worktree"])
    second = launch.launch(ctx, "branchy", "Second", {"branch": BRANCH})
    return inited, ctx, first, second


def finish(ctx, task):
    state.update(ctx, task["id"], lambda t: state.set_status(t, "finished"))


def merge(second, inited):
    git("push", "-u", "origin", BRANCH, cwd=second["worktree"])
    git("push", "origin", f"{BRANCH}:main", cwd=second["worktree"])
    git("push", "origin", "--delete", BRANCH, cwd=inited.repo)


def local_branch(inited):
    return git("branch", "--list", BRANCH, cwd=inited.repo)


def row(ctx, task):
    return next(r for r in delete.clean_report(ctx) if r["id"] == task["id"])


def test_clean_selects_a_task_whose_branch_is_used_by_another_task(shared):
    inited, ctx, first, second = shared
    finish(ctx, first)
    assert row(ctx, first)["selected"]
    assert row(ctx, first)["reason"] == f"branch used by task {second['id']}"
    plan = delete.delete(ctx, first["id"])
    assert f"- Local branch {BRANCH} is kept: task {second['id']} uses it" in delete.render_plan(plan)
    assert local_branch(inited)


def test_the_last_task_deletes_the_merged_branch(shared):
    inited, ctx, first, second = shared
    merge(second, inited)
    finish(ctx, first)
    finish(ctx, second)
    delete.delete(ctx, first["id"])
    assert local_branch(inited)
    delete.delete(ctx, second["id"])
    assert not local_branch(inited)


@pytest.mark.parametrize("committed", [False, True])
def test_work_only_in_the_worktree_is_not_selected(shared, committed):
    inited, ctx, first, second = shared
    worktree = inited.worktrees / first["id"]
    (worktree / "extra.txt").write_text("extra")
    if committed:
        commit_all(worktree, "extra")
    finish(ctx, first)
    assert not row(ctx, first)["selected"]
    assert delete.plan_delete(ctx, first["id"])["needs_confirm"]


def test_cancel_keeps_a_branch_used_by_another_task(shared):
    inited, ctx, first, second = shared
    assert "is kept" in delete.render_cancel_plan(delete.plan_cancel(ctx, first["id"]))
    result = delete.cancel(ctx, first["id"])
    assert local_branch(inited)
    assert result["branch"] is None and result["branch_commit"] is None


def test_a_removed_worktree_folder_does_not_keep_the_branch(shared):
    inited, ctx, first, second = shared
    merge(second, inited)
    (inited.worktrees / second["id"]).rename(inited.work / "moved")
    delete.delete(ctx, first["id"])
    assert not local_branch(inited)
