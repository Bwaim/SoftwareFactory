import json

from conftest import write_pipeline, write_step

WARNING = "This code will run on this machine. Read it before importing."


def test_cli_export_import_round_trip(inited):
    write_step(inited.fdir, "a", {"type": "command"}, 'sh "$FACTORY_STEP_DIR/run.sh"\n')
    (inited.fdir / "steps" / "run.sh").write_text("echo hi\n")
    write_pipeline(inited.fdir, {"id": "p", "steps": ["a"]})
    out = inited.repo / "b.json"
    inited.factory("export", "pipeline", "p", "--out", out)
    assert json.loads(out.read_text())["format"] == "software-factory-bundle"
    (inited.fdir / "pipelines" / "p.yaml").unlink()
    (inited.fdir / "steps" / "a.md").unlink()
    (inited.fdir / "steps" / "run.sh").unlink()
    dry = inited.factory("import", out, "--dry-run").stdout
    assert "new pipelines/p.yaml" in dry
    assert WARNING in dry
    assert "echo hi" in dry
    assert not (inited.fdir / "pipelines" / "p.yaml").exists()
    inited.factory("import", out)
    assert (inited.fdir / "pipelines" / "p.yaml").exists()
    assert (inited.fdir / "steps" / "run.sh").exists()


def test_cli_import_reads_stdin(inited):
    write_step(inited.fdir, "s", {})
    out = inited.factory("export", "step", "s").stdout
    (inited.fdir / "steps" / "s.md").unlink()
    plan = json.loads(inited.factory("import", "--json", "--dry-run", input=out).stdout)
    assert plan["id"] == "s" and plan["files"][0]["path"] == "steps/s.md"
    assert plan["files"][0]["status"] == "new"
