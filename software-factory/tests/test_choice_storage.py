import json
import shutil
import subprocess

import pytest

from conftest import SF, write_pipeline, write_step
from factory import repo, settings
from serverutil import info, request
from test_choices import TEXT, choice, write_steps
from test_loop_authoring import EDITOR, ROUND_TRIP, extract

RULES = [{"when": "verdict", "is": "bad", "to": "start", "max": 2}, {"when": "verdict", "is": "small", "to": "last"}]
STEPS = [{"id": "triage", "name": "start"},
         choice({"bug": ["fix", {"id": "review", "redirect": RULES}], "docs": []}, default="docs"),
         {"id": "ship", "name": "last"}]


@pytest.fixture
def stored(inited):
    write_step(inited.fdir, "triage", {"outputs": {"kind": TEXT}})
    write_step(inited.fdir, "review", {"outputs": {"verdict": TEXT}})
    write_steps(inited, "fix", "ship")
    write_pipeline(inited.fdir, {"id": "cp", "worktree": False, "steps": STEPS})
    return inited


def test_the_editor_api_saves_and_loads_a_choice_unchanged(stored):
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


def test_a_step_in_a_path_cannot_be_deleted(stored):
    r = stored.factory("step", "delete", "fix", check=False)
    assert r.returncode == 1 and "pipeline cp (local)" in r.stderr


def test_export_and_import_keep_the_steps_of_the_paths(stored):
    out = stored.work / "cp.factory.json"
    stored.factory("export", "pipeline", "cp", "--out", out)
    paths = {f["path"] for f in json.loads(out.read_text())["files"]}
    assert {"steps/fix.md", "steps/review.md"} <= paths
    shutil.rmtree(stored.fdir / "steps")
    (stored.fdir / "pipelines" / "cp.yaml").unlink()
    stored.factory("import", out)
    assert (stored.fdir / "steps" / "fix.md").exists() and (stored.fdir / "pipelines" / "cp.yaml").exists()


def test_import_refuses_a_choice_with_a_bad_step(stored):
    out = stored.work / "cp.factory.json"
    stored.factory("export", "pipeline", "cp", "--out", out)
    out.write_text(out.read_text().replace("- fix\\n", "- 3\\n"))
    r = stored.factory("import", out, check=False)
    assert r.returncode == 1 and "must be a list of step ids" in r.stderr


def test_settings_find_the_column_of_a_step_in_a_path(stored):
    steps = ["triage", choice({"bug": [{"id": "fix", "column": "Plan"}]}), "ship"]
    write_pipeline(stored.fdir, {"id": "cols", "worktree": False, "steps": steps})
    assert "Plan" in settings.file_columns(stored.fdir / "pipelines" / "cols.yaml")


def node(work, script):
    path = work / "page.js"
    path.write_text(script)
    return json.loads(subprocess.run(["node", str(path)], capture_output=True, text=True, check=True).stdout)


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_the_editor_model_keeps_choices_redirects_and_names(work):
    source = EDITOR.read_text()
    functions = "\n".join(extract(source, n) for n in ROUND_TRIP)
    odd = {"id": "odd", "redirect": "start"}
    script = ("const DEFAULT_LOOP_MAX = 2;\n" + functions + f"\nconst m = modelOf({json.dumps({'id': 'cp', 'steps': [*STEPS, odd]})});\n"
              "console.log(JSON.stringify(dataOf(m).steps));\n")
    saved = node(work, script)
    assert saved[1] == STEPS[1]
    assert [s.get("name") for s in saved if "id" in s] == ["start", "last", None]
    assert saved[3]["redirect"] == "start"


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_the_editor_edits_a_redirect(work):
    source = EDITOR.read_text()
    functions = "\n".join(extract(source, n) for n in ["isMap", "redirectOf", "redirectData", "redirectMarkText"])
    script = functions + f"""
const r = redirectOf({json.dumps(RULES)});
r.edited = true;
r.rules[0].to = "last";
delete r.rules[0].max;
const none = redirectOf({json.dumps(RULES)});
none.edited = true;
none.rules = [];
console.log(JSON.stringify([redirectData(r), redirectData(none) === undefined, redirectMarkText({{ redirect: r }}), redirectMarkText({{ redirect: null }})]));
"""
    assert node(work, script) == [[{"when": "verdict", "is": "bad", "to": "last"}, RULES[1]], True, "⇢ last, last", ""]


def test_the_editor_page_has_the_choice_and_redirect_controls():
    page = EDITOR.read_text()
    for text in ("choiceRow(s, i)", "redirectBlock(s, i, redirectTag)", 'field("name"', "Edit a choice in the pipeline file"):
        assert text in page, text


def test_the_dashboard_shows_the_new_events_and_the_skipped_state():
    page = (SF / "lib" / "factory" / "web" / "dashboard.html").read_text()
    for text in ('choice_taken: "Path taken"', 'redirected: "Redirected"', ".steps .skipped .mark", ".steps .skipped .sname"):
        assert text in page, text
