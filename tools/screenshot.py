"""Regenerate docs/screenshot.png (light and dark, offscreen, 2x).

Usage: python3 tools/screenshot.py [--es] [output.png]
--es renders the Spanish UI (default output docs/screenshot-es.png).
Needs PyQt5 and the Inter font. Uses a throwaway HOME with sample files.
"""
import os, sys, tempfile, time
root = tempfile.mkdtemp()
home = os.path.join(root, "home"); os.makedirs(home)
for var, sub in (("HOME", ""), ("XDG_DATA_HOME", ".local/share"), ("XDG_CONFIG_HOME", ".config"), ("XDG_CACHE_HOME", ".cache")):
    d = os.path.join(home, sub); os.makedirs(d, exist_ok=True); os.environ[var] = d
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QT_SCALE_FACTOR"] = "2"
repo = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, repo)
args = sys.argv[1:]
lang = "es" if "--es" in args else "en"
args = [a for a in args if a != "--es"]
out = args[0] if args else os.path.join(repo, "docs", "screenshot-es.png" if lang == "es" else "screenshot.png")

# fake files: newest first
if lang == "es":
    files = [
        ("Documentos/Facturas", "Factura-0042.pdf"),
        ("Documentos", "pendientes.md"),
        ("Imágenes/Capturas", "captura.png"),
        ("Documentos/Universidad", "Borrador tesis.docx"),
        ("Documentos", "Presupuesto 2026.ods"),
        ("Imágenes", "Foto vacaciones.jpg"),
    ]
    pinned = os.path.join(home, "Documentos", "notas.txt")
else:
    files = [
        ("Documents/Invoices", "Invoice-0042.pdf"),
        ("Documents", "todo.md"),
        ("Pictures/Screenshots", "screenshot.png"),
        ("Documents/University", "Thesis draft.docx"),
        ("Documents", "Budget 2026.ods"),
        ("Pictures", "Vacation photo.jpg"),
    ]
    pinned = os.path.join(home, "Documents", "notes.txt")
os.makedirs(os.path.dirname(pinned), exist_ok=True); open(pinned, "w").write("x")
from PyQt5.QtCore import QUrl
marks = []
t = 1767000000
for i, (d, n) in enumerate(files):
    p = os.path.join(home, d, n); os.makedirs(os.path.dirname(p), exist_ok=True); open(p, "w").write("x")
    ts = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t - i * 600))
    marks.append(f'<bookmark href="{QUrl.fromLocalFile(p).toString(QUrl.FullyEncoded)}" added="{ts}" modified="{ts}" visited="{ts}"/>')
open(os.path.join(os.environ["XDG_DATA_HOME"], "recently-used.xbel"), "w").write(
    '<?xml version="1.0"?><xbel version="1.0">' + "".join(marks) + "</xbel>")

from PyQt5.QtCore import Qt, QPoint, QRect
from PyQt5.QtGui import QFont, QFontDatabase, QImage, QPainter, QLinearGradient, QColor
from PyQt5.QtWidgets import QApplication, QWidget
QApplication.setAttribute(Qt.AA_EnableHighDpiScaling)
QApplication.setAttribute(Qt.AA_UseHighDpiPixmaps)
app = QApplication([])
app.setFont(QFont("Inter", 10))
from deepin_jumplist import i18n
i18n.set_language(lang)
from deepin_jumplist.config import Config
from deepin_jumplist.popup import JumpListPopup
from deepin_jumplist.dialogs import OptionsDialog, AboutDialog
from deepin_jumplist.theme import RoundedMenu
from deepin_jumplist.i18n import _

def grab(w):
    w.show(); app.processEvents(); w.ensurePolished(); app.processEvents()
    pm = w.grab(); w.hide(); return pm

def panels(theme):
    cfg = Config()
    cfg["theme"] = theme; cfg["max_items"] = 6; cfg["show_pinned"] = True; cfg["include_folders"] = True
    cfg.pin(pinned) if not cfg.is_pinned(pinned) else None
    pop = JumpListPopup(cfg, lambda: None); pop.rebuild()
    pop.scroll.setFixedHeight(pop.scroll.widget().sizeHint().height()); pop.adjustSize()
    pop.show(); app.processEvents()
    r = pop.rows[1]; r._hover = True; r._update_pin_visibility(); r.update(); app.processEvents()
    pp = pop.grab(); pop.hide()
    m = RoundedMenu(theme_mode=theme)
    m.addAction(_("Show jump list")); m.addSeparator()
    a = m.addAction(_("Options…")); m.addAction(_("About")); m.addSeparator(); m.addAction(_("Exit"))
    m.popup(QPoint(0, 0)); app.processEvents(); m.setActiveAction(a); app.processEvents()
    mp = m.grab(); m.hide()
    o = OptionsDialog(cfg, lambda: None, lambda: None); op = grab(o)
    ab = AboutDialog(theme); ap = grab(ab)
    ab2 = AboutDialog(theme); ab2.tabs.setCurrentIndex(1); cp = grab(ab2)
    return [pp, mp, op, ap, cp]

rows = [panels("light"), panels("dark")]
G = 40
widths = [max(r[i].width() for r in rows) // 2 for i in range(5)]
heights = [max(p.height() for p in r) // 2 for r in rows]
W = G + sum(w + G for w in widths)
H = G + sum(h + G for h in heights)
img = QImage(W * 2, H * 2, QImage.Format_ARGB32); img.setDevicePixelRatio(2)
p = QPainter(img); p.setRenderHint(QPainter.SmoothPixmapTransform)
g = QLinearGradient(0, 0, W, H); g.setColorAt(0, QColor("#7f9cc6")); g.setColorAt(1, QColor("#4a6390"))
p.fillRect(QRect(0, 0, W, H), g)
y = G
for ri, r in enumerate(rows):
    x = G
    for i, pm in enumerate(r):
        p.drawPixmap(x, y, pm); x += widths[i] + G
    y += heights[ri] + G
p.end()
img.save(out)
print(W, H)
