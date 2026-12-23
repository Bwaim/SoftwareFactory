import pytest

from conftest import write_pipeline, write_step
from serverutil import info, request


@pytest.fixture
def api(inited):
    write_step(inited.fdir, "one", {"category": "review"}, body="Hello.\n")
    write_pipeline(inited.fdir, {"id": "pp", "steps": ["one"]})
    inited.factory("pipeline", "edit", "pp")
    yield inited, info(inited.fdir)
    inited.factory("server", "stop", check=False)


def test_export_then_import_over_api(api):
    inited, i = api
    status, exported = request(i, "POST", "/api/share/export", {"kind": "pipeline", "id": "pp"})
    assert status == 200 and exported["filename"] == "pp.factory.json"
    assert exported["bundle"]["files"]
    from factory import share
    text = share.bundle_text(exported["bundle"])
    (inited.fdir / "pipelines" / "pp.yaml").unlink()
    (inited.fdir / "steps" / "one.md").unlink()
    status, preview = request(i, "POST", "/api/share/import/dry-run", {"text": text})
    assert status == 200
    assert {f["status"] for f in preview["files"]} == {"new"}
    status, done = request(i, "POST", "/api/share/import", {"text": text, "target": "local"})
    assert status == 200
    assert (inited.fdir / "pipelines" / "pp.yaml").exists()
    assert (inited.fdir / "steps" / "one.md").exists()


def test_import_errors_are_400(api):
    inited, i = api
    status, body = request(i, "POST", "/api/share/import", {"text": "garbage"})
    assert status == 400 and body["error"]
    status, exported = request(i, "POST", "/api/share/export", {"kind": "step", "id": "one"})
    from factory import share
    text = share.bundle_text(exported["bundle"])
    (inited.fdir / "steps" / "one.md").write_text("---\ntype: command\n---\nChanged.\n")
    status, body = request(i, "POST", "/api/share/import", {"text": text})
    assert status == 400 and "already exist and differ" in body["error"]


def test_import_replace_repairs_invalid_step(api):
    inited, i = api
    status, exported = request(i, "POST", "/api/share/export", {"kind": "step", "id": "one"})
    from factory import share
    text = share.bundle_text(exported["bundle"])
    step_file = inited.fdir / "steps" / "one.md"
    valid_text = step_file.read_text()
    step_file.write_text("---\ntype: command\n---\nChanged.\n")
    status, body = request(i, "POST", "/api/share/import", {"text": text, "replace": True})
    assert status == 200, body
    assert step_file.read_text() == valid_text


def test_info_reports_library(api):
    inited, i = api
    status, data = request(i, "GET", "/api/info")
    assert status == 200 and data["library"] is True


def test_import_accepts_body_over_one_mib(api):
    inited, i = api
    write_step(inited.fdir, "big", {"category": "review"}, body="x" * 1_300_000 + "\n")
    status, exported = request(i, "POST", "/api/share/export", {"kind": "step", "id": "big"})
    assert status == 200
    from factory import share
    import json
    text = share.bundle_text(exported["bundle"])
    (inited.fdir / "steps" / "big.md").unlink()
    raw = json.dumps({"text": text, "target": "local"}).encode()
    assert 1.2 * 1024 * 1024 < len(raw) < 1.9 * 1024 * 1024
    status, preview = request(i, "POST", "/api/share/import/dry-run", {"text": text})
    assert status == 200, preview


def test_other_routes_keep_one_mib_limit(api):
    import http.client
    import json
    from serverutil import api_path
    inited, i = api
    # Declare an oversized length without sending the body: the server must refuse on the header alone.
    conn = http.client.HTTPConnection("127.0.0.1", i["port"], timeout=30)
    conn.putrequest("POST", api_path(i, "/api/pipelines/check"))
    conn.putheader("X-Factory-Token", i["token"])
    conn.putheader("Content-Type", "application/json")
    conn.putheader("Content-Length", str(1024 * 1024 + 10))
    conn.endheaders()
    r = conn.getresponse()
    assert r.status == 400
    assert json.loads(r.read())["error"] == "The request body is too large or has a bad length."
