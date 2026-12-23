"""GUI smoke tests (offscreen). Skipped when PyQt5 is not installed."""
import os

import pytest

pytest.importorskip("PyQt5.QtWidgets")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt5.QtWidgets import QApplication, QFileDialog  # noqa: E402


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def env(tmp_path, monkeypatch):
    from deepin_jumplist import recent

    monkeypatch.setattr(recent, "IS_MAC", False)  # read the xbel file on every system
    for var, sub in (("HOME", ""), ("XDG_DATA_HOME", "data"), ("XDG_CONFIG_HOME", "config"), ("XDG_CACHE_HOME", "cache")):
        d = tmp_path / sub
        d.mkdir(exist_ok=True)
        monkeypatch.setenv(var, str(d))
    docs = tmp_path / "Docs"
    docs.mkdir()
    (docs / "a.txt").write_text("x")
    (tmp_path / "data" / "recently-used.xbel").write_text(
        f'<xbel version="1.0"><bookmark href="file://{docs}/a.txt" added="2026-01-01T00:00:00Z"/></xbel>'
    )
    return tmp_path


@pytest.mark.parametrize("lang", ["en", "es"])
def test_pin_a_file_does_not_crash(app, env, monkeypatch, lang):
    from deepin_jumplist import i18n
    from deepin_jumplist.config import Config
    from deepin_jumplist.popup import JumpListPopup

    i18n.set_language(lang)
    picked = str(env / "Docs" / "a.txt")
    calls = []

    def fake_dialog(parent, title, directory):
        calls.append(title)
        return [picked], ""

    monkeypatch.setattr(QFileDialog, "getOpenFileNames", staticmethod(fake_dialog))
    cfg = Config()
    popup = JumpListPopup(cfg, lambda: None)
    popup._pin_file_dialog()
    assert cfg.pinned == [picked]
    assert calls == [i18n._("Pin files to the jump list")]
    i18n.set_language(None)


def test_recent_folders_section(app, env):
    from deepin_jumplist import i18n
    from deepin_jumplist.config import Config
    from deepin_jumplist.popup import JumpListPopup

    i18n.set_language("en")
    cfg = Config()
    popup = JumpListPopup(cfg, lambda: None)
    popup.rebuild()
    assert [r.path for r in popup.rows] == [str(env / "Docs" / "a.txt")]

    cfg["include_folders"] = True
    popup.rebuild()
    assert [r.path for r in popup.rows] == [str(env / "Docs" / "a.txt"), str(env / "Docs")]

    popup._remove_recent(str(env / "Docs"))
    assert [r.path for r in popup.rows] == [str(env / "Docs" / "a.txt")]
    i18n.set_language(None)


@pytest.mark.parametrize(
    "lang, plain", [("en", ["Pinned", "Recent", "Recent folders"]), ("es", ["Anclados", "Recientes", "Carpetas recientes"])]
)
def test_section_headers_follow_their_options(app, env, lang, plain):
    from deepin_jumplist import i18n
    from deepin_jumplist.config import Config
    from deepin_jumplist.popup import JumpListPopup, SectionHeader

    i18n.set_language(lang)
    pinned = env / "Docs" / "b.txt"
    pinned.write_text("x")
    cfg = Config()
    cfg["include_folders"] = True
    cfg.pin(str(pinned))
    popup = JumpListPopup(cfg, lambda: None)

    def headers():
        popup.rebuild()
        return popup.scroll.widget().findChildren(SectionHeader)

    shown = headers()  # both options start on
    assert [h.text_label.text() for h in shown] == [t.upper() for t in plain]
    assert all(not h.icon_label.pixmap().isNull() for h in shown)
    shown[0].text_label.ensurePolished()
    assert shown[0].text_label.font().bold()

    cfg["header_caps"] = False
    cfg["header_icons"] = False
    shown = headers()
    assert [h.text_label.text() for h in shown] == plain
    assert all(h.icon_label is None for h in shown)
    i18n.set_language(None)


@pytest.mark.parametrize("key", ["header_icons", "header_caps"])
def test_header_options_are_saved(app, env, monkeypatch, key):
    from deepin_jumplist import dialogs
    from deepin_jumplist.config import Config

    monkeypatch.setattr(dialogs, "set_autostart", lambda enabled: None)
    dialog = dialogs.OptionsDialog(Config(), lambda: None, lambda: None)
    assert dialog.header_icons.isChecked() and dialog.header_caps.isChecked()
    getattr(dialog, key).setChecked(False)
    dialog._save()
    saved = Config()
    assert {k: saved[k] for k in ("header_icons", "header_caps")} == {"header_icons": True, "header_caps": True, key: False}


def test_mac_menu_translator_leaves_other_texts_alone(app):
    from PyQt5.QtCore import QCoreApplication

    from deepin_jumplist import i18n
    from deepin_jumplist.macos import app_menu_translator

    i18n.set_language("es")
    translator = app_menu_translator(app)
    app.installTranslator(translator)
    try:
        assert QCoreApplication.translate("MAC_APPLICATION_MENU", "Hide Others") == "Ocultar otros"
        assert QCoreApplication.translate("QPlatformTheme", "Save") == "Save"
    finally:
        app.removeTranslator(translator)
        i18n.set_language(None)


