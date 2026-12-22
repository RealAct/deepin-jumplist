"""Render the app's SVG icon to an .icns. Usage: make_icon.py icon.svg out.icns"""

import os
import subprocess
import sys
import tempfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt5.QtCore import QRectF, Qt  # noqa: E402
from PyQt5.QtGui import QGuiApplication, QImage, QPainter  # noqa: E402
from PyQt5.QtSvg import QSvgRenderer  # noqa: E402

# The SVG's rounded square is 112 of 128 units wide. Apple's icon grid makes it
# 824 of 1024, so scale the drawing down to look the same size as its neighbours.
SCALE = (824 / 1024) / (112 / 128)


def main(svg: str, icns: str) -> None:
    _app = QGuiApplication([])
    renderer = QSvgRenderer(svg)
    with tempfile.TemporaryDirectory(suffix=".iconset") as folder:
        for points in (16, 32, 128, 256, 512):
            for scale in (1, 2):
                size = points * scale
                image = QImage(size, size, QImage.Format_ARGB32_Premultiplied)
                image.fill(Qt.transparent)
                painter = QPainter(image)
                painter.setRenderHint(QPainter.Antialiasing)
                side = size * SCALE
                renderer.render(painter, QRectF((size - side) / 2, (size - side) / 2, side, side))
                painter.end()
                image.save(os.path.join(folder, f"icon_{points}x{points}{'@2x' if scale == 2 else ''}.png"))
        subprocess.check_call(["iconutil", "--convert", "icns", "--output", icns, folder])


if __name__ == "__main__":
    main(*sys.argv[1:3])
