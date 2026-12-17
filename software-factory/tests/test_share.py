import time

import pytest
import yaml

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


def test_export_identical_clash_is_executable_if_any_copy_is(inited):
    body = 'sh "$FACTORY_STEP_DIR/run.sh"\n'
    a = write_step(inited.fdir, "a", {"type": "command"}, body)
    b = write_step(inited.library, "b", {"type": "command"}, body)
    (a.parent / "run.sh").write_text("same\n")
    (b.parent / "run.sh").write_text("same\n")
    (a.parent / "run.sh").chmod(0o644)
    (b.parent / "run.sh").chmod(0o755)
    write_pipeline(inited.fdir, {"id": "p", "steps": ["a", "b"]})
    files = {f["path"]: f for f in share.export(ctx_of(inited), "pipeline", "p")["bundle"]["files"]}
    assert files["steps/run.sh"]["executable"] is True


def test_parse_size_limit_ignores_the_fence(inited):
    bundle = mk(files=[step_file("a")])
    text = share.bundle_text(bundle)
    pad = share.MAX_BYTES - len(text.encode("utf-8"))
    padded = text[:-2] + " " * pad + text[-2:]
    assert len(padded.encode("utf-8")) == share.MAX_BYTES
    assert share.parse("```json\n" + padded + "\n```").id == "a"


def test_export_refuses_oversize(inited):
    write_step(inited.fdir, "big", {}, "x" * (share.MAX_BYTES + 1))
    with pytest.raises(FactoryError, match="bytes"):
        share.export(ctx_of(inited), "step", "big")


def test_export_has_no_paths(inited):
    write_step(inited.fdir, "s", {})
    ctx = ctx_of(inited)
    text = share.bundle_text(share.export(ctx, "step", "s")["bundle"])
    assert str(ctx.main) not in text and str(inited.library) not in text


STEP_TEXT = "---\nid: {id}\ndescription: d\ntype: command\n---\n\n{body}"


def step_file(sid, body="echo hi\n", path=None, nl="\n"):
    text = STEP_TEXT.format(id=sid, body=body).replace("\n", nl)
    return {"path": path or f"steps/{sid}.md", "role": "step", "text": text}


def mk(kind="step", id="a", files=None):
    return {"format": share.FORMAT, "version": 1, "kind": kind, "id": id, "files": files}


def parse_of(bundle):
    return share.parse(share.bundle_text(bundle))


def test_parse_round_trips_export(inited):
    a = write_step(inited.fdir, "a", {"type": "command"}, 'sh "$FACTORY_STEP_DIR/run.sh"\n')
    (a.parent / "run.sh").write_text("echo hi\n")
    write_pipeline(inited.fdir, {"id": "p", "steps": ["a"]})
    result = share.export(ctx_of(inited), "pipeline", "p")
    parsed = share.parse(share.bundle_text(result["bundle"]))
    assert (parsed.kind, parsed.id) == ("pipeline", "p")
    assert [f["path"] for f in parsed.files] == paths(result)
    assert all("executable" in f for f in parsed.files)
    assert set(parsed.steps) == {"a"} and parsed.pipeline["id"] == "p"


def test_parse_accepts_fenced_and_padded_text():
    text = share.bundle_text(mk(files=[step_file("a")]))
    parsed = share.parse("\n```json\n" + text + "\n```\n  ")
    assert parsed.id == "a"
    assert share.parse("```\n" + text + "```").id == "a"
    assert share.parse("```json " + text.strip() + "```").id == "a"


def test_parse_refuses_a_large_unclosed_fence_quickly():
    started = time.monotonic()
    with pytest.raises(FactoryError, match="not valid JSON"):
        share.parse("```" + "a" * 200_000)
    with pytest.raises(FactoryError, match="byte limit"):
        share.parse("```" + "a" * (share.MAX_BYTES + 1))
    assert time.monotonic() - started < 10


