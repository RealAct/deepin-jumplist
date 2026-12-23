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
from ctypes import c_void_p
from datetime import datetime
from typing import Callable, List, Optional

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


class RecentIndex:
    """Cached Spotlight results, so the list opens instantly and is brought up
    to date in the background."""

    def __init__(self, query: Callable[[], Optional[List[RecentItem]]] = query_spotlight):
        self._query = query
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

        def work():
            fresh = self._query()
            if fresh is not None and fresh != self._items:
                self._items = fresh
                on_changed()

        self._thread = threading.Thread(target=work, name="spotlight", daemon=True)
        self._thread.start()


recent_index = RecentIndex()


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


def style_title_bar(widget, dark: bool, background) -> None:
    """Make the native title bar of a window follow the app's light or dark
    theme, which can differ from the system's, and blend with its background."""
    from PyQt5.QtGui import QGuiApplication

    if QGuiApplication.platformName() != "cocoa":
        return  # winId() is only an NSView with the real macOS platform plugin
    import objc
    from AppKit import NSAppearance, NSColor, NSColorSpace

    window = objc.objc_object(c_void_p=int(widget.winId())).window()
    name = "NSAppearanceNameDarkAqua" if dark else "NSAppearanceNameAqua"
    window.setAppearance_(NSAppearance.appearanceNamed_(name))
    # Qt paints the content in the window's color space, by default the display's.
    # Use the same one for both, or the title bar gets a slightly different shade.
    window.setColorSpace_(NSColorSpace.sRGBColorSpace())
    window.setTitlebarAppearsTransparent_(True)
    window.setBackgroundColor_(
        NSColor.colorWithSRGBRed_green_blue_alpha_(background.redF(), background.greenF(), background.blueF(), 1.0)
    )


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
