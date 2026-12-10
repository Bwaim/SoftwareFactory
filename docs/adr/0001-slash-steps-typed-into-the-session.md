# Slash steps are typed into the task session

The task session receives each step from the output of the `factory next` Bash command. Claude Code does not parse a slash command inside a tool result, and the agent cannot start skills that set `disable-model-invocation: true`. So a slash step never started its command. We decided that `factory next` types the first line of a slash step into the session as a user message, through the terminal adapter. It prints the other body lines, the footer, and an instruction to end the turn.

## Considered Options

- Print the body as before and tell the agent to start the skill. Rejected, because the agent cannot start skills that only a user can start, and it copies the skill behavior instead.
- Type the whole body. Rejected after a live test. Claude Code treats a typed message of more than about 3 lines as pasted text and does not start the command.
- A detached sender that waits until the session is idle, then types the body. Rejected after a live test. Claude Code queues a slash command that arrives during a tool call and runs it when the turn ends, so the wait adds a process without a benefit.

## Consequences

- A slash step needs an adapter that can type into the session. `factory next` fails with an error if typing fails, and it never falls back to plain text.
- A slash step cannot run in a subagent, because a subagent cannot receive a typed message. `factory pipeline check` reports it as an error.
