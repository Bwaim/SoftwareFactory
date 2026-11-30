import os

from factory import install_files
from factory.install_files import Item


def test_status_new_same_different(tmp_path):
    dest = tmp_path / "a.md"
    item = Item(dest, "hello\n", "steps/a.md", False)
    assert install_files.status(item) == "new"
    dest.write_text("hello\n")
    assert install_files.status(item) == "same"
    dest.write_text("other\n")
    assert install_files.status(item) == "different"


def test_write_skips_same_and_sets_executable(tmp_path):
    same = tmp_path / "same.md"
    same.write_text("x\n")
    new = tmp_path / "sub" / "run.sh"
    items = [Item(same, "x\n", "steps/same.md", False), Item(new, "#!/bin/sh\n", "steps/run.sh", True)]
    written = install_files.write(items, skip_same=True)
    assert written == [str(new)]
    assert os.stat(new).st_mode & 0o100


def test_conflicts_carry_label(tmp_path):
    dest = tmp_path / "x.md"
    dest.write_text("old\n")
    found = install_files.conflicts([Item(dest, "new\n", "steps/x.md", False)])
    assert len(found) == 1
    assert found[0]["path"] == str(dest)
    assert "+++ steps/x.md" in found[0]["diff"]


def test_commit_offer_none_when_nothing_written(tmp_path):
    assert install_files.commit_offer(None, "generic", tmp_path, "import", "step", "x", []) is None


def test_write_non_executable_respects_umask(tmp_path):
    old = os.umask(0o022)
    try:
        dest = tmp_path / "a.md"
        install_files.write([Item(dest, "x\n", "steps/a.md", False)])
        assert os.stat(dest).st_mode & 0o777 == 0o644
    finally:
        os.umask(old)


def test_mode_change_counts_as_different_and_is_written(tmp_path):
    dest = tmp_path / "run.sh"
    dest.write_text("#!/bin/sh\n")
    dest.chmod(0o644)
    item = Item(dest, "#!/bin/sh\n", "steps/run.sh", True)
    assert install_files.status(item) == "different"
    assert "becomes executable" in install_files.diff(item)
    assert install_files.write([item], skip_same=True) == [str(dest)]
    assert os.stat(dest).st_mode & 0o100
    assert install_files.status(item) == "same"
