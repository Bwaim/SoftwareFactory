## Agent skills

### Issue tracker

Issues are tracked in GitHub Issues (Bwaim/SoftwareFactory) with the `gh` CLI. See `docs/agents/issue-tracker.md`.

### Triage labels

Default labels: needs-triage, needs-info, ready-for-agent, ready-for-human, wontfix. See `docs/agents/triage-labels.md`.

### Domain docs

Single-context: one `GLOSSARY.md` and `docs/adr/` at the repo root. See `docs/agents/domain.md`.

## Factory definitions

The `.factory` folder is only in the main checkout, not in worktrees. Do not search the disk for it.

- Read a step: `factory step show <id>`. Add `--json` to see all its fields, such as `done_when` and `outputs`.
- Read a pipeline: run `factory pipeline list --json`, then read the file at its `path`.

## Tests

Run all test commands from `software-factory/`.

- During work, run only the related test files: `uv run --with pytest --with pyyaml pytest tests/<file>.py`
- After a change to `software-factory/lib/factory/adapters/herdr.py` or `software-factory/tests/fake_herdr.py`, run the smoke script against a real Herdr: `uv run --with pyyaml python tests/smoke_herdr.py`
- Run the full suite once, after the review fixes and before the push: `uv run --with pytest --with pyyaml --with pytest-xdist pytest -n auto`. Do not run it before the review, even if a skill says so. Run it again only if a rebase brings new commits from `origin/main`.
- If the branch changes only Markdown files outside `software-factory/`, skip all tests. Compare with `origin/main` and include uncommitted changes.
- Run the full suite in the background. It takes about 3 minutes on a 12-core Mac.
- Run only one full suite at a time on the machine, because it uses all the cores.
- If a test already fails on `origin/main`, find the commit that broke it before you change the test or the code. To find it, run the test on older commits.

## Reviews

Before a review, run `git fetch origin main`. Use `origin/main` as the base, never the local `main`: `git diff origin/main...HEAD`.

If the diff changes 50 lines or fewer, all in Markdown files outside `software-factory/`, review both axes (Standards and Spec) inline, without sub-agents.
