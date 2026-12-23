"""Options and About windows: frameless with rounded corners, except on macOS,
where they have the native window frame."""

from __future__ import annotations

from typing import Callable, Optional

from PyQt5.QtCore import QEvent, QPoint, Qt
from PyQt5.QtGui import QColor, QPainter
from PyQt5.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLayout,
    QPushButton,
    QSpinBox,
    QTabWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from . import APP_NAME, VERSION
from .config import MAX_ITEMS, MIN_ITEMS, Config, set_autostart
from .desktop import IS_MAC
from .icons import app_icon, realact_logo
from .i18n import _
from .macos import style_title_bar, update_title_color
from .recent import load_recent, load_recent_folders
from .theme import (
    RADIUS,
    apply_mask_if_needed,
    current_colors,
    dialog_stylesheet,
    make_rounded_window,
    paint_rounded_background,
)


class RoundedDialog(QDialog):
    """Frameless dialog with a painted rounded background, its own title bar
    (drag to move) and a close button. ``heading`` replaces the title in the
    title bar: it is centered, with a large app icon above it.

    On macOS the window has the system's own frame and title bar instead, with
    the close button on the left."""

    def __init__(
        self, title: str, theme_mode: str = "auto", parent: Optional[QWidget] = None, heading: Optional[str] = None
    ):
        self.native_frame = IS_MAC
        if self.native_frame:
            flags = Qt.CustomizeWindowHint | Qt.WindowTitleHint | Qt.WindowCloseButtonHint
        else:
            flags = Qt.FramelessWindowHint | Qt.NoDropShadowWindowHint
        super().__init__(parent, Qt.Dialog | flags)
        self.setWindowTitle(title)
        self.setWindowIcon(app_icon())
        if not self.native_frame:
            make_rounded_window(self)
        self.colors = current_colors(theme_mode)
        self.setStyleSheet(dialog_stylesheet(self.colors))
        self._drag_offset: Optional[QPoint] = None

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 10, 16, 16)
        root.setSpacing(12)

        if heading or not self.native_frame:
            root.addLayout(self._header(heading, title))

        self.body = QVBoxLayout()
        self.body.setSpacing(12)
        root.addLayout(self.body)

    def _header(self, heading: Optional[str], title: str) -> QHBoxLayout:
        bar = QHBoxLayout()
        bar.setSpacing(8)
        label = QLabel(heading or title)
        label.setObjectName("titleLabel")
        self._title_label = label
        if heading:
            if not self.native_frame:
                bar.addSpacing(28 + bar.spacing())  # balances the close button and its gap
            column = QVBoxLayout()
            column.setContentsMargins(0, 0 if self.native_frame else 8, 0, 6)
            column.setSpacing(8)
            column.addWidget(_app_logo(64))
            label.setAlignment(Qt.AlignCenter)
            column.addWidget(label)
            bar.addLayout(column, 1)
        else:
            icon = QLabel()
            icon.setPixmap(app_icon().pixmap(18, 18))
            bar.addWidget(icon)
            bar.addWidget(label, 1)
        if not self.native_frame:
            close = QToolButton()
            close.setObjectName("closeButton")
            close.setText("✕")
            close.setFixedSize(28, 28)
            close.setCursor(Qt.PointingHandCursor)
            close.setToolTip(_("Close"))
            close.clicked.connect(self.reject)
            bar.addWidget(close, 0, Qt.AlignTop if heading else Qt.AlignVCenter)
        return bar

    def paintEvent(self, event):  # noqa: N802
        if self.native_frame:
            QPainter(self).fillRect(self.rect(), self._solid_background())
            return
        paint_rounded_background(self, self.colors, RADIUS)

    def _solid_background(self) -> QColor:
        color = QColor(self.colors.bg)
        color.setAlpha(255)
        return color

    def showEvent(self, event):  # noqa: N802
        # Sizes are only right once the stylesheet fonts are applied, so fit
        # the window (and any word-wrapped labels) again when it is shown.
        self.ensurePolished()
        for w in self.findChildren(QWidget):
            w.ensurePolished()
            # Lay out like on Linux: the macOS style would let widgets stick
            # out of their cells to make room for native focus rings.
            w.setAttribute(Qt.WA_LayoutUsesWidgetRect, True)
        # Styled check boxes under-report their width (the custom indicator
        # and spacing are not counted), which clipped longer translations.
        for box in self.findChildren(QCheckBox):
            box.setMinimumWidth(box.fontMetrics().horizontalAdvance(box.text()) + 40)
        # The nested form layout still caches the old widths at this point.
        for layout in self.findChildren(QLayout):
            layout.invalidate()
        self.resize(self.sizeHint())  # adjustSize() caps at 2/3 of the screen
        for label in self.findChildren(QLabel):
            if label.wordWrap() and label.width() > 0:
                label.setMinimumHeight(label.heightForWidth(label.width()) + 4)
        self.resize(self.sizeHint())  # adjustSize() caps at 2/3 of the screen
        if self.native_frame:
            self.setFixedSize(self.size())  # like the frameless windows, not resizable
            style_title_bar(self, self.colors.dark, self._solid_background())
        super().showEvent(event)

    def changeEvent(self, event):  # noqa: N802
        super().changeEvent(event)
        if self.native_frame and event.type() == QEvent.ActivationChange and self.isVisible():
            update_title_color(self)

    def resizeEvent(self, event):  # noqa: N802
        super().resizeEvent(event)
        if not self.native_frame:
            apply_mask_if_needed(self, RADIUS)

    def mousePressEvent(self, event):  # noqa: N802
        if (
            not self.native_frame
            and event.button() == Qt.LeftButton
            and event.pos().y() < self._title_label.geometry().bottom() + 10
        ):
            self._drag_offset = event.globalPos() - self.frameGeometry().topLeft()
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):  # noqa: N802
        if self._drag_offset is not None and event.buttons() & Qt.LeftButton:
            self.move(event.globalPos() - self._drag_offset)
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):  # noqa: N802
        self._drag_offset = None
        super().mouseReleaseEvent(event)

    def center_on_screen(self) -> None:
        screen = self.screen() if hasattr(self, "screen") else None
        if screen is None:
            return
        geo = screen.availableGeometry()
        self.adjustSize()
        self.move(geo.center() - self.rect().center())


