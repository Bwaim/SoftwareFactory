import re

from . import keys

NOT_SET = "(not set)"
IF_NEEDED = [
    "If needed:",
    '- If you cannot continue without the user, run `factory block "<question>"`, ask the user, then run `factory unblock` when the user answers.',
    "- Only after the user approves: skip this step with `factory skip`, or move to another step with `factory goto <step id, name or position> --reason \"<why>\"`.",
]
SESSION_END = "When the step is done, run `factory done`."
WAIT_END = "When the actions of this step are done, run `factory wait`. The factory tells you when the external event happens."
SUBAGENT_END = "End with a short report. If you need an answer from the user, say so in the report and stop."
SUBAGENT_AFTER = "When the subagent ends, read its report. If it needs the user, ask the user, then run `factory next` again. Otherwise run `factory done`."
PARALLEL_START = "Parallel entry `{label}`. Open steps: {count}. Start one subagent for each step below. Send all the Agent calls in one message."
PARALLEL_AFTER = [
    "Only you run `factory done <step>`. A subagent never runs it. The task goes on when every step is done or skipped.",
    "If a step fails, the other steps continue. To get the prompts of the open steps again, run `factory next`. Do not start a step again while its subagent still runs.",
    '- If you cannot continue without the user, run `factory block "<question>"`, ask the user, then run `factory unblock` when the user answers. You can still close the other steps.',
    "- Only after the user approves: skip one step with `factory skip <step>`, or move to another step with `factory goto <step id, name or position> --reason \"<why>\"`.",
]
COMMAND_RUN = "Run `factory run-command`. It runs the step command and prints its output and its exit code."
COMMAND_OUTPUTS = "The command sets these outputs. Never set them yourself and never write their files. If one is missing, run `factory block` and tell the user that the step command did not set it."
COMMAND_RETRY = "If the exit code is not 0, fix the cause or ask the user, then run `factory run-command` again."
SEPARATOR = "---"
SLASH_RE = re.compile(r"/[A-Za-z0-9][\w.-]*(:[\w.-]+)?(\s|$)")
SLASH_TYPED = "The factory typed this step into the session as your next message. End your turn now."
SLASH_SENT = "The factory already typed this step into the session as a message."


def split_slash(text):
    lines = (text or "").strip().splitlines()
    first = lines[0].rstrip() if lines else ""
    if SLASH_RE.match(first) is None:
        return None
    return first, "\n".join(lines[1:]).strip("\n")


def is_slash(text):
    return split_slash(text) is not None


def fill(text, values, config_values):
    def sub(m):
        inner = m.group(1)
        if inner.startswith(keys.CONFIG_PREFIX):
            value = config_values.get(inner[len(keys.CONFIG_PREFIX):])
        else:
            value = values.get(inner)
        return NOT_SET if value is None or value == "" else str(value)
    return keys.PLACEHOLDER_RE.sub(sub, text or "")


def show_names(text):
    return keys.PLACEHOLDER_RE.sub(lambda m: f"<{m.group(1)}>", text or "")


def output_name_line(name, out):
    flag = ", optional" if out["optional"] else ""
    desc = out["description"].strip().rstrip(".")
    return f"- `{name}` ({out['type']}{flag})" + (f": {desc}." if desc else ".")


def output_line(name, out):
    line = output_name_line(name, out) + " "
    if out["type"] == "file":
        return line + f"Set it with `factory state set {name} <path>`. Get a path in the artifacts folder with `factory artifact path <name>`."
    return line + f"Set it with `factory state set {name} <value>`."


def output_lines(outputs, title):
    if not outputs:
        return []
    return [title] + [output_line(name, out) for name, out in outputs.items()]


def exclusive_line(name):
    return (f"This step uses `{name}`. Only one task at a time runs it. "
            f"Before a long wait for the user, free it with `factory exclusive release {name}`. "
            f"Take it again with `factory exclusive acquire {name}`.")


def released_line(name):
    return f"You released `{name}`. Run `factory exclusive acquire {name}` before you use it again."


def end_line(step):
    return WAIT_END if step.wait_external else SESSION_END


def loop_lines(step, loop_keys):
    if step.type == "command":
        return [f"This step controls a loop. The command sets `{key}` to `none` when nothing is left." for key in loop_keys]
    return [f"This step controls a loop. Set `{key}` to `none` when nothing is left." for key in loop_keys]


def footer(step_line, step, outputs, last, help_lines, extra=()):
    lines = [SEPARATOR, step_line] + output_lines(outputs, "Outputs to set:") + list(extra)
    if step.done_when:
        lines.append(f"Done when: {step.done_when}")
    if help_lines:
        lines += IF_NEEDED
    return lines + [last]


def prompt_with_footer(prompt, step_line, step, outputs, last, help_lines, extra=()):
    return "\n".join([prompt.rstrip("\n"), ""] + footer(step_line, step, outputs, last, help_lines, extra))


def subagent_call(prompt, step_line, step, outputs, model, effort, extra=()):
    inner = prompt_with_footer(prompt, step_line, step, outputs, SUBAGENT_END, False, extra)
    return "\n".join([step_line, "Run this step in a subagent. Call the Agent tool with:",
                      f"- model: {model or 'inherit'}", f"- effort: {effort or 'inherit'}",
                      "- prompt:", "<<<", inner, ">>>"])


def subagent_text(prompt, step_line, step, outputs, model, effort, extra=()):
    return "\n".join([subagent_call(prompt, step_line, step, outputs, model, effort, extra),
                      WAIT_END if step.wait_external else SUBAGENT_AFTER])


def parallel_text(label, calls):
    blocks = [f"{call}\nWhen this subagent ends, read its report. If the step is done, run `factory done {name}`." for name, call in calls]
    return "\n\n".join([PARALLEL_START.format(label=label, count=len(calls)), *blocks, SEPARATOR + "\n" + "\n".join(PARALLEL_AFTER)])


def command_text(step_line, step, outputs, extra=()):
    lines = [step_line, COMMAND_RUN]
    if outputs:
        lines += [COMMAND_OUTPUTS] + [output_name_line(name, out) for name, out in outputs.items()]
    lines += list(extra)
    if step.done_when:
        lines.append(f"Done when: {step.done_when}")
    return "\n".join(lines + [COMMAND_RETRY] + IF_NEEDED + [end_line(step)])


def slash_text(rest, step_line, step, outputs, typed, extra=()):
    lines = footer(step_line, step, outputs, end_line(step), True, extra)[2:]
    body = [rest, ""] if rest else []
    return "\n".join([step_line] + body + lines + [SLASH_TYPED if typed else SLASH_SENT])


def step_text(step, prompt, step_line, outputs, model=None, effort=None, loop_keys=(), exclusive=None, slash=None):
    extra = loop_lines(step, loop_keys)
    if exclusive:
        extra.append(exclusive_line(exclusive))
    if step.type == "command":
        return command_text(step_line, step, outputs, extra)
    if slash is not None:
        return slash_text(split_slash(prompt)[1], step_line, step, outputs, slash == "typed", extra)
    if step.run_in == "subagent":
        return subagent_text(prompt, step_line, step, outputs, model, effort, extra)
    return prompt_with_footer(prompt, step_line, step, outputs, end_line(step), True, extra)
