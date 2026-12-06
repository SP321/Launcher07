import ctypes
import logging
import os
import sys
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from logging.handlers import RotatingFileHandler

from PyQt6.QtCore import QFileInfo, QObject, QSize, Qt, pyqtSignal
from PyQt6.QtGui import QIcon
from PyQt6.QtWidgets import (
    QApplication,
    QFileIconProvider,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from util import DATA_DIR, get_games

log = logging.getLogger("launcher07")

ICON_SIZE = 32
APP_DIR = os.path.dirname(os.path.abspath(__file__))
APP_ICON = os.path.join(APP_DIR, "icon.png")

# Theme
OLIVE = "#4c5844"
OLIVE_DARK = "#3e4637"
OLIVE_ALT = "#434d3c"
OLIVE_LIGHT = "#5a6a50"
BEVEL_HI = "#8c9284"
BEVEL_LO = "#292c21"
GOLD = "#c4b550"
GOLD_SEL = "#958831"
TEXT = "#d8ded3"
TEXT_DIM = "#a0aa95"

RAISED = (
    f"border: 1px solid; border-color: {BEVEL_HI} {BEVEL_LO} {BEVEL_LO} {BEVEL_HI};"
)
SUNKEN = (
    f"border: 1px solid; border-color: {BEVEL_LO} {BEVEL_HI} {BEVEL_HI} {BEVEL_LO};"
)

CLASSIC_QSS = f"""
* {{ font: 8pt Tahoma, Verdana, sans-serif; color: {TEXT}; }}
#root {{ background: {OLIVE}; border: 1px solid {BEVEL_LO}; }}
#title {{ color: {GOLD}; font: bold 9pt; padding: 3px 4px; }}
#status {{ color: {TEXT_DIM}; padding: 2px 4px; }}
QPushButton {{ background: {OLIVE}; padding: 0; {RAISED} }}
QPushButton:hover {{ background: {OLIVE_LIGHT}; color: {GOLD}; }}
QPushButton:pressed {{ {SUNKEN} }}
#closebtn:hover {{ background: #7a3a2a; color: white; }}
QTableWidget {{ background: {OLIVE_DARK}; alternate-background-color: {OLIVE_ALT}; {SUNKEN} }}
QTableWidget::item {{ padding-left: 4px; }}
QTableWidget::item:selected {{ background: {GOLD_SEL}; color: white; }}
QHeaderView::section {{ background: {OLIVE_LIGHT}; color: {GOLD}; font-weight: bold; padding: 3px 6px; {RAISED} }}
QScrollBar:vertical {{ background: {OLIVE_DARK}; width: 14px; }}
QScrollBar::handle {{ background: {OLIVE_LIGHT}; min-height: 20px; {RAISED} }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: none; }}
"""


def setup_logging():
    """
    setup_logging
    """
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    handlers = [
        RotatingFileHandler(
            DATA_DIR / "launcher.log",
            maxBytes=1_000_000,
            backupCount=1,
            encoding="utf-8",
        )
    ]
    if sys.stderr:  # terminal run; None in windowed exe
        handlers.append(logging.StreamHandler())
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        handlers=handlers,
    )


def load_icon(path):
    """
    load_icon

    Args:
        path (str): .ico or .exe path.

    Returns:
        QIcon: Icon, empty if missing.
    """
    if not path or not os.path.exists(path):
        return QIcon()
    if path.lower().endswith(".ico"):
        return QIcon(path)
    return QFileIconProvider().icon(QFileInfo(path))


