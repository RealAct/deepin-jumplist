"""macOS integration: Spotlight recents, Dock clicks, focus, language, login item.

Only the standard library is imported at module level (PyObjC and Qt are
imported where they are used), so the parsing code can be tested anywhere.
"""

from __future__ import annotations

import os
import plistlib
import re
import subprocess
import sys
import threading
import time
import unicodedata
from ctypes import CDLL, c_char_p, c_int, c_size_t, c_ssize_t, c_void_p, create_string_buffer
from datetime import datetime
from typing import Callable, Iterable, List, Optional, Set

from .recent import PACKAGE_MIME, RecentItem

BUNDLE_ID = "net.realact.deepin-jumplist"
SUPPORT_DIR_NAME = "Deepin Jumplist"

# -- recent files ----------------------------------------------------------
# macOS keeps no recently-used.xbel. Its per-app "recent documents" lists are
# private and need Full Disk Access, but Spotlight records when each file was
# last opened (kMDItemLastUsedDate) and lets every app query it.
RECENT_DAYS = 90
SPOTLIGHT_QUERY = f"kMDItemLastUsedDate >= $time.today(-{RECENT_DAYS})"
SPOTLIGHT_TIMEOUT = 5.0

_LINE = re.compile(
    r"^(?P<path>/.*?)\s+kMDItemLastUsedDate = (?P<date>\d{4}-\d\d-\d\d \d\d:\d\d:\d\d [+-]\d{4})"
    r"\s+kMDItemContentType = (?P<type>.*?)\s*$"
)
_SYSTEM_DIRS = ("/Applications", "/Library", "/System", "/bin", "/dev", "/opt", "/private", "/sbin", "/usr")
_FOLDER_TYPES = ("public.folder", "public.directory")
# Bundles that are software rather than documents.
_SOFTWARE_SUFFIXES = (
    ".app", ".appex", ".bundle", ".framework", ".kext", ".plugin", ".prefpane", ".qlgenerator", ".saver", ".xpc",
)


def is_user_path(path: str, home: Optional[str] = None) -> bool:
    """False for applications, system files, hidden files and app support data."""
    home = home or os.path.expanduser("~")
    parts = path.split("/")
    if any(p.startswith(".") for p in parts if p):
        return False
    if any(p.lower().endswith(_SOFTWARE_SUFFIXES) for p in parts):
        return False
    if any(path == d or path.startswith(d + "/") for d in _SYSTEM_DIRS):
        return False
    library = os.path.join(home, "Library")
    if path == library or path.startswith(library + "/"):
        # iCloud Drive and other cloud folders live inside ~/Library.
        cloud = (os.path.join(library, "Mobile Documents"), os.path.join(library, "CloudStorage"))
        return any(path.startswith(c + "/") for c in cloud)
    return path not in ("/", "/Users", "/Volumes", home)


def parse_mdfind(output: str, home: Optional[str] = None) -> List[RecentItem]:
    """Parse ``mdfind -attr`` output into items, newest first."""
    items = {}
    for line in output.splitlines():
        m = _LINE.match(line)
        if not m or not is_user_path(m["path"], home):
            continue
        timestamp = datetime.strptime(m["date"], "%Y-%m-%d %H:%M:%S %z").timestamp()
        content_type = m["type"]
        mime = None
        if content_type in _FOLDER_TYPES:
            mime = "inode/directory"
        elif os.path.isdir(m["path"]):
            if content_type == "public.volume":
                continue
            mime = PACKAGE_MIME  # a document stored as a folder: .pages, .rtfd, .band...
        old = items.get(m["path"])
        if old is None or timestamp > old.timestamp:
            items[m["path"]] = RecentItem(m["path"], timestamp, mime)
    return sorted(items.values(), key=lambda i: i.timestamp, reverse=True)


