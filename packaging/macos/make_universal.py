"""Merge the Intel PyQt5 wheels into the installed Apple Silicon ones (or the
other way round), because PyPI has no universal PyQt5. Every other dependency
already ships universal binaries.

Usage: make_universal.py   (run with the Python that has PyQt5 installed)
"""

import importlib.metadata
import platform
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

MACHO_MAGIC = {b"\xcf\xfa\xed\xfe", b"\xca\xfe\xba\xbe"}
OTHER = {
    "arm64": {"PyQt5": "macosx_11_0_x86_64", "PyQt5-Qt5": "macosx_10_13_x86_64"},
    "x86_64": {"PyQt5": "macosx_11_0_arm64", "PyQt5-Qt5": "macosx_11_0_arm64"},
}


def is_macho(path: Path) -> bool:
    with open(path, "rb") as fh:
        return fh.read(4) in MACHO_MAGIC


def archs(path: Path) -> set:
    return set(subprocess.check_output(["lipo", "-archs", str(path)], text=True).split())


def main() -> None:
    import PyQt5

    site = Path(PyQt5.__file__).resolve().parent.parent
    merged = 0
    with tempfile.TemporaryDirectory() as tmp:
        for package, tag in OTHER[platform.machine()].items():
            version = importlib.metadata.version(package)
            wheels = Path(tmp, package)
            subprocess.check_call(
                [sys.executable, "-m", "pip", "download", "--quiet", "--no-deps", "--only-binary=:all:",
                 "--platform", tag, "--dest", str(wheels), f"{package}=={version}"]
            )
            unpacked = wheels / "unpacked"
            with zipfile.ZipFile(next(wheels.glob("*.whl"))) as zf:
                zf.extractall(unpacked)
            for other in unpacked.rglob("*"):
                if other.is_symlink() or not other.is_file() or not is_macho(other):
                    continue
                here = site / other.relative_to(unpacked)
                if not here.exists():
                    print(f"not in this architecture's wheel, skipped: {here.name}")
                    continue
                if len(archs(here)) > 1:
                    continue
                out = Path(tmp, "fat")
                subprocess.check_call(["lipo", "-create", str(here), str(other), "-output", str(out)])
                mode = here.stat().st_mode
                here.write_bytes(out.read_bytes())
                here.chmod(mode)
                subprocess.check_call(["codesign", "--force", "--sign", "-", str(here)], stderr=subprocess.DEVNULL)
                merged += 1
    print(f"{merged} binaries are now universal")


if __name__ == "__main__":
    main()
