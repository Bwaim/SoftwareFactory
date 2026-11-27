import difflib
import os
from dataclasses import dataclass
from pathlib import Path

from . import fsio, library


@dataclass
class Item:
    dest: Path
    text: str
    label: str
    executable: bool


def _disk_text(item):
    return item.dest.read_bytes().decode("utf-8", errors="replace")


def _umask():
    mask = os.umask(0)
    os.umask(mask)
    return mask


def status(item):
    if not item.dest.exists():
        return "new"
    return "same" if item.dest.read_bytes() == item.text.encode("utf-8") else "different"


def diff(item):
    return "".join(difflib.unified_diff(_disk_text(item).splitlines(True), item.text.splitlines(True),
                                        fromfile=str(item.dest), tofile=item.label))


def conflicts(items):
    return [{"path": str(i.dest), "diff": diff(i)} for i in items if status(i) == "different"]


def write(items, skip_same=False):
    written = []
    for item in items:
        if skip_same and status(item) == "same":
            continue
        fsio.atomic_write_text(item.dest, item.text)
        item.dest.chmod(0o755 if item.executable else 0o666 & ~_umask())
        written.append(str(item.dest))
    return written


def commit_offer(ctx, target, root, action, kind, item_id, written):
    if target == "generic" and written and library.in_git(root):
        return {"message": library.message(action, kind, item_id), "paths": written}
    return None