@pytest.mark.parametrize(
    "text",
    [
        "hello",
        "[]",
        '{"format": "software-factory-bundle", "version": 1, "kind": "step", "id": "a"}',
        '{"format": "software-factory-bundle", "version": 1, "kind": "step", "id": "a", "files": [{"path": "steps/a.md", "role": "step"}]}',
        '{"format": "other", "version": 1, "kind": "step", "id": "a", "files": []}',
        '{"format": "software-factory-bundle", "version": "1", "kind": "step", "id": "a", "files": []}',
        '{"format": "software-factory-bundle", "version": 1, "kind": "thing", "id": "a", "files": []}',
        '{"format": "software-factory-bundle", "version": 1, "kind": "step", "id": "a", "files": ["x"]}',
        '{"format": "software-factory-bundle", "version": 1, "kind": "step", "id": "a", "files": [{"path": 3, "role": "step", "text": ""}]}',
        '{"format": "software-factory-bundle", "version": 1, "kind": "step", "id": "a", "files": [{"path": "steps/a.md", "role": "x", "text": ""}]}',
    ],
)
def test_parse_rejects_garbage(text):
    with pytest.raises(FactoryError):
        share.parse(text)


def test_parse_rejects_oversize():
    with pytest.raises(FactoryError, match="over the"):
        share.parse("x" * (share.MAX_BYTES + 1))


def test_parse_rejects_newer_version():
    b = mk(files=[step_file("a")])
    b["version"] = 2
    with pytest.raises(FactoryError) as e:
        parse_of(b)
    assert str(e.value) == "The bundle was made by a newer Software Factory; update first."
    b["version"] = 0
    with pytest.raises(FactoryError):
        parse_of(b)


def script(name):
    return {"path": f"steps/{name}", "role": "script", "text": "x\n"}


BAD = [
    ("steps/../x.sh", lambda p: [step_file("a", 'sh "$FACTORY_STEP_DIR/x.sh"\n'), script("../x.sh")]),
    ("steps/a/b.sh", lambda p: [step_file("a"), script("a/b.sh")]),
    ("steps/.", lambda p: [step_file("a"), script(".")]),
    ("steps/..", lambda p: [step_file("a"), script("..")]),
    ("steps/a..b.sh", lambda p: [step_file("a", 'sh "$FACTORY_STEP_DIR/a..b.sh"\n'), script("a..b.sh")]),
    ("steps/t.md", lambda p: [step_file("a", 'cat "$FACTORY_STEP_DIR/t.md"\n'), script("t.md")]),
    ("steps/../../evil.md", lambda p: [step_file("a"), step_file("evil", path="steps/../../evil.md")]),
    ("steps/sub/a.md", lambda p: [step_file("a", path="steps/sub/a.md")]),
    ("pipelines/x.yaml", lambda p: [step_file("a", path="pipelines/x.yaml")]),
    ("pipelines/../p.yaml", lambda p: [step_file("a"), {"path": "pipelines/../p.yaml", "role": "pipeline", "text": "id: p\n"}]),
    ("steps/a.md", lambda p: [step_file("a"), step_file("a")]),
    ("steps/lonely.sh", lambda p: [step_file("a"), script("lonely.sh")]),
]


@pytest.mark.parametrize("path,make", BAD, ids=[b[0] for b in BAD])
def test_parse_rejects_bad_paths(path, make):
    with pytest.raises(FactoryError) as e:
        parse_of(mk(files=make(path)))
    assert path in str(e.value)


def test_parse_rejects_main_role_mismatch():
    pipeline = {"path": "pipelines/p.yaml", "role": "pipeline", "text": "id: p\nsteps: [a]\n"}
    with pytest.raises(FactoryError):
        parse_of(mk("pipeline", "p", [step_file("a"), pipeline]))
    with pytest.raises(FactoryError):
        parse_of(mk("step", "a", [pipeline, step_file("a")]))
    with pytest.raises(FactoryError):
        parse_of(mk("pipeline", "p", [step_file("a")]))
    with pytest.raises(FactoryError):
        parse_of(mk("step", "b", [step_file("a")]))


