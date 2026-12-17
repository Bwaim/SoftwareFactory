import http.client

from conftest import SF
from serverutil import info

MANUAL = SF / "lib" / "factory" / "web" / "manual"


def get(i, path, headers=None):
    conn = http.client.HTTPConnection("127.0.0.1", i["port"], timeout=30)
    conn.request("GET", path, headers={"Host": f"127.0.0.1:{i['port']}", **(headers or {})})
    res = conn.getresponse()
    return res, res.read()


def test_manual_lists_its_pages_and_loads_files_by_relative_path():
    page = (MANUAL / "index.html").read_text()
    for pid, label in (("home", "Home"), ("installation", "Installation"), ("create-pipelines", "Create pipelines")):
        assert f'<a href="#{pid}" data-page="{pid}">{label}</a>' in page
        assert f'data-page="{pid}"' in page
    assert 'src="captn-intro.mp4"' in page and 'poster="captn-intro-poster.png"' in page


def test_server_serves_the_manual_under_help(inited):
    inited.factory("dashboard")
    try:
        i = info(inited.fdir)
        res, _ = get(i, "/help")
        assert res.status == 302 and res.getheader("Location") == "/help/"
        res, body = get(i, "/help/")
        assert res.status == 200 and res.getheader("Content-Type").startswith("text/html") and b"Create pipelines" in body
        res, body = get(i, "/help/captn-intro-poster.png")
        assert res.status == 200 and res.getheader("Content-Type") == "image/png" and body[:4] == b"\x89PNG"
        res, part = get(i, "/help/captn-intro-poster.png", {"Range": "bytes=0-99"})
        assert res.status == 206 and len(part) == 100 and part == body[:100]
        assert res.getheader("Content-Range") == f"bytes 0-99/{len(body)}"
        res, part = get(i, "/help/captn-intro-poster.png", {"Range": "bytes=-10"})
        assert res.status == 206 and part == body[-10:]
        res, _ = get(i, "/help/captn-intro-poster.png", {"Range": f"bytes={len(body)}-"})
        assert res.status == 416
        res, _ = get(i, "/help/captn-intro.mp4")
        assert res.status == (200 if (MANUAL / "captn-intro.mp4").exists() else 404)
    finally:
        inited.factory("server", "stop", check=False)
