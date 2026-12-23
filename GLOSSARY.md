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