def test_parse_rejects_id_mismatch():
    f = step_file("a")
    f["text"] = STEP_TEXT.format(id="b", body="echo\n")
    with pytest.raises(FactoryError, match="steps/a.md"):
        parse_of(mk(files=[f]))


def test_parse_rejects_invalid_step_and_pipeline():
    bad = step_file("a")
    bad["text"] = "no frontmatter"
    with pytest.raises(FactoryError, match="steps/a.md"):
        parse_of(mk(files=[bad]))
    for text in ("[1, 2]\n", "id: other\n", "a: [\n"):
        pipeline = {"path": "pipelines/p.yaml", "role": "pipeline", "text": text}
        with pytest.raises(FactoryError, match="pipelines/p.yaml"):
            parse_of(mk("pipeline", "p", [pipeline]))


def test_parse_pipeline_without_id_takes_path_id():
    pipeline = {"path": "pipelines/p.yaml", "role": "pipeline", "text": "steps: [a]\n"}
    parsed = parse_of(mk("pipeline", "p", [pipeline, step_file("a")]))
    assert parsed.pipeline["id"] == "p"
    assert parsed.files[0]["text"] == "steps: [a]\n"


def test_parse_accepts_crlf_step():
    f = step_file("a", 'sh "$FACTORY_STEP_DIR/r.sh"\n', nl="\r\n")
    parsed = parse_of(mk(files=[f, script("r.sh")]))
    assert "\r\n" in parsed.files[0]["text"]
    assert parsed.steps["a"][0]["id"] == "a" and "\r" not in parsed.steps["a"][1]


def test_parse_rejects_lone_surrogate_in_text():
    raw = share.bundle_text(mk(files=[step_file("a", 'sh "$FACTORY_STEP_DIR/r.sh"\n'), script("r.sh")]))
    raw = raw.replace('"text": "x\\n"', '"text": "echo \\ud800\\n"')
    assert "\\ud800" in raw
    with pytest.raises(FactoryError, match="steps/r.sh"):
        share.parse(raw)


CONFLICT = "Some files already exist and differ. Show the difference to the user, then run again with --replace after approval."


def by_path(result):
    return {f["path"]: f for f in result["files"]}


def export_and_delete(inited, kind, item_id):
    ctx = ctx_of(inited)
    text = share.bundle_text(share.export(ctx, kind, item_id)["bundle"])
    for f in share.parse(text).files:
        (inited.fdir / f["path"]).unlink(missing_ok=True)
    return text


def command_pipeline(inited):
    a = write_step(inited.fdir, "a", {"type": "command"}, 'sh "$FACTORY_STEP_DIR/run.sh"\n')
    run = a.parent / "run.sh"
    run.write_text("echo hi\n")
    run.chmod(0o755)
    write_step(inited.fdir, "b", {})
    write_pipeline(inited.fdir, {"id": "p", "steps": ["a", "b"]})
    return export_and_delete(inited, "pipeline", "p")


def test_dry_run_lists_statuses_and_text(inited):
    text = command_pipeline(inited)
    result = share.import_bundle(ctx_of(inited), text, dry_run=True)
    assert (result["kind"], result["id"], result["target"]) == ("pipeline", "p", "local")
    files = by_path(result)
    assert list(files) == ["pipelines/p.yaml", "steps/a.md", "steps/b.md", "steps/run.sh"]
    assert all(f["status"] == "new" and f["text"] and "diff" not in f for f in files.values())
    assert files["steps/a.md"]["runs_shell"] is True
    assert files["steps/b.md"]["runs_shell"] is False
    assert files["steps/run.sh"]["executable"] is True and files["steps/run.sh"]["role"] == "script"
    assert result["conflicts"] is False and "written" not in result
    assert not (inited.fdir / "pipelines" / "p.yaml").exists()


