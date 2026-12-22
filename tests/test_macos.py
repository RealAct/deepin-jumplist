"""macOS logic that can be checked on any system."""
import plistlib
import time

import pytest

from deepin_jumplist import macos, recent
from deepin_jumplist.recent import PACKAGE_MIME, RecentItem, load_recent, load_recent_folders

HOME = "/Users/eli"


def line(path, date="2026-12-01 10:00:00 +0000", kind="public.plain-text"):
    return f"{path}   kMDItemLastUsedDate = {date}   kMDItemContentType = {kind}"


def test_parse_mdfind_orders_and_filters():
    out = "\n".join(
        [
            line(f"{HOME}/Documents/old  name.txt", "2026-11-01 10:00:00 +0000"),
            line(f"{HOME}/Desktop/Año.pdf", "2026-12-02 10:00:00 +0100", "com.adobe.pdf"),
            line(f"{HOME}/Projects", "2026-11-15 10:00:00 +0000", "public.folder"),
            line("/Applications/Safari.app", kind="com.apple.application-bundle"),
            f"{HOME}/never-opened.txt   kMDItemLastUsedDate = (null)   kMDItemContentType = public.plain-text",
            "garbage",
        ]
    )
    items = macos.parse_mdfind(out, HOME)
    assert [i.path for i in items] == [
        f"{HOME}/Desktop/Año.pdf", f"{HOME}/Projects", f"{HOME}/Documents/old  name.txt",
    ]
    assert items[0].timestamp == recent.parse_timestamp("2026-12-02T09:00:00Z")
    assert items[1].mime_type == "inode/directory"


@pytest.mark.parametrize(
    "path, expected",
    [
        (f"{HOME}/Documents/a.txt", True),
        ("/Volumes/Work/a.txt", True),
        (f"{HOME}/Library/Mobile Documents/com~apple~CloudDocs/a.txt", True),
        (f"{HOME}/Library/CloudStorage/Dropbox/a.txt", True),
        (f"{HOME}/Library/Preferences/a.plist", False),
        (f"{HOME}/.config/a", False),
        (f"{HOME}/Downloads/Tool.app", False),
        ("/System/Library/x", False),
        ("/Volumes", False),
        (HOME, False),
    ],
)
def test_is_user_path(path, expected):
    assert macos.is_user_path(path, HOME) is expected


def test_document_packages_are_files_not_folders(tmp_path, monkeypatch):
    package = tmp_path / "Letter.pages"
    package.mkdir()
    folder = tmp_path / "Photos"
    folder.mkdir()
    items = [RecentItem(str(package), 2.0, PACKAGE_MIME), RecentItem(str(folder), 1.0, "inode/directory")]
    monkeypatch.setattr(recent, "IS_MAC", True)
    monkeypatch.setattr(macos, "recent_index", macos.RecentIndex(lambda: items))
    assert [i.path for i in load_recent(10)] == [str(package)]
    assert [i.path for i in load_recent_folders(10)] == [str(tmp_path), str(folder)]


def test_index_refresh_reports_changes_and_survives_failures():
    answers = [[RecentItem("/a", 1.0)], [RecentItem("/b", 2.0)], None]
    index = macos.RecentIndex(lambda: answers.pop(0))
    changes = []
    assert [i.path for i in index.items()] == ["/a"]
    for _round in range(2):
        index.refresh(lambda: changes.append(time.time()))
        index._thread.join()
    assert [i.path for i in index.items()] == ["/b"]  # kept when Spotlight fails
    assert len(changes) == 1


def test_login_item(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    macos.set_login_item(True)
    with open(macos.login_item_path(), "rb") as fh:
        plist = plistlib.load(fh)
    assert plist["RunAtLoad"] is True and plist["ProgramArguments"][-1] == "--background"
    macos.set_login_item(False)
    macos.set_login_item(False)  # already gone
    assert not (tmp_path / "Library/LaunchAgents" / (macos.BUNDLE_ID + ".plist")).exists()
