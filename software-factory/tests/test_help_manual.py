import http.client

from conftest import SF
from serverutil import info

MANUAL = SF / "lib" / "factory" / "web" / "manual"


def get(i, path):
    conn = http.client.HTTPConnection("127.0.0.1", i["port"], timeout=30)
    conn.request("GET", path, headers={"Host": f"127.0.0.1:{i['port']}"})
    res = conn.getresponse()
    return res, res.read()


def test_manual_lists_its_pages_and_has_no_video():
    page = (MANUAL / "index.html").read_text()
    for pid, label in (("home", "Home"), ("installation", "Installation"), ("create-pipelines", "Create pipelines")):
        assert f'<a href="#{pid}" data-page="{pid}">{label}</a>' in page
        assert f'data-page="{pid}"' in page
    assert "<video" not in page and ".mp4" not in page
    assert [p.name for p in MANUAL.iterdir()] == ["index.html"]


def test_server_serves_the_manual_under_help(inited):
    inited.factory("dashboard")
    try:
        i = info(inited.fdir)
        res, _ = get(i, "/help")
        assert res.status == 302 and res.getheader("Location") == "/help/"
        res, body = get(i, "/help/")
        assert res.status == 200 and res.getheader("Content-Type").startswith("text/html") and b"Create pipelines" in body
    finally:
        inited.factory("server", "stop", check=False)


def test_manual_explains_schedules():
    page = (MANUAL / "index.html").read_text()
    for part in ("Schedule a task", ".factory/schedules.yaml", "On this Mac", "does not commit", "git add -f", "factory schedule", "Repeat on a schedule"):
        assert part in page, part
    assert "on the pipeline's row" not in page
