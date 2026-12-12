"""Visual identity for LANLink."""
from __future__ import annotations

from PySide6.QtGui import QColor, QFont, QPalette
from PySide6.QtWidgets import QApplication

from ..config import resource_path

# Palette -------------------------------------------------------------------
BG0 = "#070b10"
BG1 = "#0b1118"
BG2 = "#0f1722"
CARD = "#111a25"
CARD_HI = "#142130"
BORDER = "#1d2b3a"
BORDER_SOFT = "#17222f"
TEXT = "#e9f0f7"
TEXT2 = "#c3d0df"
MUTED = "#7f92a8"
MUTED2 = "#5d7085"
ACCENT = "#2dd4bf"
ACCENT2 = "#38bdf8"
BLUE = "#5b9dff"
OK = "#34d399"
WARN = "#fbbf24"
ERR = "#fb7185"
PURPLE = "#a78bfa"


def stylesheet() -> str:
    chevron = resource_path("assets/chevron_down.png").as_posix()
    chevron_hi = resource_path("assets/chevron_down_hover.png").as_posix()
    return f"""
* {{
    outline: none;
}}
QWidget {{
    color: {TEXT};
    font-family: "Microsoft YaHei UI", "Microsoft YaHei", "Segoe UI";
    font-size: 13px;
}}
QMainWindow, QWidget#Root {{
    background: {BG0};
}}
QWidget#Content {{
    background: {BG0};
}}
QFrame#Sidebar {{
    background: {BG1};
    border-right: 1px solid {BORDER_SOFT};
}}
QFrame#HeaderLine {{
    background: {BORDER_SOFT};
    max-height: 1px;
    min-height: 1px;
    border: none;
}}
QFrame#Card {{
    background: {CARD};
    border: 1px solid {BORDER};
    border-radius: 16px;
}}
QFrame#CardSoft {{
    background: {BG2};
    border: 1px solid {BORDER_SOFT};
    border-radius: 13px;
}}
QFrame#Hero {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
        stop:0 #101b26, stop:0.55 #0e1822, stop:1 #0d1620);
    border: 1px solid {BORDER};
    border-radius: 20px;
}}
QFrame#HeroRunning {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
        stop:0 #0d1f24, stop:0.5 #0d1b26, stop:1 #0e1826);
    border: 1px solid #1e4d4b;
    border-radius: 20px;
}}
QFrame#Divider {{
    background: {BORDER_SOFT};
    max-height: 1px;
    min-height: 1px;
    border: none;
}}
QLabel {{
    background: transparent;
}}
QLabel#Brand {{
    font-size: 19px;
    font-weight: 700;
    letter-spacing: 1px;
}}
QLabel#BrandSub {{
    color: {MUTED};
    font-size: 11px;
    letter-spacing: 2px;
}}
QLabel#PageTitle {{
    font-size: 27px;
    font-weight: 700;
}}
QLabel#PageSub {{
    color: {MUTED};
    font-size: 13px;
}}
QLabel#CardTitle {{
    font-size: 15px;
    font-weight: 700;
    color: {TEXT};
}}
QLabel#CardHint {{
    color: {MUTED};
    font-size: 12px;
}}
QLabel#Huge {{
    font-size: 24px;
    font-weight: 700;
}}
QLabel#Value {{
    font-size: 14px;
    font-weight: 600;
    color: {TEXT};
}}
QLabel#Mono {{
    font-family: "Cascadia Mono", "Consolas", "Microsoft YaHei UI";
    font-size: 12px;
    color: {TEXT2};
}}
QLabel#Muted {{
    color: {MUTED};
    font-size: 12px;
}}
QLabel#Tiny {{
    color: {MUTED2};
    font-size: 11px;
}}
QLabel#Accent {{
    color: {ACCENT};
}}
QLabel#WarnText {{
    color: {WARN};
}}
QLabel#ErrText {{
    color: {ERR};
}}
QPushButton {{
    background: #152232;
    border: 1px solid #26384c;
    border-radius: 9px;
    padding: 8px 14px;
    color: #dbe7f3;
    min-height: 18px;
}}
QPushButton:hover {{
    background: #1a2a3c;
    border-color: #33516d;
}}
QPushButton:pressed {{
    background: #0f1a26;
}}
QPushButton:disabled {{
    color: #5c6f84;
    background: #0f1722;
    border-color: #1a2634;
}}
QPushButton#Primary {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #2dd4bf, stop:1 #38bdf8);
    border: 1px solid #5eead4;
    color: #041418;
    font-weight: 700;
    font-size: 14px;
    padding: 11px 26px;
    border-radius: 11px;
}}
QPushButton#Primary:hover {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #5eead4, stop:1 #67d3ff);
}}
QPushButton#Primary:pressed {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #14b8a6, stop:1 #0ea5e9);
}}
QPushButton#Primary:disabled {{
    background: #16313a;
    border-color: #1d4a50;
    color: #4f7d80;
}}
QPushButton#Danger {{
    background: #2a1420;
    border: 1px solid #6d2540;
    color: #fda4b8;
    font-weight: 700;
    font-size: 14px;
    padding: 11px 26px;
    border-radius: 11px;
}}
QPushButton#Danger:hover {{
    background: #3a1a2a;
    border-color: #a33157;
    color: #fecdd8;
}}
QPushButton#Ghost {{
    background: transparent;
    border: 1px solid {BORDER};
    color: {TEXT2};
}}
QPushButton#Ghost:hover {{
    background: #121d29;
    border-color: #2a4055;
    color: {TEXT};
}}
QPushButton#IconButton {{
    background: transparent;
    border: 1px solid transparent;
    border-radius: 8px;
    padding: 5px 8px;
    color: {MUTED};
    font-size: 12px;
}}
QPushButton#IconButton:hover {{
    background: #16222f;
    border-color: {BORDER};
    color: {ACCENT};
}}
QPushButton#LinkButton {{
    background: transparent;
    border: none;
    color: {ACCENT};
    padding: 2px 4px;
    font-size: 12px;
}}
QPushButton#LinkButton:hover {{
    color: #7ff5e5;
    text-decoration: underline;
}}
QLineEdit {{
    background: #0a121b;
    border: 1px solid #223246;
    border-radius: 9px;
    padding: 9px 12px;
    color: {TEXT};
    selection-background-color: {ACCENT};
    selection-color: #041418;
    min-height: 20px;
}}
QLineEdit:focus {{
    border-color: {ACCENT};
    background: #0b141e;
}}
QLineEdit:disabled {{
    color: {MUTED};
    background: #0d141c;
    border-color: #182331;
}}
QComboBox {{
    background: #0a121b;
    border: 1px solid #223246;
    border-radius: 9px;
    padding: 8px 12px;
    color: {TEXT};
    min-height: 22px;
}}
QComboBox:hover {{
    border-color: #2f4a63;
}}
QComboBox:focus {{
    border-color: {ACCENT};
}}
QComboBox:disabled {{
    color: {MUTED};
    background: #0d141c;
    border-color: #182331;
}}
QComboBox::drop-down {{
    border: none;
    width: 28px;
}}
QComboBox::down-arrow {{
    image: url({chevron});
    width: 12px;
    height: 12px;
}}
QComboBox::down-arrow:hover {{
    image: url({chevron_hi});
}}
QComboBox QAbstractItemView {{
    background: #101a25;
    border: 1px solid #26384c;
    border-radius: 8px;
    padding: 4px;
    color: {TEXT};
    selection-background-color: #17303a;
    selection-color: {ACCENT};
    outline: none;
}}
QComboBox QAbstractItemView::item {{
    padding: 8px 10px;
    border-radius: 6px;
    min-height: 22px;
}}
QTableWidget {{
    background: transparent;
    border: none;
    gridline-color: transparent;
    selection-background-color: rgba(45, 212, 191, 0.10);
    selection-color: {TEXT};
    alternate-background-color: rgba(15, 23, 34, 0.45);
}}
QTableWidget::item {{
    border-bottom: 1px solid {BORDER_SOFT};
    padding: 7px 8px;
}}
QTableWidget::item:selected {{
    background: rgba(45, 212, 191, 0.10);
}}
QHeaderView {{
    background: transparent;
    border: none;
}}
QHeaderView::section {{
    background: transparent;
    color: {MUTED};
    border: none;
    border-bottom: 1px solid {BORDER};
    padding: 9px 8px;
    font-weight: 600;
    font-size: 12px;
}}
QPlainTextEdit#Log {{
    background: #060a0f;
    border: 1px solid #16222f;
    border-radius: 12px;
    color: #b9c8d8;
    font-family: "Cascadia Mono", "Consolas", "Microsoft YaHei UI";
    font-size: 12px;
    padding: 12px;
    selection-background-color: #1b4a4c;
    selection-color: #eafffb;
}}
QScrollArea {{
    background: transparent;
    border: none;
}}
QScrollArea > QWidget > QWidget {{
    background: transparent;
}}
QScrollBar:vertical {{
    background: transparent;
    width: 10px;
    margin: 2px 0 2px 0;
}}
QScrollBar::handle:vertical {{
    background: #26384b;
    min-height: 32px;
    border-radius: 5px;
}}
QScrollBar::handle:vertical:hover {{
    background: #38536d;
}}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
    height: 0;
}}
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{
    background: transparent;
}}
QScrollBar:horizontal {{
    background: transparent;
    height: 10px;
}}
QScrollBar::handle:horizontal {{
    background: #26384b;
    min-width: 32px;
    border-radius: 5px;
}}
QToolTip {{
    background: #101a25;
    color: {TEXT};
    border: 1px solid #2a4055;
    border-radius: 6px;
    padding: 6px 8px;
}}
QMenu {{
    background: #0e1721;
    border: 1px solid #26384c;
    border-radius: 9px;
    padding: 6px;
    color: {TEXT};
}}
QMenu::item {{
    padding: 8px 28px 8px 14px;
    border-radius: 6px;
}}
QMenu::item:selected {{
    background: rgba(45, 212, 191, 0.12);
    color: {ACCENT};
}}
QMenu::separator {{
    height: 1px;
    background: {BORDER};
    margin: 5px 8px;
}}
QDialog {{
    background: {BG1};
}}
QMessageBox {{
    background: {BG1};
}}
QMessageBox QLabel {{
    color: {TEXT};
}}
QStatusBar {{
    background: {BG1};
}}
"""


