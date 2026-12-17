"""The dashboard's and editor's display choices (theme, layout, open panels, ...), kept in a file.

The pages keep them in localStorage, which belongs to an origin. The server takes a new port at each start, so
localStorage alone forgot them at each relaunch. The server writes the saved values into each page it serves, and the
page copies them into localStorage before its own scripts read it.
"""
import json
import re

from . import fsio, workspaces
from .errors import FactoryError

KEY_RE = re.compile(r"factory[A-Za-z0-9._-]{0,200}")
MAX_VALUE = 4096
MAX_KEYS = 1000


def path():
    return workspaces.home() / "dashboard-prefs.json"


def valid(key, value):
    return isinstance(key, str) and KEY_RE.fullmatch(key) is not None and isinstance(value, str) and len(value) <= MAX_VALUE


def read():
    """The saved choices; an unreadable file counts as none."""
    try:
        data = fsio.read_json(path(), {})
    except (ValueError, OSError):
        return {}
    if not isinstance(data, dict):
        return {}
    return {k: v for k, v in data.items() if valid(k, v)}


def save(changes):
    """Set each key to its string value, or remove it when the value is null."""
    if not isinstance(changes, dict):
        raise FactoryError("`set` must be an object of keys to string values or null.")
    for key, value in changes.items():
        if not valid(key, "" if value is None else value):
            raise FactoryError(f"Invalid preference {key!r}.")

    with fsio.locked(path()):
        data = read()
        for key, value in changes.items():
            if value is None:
                data.pop(key, None)
            else:
                data[key] = value
        if len(data) > MAX_KEYS:
            raise FactoryError("Too many preferences.")
        fsio.write_json(path(), data)
    return {"ok": True}


def page_script():
    """A <script> that hands the saved choices to the page. `<` is escaped so a value cannot close the tag."""
    data = json.dumps(read(), ensure_ascii=False).replace("<", "\\u003c")
    return f"<script>window.FACTORY_PREFS = {data};</script>\n"


def inject(html):
    """The page with the script just after <head>, before any script of the page reads localStorage."""
    marker = b"<head>\n"
    if marker not in html:
        return html
    return html.replace(marker, marker + page_script().encode("utf-8"), 1)
