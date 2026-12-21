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
    for pid, label in (("home", "Home"), ("installation", "Installation"), ("create-pipelines", "Create pipelines"),
                       ("schedule-tasks", "Schedule tasks")):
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


def page_section(pid):
    page = (MANUAL / "index.html").read_text()
    start = page.index(f'id="page-{pid}"')
    return page[start:page.index("</main>", start)]


def test_schedule_tasks_page_explains_scheduling():
    section = page_section("schedule-tasks")
    for part in ("Repeat on a schedule", "Launch a task", "Add to the backlog", "Save schedule", "Scheduled",
                 "On this Mac", "Edit", "Delete", ".factory/schedules.yaml", "does not commit", "git add -f",
                 "factory schedule list", "factory schedule run", "Skipped", "Failed", "while CAPTN is running"):
        assert part in section, part
    assert "on the pipeline's row" not in section


def test_scheduling_lives_on_its_own_page():
    assert "Schedule a task" not in page_section("create-pipelines")
    assert "factory schedule" not in page_section("create-pipelines")
    page = (MANUAL / "index.html").read_text()
    assert 'href="#schedule-tasks"' in page_section("home")
    assert "'schedule-tasks': 'Schedule tasks · CAPTN user manual'" in page


def test_manual_follows_the_dashboard_theme():
    page = (MANUAL / "index.html").read_text()
    head = page[:page.index("</head>")]
    assert '<link rel="stylesheet" href="/static/themes.css">' in head
    assert 'localStorage.getItem("factory.theme")' in head and 'localStorage.getItem("factory.palette")' in head
    assert "window.FACTORY_PREFS" in head
    style = head[head.index("<style>"):head.index("</style>")]
    import re
    assert re.findall(r"#[0-9A-Fa-f]{3,8}\b", style) == [], "colours come from themes.css"
    assert "prefers-color-scheme" not in style
    logo = page[page.index("<svg", page.index('class="brand"')):page.index("</svg>", page.index('class="brand"'))]
    assert 'fill="var(--bot-hat)"' in logo and 'fill="var(--bot-badge)"' in logo and "#" not in logo


def test_server_hands_the_saved_theme_to_the_manual(inited):
    import json
    (inited.home / "dashboard-prefs.json").write_text(json.dumps({"factory.palette": "retropunk", "factory.theme": "light"}))
    inited.factory("dashboard")
    try:
        _, body = get(info(inited.fdir), "/help/")
        assert b'window.FACTORY_PREFS = {"factory.palette": "retropunk", "factory.theme": "light"}' in body
    finally:
        inited.factory("server", "stop", check=False)
