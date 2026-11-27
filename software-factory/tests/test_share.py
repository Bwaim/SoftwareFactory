import pytest

from factory import repo, share
from factory.errors import FactoryError

from conftest import write_pipeline, write_step


def ctx_of(inited):
    return repo.load_ctx(cwd=inited.repo)


def paths(result):
    return [f["path"] for f in result["bundle"]["files"]]


def test_export_pipeline_collects_steps_and_scripts(inited):
    g = write_step(inited.library, "g", {"type": "group", "steps": ["a", "user-validation"]}, body="")
    a = write_step(inited.fdir, "a", {"type": "command"}, 'sh "$FACTORY_STEP_DIR/run.sh"\r\n')
    run = a.parent / "run.sh"
    run.write_text("echo hi\r\n")
    run.chmod(0o755)
    p = write_pipeline(inited.fdir, {"id": "p", "steps": ["g"]})
    result = share.export(ctx_of(inited), "pipeline", "p")
    assert paths(result) == ["pipelines/p.yaml", "steps/g.md", "steps/a.md", "steps/run.sh"]
    assert result["filename"] == "p.factory.json"
    files = result["bundle"]["files"]
    assert [f["text"] for f in files] == [
        p.read_bytes().decode(), g.read_bytes().decode(), a.read_bytes().decode(), run.read_bytes().decode()
    ]
    assert files[3]["executable"] is True and files[3]["role"] == "script"
    assert result["warnings"] == []


def test_export_step_includes_done_check_script(inited):
    s = write_step(inited.fdir, "s", {"done_check": '"$FACTORY_STEP_DIR/check.sh"'})
    (s.parent / "check.sh").write_text("exit 0\n")
    result = share.export(ctx_of(inited), "step", "s")
    assert paths(result) == ["steps/s.md", "steps/check.sh"]


def test_export_refuses_builtin(inited):
    with pytest.raises(FactoryError, match="Built-in items cannot be exported. Everyone already has them."):
        share.export(ctx_of(inited), "step", "user-validation")


def test_export_warns_on_missing_step_and_md_reference(inited):
    s = write_step(inited.fdir, "s", {"type": "command"}, 'cat "$FACTORY_STEP_DIR/x.md"\n')
    write_pipeline(inited.fdir, {"id": "p", "steps": ["s", "ghost"]})
    result = share.export(ctx_of(inited), "pipeline", "p")
    assert "The step `ghost` does not exist and is not in the bundle." in result["warnings"]
    assert "The file `x.md` used by step `s` is not exported: `.md` files cannot travel as scripts." in result["warnings"]
    assert paths(result) == ["pipelines/p.yaml", "steps/s.md"]


def test_export_skips_disallowed_script_names(inited):
    s = write_step(inited.fdir, "s", {"type": "command"}, '"$FACTORY_STEP_DIR/.env.sh"; "$FACTORY_STEP_DIR/lint..sh"\n')
    (s.parent / ".env.sh").write_text("x\n")
    (s.parent / "lint..sh").write_text("x\n")
    result = share.export(ctx_of(inited), "step", "s")
    assert paths(result) == ["steps/s.md"]
    assert len(result["warnings"]) == 2
    assert all("its name is not allowed in a bundle." in w for w in result["warnings"])
    assert not any(share.script_name_ok(n) for n in (".env.sh", "lint..sh", "x.md", ".."))
    assert share.script_name_ok("run.sh")
    if hasattr(share, "parse"):
        share.parse(share.bundle_text(result["bundle"]))


def test_export_refuses_script_clash(inited):
    body = 'sh "$FACTORY_STEP_DIR/run.sh"\n'
    a = write_step(inited.fdir, "a", {"type": "command"}, body)
    b = write_step(inited.library, "b", {"type": "command"}, body)
    (a.parent / "run.sh").write_text("one\n")
    (b.parent / "run.sh").write_text("two\n")
    write_pipeline(inited.fdir, {"id": "p", "steps": ["a", "b"]})
    with pytest.raises(FactoryError) as e:
        share.export(ctx_of(inited), "pipeline", "p")
    assert "run.sh" in str(e.value) and "`a`" in str(e.value) and "`b`" in str(e.value)


def test_export_bundles_identical_clash_once(inited):
    body = 'sh "$FACTORY_STEP_DIR/run.sh"\n'
    a = write_step(inited.fdir, "a", {"type": "command"}, body)
    b = write_step(inited.library, "b", {"type": "command"}, body)
    (a.parent / "run.sh").write_text("same\n")
    (b.parent / "run.sh").write_text("same\n")
    write_pipeline(inited.fdir, {"id": "p", "steps": ["a", "b"]})
    assert paths(share.export(ctx_of(inited), "pipeline", "p")).count("steps/run.sh") == 1


def test_export_refuses_oversize(inited):
    write_step(inited.fdir, "big", {}, "x" * (share.MAX_BYTES + 1))
    with pytest.raises(FactoryError, match="bytes"):
        share.export(ctx_of(inited), "step", "big")


def test_export_has_no_paths(inited):
    write_step(inited.fdir, "s", {})
    ctx = ctx_of(inited)
    text = share.bundle_text(share.export(ctx, "step", "s")["bundle"])
    assert str(ctx.main) not in text and str(inited.library) not in text
