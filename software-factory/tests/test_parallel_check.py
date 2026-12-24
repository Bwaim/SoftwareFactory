import pytest

from conftest import write_step
from test_choices import TEXT, check_messages, choice, write_steps

SUB = {"run_in": "subagent"}


@pytest.fixture
def reviews(inited):
    write_steps(inited, "standards", "spec", **SUB)
    write_steps(inited, "build", "ship")
    return inited


def entry(*steps, **fields):
    return {"parallel": list(steps), **fields}


def errors(inited, steps, **kw):
    return [m for level, m in check_messages(inited, steps, **kw) if level == "error"]


def warnings(inited, steps, **kw):
    return [m for level, m in check_messages(inited, steps, **kw) if level == "warning"]


def test_a_parallel_entry_is_valid_in_the_main_list_and_in_a_path(reviews):
    both = entry("standards", {"id": "spec", "model": "opus"}, name="reviews", column="Plan")
    assert check_messages(reviews, ["build", both, "ship"]) == []
    paths = choice({"yes": ["build", both], "no": []})
    assert check_messages(reviews, [paths, "ship"], inputs={"kind": TEXT}) == []


@pytest.mark.parametrize("value, text", [
    (entry("standards"), "at least 2 steps"),
    (entry(), "at least 2 steps"),
    ({"parallel": "standards"}, "must be a list of steps"),
    (entry("standards", 3), "must be a step id or a map with an `id`"),
    (entry("standards", "spec", choice({"a": []})), "cannot contain a choice or another parallel entry"),
    (entry("standards", "spec", entry("build", "ship")), "cannot contain a choice or another parallel entry"),
    (entry("standards", "spec", model="opus"), "unknown field `model`"),
    (entry("standards", "spec", column="Nowhere"), "`Nowhere`, which is not in the board columns"),
    (entry("standards", "nope"), "The step `nope` does not exist."),
    (entry("standards", "spec", name="ship"), "the name `ship` is the id of a step"),
    (entry("standards", "spec", name="Bad Name"), "must be lowercase"),
])
def test_a_malformed_parallel_entry_is_an_error(reviews, value, text):
    found = errors(reviews, ["build", value, "ship"])
    assert any(text in m for m in found), found


def test_a_path_keeps_the_rules_of_a_parallel_entry(reviews):
    found = errors(reviews, [choice({"yes": [entry("standards")]}), "ship"], inputs={"kind": TEXT})
    assert any("at least 2 steps" in m for m in found)


@pytest.mark.parametrize("manifest, body, text", [
    ({}, "Do it.\n", "runs in the session"),
    ({}, "/plugin:review now\n", "runs in the session"),
    ({"type": "command"}, "true\n", "is a `command` step"),
    ({"type": "group", "steps": ["standards"]}, "", "is a `group` step"),
    ({**SUB, "wait_external": True}, "Do it.\n", "`wait_external`"),
    ({**SUB, "exclusive": "emulator"}, "Do it.\n", "`exclusive`"),
])
def test_only_subagent_steps_can_run_in_parallel(reviews, manifest, body, text):
    write_step(reviews.fdir, "odd", manifest, body)
    found = errors(reviews, ["build", entry("standards", "odd"), "ship"])
    assert any("`odd`" in m and text in m for m in found), found


@pytest.mark.parametrize("field, value", [
    ("loop", {"back_to": "build", "while": "k", "max": 2}),
    ("redirect", [{"when": "k", "is": "v", "to": "ship"}]),
])
def test_loop_and_redirect_go_on_the_next_step(reviews, field, value):
    on_entry = errors(reviews, ["build", entry("standards", "spec", **{field: value}), "ship"])
    on_step = errors(reviews, ["build", entry("standards", {"id": "spec", field: value}), "ship"])
    for found in (on_entry, on_step):
        assert len(found) == 1 and f"`{field}`" in found[0] and "next step" in found[0], found


def test_two_steps_that_set_the_same_key_are_an_error(reviews):
    write_steps(reviews, "standards", "spec", outputs={"findings": TEXT}, **SUB)
    found = errors(reviews, [entry("standards", "spec"), "ship"])
    assert len(found) == 1 and "`findings`" in found[0] and "`standards`" in found[0] and "`spec`" in found[0]


def test_a_key_of_a_step_of_the_same_entry_is_a_warning(reviews):
    write_step(reviews.fdir, "standards", {"outputs": {"findings": TEXT}, **SUB})
    write_step(reviews.fdir, "spec", SUB, "Read {{findings}}.\n")
    both = entry("standards", "spec")
    found = warnings(reviews, [both, "ship"])
    assert len(found) == 1 and "`findings`" in found[0] and "same time" in found[0]
    write_step(reviews.fdir, "build", {"outputs": {"findings": TEXT}})
    assert warnings(reviews, ["build", both, "ship"]) == []


def test_the_warning_stays_inside_a_loop_when_only_the_entry_sets_the_key(reviews):
    write_step(reviews.fdir, "standards", {"outputs": {"findings": TEXT}, **SUB})
    write_step(reviews.fdir, "spec", SUB, "Read {{findings}}.\n")
    fix = {"id": "build", "loop": {"back_to": "reviews", "while": "findings", "max": 2}}
    found = warnings(reviews, [entry("standards", "spec", name="reviews"), fix, "ship"])
    assert any("same time" in m for m in found), found


def test_the_next_step_can_use_the_keys_of_all_parallel_steps(reviews):
    write_step(reviews.fdir, "standards", {"outputs": {"one": TEXT}, **SUB})
    write_step(reviews.fdir, "spec", {"outputs": {"two": TEXT}, **SUB})
    write_step(reviews.fdir, "ship", {}, "{{one}} {{two}}\n")
    assert check_messages(reviews, [entry("standards", "spec"), "ship"]) == []


def test_a_column_on_a_parallel_step_is_a_warning(reviews):
    write_step(reviews.fdir, "standards", {"column": "Plan", **SUB})
    found = check_messages(reviews, [entry("standards", {"id": "spec", "column": "Plan"}), "ship"])
    assert [level for level, _ in found] == ["warning", "warning"]
    assert all("column" in m and "no effect" in m for _, m in found)


def test_the_same_step_twice_needs_a_name_for_each_use(reviews):
    found = errors(reviews, [entry("spec", {"id": "spec", "name": "second"}), "ship"])
    assert len(found) == 1 and "`spec`" in found[0] and "`name`" in found[0]
    named = entry({"id": "spec", "name": "first"}, {"id": "spec", "name": "second"})
    assert errors(reviews, [named, "ship"]) == []


@pytest.mark.parametrize("target", ["reviews", "spec"])
def test_a_loop_and_a_redirect_can_target_the_entry_or_a_step_inside(reviews, target):
    write_step(reviews.fdir, "build", {"outputs": {"verdict": TEXT}})
    both = entry("standards", "spec", name="reviews")
    loop = {"id": "build", "loop": {"back_to": target, "while": "verdict", "max": 2}}
    redirect = {"id": "build", "redirect": [{"when": "verdict", "is": "bad", "to": target, "max": 2}]}
    assert errors(reviews, [both, loop, "ship"]) == []
    assert errors(reviews, [both, redirect, "ship"]) == []