def apply_theme(app: QApplication) -> None:
    app.setStyle("Fusion")
    font = QFont("Microsoft YaHei UI", 9)
    font.setStyleStrategy(QFont.StyleStrategy.PreferAntialias)
    app.setFont(font)

    pal = QPalette()
    pal.setColor(QPalette.ColorRole.Window, QColor(BG1))
    pal.setColor(QPalette.ColorRole.WindowText, QColor(TEXT))
    pal.setColor(QPalette.ColorRole.Base, QColor("#0a121b"))
    pal.setColor(QPalette.ColorRole.AlternateBase, QColor(BG2))
    pal.setColor(QPalette.ColorRole.Text, QColor(TEXT))
    pal.setColor(QPalette.ColorRole.Button, QColor("#152232"))
    pal.setColor(QPalette.ColorRole.ButtonText, QColor(TEXT))
    pal.setColor(QPalette.ColorRole.Highlight, QColor(ACCENT))
    pal.setColor(QPalette.ColorRole.HighlightedText, QColor("#041418"))
    pal.setColor(QPalette.ColorRole.ToolTipBase, QColor("#101a25"))
    pal.setColor(QPalette.ColorRole.ToolTipText, QColor(TEXT))
    pal.setColor(QPalette.ColorRole.PlaceholderText, QColor(MUTED2))
    app.setPalette(pal)
    app.setStyleSheet(stylesheet())