def test_reimport_is_noop(inited):
    text = command_pipeline(inited)
    ctx = ctx_of(inited)
    for target in ("local", "generic"):
        first = share.import_bundle(ctx, text, target=target)
        assert first["written"]
        again = share.import_bundle(ctx, text, target=target)
        assert all(f["status"] == "same" for f in again["files"])
        assert again["written"] == [] and again["library_commit"] is None


def test_conflict_needs_replace_and_shows_full_script(inited):
    text = command_pipeline(inited)
    ctx = ctx_of(inited)
    share.import_bundle(ctx, text)
    run = inited.fdir / "steps" / "run.sh"
    run.write_text("echo changed\n")
    run.chmod(0o644)
    plan = share.import_bundle(ctx, text, dry_run=True)
    f = by_path(plan)["steps/run.sh"]
    assert f["status"] == "different" and "echo changed" in f["diff"] and f["text"] == "echo hi\n"
    assert plan["conflicts"] is True
    with pytest.raises(FactoryError) as e:
        share.import_bundle(ctx, text)
    assert str(e.value) == CONFLICT
    assert run.read_text() == "echo changed\n"
    done = share.import_bundle(ctx, text, replace=True)
    assert done["written"] == [str(run)]
    assert run.read_text() == "echo hi\n" and run.stat().st_mode & 0o100


def test_generic_import_commit_offer(inited):
    text = command_pipeline(inited)
    result = share.import_bundle(ctx_of(inited), text, target="generic")
    assert result["library_commit"]["message"] == "Factory library: import pipeline p"
    lib = str(inited.library.resolve())
    assert result["library_commit"]["paths"] == result["written"]
    assert len(result["written"]) == 4
    assert all(p.startswith(lib + "/") for p in result["written"])
    assert (inited.library / "pipelines" / "p.yaml").exists()


def test_bad_target_refused(inited):
    text = command_pipeline(inited)
    with pytest.raises(FactoryError) as e:
        share.import_bundle(ctx_of(inited), text, target="library")
    assert str(e.value) == "The target must be `local` or `generic`."
    assert not (inited.library / "pipelines" / "p.yaml").exists()
    assert not (inited.fdir / "pipelines" / "p.yaml").exists()


def test_generic_without_library_refused(inited):
    text = command_pipeline(inited)
    data = yaml.safe_load((inited.fdir / "factory.yaml").read_text())
    data.pop("library")
    (inited.fdir / "factory.yaml").write_text(yaml.safe_dump(data))
    with pytest.raises(FactoryError) as e:
        share.import_bundle(ctx_of(inited), text, target="generic")
    assert str(e.value) == "No library is configured."


def group_file(sid, children):
    text = f"---\nid: {sid}\ndescription: d\ntype: group\nsteps: [{', '.join(children)}]\n---\n"
    return {"path": f"steps/{sid}.md", "role": "step", "text": text}


def test_import_blocks_group_loop(inited):
    write_step(inited.fdir, "x", {"type": "group", "steps": ["y"]}, body="")
    text = share.bundle_text(mk("step", "y", [group_file("y", ["x"])]))
    for dry_run in (True, False):
        with pytest.raises(FactoryError, match="Group step loop"):
            share.import_bundle(ctx_of(inited), text, dry_run=dry_run)
    assert not (inited.fdir / "steps" / "y.md").exists()


def pipeline_file(text):
    return {"path": "pipelines/p.yaml", "role": "pipeline", "text": text}


