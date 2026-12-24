import json
import shutil

import pytest

from conftest import SF, write_pipeline, write_step
from factory import settings
from serverutil import info, request
from test_choice_storage import node
from test_choices import TEXT, choice, write_steps
from test_loop_authoring import EDITOR, ROUND_TRIP, extract

REVIEWS = {"parallel": ["standards", {"id": "spec", "name": "second", "model": "opus"}], "name": "reviews", "column": "Plan"}
STEPS = ["build", REVIEWS, choice({"yes": [{"parallel": ["standards", "spec"]}, "build"], "no": []}), "ship"]
EDITOR_HELPERS = ("isMap", "parallelSteps", "loopTargets", "nearestIndex", "backToChoices", "targetNames", "stepText", "parallelText", "pathText")


@pytest.fixture
def stored(inited):
    write_steps(inited, "standards", "spec", run_in="subagent")
    write_step(inited.fdir, "build", {"outputs": {"kind": TEXT}})
    write_steps(inited, "ship")
    write_pipeline(inited.fdir, {"id": "pp", "worktree": False, "steps": STEPS})
    return inited


def test_the_editor_api_saves_and_loads_a_parallel_entry_unchanged(stored):
    stored.factory("pipeline", "edit")
    try:
        server = info(stored.fdir)
        data = {"id": "saved", "description": "d", "worktree": False, "steps": STEPS}
        status, saved = request(server, "POST", "/api/pipelines/save", {"data": data, "level": "local"})
        assert status == 200, saved
        status, loaded = request(server, "GET", "/api/pipelines/saved")
        assert loaded["data"]["steps"] == STEPS
    finally:
        stored.factory("server", "stop", check=False)


def test_a_parallel_step_cannot_be_deleted(stored):
    r = stored.factory("step", "delete", "spec", check=False)
    assert r.returncode == 1 and "pipeline pp (local)" in r.stderr


def test_export_and_import_keep_the_parallel_steps(stored):
    out = stored.work / "pp.factory.json"
    stored.factory("export", "pipeline", "pp", "--out", out)
    paths = {f["path"] for f in json.loads(out.read_text())["files"]}
    assert {"steps/standards.md", "steps/spec.md"} <= paths
    shutil.rmtree(stored.fdir / "steps")
    (stored.fdir / "pipelines" / "pp.yaml").unlink()
    stored.factory("import", out)
    assert (stored.fdir / "steps" / "spec.md").exists() and (stored.fdir / "pipelines" / "pp.yaml").exists()


def test_import_refuses_a_parallel_entry_with_a_bad_step(stored):
    write_pipeline(stored.fdir, {"id": "pp", "worktree": False, "steps": ["build", REVIEWS, "ship"]})
    out = stored.work / "pp.factory.json"
    stored.factory("export", "pipeline", "pp", "--out", out)
    out.write_text(out.read_text().replace("- standards\\n", "- 3\\n"))
    r = stored.factory("import", out, check=False)
    assert r.returncode == 1 and "`parallel` must be a list of step ids" in r.stderr


def test_settings_find_only_the_column_of_the_entry(stored):
    entry = {"parallel": [{"id": "standards", "column": "Test"}, "spec"], "column": "Plan"}
    path = write_pipeline(stored.fdir, {"id": "cols", "worktree": False, "steps": [entry, "ship"]})
    found = settings.file_columns(path)
    assert "Plan" in found and "Test" not in found


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_the_editor_model_keeps_a_parallel_entry(work):
    functions = "\n".join(extract(EDITOR.read_text(), n) for n in ROUND_TRIP)
    script = ("const DEFAULT_LOOP_MAX = 2;\n" + functions + f"\nconst m = modelOf({json.dumps({'id': 'pp', 'steps': STEPS})});\n"
              "console.log(JSON.stringify(dataOf(m).steps));\n")
    saved = node(work, script)
    assert saved[1:3] == STEPS[1:3]


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_the_editor_offers_a_parallel_entry_as_a_target(work):
    functions = "\n".join(extract(EDITOR.read_text(), n) for n in EDITOR_HELPERS)
    model = [{"id": "build"}, {"id": "", "parallel": REVIEWS}, {"id": "ship"}]
    script = (f"const state = {{ model: {{ steps: {json.dumps(model)} }} }};\n" + functions +
              f"\nconsole.log(JSON.stringify([backToChoices(2, 'spec'), nearestIndex(2, 'spec'), targetNames(), pathText({json.dumps(['build', REVIEWS])})]));\n")
    assert node(work, script) == [[["0", "1. build"], ["1", "2. reviews"], ["2", "3. ship"]], 1,
                                  ["build", "reviews", "ship"], "build → (standards + spec (second))"]


def test_the_pages_show_parallel_steps():
    editor = EDITOR.read_text()
    dashboard = (SF / "lib" / "factory" / "web" / "dashboard.html").read_text()
    assert "parallelRow(s, i)" in editor and "Edit parallel steps in the pipeline file" in editor
    assert "In parallel: ${s.parallel_label}" in dashboard and ".steps .inside" in dashboard
