"""macOS logic that can be checked on any system."""
import os
import plistlib
import subprocess
import sys
import time
import unicodedata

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


def test_index_asks_for_folder_access_once_and_queries_again():
    before, after = [RecentItem("/a", 1.0)], [RecentItem("/Downloads/b.md", 2.0), RecentItem("/a", 1.0)]
    allowed = []
    index = macos.RecentIndex(lambda: after if allowed else before, lambda: allowed.append(1))
    changes = []
    assert index.items() == before
    assert not allowed  # opening the list never waits for the question
    for _round in range(2):
        index.refresh(lambda: changes.append(1))
        index._thread.join()
    assert index.items() == after
    assert allowed == [1] and changes == [1]


MARKS = {"com.apple.macl", "com.apple.quarantine", "com.apple.metadata:kMDItemWhereFroms"}
FILE_TYPES = (
    ".jpg .png .webp .gif .heic .mp4 .mov .mp3 .pdf .doc .docx .xls .pptx .html .md .txt .json .py "
    ".zip .7z .deb .rpm .exe .msi .dmg .pkg .iso .torrent .unknownext"
).split()


def downloads(tmp_path, *names, age=3600):
    """Create files that were downloaded ``age`` seconds ago; their change time is now."""
    folder = tmp_path / "Downloads"
    folder.mkdir(exist_ok=True)
    for name in names:
        (folder / name).write_text("x")
        os.utime(folder / name, (time.time() - age,) * 2)
    return folder


def test_every_file_type_is_listed(tmp_path, monkeypatch):
    names = ["file" + suffix for suffix in FILE_TYPES] + ["no extension"]
    folder = downloads(tmp_path, *names)
    monkeypatch.setattr(recent, "IS_MAC", True)
    monkeypatch.setattr(macos, "_SYSTEM_DIRS", ())  # temporary folders are in /private on a Mac
    from_spotlight = macos.parse_mdfind("\n".join(line(folder / n, kind="dyn.age80") for n in names), str(tmp_path))
    for items in (from_spotlight, macos.opened_downloads([str(folder)], attributes=lambda path: MARKS)):
        monkeypatch.setattr(macos, "recent_index", macos.RecentIndex(lambda: items))
        assert {i.name for i in load_recent(100)} == set(names)


def test_opened_downloads_that_macos_did_not_record(tmp_path):
    folder = downloads(tmp_path, "opened.jpg", "never opened.jpg", "own.txt", "recorded.pdf", ".hidden")
    (folder / "folder").mkdir()
    downloads(tmp_path, "just downloaded.jpg", age=0)
    marks = {
        "never opened.jpg": MARKS - {"com.apple.macl"},
        "own.txt": {"com.apple.macl"},
        "recorded.pdf": MARKS | {"com.apple.lastuseddate#PS"},
    }

    def found(**kwargs):
        return macos.opened_downloads([str(folder)], attributes=lambda p: marks.get(os.path.basename(p), MARKS), **kwargs)

    items = found()
    assert [i.path for i in items] == [str(folder / "opened.jpg")]
    assert abs(items[0].timestamp - time.time()) < 60  # when it was opened, not downloaded
    assert found(now=time.time() + 91 * 86400) == []
    assert macos.opened_downloads([str(tmp_path / "missing")]) == []


def test_opened_downloads_covers_all_allowed_folders(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr(macos, "_without_bursts", lambda items: items)  # they are all created at once
    wanted = [
        "Desktop/a.webp", "Documents/b.pdf", "Downloads/c.avif", "Downloads/Sub/PEÑA.mp4", "Documents/1/2/3/4/d.txt",
    ]
    unwanted = [
        "Documents/1/2/3/4/5/deep.txt", "Downloads/Tool.app/Contents/e.txt", "Downloads/.hidden/f.txt",
        "Documents/web/node_modules/g.js", "Pictures/h.jpg",
    ]
    for name in wanted + unwanted:
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("x")
        os.utime(path, (time.time() - 3600,) * 2)
    items = macos.opened_downloads(attributes=lambda path: MARKS)
    assert sorted(i.path for i in items) == sorted(str(tmp_path / name) for name in wanted)


def test_files_opened_together_are_listed_but_unpacked_ones_are_not(tmp_path):
    folder = downloads(tmp_path, *(f"photo {n}.jpg" for n in range(6)))
    (folder / "archive").mkdir()
    for n in range(6):
        (folder / "archive" / f"{n}.txt").write_text("x")
        os.utime(folder / "archive" / f"{n}.txt", (time.time() - 3600,) * 2)
    items = macos.opened_downloads([str(folder)], attributes=lambda path: MARKS)
    assert sorted(i.name for i in items) == [f"photo {n}.jpg" for n in range(6)]


def test_files_touched_together_were_not_opened_by_hand():
    opened = [RecentItem("/a", 100.0), RecentItem("/b", 200.0), RecentItem("/c", 201.0)]
    unpacked = [RecentItem(f"/zip/{n}", 300.0 + n) for n in range(20)]
    assert macos._without_bursts(unpacked + opened) == opened
    assert macos._without_bursts([]) == []


def test_merge_items_prefers_the_recorded_date():
    name = "/Users/eli/Downloads/PEÑA.mp4"
    recorded = [RecentItem(unicodedata.normalize("NFD", name), 5.0), RecentItem("/a", 1.0)]
    extra = [RecentItem(unicodedata.normalize("NFC", name), 9.0), RecentItem("/b", 3.0)]
    assert [i.timestamp for i in macos.merge_items(recorded, extra)] == [5.0, 3.0, 1.0]


def test_index_reads_downloads_only_after_asking_for_access():
    calls = []
    index = macos.RecentIndex(
        lambda: [RecentItem("/a", 1.0)],
        lambda: calls.append("ask"),
        lambda: calls.append("read") or [RecentItem("/b", 2.0)],
    )
    assert [i.path for i in index.items()] == ["/a"]
    assert calls == []  # reading would block the window until the question is answered
    for _round in range(2):
        index.refresh(lambda: calls.append("changed"))
        index._thread.join()
    assert [i.path for i in index.items()] == ["/b", "/a"]
    assert calls == ["ask", "read", "changed", "read"]


@pytest.mark.skipif(sys.platform != "darwin", reason="needs macOS extended attributes")
def test_xattr_names(tmp_path):
    path = tmp_path / "PEÑA.txt"
    path.write_text("x")
    for name in ("com.apple.quarantine", "net.realact.test"):
        subprocess.check_call(["/usr/bin/xattr", "-w", name, "0081;0;Test;", str(path)])
    assert {"com.apple.quarantine", "net.realact.test"} <= macos.xattr_names(str(path))
    assert macos.xattr_names(str(tmp_path / "missing")) == set()


def test_folder_access_survives_missing_folders(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    (tmp_path / "Documents").mkdir()
    listed = []
    real = macos.os.listdir
    monkeypatch.setattr(macos.os, "listdir", lambda path: listed.append(path) or real(path))
    macos.request_folder_access()
    assert listed == [str(tmp_path / name) for name in ("Downloads", "Documents", "Desktop")]


def test_login_item(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    macos.set_login_item(True)
    with open(macos.login_item_path(), "rb") as fh:
        plist = plistlib.load(fh)
    assert plist["RunAtLoad"] is True and plist["ProgramArguments"][-1] == "--background"
    macos.set_login_item(False)
    macos.set_login_item(False)  # already gone
    assert not (tmp_path / "Library/LaunchAgents" / (macos.BUNDLE_ID + ".plist")).exists()