class IconDownloader(QObject):
    """
    IconDownloader
    """

    downloaded = pyqtSignal(int, str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._pool = ThreadPoolExecutor(max_workers=4)

    def fetch(self, row, url, path):
        self._pool.submit(self._download, row, url, path)

    def _download(self, row, url, path):
        try:
            with urllib.request.urlopen(url, timeout=10) as resp:
                data = resp.read()
        except (OSError, ValueError) as e:
            log.warning("Icon download failed %s: %s", url, e)
            return
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = path + ".part"
        with open(tmp, "wb") as f:
            f.write(data)
        os.replace(tmp, path)
        self.downloaded.emit(row, path)

    def shutdown(self):
        self._pool.shutdown(wait=False, cancel_futures=True)


class LauncherWindow(QWidget):
    def __init__(self):
        super().__init__()
        self.is_maximized = False
        self._drag_offset = None
        self.resize(900, 580)
        self.setMinimumSize(600, 400)
        self.setWindowFlags(Qt.WindowType.FramelessWindowHint)
        self.set_color()
        self.icons = IconDownloader(self)
        self.icons.downloaded.connect(self.set_row_icon)
        self.init_ui()

    def set_color(self):
        self.setObjectName("root")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet(CLASSIC_QSS)

    def init_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.setSpacing(4)

        title_bar = QHBoxLayout()
        title_bar.setSpacing(2)
        logo = QLabel()
        logo.setPixmap(QIcon(APP_ICON).pixmap(16, 16))
        title_bar.addWidget(logo)
        self.title = QLabel("LAUNCHER07")
        self.title.setObjectName("title")
        self.title.setAlignment(
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        )
        title_bar.addWidget(self.title)
        title_bar.addStretch()

        for text, slot, name in (
            ("_", self.showMinimized, "winbtn"),
            ("□", self.toggle_maximize, "winbtn"),
            ("x", self.close, "closebtn"),
        ):
            button = QPushButton(text)
            button.setObjectName(name)
            button.setFixedSize(18, 16)
            button.clicked.connect(slot)
            title_bar.addWidget(button)

        layout.addLayout(title_bar)

        self.table = QTableWidget()
        self.table.setColumnCount(2)
        self.table.setHorizontalHeaderLabels(["GAME", "PLATFORM"])
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Fixed)
        header.resizeSection(1, 140)
        header.setHighlightSections(False)
        header.setDefaultAlignment(
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        )
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(ICON_SIZE + 8)
        self.table.setIconSize(QSize(ICON_SIZE, ICON_SIZE))
        self.table.setShowGrid(False)
        self.table.setAlternatingRowColors(True)
        self.table.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.cellDoubleClicked.connect(self.launch_game)
        layout.addWidget(self.table)

        self.status = QLabel("Double-click a game to play")
        self.status.setObjectName("status")
        layout.addWidget(self.status)

        self.populate_table()

    # Drag
    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and not self.is_maximized:
            self._drag_offset = (
                event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            )

    def mouseMoveEvent(self, event):
        if self._drag_offset is not None:
            self.move(event.globalPosition().toPoint() - self._drag_offset)

    def mouseReleaseEvent(self, event):
        self._drag_offset = None

    def mouseDoubleClickEvent(self, event):
        self.toggle_maximize()

    def toggle_maximize(self):
        if self.is_maximized:
            self.showNormal()
        else:
            self.showMaximized()
        self.is_maximized = not self.is_maximized

    def populate_table(self):
        games = get_games()
        self.table.setRowCount(len(games))
        for row, game in enumerate(games):
            platform, name, link, icon, icon_url = game
            game_item = QTableWidgetItem(load_icon(icon), name)
            self.table.setItem(row, 0, game_item)

            platform_item = QTableWidgetItem(platform)
            platform_item.setData(Qt.ItemDataRole.UserRole, link)
            self.table.setItem(row, 1, platform_item)

            if icon_url:
                self.icons.fetch(row, icon_url, icon)

    def set_row_icon(self, row, path):
        item = self.table.item(row, 0)
        if item:
            item.setIcon(load_icon(path))

    def closeEvent(self, event):
        self.icons.shutdown()
        super().closeEvent(event)

    def launch_game(self, row, column):
        uri = self.table.item(row, 1).data(Qt.ItemDataRole.UserRole)
        if uri:
            try:
                os.startfile(uri)
            except OSError as e:
                log.error("Launch failed %s: %s", uri, e)


if __name__ == "__main__":
    # Taskbar
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Launcher07")
    setup_logging()
    log.info("Start")
    app = QApplication([])
    app.setWindowIcon(QIcon(APP_ICON))
    window = LauncherWindow()
    window.show()
    app.exec()
