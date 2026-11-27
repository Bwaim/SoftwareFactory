import json
import subprocess
import sys

from conftest import BIN, write_pipeline, write_step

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


def refused(r, message):
    assert r.returncode == 1
    assert message in r.stderr
    assert "Traceback" not in r.stderr


def test_cli_import_file_mistakes_are_clean_errors(inited):
    missing = inited.repo / "missing.json"
    refused(inited.factory("import", missing, check=False), f"Cannot read {missing}: No such file or directory")
    binary = inited.repo / "bin.json"
    binary.write_bytes(b"\xff\xfe{}")
    refused(inited.factory("import", binary, check=False), f"{binary} is not UTF-8 text.")
    f = inited.factory
    raw = subprocess.run([sys.executable, str(BIN), "import", "-"], cwd=f.cwd, env=f.env, input=b"\xff\xfe{}",
                         capture_output=True, timeout=180)
    refused(subprocess.CompletedProcess(raw.args, raw.returncode, raw.stdout.decode(), raw.stderr.decode()),
            "stdin is not UTF-8 text.")


def test_cli_export_unwritable_out_is_clean_error(inited):
    write_step(inited.fdir, "s", {})
    out = inited.repo / "no-such-dir" / "s.json"
    refused(inited.factory("export", "step", "s", "--out", out, check=False), f"Cannot write {out}: No such file or directory")


def test_cli_dry_run_shows_difference(inited):
    write_step(inited.fdir, "s", {}, "Do the step.\n")
    out = inited.repo / "b.json"
    inited.factory("export", "step", "s", "--out", out)
    write_step(inited.fdir, "s", {}, "Do something else.\n")
    dry = inited.factory("import", out, "--dry-run").stdout
    lines = dry.splitlines()
    assert "different steps/s.md" in lines
    assert any(line.startswith("--- ") for line in lines) and any(line.startswith("+++ ") for line in lines)
    assert "-Do something else." in lines and "+Do the step." in lines


def test_cli_generic_import_prints_commit_offer(inited):
    write_step(inited.fdir, "s", {})
    out = inited.repo / "b.json"
    inited.factory("export", "step", "s", "--out", out)
    printed = inited.factory("import", out, "--generic").stdout
    assert "Library commit offer: factory library commit 'Factory library: import step s' " in printed
    assert str((inited.library / "steps" / "s.md").resolve()) in printed
