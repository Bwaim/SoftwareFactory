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
