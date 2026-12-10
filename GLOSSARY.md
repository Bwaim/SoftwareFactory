# Software Factory

The Software Factory runs pipelines of steps for a task, each task in its own Claude Code session.

## Language

**Slash step**:
An `ai` step whose body starts with a slash command, such as `/plugin:skill args`. The factory types it into the task session as a user message.
_Avoid_: Skill step, command step