def test_import_blocks_pipeline_errors_but_warns_missing_step(inited):
    ctx = ctx_of(inited)
    bad = share.bundle_text(mk("pipeline", "p", [pipeline_file("id: p\nsteps: [a]\n"), step_file("a")]))
    with pytest.raises(FactoryError, match="no `worktree` key"):
        share.import_bundle(ctx, bad)
    assert not (inited.fdir / "pipelines" / "p.yaml").exists()
    ok = share.bundle_text(mk("pipeline", "p", [pipeline_file("id: p\nworktree: false\nsteps: [a, ghost]\n"), step_file("a")]))
    result = share.import_bundle(ctx, ok)
    assert "The step `ghost` is not in the bundle or in this workspace." in result["warnings"]
    assert not any("does not exist" in w for w in result["warnings"])
    assert (inited.fdir / "pipelines" / "p.yaml").exists()


def plain_step(sid):
    return {"path": f"steps/{sid}.md", "role": "step", "text": f"---\nid: {sid}\ndescription: d\ntype: ai\n---\n\nDo it.\n"}


def test_shadow_warnings(inited):
    ctx = ctx_of(inited)
    text = share.bundle_text(mk("step", "user-validation", [plain_step("user-validation")]))
    local = share.import_bundle(ctx, text, dry_run=True)
    assert local["warnings"] == ["This local step `user-validation` will override the built-in step `user-validation` in this workspace."]
    generic = share.import_bundle(ctx, text, target="generic", dry_run=True)
    assert generic["warnings"] == ["This library step `user-validation` will override the built-in step `user-validation` in this workspace."]
    write_step(inited.fdir, "s", {})
    hidden = share.import_bundle(ctx, share.bundle_text(mk("step", "s", [plain_step("s")])), target="generic", dry_run=True)
    assert hidden["warnings"] == ["The local step `s` hides the imported library step `s` in this workspace."]


def test_pipeline_shadow_and_missing_requirements(inited):
    ctx = ctx_of(inited)
    write_pipeline(inited.library, {"id": "p", "steps": ["a"]})
    step = step_file("a")
    step["text"] = step["text"].replace("type: command\n", "type: command\nrequires: [no-such-tool-xyz]\n")
    text = share.bundle_text(mk("pipeline", "p", [pipeline_file("id: p\nworktree: false\nsteps: [a]\n"), step]))
    warnings = share.import_bundle(ctx, text, dry_run=True)["warnings"]
    assert "This local pipeline `p` will override the library pipeline `p` in this workspace." in warnings
    assert "Missing requirements: no-such-tool-xyz." in warnings


def test_round_trip_preserves_bytes(inited):
    a = inited.fdir / "steps" / "a.md"
    a.parent.mkdir(parents=True, exist_ok=True)
    a.write_bytes('---\nid: a\ndescription: d\ntype: command\n---\n\nsh "$FACTORY_STEP_DIR/run.sh" # é ✓'.encode())
    run = a.parent / "run.sh"
    run.write_bytes(b"echo one\r\necho two\r\n")
    b = a.parent / "b.md"
    b.write_bytes(b"---\r\nid: b\r\ndescription: d\r\ntype: ai\r\n---\r\n\r\nDo b.\r\n")
    write_pipeline(inited.fdir, {"id": "p", "steps": ["a", "b"]})
    originals = {p: p.read_bytes() for p in (a, run, b, inited.fdir / "pipelines" / "p.yaml")}
    text = export_and_delete(inited, "pipeline", "p")
    assert not any(p.exists() for p in originals)
    share.import_bundle(ctx_of(inited), text)
    assert {p: p.read_bytes() for p in originals} == originals
    again = share.import_bundle(ctx_of(inited), text, dry_run=True)
    assert all(f["status"] == "same" for f in again["files"])


def test_executable_only_for_flagged_scripts(inited):
    text = share.bundle_text(mk("step", "a", [step_file("a", 'sh "$FACTORY_STEP_DIR/x.sh"\n'), script("x.sh")]))
    result = share.import_bundle(ctx_of(inited), text)
    assert by_path(result)["steps/x.sh"]["executable"] is False
    x = inited.fdir / "steps" / "x.sh"
    assert x.exists() and not x.stat().st_mode & 0o111


