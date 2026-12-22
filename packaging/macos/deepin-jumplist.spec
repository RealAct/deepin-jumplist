# PyInstaller recipe for "Deepin Jumplist.app". Run through build-dmg.sh.
import os
import sys

ROOT = os.path.abspath(os.path.join(SPECPATH, "..", ".."))
sys.path.insert(0, ROOT)
from deepin_jumplist import APP_NAME, VERSION  # noqa: E402
from deepin_jumplist.macos import BUNDLE_ID  # noqa: E402

a = Analysis(
    [os.path.join(SPECPATH, "launcher.py")],
    pathex=[ROOT],
    datas=[(os.path.join(ROOT, "deepin_jumplist", "resources"), "deepin_jumplist/resources")],
    hiddenimports=["AppKit", "Foundation", "PyQt5.QtSvg"],
    excludes=["PyQt5.QtDBus", "PyQt5.QtX11Extras", "tkinter"],
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    exclude_binaries=True,
    name=APP_NAME,
    console=False,
    target_arch="universal2",
)
coll = COLLECT(exe, a.binaries, a.datas, name=APP_NAME)
app = BUNDLE(
    coll,
    name=APP_NAME + ".app",
    icon=os.environ["ICNS"],
    bundle_identifier=BUNDLE_ID,
    version=VERSION,
    info_plist={
        "CFBundleDevelopmentRegion": "en",
        "CFBundleLocalizations": ["en", "es"],
        "LSApplicationCategoryType": "public.app-category.productivity",
        "LSMinimumSystemVersion": "11.0",
        "NSHighResolutionCapable": True,
        "NSRequiresAquaSystemAppearance": False,
    },
)
