import json

import pytest

from factory import ui_prefs
from factory.errors import FactoryError
from serverutil import info, request


def test_save_sets_and_removes():
    ui_prefs.save({"factory.workspaceLayout": "column", "factory.theme": "light"})
    ui_prefs.save({"factory.theme": None})
    assert ui_prefs.read() == {"factory.workspaceLayout": "column"}


@pytest.mark.parametrize("changes", [{"other.key": "x"}, {"factory.x": 3}, {"factory.x": "x" * 5000}, ["factory.x"]])
def test_save_refuses_bad_changes(changes):
    with pytest.raises(FactoryError):
        ui_prefs.save(changes)
    assert ui_prefs.read() == {}


def test_unreadable_file_counts_as_none():
    ui_prefs.path().parent.mkdir(parents=True, exist_ok=True)
    ui_prefs.path().write_text("{not json")
    assert ui_prefs.read() == {}
    ui_prefs.save({"factory.theme": "light"})
    assert ui_prefs.read() == {"factory.theme": "light"}


def test_page_script_cannot_close_the_tag():
    ui_prefs.save({"factory.x": "</script><script>alert(1)"})
    script = ui_prefs.page_script()
    assert script.count("</script>") == 1
    assert json.loads(script.removeprefix("<script>window.FACTORY_PREFS = ").removesuffix(";</script>\n")) == {"factory.x": "</script><script>alert(1)"}


def test_pages_carry_the_saved_choices_across_server_restarts(inited):
    inited.factory("dashboard")
    i = info()
    assert request(i, "POST", "/api/ui-prefs/save", {"set": {"factory.workspaceLayout": "column"}}) == (200, {"ok": True})
    assert request(i, "POST", "/api/ui-prefs/save", {"set": {"nope": "x"}})[0] == 400
    assert request(i, "POST", "/api/ui-prefs/save", {"set": {"factory.theme": "light"}}, token=False)[0] == 401
    inited.factory("server", "stop")
    inited.factory("dashboard")
    j = info()
    for page in ("/dashboard", "/editor"):
        status, html = request(j, "GET", page, token=False)
        assert status == 200 and 'window.FACTORY_PREFS = {"factory.workspaceLayout": "column"};' in html.split("\n", 6)[3]
