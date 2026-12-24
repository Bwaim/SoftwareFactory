# Software Factory

The Software Factory runs pipelines of steps for a task, each task in its own Claude Code session.

## Language

**Slash step**:
An `ai` step whose body starts with a slash command, such as `/plugin:skill args`. The factory types it into the task session as a user message.
_Avoid_: Skill step, command step

**Backlog entry**:
A piece of future work recorded in the factory backlog, with an id such as `b3`, a title and a summary. It is separate from a GitHub issue.
_Avoid_: Backlog issue, backlog item

**Schedule**:
A saved launch of a pipeline with days and a time, stored in `.factory/schedules.yaml`. It runs only on machines where it is turned on, while CAPTN's local server runs.
_Avoid_: Cron job, recurring task

**Choice**:
A point in a pipeline where the value of a task key selects one **path**. The other paths do not run. All paths join at the next step after the choice.
_Avoid_: Branch, fork, condition

**Path**:
A named list of steps inside a **choice**.
_Avoid_: Branch (it means the git branch)

**Redirect**:
A jump to a named step, before or after the current step, that the pipeline defines and the value of a task key starts.
_Avoid_: Goto (it is the manual jump that the user approves), branch

**Parallel entry**:
A point in a pipeline where two or more steps run at the same time, in the same task. The task goes to the next entry when every step is done or skipped.
_Avoid_: Parallel group (a group is a sequence of steps), fork