def _separator() -> QFrame:
    line = QFrame()
    line.setObjectName("separator")
    return line


def _app_logo(size: int) -> QLabel:
    label = QLabel()
    label.setObjectName("appLogo")
    label.setPixmap(app_icon().pixmap(size, size))
    label.setAlignment(Qt.AlignCenter)
    return label


class OptionsDialog(RoundedDialog):
    def __init__(self, config: Config, on_changed: Callable[[], None], show_about: Callable[[], None], parent=None):
        super().__init__(_("Options"), config["theme"], parent, heading=APP_NAME)
        self.config = config
        self.on_changed = on_changed
        self.setMinimumWidth(420)

        form = QFormLayout()
        form.setHorizontalSpacing(16)
        form.setVerticalSpacing(12)
        form.setLabelAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        form.setFormAlignment(Qt.AlignLeft | Qt.AlignTop)
        form.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)

        self.max_items = QSpinBox()
        self.max_items.setRange(MIN_ITEMS, MAX_ITEMS)
        self.max_items.setValue(config["max_items"])
        self.max_items.setSuffix(_(" items"))
        form.addRow(_("Recent items to show"), self.max_items)

        self.show_pinned = QCheckBox(_("Show pinned items"))
        self.show_pinned.setChecked(config["show_pinned"])
        form.addRow("", self.show_pinned)

        self.include_folders = QCheckBox(_("Show recent folders"))
        self.include_folders.setChecked(config["include_folders"])
        form.addRow("", self.include_folders)

        self.header_icons = QCheckBox(_("Show icons in the list headers"))
        self.header_icons.setChecked(config["header_icons"])
        form.addRow("", self.header_icons)

        self.header_caps = QCheckBox(_("Show list headers in capital letters"))
        self.header_caps.setChecked(config["header_caps"])
        form.addRow("", self.header_caps)

        self.theme = QComboBox()
        self.theme.addItem(_("Follow system"), "auto")
        self.theme.addItem(_("Light"), "light")
        self.theme.addItem(_("Dark"), "dark")
        self.theme.setCurrentIndex(max(0, self.theme.findData(config["theme"])))
        form.addRow(_("Appearance"), self.theme)

        self.start_at_login = QCheckBox(_("Start when I log in"))
        self.start_at_login.setChecked(config["start_at_login"])
        form.addRow("", self.start_at_login)

        self.menu_bar_icon = QCheckBox(_("Show icon in the menu bar"), self)
        self.menu_bar_icon.setToolTip(
            _(
                "When this is off, use the Dock icon: click it to open the list, or\n"
                "right-click it for Options."
            )
        )
        self.menu_bar_icon.setChecked(config["show_menu_bar_icon"])
        if IS_MAC:
            form.addRow("", self.menu_bar_icon)
        else:
            self.menu_bar_icon.hide()

        self.native_menu = QCheckBox(_("Use the system tray menu (compatibility)"), self)
        self.native_menu.setToolTip(
            _(
                "Shows an icon in the system tray, with a menu drawn by the panel.\n"
                "When this is off there is no tray icon: use the dock icon instead."
            )
        )
        self.native_menu.setChecked(config["native_tray_menu"])
        if IS_MAC:
            self.native_menu.hide()  # the menu bar never replaces our menu
        else:
            form.addRow("", self.native_menu)
        self.body.addLayout(form)

        self.body.addWidget(_separator())
        clear_row = QHBoxLayout()
        clear_hint = QLabel(_("Hide everything currently in the Recent list."))
        clear_hint.setObjectName("dimLabel")
        clear_row.addWidget(clear_hint, 1)
        clear = QPushButton(_("Clear recent"))
        clear.clicked.connect(self._clear_recent)
        clear_row.addWidget(clear)
        self.body.addLayout(clear_row)

        buttons = QHBoxLayout()
        self.about_button = QPushButton(_("About"))
        self.about_button.clicked.connect(lambda: show_about())
        buttons.addWidget(self.about_button)
        buttons.addStretch(1)
        cancel = QPushButton(_("Cancel"))
        cancel.clicked.connect(self.reject)
        save = QPushButton(_("Save"))
        save.setObjectName("primary")
        save.setDefault(True)
        save.clicked.connect(self._save)
        buttons.addWidget(cancel)
        buttons.addWidget(save)
        self.body.addLayout(buttons)

    def _clear_recent(self) -> None:
        hidden = self.config["hidden"]
        items = load_recent(10_000, hidden=hidden) + load_recent_folders(10_000, hidden=hidden)
        self.config.clear_recent(items)
        self.on_changed()

    def _save(self) -> None:
        c = self.config
        c["max_items"] = self.max_items.value()
        c["show_pinned"] = self.show_pinned.isChecked()
        c["include_folders"] = self.include_folders.isChecked()
        c["header_icons"] = self.header_icons.isChecked()
        c["header_caps"] = self.header_caps.isChecked()
        c["theme"] = self.theme.currentData()
        c["native_tray_menu"] = self.native_menu.isChecked()
        c["show_menu_bar_icon"] = self.menu_bar_icon.isChecked()
        c["start_at_login"] = self.start_at_login.isChecked()
        try:
            set_autostart(c["start_at_login"])
        except OSError:
            pass
        c.save()
        self.on_changed()
        self.accept()


