import pytest

from conftest import events, fake_calls, fake_config, task_from_pipeline, write_pipeline, write_step
from factory import step_format

BODY = "/demo:grill {{ticket}} please\nSecond line.\n"


@pytest.fixture
def slash(inited):
    write_step(inited.fdir, "grill", {"done_when": "The grill ended.",
                                      "outputs": {"notes": {"type": "text", "description": "Notes", "optional": True}}},
               body=BODY)
    write_pipeline(inited.fdir, {"id": "sp", "steps": ["grill"]})
    task_from_pipeline(inited, "sp", state={"ticket": "ABC-1"}, terminal_handle={"agent": "t1"})
    return inited


def typed(fdir):
    return [c["text"] for c in fake_calls(fdir) if c["op"] == "send_prompt"]


def test_next_types_the_slash_step_into_the_session(slash):
    out = slash.factory("next", "--task", "t1").stdout
    assert typed(slash.fdir) == ["/demo:grill ABC-1 please"]
    assert "/demo:grill" not in out
    assert out.index("Second line.") < out.index("Done when: The grill ended.")
    assert "End your turn now." in out
    assert "Done when: The grill ended." in out
    assert "`notes`" in out
    assert "run `factory done`" in out
    assert [e["type"] for e in events(slash.fdir, "t1")] == ["step_started", "prompt_sent"]


def test_second_next_does_not_type_again(slash):
    slash.factory("next", "--task", "t1")
    out = slash.factory("next", "--task", "t1").stdout
    assert len(typed(slash.fdir)) == 1
    assert "Second line." in out
    assert "Done when: The grill ended." in out
    assert "End your turn now." not in out


@pytest.mark.parametrize("cfg", [{"send_prompt_fails": True}, {"question_box": True}, {"capabilities": ["focus", "state"]}])
def test_failed_typing_fails_next_and_types_on_the_next_call(slash, cfg):
    fake_config(slash.fdir, **cfg)
    r = slash.factory("next", "--task", "t1", check=False)
    assert r.returncode == 1
    assert typed(slash.fdir) == []
    assert events(slash.fdir, "t1")[-1]["type"] == "prompt_failed"
    fake_config(slash.fdir)
    assert "End your turn now." in slash.factory("next", "--task", "t1").stdout
    assert len(typed(slash.fdir)) == 1


def test_goto_back_types_the_slash_step_again(inited):
    write_step(inited.fdir, "grill", {}, body=BODY)
    write_step(inited.fdir, "after", {})
    write_pipeline(inited.fdir, {"id": "sp", "steps": ["grill", "after"]})
    task_from_pipeline(inited, "sp", state={"ticket": "ABC-1"}, terminal_handle={"agent": "t1"})
    inited.factory("next", "--task", "t1")
    inited.factory("done", "--task", "t1")
    inited.factory("next", "--task", "t1")
    inited.factory("goto", "grill", "--reason", "again", "--task", "t1")
    assert "End your turn now." in inited.factory("next", "--task", "t1").stdout
    assert len(typed(inited.fdir)) == 2


def manifest(**fields):
    return {"id": "s", "type": "ai", "description": "d", **fields}


def test_slash_step_cannot_run_in_a_subagent():
    errors, _ = step_format.validate(manifest(run_in="subagent"), "\n/demo:grill now\n")
    assert any("subagent" in e and "slash" in e for e in errors)


@pytest.mark.parametrize("body", ["/tmp/input.txt is the input.\n", "Run /demo:grill later.\n"])
def test_body_that_is_not_a_slash_step_can_run_in_a_subagent(body):
    assert step_format.validate(manifest(run_in="subagent"), body)[0] == []
