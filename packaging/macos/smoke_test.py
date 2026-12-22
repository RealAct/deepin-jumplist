"""End-to-end check of the installed .app on a real Mac (used by CI).

Usage: smoke_test.py "/Applications/Deepin Jumplist.app" screenshots/
Needs pyobjc-framework-Quartz. Opens and closes windows, so don't run it on a
Mac you are working on.
"""

import subprocess
import sys
import time
from pathlib import Path

import Quartz

APP, SHOTS = sys.argv[1], Path(sys.argv[2])
NAME = "Deepin Jumplist"
BINARY = f"{APP}/Contents/MacOS/{NAME}"
POPUP_WIDTH = 340


def windows():
    """(width, height, x, y, id) of the app's visible windows, without the menu bar icon."""
    info = Quartz.CGWindowListCopyWindowInfo(Quartz.kCGWindowListOptionOnScreenOnly, Quartz.kCGNullWindowID)
    result = []
    for w in info:
        b = w["kCGWindowBounds"]
        if w.get("kCGWindowOwnerName") == NAME and b["Height"] > 60:
            result.append((int(b["Width"]), int(b["Height"]), int(b["X"]), int(b["Y"]), w["kCGWindowNumber"]))
    return result


def popup_open():
    return any(w[0] == POPUP_WIDTH for w in windows())


def wait(condition, what, seconds=20):
    end = time.time() + seconds
    while time.time() < end:
        if condition():
            print("ok  ", what, windows(), flush=True)
            return
        time.sleep(0.2)
    shot("failure")
    sys.exit(f"FAILED: {what}; windows: {windows()}")


def shot(name):
    """Capture only the app's own windows, never the rest of the screen."""
    time.sleep(0.8)
    for i, window in enumerate(windows()):
        subprocess.run(["screencapture", "-x", "-o", f"-l{window[4]}", str(SHOTS / f"{name}-{i}.png")])


def dock_click():
    # "open -a" sends a running app the same reopen event as the Dock.
    time.sleep(1)
    subprocess.check_call(["open", "-a", APP])


def move_mouse(x, y):
    Quartz.CGWarpMouseCursorPosition((x, y))


def running():
    return subprocess.run(["pgrep", "-f", BINARY], stdout=subprocess.DEVNULL).returncode == 0


SHOTS.mkdir(parents=True, exist_ok=True)
screen = Quartz.CGDisplayBounds(Quartz.CGMainDisplayID()).size
print("screen", screen.width, screen.height)
archs = subprocess.check_output(["lipo", "-archs", BINARY], text=True).split()
assert set(archs) == {"arm64", "x86_64"}, archs
assert NAME in subprocess.check_output([BINARY, "--version"], text=True)

move_mouse(screen.width / 2, screen.height - 20)
dock_click()
wait(popup_open, "first launch opens the list", 60)
shot("1-list")
dock_click()
wait(lambda: not popup_open(), "Dock click closes the list")
dock_click()
wait(popup_open, "Dock click opens it again")
subprocess.check_call(["open", "-a", "Finder"])
wait(lambda: not popup_open(), "switching to another app closes the list")

subprocess.check_call([BINARY, "--options"])
wait(lambda: len(windows()) == 1, "Options opens")
shot("2-options")
subprocess.check_call([BINARY, "--about"])
wait(lambda: len(windows()) == 2, "About opens")
shot("3-about")
subprocess.check_call([BINARY, "--quit"])
wait(lambda: not running(), "quits")

subprocess.check_call(["open", "-g", "-b", "net.realact.deepin-jumplist", "--args", "--background"])
wait(running, "login item command starts the app")
time.sleep(5)
assert not windows(), windows()
dock_click()
wait(popup_open, "Dock click opens the list after a background start")
subprocess.check_call([BINARY, "--quit"])
wait(lambda: not running(), "quits")