DEEPIN_EN_ESPANOL_URL = "https://deepinenespañol.org"
REALACT_URL = "https://realact.net"
ABOUT_WIDTH = 380


def _link(url: str, color) -> str:
    return f'<a style="color:{color.name()}; text-decoration: none;" href="{url}">{url}</a>'


def _centered_label(html: str, width: int, object_name: str = "") -> QLabel:
    label = QLabel(html)
    if object_name:
        label.setObjectName(object_name)
    label.setWordWrap(True)
    label.setAlignment(Qt.AlignCenter)
    label.setOpenExternalLinks(True)
    label.setTextInteractionFlags(Qt.TextBrowserInteraction)
    label.setMinimumHeight(label.heightForWidth(width) + 4)
    return label


class AboutDialog(RoundedDialog):
    """About window with two tabs: About and Credits."""

    def __init__(self, theme_mode: str = "auto", parent=None):
        super().__init__(_("About"), theme_mode, parent)
        self.setFixedWidth(ABOUT_WIDTH)
        c = self.colors
        link_color = c.accent.lighter(135) if c.dark else c.accent
        inner = ABOUT_WIDTH - 32 - 24  # dialog margins + tab page margins

        self.tabs = QTabWidget()
        self.tabs.setStyleSheet(
            "QTabWidget::pane { border: none; background: transparent; }"
            "QTabWidget::tab-bar { alignment: center; }"
            f"QTabBar::tab {{ background: {c.css(c.field)}; color: {c.css(c.fg)};"
            f" border: 1px solid {c.css(c.border)}; border-radius: 8px;"
            " padding: 5px 18px; margin: 0 3px 6px 3px; }"
            f"QTabBar::tab:selected {{ background: {c.css(c.accent)}; color: {c.css(c.accent_fg)};"
            f" border-color: {c.css(c.accent)}; }}"
            f"QTabBar::tab:hover:!selected {{ background: {c.css(c.hover)}; }}"
        )

        # -- About tab ---------------------------------------------------
        about = QWidget()
        lay = QVBoxLayout(about)
        lay.setContentsMargins(12, 8, 12, 4)
        lay.setSpacing(10)

        lay.addWidget(_app_logo(72))

        name = QLabel(APP_NAME)
        name.setObjectName("bigTitle")
        name.setAlignment(Qt.AlignCenter)
        lay.addWidget(name)

        version = QLabel(_("Version {version}", version=VERSION))
        version.setObjectName("dimLabel")
        version.setAlignment(Qt.AlignCenter)
        lay.addWidget(version)

        lay.addWidget(
            _centered_label(
                _(
                    "A Windows 11 style jump list for the macOS Dock. Click the Dock icon for "
                    "one-click access to your recent and pinned files."
                )
                if IS_MAC
                else _(
                    "A Windows 11 style jump list for the Deepin dock and other Debian based "
                    "desktops. Click the dock icon for one-click access to your recent and pinned files."
                ),
                inner,
            )
        )
        lay.addWidget(
            _centered_label(
                _(
                    "Created by Eli Linares for {link}",
                    # On its own line so the URL is never split after "https://".
                    link="<br>" + _link(DEEPIN_EN_ESPANOL_URL, link_color),
                ),
                inner,
            )
        )
        lay.addStretch(1)
        self.tabs.addTab(about, _("About"))

        # -- Credits tab -------------------------------------------------
        credits = QWidget()
        clay = QVBoxLayout(credits)
        clay.setContentsMargins(12, 8, 12, 4)
        clay.setSpacing(0)
        clay.addStretch(1)
        clay.addWidget(_centered_label(_("Created by Eli Linares"), inner, "creditName"))
        clay.addSpacing(14)
        logo = QLabel()
        logo.setObjectName("realactLogo")
        logo.setPixmap(realact_logo(96, self.devicePixelRatioF()))
        logo.setAlignment(Qt.AlignCenter)
        if not c.dark:
            # The logo has white borders, so give it a dark tile on a light window.
            logo.setStyleSheet("background: #1f2230; border-radius: 16px; padding: 12px;")
        clay.addWidget(logo, 0, Qt.AlignHCenter)
        clay.addSpacing(14)
        clay.addWidget(_centered_label(_link(REALACT_URL, link_color), inner))
        clay.addStretch(1)
        self.tabs.addTab(credits, _("Credits"))

        self.body.addWidget(self.tabs)

        row = QHBoxLayout()
        row.addStretch(1)
        ok = QPushButton(_("Close"))
        ok.setObjectName("primary")
        ok.clicked.connect(self.accept)
        row.addWidget(ok)
        row.addStretch(1)
        self.body.addLayout(row)