def test_options_fits_its_longest_label(app, env):
    from PyQt5.QtWidgets import QCheckBox

    from deepin_jumplist import i18n
    from deepin_jumplist.config import Config
    from deepin_jumplist.dialogs import OptionsDialog

    i18n.set_language("es")
    dialog = OptionsDialog(Config(), lambda: None, lambda: None)
    dialog.show()
    app.processEvents()
    for box in dialog.findChildren(QCheckBox):
        if box.isVisible():
            assert box.mapTo(dialog, box.rect().topRight()).x() <= dialog.width() - 16
    dialog.close()
    i18n.set_language(None)


@pytest.mark.parametrize("mac", [True, False])
def test_menu_bar_option_is_only_offered_on_macos(app, env, monkeypatch, mac):
    from deepin_jumplist import dialogs
    from deepin_jumplist.config import Config

    monkeypatch.setattr(dialogs, "IS_MAC", mac)
    monkeypatch.setattr(dialogs, "set_autostart", lambda enabled: None)
    changes = []
    dialog = dialogs.OptionsDialog(Config(), lambda: changes.append(1), lambda: None)
    dialog.show()
    assert dialog.menu_bar_icon.isVisible() is mac
    assert dialog.menu_bar_icon.isChecked()  # shown unless turned off
    dialog.menu_bar_icon.setChecked(False)
    dialog._save()
    assert changes == [1]
    assert Config()["show_menu_bar_icon"] is False


@pytest.mark.parametrize("mac", [True, False])
@pytest.mark.parametrize("wanted", [True, False])
def test_tray_icon_follows_its_option(monkeypatch, mac, wanted):
    from types import SimpleNamespace

    from deepin_jumplist import app as app_module

    monkeypatch.setattr(app_module, "IS_MAC", mac)
    shown = []
    # The other system's option must not matter.
    config = {"show_menu_bar_icon": wanted if mac else not wanted, "native_tray_menu": not wanted if mac else wanted}
    jl = SimpleNamespace(tray=SimpleNamespace(setVisible=shown.append), config=config)
    app_module.JumpListApp._update_tray_visibility(jl)
    assert shown == [wanted]


def test_options_shows_the_icon_above_the_app_name_centered(app, env):
    from PyQt5.QtCore import Qt
    from PyQt5.QtWidgets import QLabel

    from deepin_jumplist import APP_NAME
    from deepin_jumplist.config import Config
    from deepin_jumplist.dialogs import OptionsDialog

    dialog = OptionsDialog(Config(), lambda: None, lambda: None)
    dialog.show()
    app.processEvents()
    label = dialog.findChild(QLabel, "titleLabel")
    assert label.text() == APP_NAME
    assert label.alignment() == Qt.AlignCenter
    logos = dialog.findChildren(QLabel, "appLogo")
    assert len(logos) == 1  # a single icon, above the name
    assert logos[0].geometry().bottom() < label.geometry().top()
    for widget in (label, logos[0]):
        assert abs(widget.geometry().center().x() - dialog.rect().center().x()) <= 1
    dialog.close()


@pytest.mark.parametrize("mac", [True, False])
@pytest.mark.parametrize("window", ["options", "about"])
def test_windows_have_the_native_frame_only_on_macos(app, env, monkeypatch, mac, window):
    from PyQt5.QtCore import Qt
    from PyQt5.QtWidgets import QLabel, QToolButton

    from deepin_jumplist import APP_NAME, dialogs
    from deepin_jumplist.config import Config

    monkeypatch.setattr(dialogs, "IS_MAC", mac)
    if window == "options":
        dialog = dialogs.OptionsDialog(Config(), lambda: None, lambda: None)
    else:
        dialog = dialogs.AboutDialog()
    dialog.center_on_screen()
    dialog.show()
    app.processEvents()
    flags = dialog.windowFlags()
    assert bool(flags & Qt.FramelessWindowHint) is not mac
    assert bool(flags & Qt.WindowCloseButtonHint) is mac
    assert dialog.testAttribute(Qt.WA_TranslucentBackground) is not mac
    assert (dialog.findChild(QToolButton, "closeButton") is None) is mac  # never two close buttons
    if mac:
        assert dialog.minimumSize() == dialog.maximumSize()  # not resizable
    if window == "options":
        for name in ("titleLabel", "appLogo"):
            label = dialog.findChild(QLabel, name)
            assert abs(label.geometry().center().x() - dialog.rect().center().x()) <= 1
        assert dialog.findChild(QLabel, "titleLabel").text() == APP_NAME
    dialog.close()


def test_options_about_button(app, env):
    from PyQt5.QtWidgets import QPushButton

    from deepin_jumplist import i18n
    from deepin_jumplist.config import Config
    from deepin_jumplist.dialogs import OptionsDialog

    i18n.set_language("en")
    opened = []
    dialog = OptionsDialog(Config(), lambda: None, lambda: opened.append(1))
    dialog.show()
    app.processEvents()
    button = dialog.about_button
    others = {b.text(): b for b in dialog.findChildren(QPushButton)}
    assert button.text() == "About"
    assert button.x() == 16  # left margin
    assert button.y() == others["Cancel"].y() and button.height() == others["Cancel"].height()
    button.click()
    assert opened == [1]
    assert dialog.isVisible()  # Options stays open, so nothing unsaved is lost
    dialog.close()
    i18n.set_language(None)


def test_logos_load(app):
    from deepin_jumplist.icons import app_icon, realact_logo

    assert not app_icon().pixmap(64, 64).isNull()
    assert realact_logo(96, 2.0).height() == 192
