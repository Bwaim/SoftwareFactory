# Parallel steps are subagents in one session

A pipeline can run several steps at the same time, for example two reviews. We decided that the steps of a parallel entry run in the same task, the same session and the same worktree. The agent starts one subagent for each step. The main session closes each step with `factory done <step>`, and the task goes to the next entry when every step is done or skipped.

## Considered Options

- One child task for each step, each with its own worktree and session. Rejected by the user. The main use is work that reads the same code and reports to the same session, such as reviews.

## Consequences

- Only `ai` steps with `run_in: subagent` can be in a parallel entry. `factory pipeline check` reports other steps as errors.
- The factory does not protect files that two parallel steps edit. Parallel steps are for work that does not edit the same files.
- A blocked task blocks the whole parallel entry, because the status belongs to the task.