def test_export_skips_binary_script(inited):
    s = write_step(inited.fdir, "s", {"type": "command"}, '"$FACTORY_STEP_DIR/helper.bin"\n')
    (s.parent / "helper.bin").write_bytes(b"\xff\xfe\x00\x81binary")
    result = share.export(ctx_of(inited), "step", "s")
    assert paths(result) == ["steps/s.md"]
    assert result["warnings"] == [
        "The file `helper.bin` used by step `s` is not exported: only text files can travel in a bundle."
    ]
    share.parse(share.bundle_text(result["bundle"]))


def requires_step(value):
    f = step_file("a")
    f["text"] = f["text"].replace("type: command\n", f"type: command\nrequires: {value}\n")
    return f


MALFORMED = [
    ("requires-items", lambda: mk("step", "a", [requires_step("[1, git]")])),
    ("requires-string", lambda: mk("step", "a", [requires_step("git")])),
    ("group-children", lambda: mk("step", "g", [{"path": "steps/g.md", "role": "step",
                                                "text": "---\nid: g\ndescription: d\ntype: group\nsteps: [5]\n---\n"}])),
    ("pipeline-steps-int", lambda: mk("pipeline", "p", [pipeline_file("id: p\nworktree: false\nsteps: [5]\n")])),
    ("pipeline-steps-str", lambda: mk("pipeline", "p", [pipeline_file("id: p\nworktree: false\nsteps: a\n"), step_file("a")])),
    ("pipeline-steps-no-id", lambda: mk("pipeline", "p", [pipeline_file("id: p\nworktree: false\nsteps: [{column: x}]\n")])),
    ("pipeline-steps-int-id", lambda: mk("pipeline", "p", [pipeline_file("id: p\nworktree: false\nsteps: [{id: 5}]\n")])),
    ("pipeline-inputs", lambda: mk("pipeline", "p", [pipeline_file("id: p\nworktree: false\ninputs: [x]\nsteps: [a]\n"),
                                                     step_file("a")])),
]


@pytest.mark.parametrize("name,make", MALFORMED, ids=[m[0] for m in MALFORMED])
def test_import_refuses_malformed_fields(inited, name, make):
    text = share.bundle_text(make())
    for dry_run in (True, False):
        with pytest.raises(FactoryError):
            share.import_bundle(ctx_of(inited), text, dry_run=dry_run)
    for sub in ("steps/a.md", "steps/g.md", "pipelines/p.yaml"):
        assert not (inited.fdir / sub).exists()


def test_import_turns_unexpected_errors_into_factory_error(inited, monkeypatch):
    def boom(*args):
        raise TypeError("unhashable type: 'list'")
    monkeypatch.setattr(share, "import_warnings", boom)
    text = share.bundle_text(mk(files=[step_file("a")]))
    with pytest.raises(FactoryError) as e:
        share.import_bundle(ctx_of(inited), text)
    assert str(e.value) == "The bundle is not valid: unhashable type: 'list'"
    assert not (inited.fdir / "steps" / "a.md").exists()


def test_md_check_ignores_case():
    assert not share.script_name_ok("victim.MD") and not share.script_name_ok("x.Md")
    with pytest.raises(FactoryError, match="steps/victim.MD"):
        parse_of(mk(files=[step_file("a", 'cat "$FACTORY_STEP_DIR/victim.MD"\n'), script("victim.MD")]))


def test_parse_refuses_paths_equal_after_casefold():
    body = 'sh "$FACTORY_STEP_DIR/Run.sh"; sh "$FACTORY_STEP_DIR/run.sh"\n'
    with pytest.raises(FactoryError, match="appears twice"):
        parse_of(mk(files=[step_file("a", body), script("Run.sh"), script("run.sh")]))