def query_spotlight() -> Optional[List[RecentItem]]:
    """Recently opened items, or None if Spotlight did not answer."""
    try:
        done = subprocess.run(
            ["/usr/bin/mdfind", "-attr", "kMDItemLastUsedDate", "-attr", "kMDItemContentType", SPOTLIGHT_QUERY],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=SPOTLIGHT_TIMEOUT,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if done.returncode != 0:
        return None
    return parse_mdfind(done.stdout.decode("utf-8", errors="surrogateescape"))


# Spotlight silently leaves out what is in these folders until the user lets the
# app use them.
PRIVATE_FOLDERS = ("Downloads", "Documents", "Desktop")

# macOS does not record that a file was opened (no kMDItemLastUsedDate) when the
# file was downloaded by a browser and opening it had to start the app, unless
# the app records it itself, like Preview does. What such an open does leave is
# an access mark on the file (com.apple.macl), and that moves the file's change
# time. Browsers can set the same mark while downloading, so the change time
# has to be clearly later than the download.
OPENED_AFTER_DOWNLOAD = 5.0  # seconds
SUBFOLDER_LEVELS = 4
BURST_FILES, BURST_SECONDS = 4, 2.0  # this many files, each this close to the next
_ACCESS_MARK = "com.apple.macl"
_DOWNLOAD_MARK = "com.apple.quarantine"
_LAST_USED_MARK = "com.apple.lastuseddate#PS"


def xattr_names(path: str) -> Set[str]:
    """Names of a file's extended attributes (os.listxattr only exists on Linux)."""
    listxattr = CDLL(None).listxattr
    listxattr.argtypes = (c_char_p, c_char_p, c_size_t, c_int)
    listxattr.restype = c_ssize_t
    raw, no_follow = os.fsencode(path), 1
    size = listxattr(raw, None, 0, no_follow)
    if size <= 0:
        return set()
    names = create_string_buffer(size)
    size = listxattr(raw, names, size, no_follow)
    return {n.decode("utf-8", "replace") for n in names.raw[: max(size, 0)].split(b"\0") if n}


def _files_below(folder: str, levels: int):
    """Yield the visible files in a folder and ``levels`` levels of subfolders,
    without looking inside applications and other bundles or code dependencies."""
    try:
        with os.scandir(folder) as entries:
            for entry in entries:
                try:
                    if entry.name.startswith("."):
                        continue
                    if entry.is_file(follow_symlinks=False):
                        yield entry
                    elif levels and entry.is_dir(follow_symlinks=False):
                        name = entry.name.lower()
                        if name != "node_modules" and not name.endswith(_SOFTWARE_SUFFIXES):
                            yield from _files_below(entry.path, levels - 1)
                except OSError:
                    continue  # deleted meanwhile
    except OSError:
        pass  # no access, or no such folder


def _without_bursts(items: List[RecentItem]) -> List[RecentItem]:
    """Drop groups of files that were all touched at the same moment. That is a
    copy, a sync or an unpacked archive, not somebody opening files."""
    result, group = [], []
    for item in sorted(items, key=lambda i: i.timestamp) + [None]:
        if group and (item is None or item.timestamp - group[-1].timestamp > BURST_SECONDS):
            if len(group) < BURST_FILES:
                result += group
            group = []
        if item is not None:
            group.append(item)
    return result


def opened_downloads(
    folders: Optional[Iterable[str]] = None,
    now: Optional[float] = None,
    attributes: Callable[[str], Set[str]] = xattr_names,
) -> List[RecentItem]:
    """Downloaded files in the private folders that were opened without macOS
    recording it.

    Only call this once the user has answered the questions for folder access,
    because reading a folder waits for the answer."""
    if folders is None:
        folders = [os.path.join(os.path.expanduser("~"), name) for name in PRIVATE_FOLDERS]
    oldest = (time.time() if now is None else now) - RECENT_DAYS * 86400
    items, in_subfolders = [], []
    for folder in folders:
        for entry in _files_below(folder, SUBFOLDER_LEVELS):
            try:
                st = entry.stat(follow_symlinks=False)
            except OSError:
                continue  # deleted meanwhile
            downloaded = max(st.st_mtime, getattr(st, "st_birthtime", 0.0))
            if st.st_ctime < oldest or st.st_ctime - downloaded <= OPENED_AFTER_DOWNLOAD:
                continue
            names = attributes(entry.path)
            if _ACCESS_MARK in names and _DOWNLOAD_MARK in names and _LAST_USED_MARK not in names:
                found = items if os.path.dirname(entry.path) == folder else in_subfolders
                found.append(RecentItem(entry.path, st.st_ctime))
    # Archives unpack into subfolders. Files directly in these folders that
    # changed together can be a selection that was opened at once.
    return items + _without_bursts(in_subfolders)


def merge_items(items: Iterable[RecentItem], extra: Iterable[RecentItem]) -> List[RecentItem]:
    """Add the ``extra`` items that are not in ``items`` yet, newest first."""
    # The same name can be spelled with composed or decomposed accents.
    result = list(items)
    known = {unicodedata.normalize("NFC", i.path) for i in result}
    result += [i for i in extra if unicodedata.normalize("NFC", i.path) not in known]
    return sorted(result, key=lambda i: i.timestamp, reverse=True)


def request_folder_access() -> None:
    """Make macOS ask for access to the private folders, if it has not yet.

    Listing a folder is what triggers the question, and it waits for the
    answer, so never call this in the main thread. macOS remembers the answer:
    later calls return at once."""
    for name in PRIVATE_FOLDERS:
        try:
            os.listdir(os.path.join(os.path.expanduser("~"), name))
        except OSError:
            pass  # denied or missing: the list just goes without its files


class RecentIndex:
    """Cached Spotlight results, so the list opens instantly and is brought up
    to date in the background."""

    def __init__(
        self,
        query: Callable[[], Optional[List[RecentItem]]] = query_spotlight,
        request_access: Optional[Callable[[], None]] = None,
        unrecorded: Optional[Callable[[], List[RecentItem]]] = None,
    ):
        self._query = query
        self._request_access = request_access  # called once, in the background
        self._unrecorded = unrecorded  # only used after request_access
        self._items: Optional[List[RecentItem]] = None
        self._thread: Optional[threading.Thread] = None

    def items(self) -> List[RecentItem]:
        if self._items is None:
            self._items = self._query() or []
        return self._items

    def refresh(self, on_changed: Callable[[], None]) -> None:
        """Query in a thread; ``on_changed`` runs in that thread if the result differs."""
        if self._thread is not None and self._thread.is_alive():
            return

        def update():
            fresh = self._query()
            if fresh is not None and self._unrecorded is not None and self._request_access is None:
                fresh = merge_items(fresh, self._unrecorded())
            if fresh is not None and fresh != self._items:
                self._items = fresh
                on_changed()

        def work():
            update()
            if self._request_access is not None:
                self._request_access()  # may wait for the user's answer
                self._request_access = None
                update()

        self._thread = threading.Thread(target=work, name="spotlight", daemon=True)
        self._thread.start()


recent_index = RecentIndex(request_access=request_folder_access, unrecorded=opened_downloads)


# -- files and settings ----------------------------------------------------
def config_dir() -> str:
    return os.path.join(os.path.expanduser("~"), "Library", "Application Support", SUPPORT_DIR_NAME)


def reveal_in_finder(path: str) -> bool:
    return subprocess.run(["/usr/bin/open", "-R", path], stderr=subprocess.DEVNULL).returncode == 0


def login_item_path() -> str:
    return os.path.join(os.path.expanduser("~"), "Library", "LaunchAgents", BUNDLE_ID + ".plist")


def set_login_item(enabled: bool) -> None:
    path = login_item_path()
    if not enabled:
        try:
            os.remove(path)
        except FileNotFoundError:
            pass
        return
    if getattr(sys, "frozen", False):
        # By bundle id, so it keeps working if the app is moved.
        command = ["/usr/bin/open", "-g", "-b", BUNDLE_ID, "--args", "--background"]
        extra = {}
    else:
        command = [sys.executable, "-m", "deepin_jumplist", "--background"]
        extra = {"WorkingDirectory": os.path.dirname(os.path.dirname(os.path.abspath(__file__)))}
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as fh:
        plistlib.dump(
            {
                "Label": BUNDLE_ID,
                "ProgramArguments": command,
                "RunAtLoad": True,
                "AssociatedBundleIdentifiers": [BUNDLE_ID],
                **extra,
            },
            fh,
        )


def preferred_language() -> str:
    """First language in System Settings > Language & Region, e.g. ``es-MX``.
    Apps started from the Dock do not get LANG."""
    try:
        from Foundation import NSLocale

        languages = NSLocale.preferredLanguages()
        return str(languages[0]) if languages else ""
    except ImportError:
        return ""


# -- Dock and focus --------------------------------------------------------
_reopen_handler = None


def on_dock_click(callback: Callable[[], None]) -> None:
    """Call ``callback`` when the Dock icon of the running app is clicked.

    The Dock sends a "reopen application" Apple event. Qt only reports it as an
    activation, which also happens on Cmd-Tab, so listen for the event itself.
    Must be called once the event loop is running, because NSApplication
    installs its own handler while it finishes launching."""
    global _reopen_handler
    import objc
    from Foundation import NSAppleEventManager, NSObject

    class DeepinJumplistReopenHandler(NSObject):
        @objc.typedSelector(b"v@:@@")
        def handleReopen_withReplyEvent_(self, event, reply):  # noqa: N802
            callback()

    _reopen_handler = DeepinJumplistReopenHandler.alloc().init()
    NSAppleEventManager.sharedAppleEventManager().setEventHandler_andSelector_forEventClass_andEventID_(
        _reopen_handler,
        b"handleReopen:withReplyEvent:",
        int.from_bytes(b"aevt", "big"),
        int.from_bytes(b"rapp", "big"),
    )


def activate_app() -> None:
    """Take keyboard focus (needed when opened from the menu bar icon)."""
    from AppKit import NSApplication

    NSApplication.sharedApplication().activateIgnoringOtherApps_(True)


def return_focus() -> None:
    """Give focus back to the app that was in front before the list opened."""
    from AppKit import NSApplication

    NSApplication.sharedApplication().hide_(None)


_TITLE_ID = "deepin-jumplist-title"


def _ns_window(widget):
    """The NSWindow of a Qt window, or None without the real macOS platform plugin."""
    from PyQt5.QtGui import QGuiApplication

    if QGuiApplication.platformName() != "cocoa":
        return None  # winId() is not an NSView
    import objc

    return objc.objc_object(c_void_p=int(widget.winId())).window()


def _title_label(window):
    title_bar = window.standardWindowButton_(0).superview()  # 0: close button
    return next((v for v in title_bar.subviews() if v.identifier() == _TITLE_ID), None)


def style_title_bar(widget, dark: bool, background) -> None:
    """Make the native title bar of a window follow the app's light or dark
    theme, which can differ from the system's, blend with its background and
    show its title in the center."""
    window = _ns_window(widget)
    if window is None:
        return
    from AppKit import NSAppearance, NSColor, NSColorSpace

    name = "NSAppearanceNameDarkAqua" if dark else "NSAppearanceNameAqua"
    window.setAppearance_(NSAppearance.appearanceNamed_(name))
    # Qt paints the content in the window's color space, by default the display's.
    # Use the same one for both, or the title bar gets a slightly different shade.
    window.setColorSpace_(NSColorSpace.sRGBColorSpace())
    window.setTitlebarAppearsTransparent_(True)
    window.setBackgroundColor_(
        NSColor.colorWithSRGBRed_green_blue_alpha_(background.redF(), background.greenF(), background.blueF(), 1.0)
    )
    _center_title(window)
    update_title_color(widget)


def _center_title(window) -> None:
    """Since macOS 26 titles are next to the window buttons, with no setting to
    center them, so hide the title and draw it again in the center."""
    if _title_label(window) is not None:
        return
    from AppKit import NSFont, NSTextField

    label = NSTextField.labelWithString_(window.title())
    label.setIdentifier_(_TITLE_ID)
    label.setFont_(NSFont.titleBarFontOfSize_(0))
    label.setTranslatesAutoresizingMaskIntoConstraints_(False)
    close_button = window.standardWindowButton_(0)
    title_bar = close_button.superview()
    title_bar.addSubview_(label)
    label.centerXAnchor().constraintEqualToAnchor_(title_bar.centerXAnchor()).setActive_(True)
    label.centerYAnchor().constraintEqualToAnchor_(close_button.centerYAnchor()).setActive_(True)
    window.setTitleVisibility_(1)  # NSWindowTitleHidden


def update_title_color(widget) -> None:
    """Dim the centered title while its window is inactive, like macOS does."""
    window = _ns_window(widget)
    label = _title_label(window) if window is not None else None
    if label is None:
        return
    from AppKit import NSColor

    label.setTextColor_(NSColor.labelColor() if widget.isActiveWindow() else NSColor.tertiaryLabelColor())


def app_menu_translator(parent):
    """Translate the standard items Qt adds to the application menu."""
    from PyQt5.QtCore import QTranslator

    from .i18n import _

    texts = {
        "About %1": _("About %1"),
        "Preferences...": _("Preferences..."),
        "Services": _("Services"),
        "Hide %1": _("Hide %1"),
        "Hide Others": _("Hide Others"),
        "Show All": _("Show All"),
        "Quit %1": _("Quit %1"),
    }

    class AppMenuTranslator(QTranslator):
        def isEmpty(self):  # noqa: N802
            return False

        def translate(self, context, source, disambiguation=None, n=-1):
            # None means "not translated"; "" would blank out Qt's own texts.
            return texts.get(source) if context == "MAC_APPLICATION_MENU" else None

    return AppMenuTranslator(parent)