def test_export_skips_script_names_equal_after_casefold(inited):
    s = write_step(inited.fdir, "s", {"type": "command"}, 'sh "$FACTORY_STEP_DIR/run.sh"; sh "$FACTORY_STEP_DIR/Run.sh"\n')
    (s.parent / "run.sh").write_text("echo low\n")
    if not (s.parent / "Run.sh").exists():
        (s.parent / "Run.sh").write_text("echo up\n")
    result = share.export(ctx_of(inited), "step", "s")
    assert paths(result) == ["steps/s.md", "steps/run.sh"]
    assert result["warnings"] == [
        "The file `Run.sh` used by step `s` is not exported: another script has the same name with a different case."
    ]
    share.parse(share.bundle_text(result["bundle"]))


def test_parse_strips_bom():
    text = share.bundle_text(mk(files=[step_file("a")]))
    assert share.parse("﻿" + text).id == "a"
    assert share.parse("﻿```json\n" + text + "```\n").id == "a"


def test_staging_ignores_broken_symlinks_and_other_files(inited):
    steps = inited.fdir / "steps"
    steps.mkdir(parents=True, exist_ok=True)
    (steps / "dangling.sh").symlink_to(steps / "nowhere.sh")
    (steps / "sub").mkdir()
    (steps / "sub" / "dangling").symlink_to(steps / "nowhere")
    text = share.bundle_text(mk(files=[step_file("a")]))
    result = share.import_bundle(ctx_of(inited), text)
    assert (steps / "a.md").exists() and result["written"]


def test_import_under_a_new_name_when_the_name_is_taken(inited):
    import json
    write_step(inited.fdir, "s", {"type": "command"}, "true\n")
    p = write_pipeline(inited.fdir, {"id": "p", "description": "Mine", "steps": ["s"]})
    text = json.dumps(share.export(ctx_of(inited), "pipeline", "p")["bundle"])
    ctx = ctx_of(inited)
    plan = share.import_bundle(ctx, text, dry_run=True)
    assert plan["name_taken"] == "local"
    plan = share.import_bundle(ctx, text, dry_run=True, new_id="p-copy")
    assert plan["name_taken"] is None and plan["id"] == "p-copy" and plan["files"][0]["path"] == "pipelines/p-copy.yaml"
    share.import_bundle(ctx, text, new_id="p-copy")
    copy = yaml.safe_load((p.parent / "p-copy.yaml").read_text())
    assert copy["id"] == "p-copy" and copy["description"] == "Mine" and copy["steps"] == ["s"]
    assert yaml.safe_load(p.read_text())["id"] == "p"


def test_new_name_must_be_a_valid_id_on_a_pipeline_bundle(inited):
    import json
    write_step(inited.fdir, "s", {"type": "command"}, "true\n")
    write_pipeline(inited.fdir, {"id": "p", "steps": ["s"]})
    ctx = ctx_of(inited)
    text = json.dumps(share.export(ctx, "pipeline", "p")["bundle"])
    with pytest.raises(FactoryError, match="is not a valid id"):
        share.import_bundle(ctx, text, dry_run=True, new_id="Bad Name")


def test_import_a_step_under_a_new_name_when_the_name_is_taken(inited):
    import json
    s = write_step(inited.fdir, "s", {"type": "command", "description": "Mine"}, "true\n")
    ctx = ctx_of(inited)
    text = json.dumps(share.export(ctx, "step", "s")["bundle"])
    assert share.import_bundle(ctx, text, dry_run=True)["name_taken"] == "local"
    plan = share.import_bundle(ctx, text, dry_run=True, new_id="s-copy")
    assert plan["name_taken"] is None and plan["files"][0]["path"] == "steps/s-copy.md"
    share.import_bundle(ctx, text, new_id="s-copy")
    copy = (s.parent / "s-copy.md").read_text()
    assert "id: s-copy" in copy and "Mine" in copy and "id: s\n" in s.read_text()
