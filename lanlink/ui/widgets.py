"""Reusable visual components for LANLink."""
from __future__ import annotations

import ctypes
from typing import Optional

from PySide6.QtCore import (
    Property,
    QEasingCurve,
    QPoint,
    QPropertyAnimation,
    QRectF,
    QSize,
    Qt,
    QTimer,
    Signal,
)
from PySide6.QtGui import (
    QColor,
    QConicalGradient,
    QFont,
    QFontMetrics,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QRadialGradient,
)
from PySide6.QtWidgets import (
    QAbstractButton,
    QFrame,
    QGraphicsOpacityEffect,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from . import theme


# ---------------------------------------------------------------------------
def set_dark_titlebar(widget: QWidget) -> None:
    try:
        hwnd = int(widget.winId())
        for attr in (20, 19):
            value = ctypes.c_int(1)
            ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, attr, ctypes.byref(value), ctypes.sizeof(value))
    except Exception:
        pass


class Card(QFrame):
    def __init__(self, parent: Optional[QWidget] = None, object_name: str = "Card"):
        super().__init__(parent)
        self.setObjectName(object_name)
        self.setFrameShape(QFrame.Shape.NoFrame)


class HLine(QFrame):
    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setObjectName("Divider")
        self.setFixedHeight(1)


class Pill(QLabel):
    COLORS = {
        "neutral": ("#1a2634", "#93a7bd", "#26384c"),
        "ok": ("rgba(52, 211, 153, 0.12)", "#6ee7b7", "rgba(52, 211, 153, 0.28)"),
        "warn": ("rgba(251, 191, 36, 0.12)", "#fcd34d", "rgba(251, 191, 36, 0.28)"),
        "error": ("rgba(251, 113, 133, 0.12)", "#fda4b8", "rgba(251, 113, 133, 0.30)"),
        "accent": ("rgba(45, 212, 191, 0.12)", "#5eead4", "rgba(45, 212, 191, 0.28)"),
        "blue": ("rgba(91, 157, 255, 0.12)", "#93c5fd", "rgba(91, 157, 255, 0.28)"),
    }

    def __init__(self, text: str = "", kind: str = "neutral", parent: Optional[QWidget] = None):
        super().__init__(text, parent)
        self.setObjectName("Pill")
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setFixedHeight(24)
        self.set_kind(kind)

    def set_kind(self, kind: str, text: Optional[str] = None) -> None:
        if text is not None:
            self.setText(text)
        bg, fg, border = self.COLORS.get(kind, self.COLORS["neutral"])
        self.setStyleSheet(
            f"QLabel#Pill {{ background: {bg}; color: {fg}; border: 1px solid {border};"
            f" border-radius: 12px; padding: 1px 10px; font-size: 11px; font-weight: 600; }}"
        )


class Dot(QWidget):
    def __init__(self, color: str = theme.MUTED, size: int = 8, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self._color = QColor(color)
        self._size = size
        self.setFixedSize(size + 6, size + 6)

    def set_color(self, color: str) -> None:
        self._color = QColor(color)
        self.update()

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF((self.width() - self._size) / 2, (self.height() - self._size) / 2, self._size, self._size)
        glow = QColor(self._color)
        glow.setAlpha(50)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(glow)
        p.drawEllipse(r.adjusted(-3, -3, 3, 3))
        p.setBrush(self._color)
        p.drawEllipse(r)


class NavItem(QAbstractButton):
    def __init__(self, title: str, subtitle: str, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self._title = title
        self._subtitle = subtitle
        self._hover = False
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedHeight(58)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def enterEvent(self, event) -> None:
        self._hover = True
        self.update()

    def leaveEvent(self, event) -> None:
        self._hover = False
        self.update()

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(10, 3, self.width() - 18, self.height() - 6)
        checked = self.isChecked()
        if checked:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(45, 212, 191, 20))
            p.drawRoundedRect(r, 10, 10)
            p.setBrush(QColor(theme.ACCENT))
            p.drawRoundedRect(QRectF(1, 14, 3, self.height() - 28), 1.5, 1.5)
        elif self._hover:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(255, 255, 255, 8))
            p.drawRoundedRect(r, 10, 10)

        title_font = QFont("Microsoft YaHei UI", 10)
        title_font.setWeight(QFont.Weight.DemiBold if checked else QFont.Weight.Normal)
        p.setFont(title_font)
        p.setPen(QColor(theme.ACCENT if checked else theme.TEXT))
        p.drawText(QRectF(24, 10, self.width() - 40, 22), Qt.AlignmentFlag.AlignVCenter, self._title)

        sub_font = QFont("Segoe UI", 6)
        sub_font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 1.8)
        p.setFont(sub_font)
        p.setPen(QColor(theme.ACCENT if checked else theme.MUTED2))
        p.drawText(QRectF(24, 31, self.width() - 40, 16), Qt.AlignmentFlag.AlignVCenter, self._subtitle)


class ToggleSwitch(QAbstractButton):
    def __init__(self, parent: Optional[QWidget] = None, checked: bool = False):
        super().__init__(parent)
        self.setCheckable(True)
        self.setChecked(checked)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedSize(46, 26)
        self._pos = 1.0 if checked else 0.0
        self._anim = QPropertyAnimation(self, b"knob", self)
        self._anim.setDuration(160)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.toggled.connect(self._animate)

    def _animate(self, checked: bool) -> None:
        self._anim.stop()
        self._anim.setStartValue(self._pos)
        self._anim.setEndValue(1.0 if checked else 0.0)
        self._anim.start()

    def get_knob(self) -> float:
        return self._pos

    def set_knob(self, value: float) -> None:
        self._pos = value
        self.update()

    knob = Property(float, get_knob, set_knob)

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(0.5, 0.5, self.width() - 1, self.height() - 1)
        off = QColor("#223246")
        on = QColor(theme.ACCENT)
        t = self._pos
        track = QColor(
            int(off.red() + (on.red() - off.red()) * t),
            int(off.green() + (on.green() - off.green()) * t),
            int(off.blue() + (on.blue() - off.blue()) * t),
        )
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(track)
        p.drawRoundedRect(rect, 13, 13)
        if 0 < t < 1:
            p.setBrush(QColor(45, 212, 191, 40))
            p.drawRoundedRect(rect.adjusted(-2, -2, 2, 2), 15, 15)
        d = 18
        x = 4 + (self.width() - d - 8) * t
        knob_color = QColor("#ffffff") if self._pos > 0.6 else QColor("#b5c5d6")
        p.setBrush(knob_color)
        p.drawEllipse(QRectF(x, 4, d, d))


class StatusOrb(QWidget):
    clicked = Signal()

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setFixedSize(180, 180)
        self._running = False
        self._busy = False
        self._hover = False
        self._paused = False
        self._phase = 0.0
        self._timer = QTimer(self)
        self._timer.setInterval(33)
        self._timer.timeout.connect(self._tick)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)

    def set_running(self, running: bool) -> None:
        self._running = running
        self._update_timer()
        self.update()

    def set_busy(self, busy: bool) -> None:
        self._busy = busy
        self._update_timer()
        self.update()

    def set_paused(self, paused: bool) -> None:
        """Stop repainting while the window is hidden (saves CPU/GPU)."""
        self._paused = paused
        self._update_timer()

    def _update_timer(self) -> None:
        if (self._running or self._busy) and not self._paused:
            self._timer.start()
        else:
            self._timer.stop()

    def _tick(self) -> None:
        self._phase = (self._phase + 5.0) % 360.0
        self.update()

    def enterEvent(self, event) -> None:
        self._hover = True
        self.update()

    def leaveEvent(self, event) -> None:
        self._hover = False
        self.update()

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and not self._busy:
            self.clicked.emit()

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        cx, cy = w / 2, h / 2
        radius = min(w, h) / 2 - 12
        accent = QColor(theme.ACCENT if self._running else "#3a5065")
        if self._busy:
            accent = QColor(theme.ACCENT2)

        # outer glow
        if self._running or self._busy:
            glow = QRadialGradient(cx, cy, radius + 18)
            c = QColor(accent)
            c.setAlpha(70 if self._running else 45)
            glow.setColorAt(0.55, c)
            c2 = QColor(accent)
            c2.setAlpha(0)
            glow.setColorAt(1.0, c2)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(glow)
            p.drawEllipse(QRectF(cx - radius - 18, cy - radius - 18, (radius + 18) * 2, (radius + 18) * 2))

        # inner disc
        disc = QRadialGradient(cx, cy - radius * 0.4, radius)
        disc.setColorAt(0.0, QColor("#14232f"))
        disc.setColorAt(0.7, QColor("#0c151e"))
        disc.setColorAt(1.0, QColor("#091016"))
        p.setBrush(disc)
        border = QColor(accent)
        border.setAlpha(140 if (self._running or self._hover) else 70)
        p.setPen(QPen(border, 1.4))
        p.drawEllipse(QRectF(cx - radius, cy - radius, radius * 2, radius * 2))

        # rotating accent arc
        if self._running or self._busy:
            pen = QPen(QColor(accent), 3.0)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            p.setPen(pen)
            p.setBrush(Qt.BrushStyle.NoBrush)
            rect = QRectF(cx - radius + 1, cy - radius + 1, (radius - 1) * 2, (radius - 1) * 2)
            p.drawArc(rect, int(self._phase * 16), int(110 * 16))

        # Wi-Fi glyph
        dot_y = cy + 42
        glyph = QColor(theme.ACCENT if self._running else "#40566c")
        if self._busy:
            glyph = QColor(theme.ACCENT2)
        pen = QPen(glyph, 5.0)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        for r in (26, 46, 66):
            rect = QRectF(cx - r, dot_y - r, 2 * r, 2 * r)
            p.drawArc(rect, 42 * 16, 96 * 16)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(glyph)
        p.drawEllipse(QRectF(cx - 4.5, dot_y - 4.5, 9, 9))


class FadeStack(QStackedWidget):
    def fade_to(self, index: int) -> None:
        if index == self.currentIndex():
            return
        self.setCurrentIndex(index)
        page = self.currentWidget()
        if page is None:
            return
        effect = QGraphicsOpacityEffect(page)
        page.setGraphicsEffect(effect)
        anim = QPropertyAnimation(effect, b"opacity", self)
        anim.setDuration(170)
        anim.setStartValue(0.35)
        anim.setEndValue(1.0)
        anim.setEasingCurve(QEasingCurve.Type.OutCubic)

        def done() -> None:
            page.setGraphicsEffect(None)
            try:
                anim.deleteLater()
            except Exception:
                pass

        anim.finished.connect(done)
        anim.start()
        self._anim = anim


class CopyButton(QPushButton):
    copied = Signal()

    def __init__(self, text: str = "复制", parent: Optional[QWidget] = None):
        super().__init__(text, parent)
        self.setObjectName("IconButton")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedHeight(24)
        self.clicked.connect(self._on_click)
        self._reset = QTimer(self)
        self._reset.setSingleShot(True)
        self._reset.timeout.connect(lambda: self.setText(text))
        self._base = text

    def _on_click(self) -> None:
        self.copied.emit()
        self.setText("已复制 ✓")
        self._reset.start(1200)


class InfoRow(QWidget):
    """A muted label + value + optional copy button."""

    def __init__(self, label: str, value: str = "—", copyable: bool = True, mono: bool = True, parent: Optional[QWidget] = None):
        super().__init__(parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(10)
        self._label = QLabel(label)
        self._label.setObjectName("Muted")
        self._label.setFixedWidth(74)
        self._value = QLabel(value)
        self._value.setObjectName("Mono" if mono else "Value")
        self._value.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self._value.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        lay.addWidget(self._label)
        lay.addWidget(self._value, 1)
        self._copy: Optional[CopyButton] = None
        if copyable:
            self._copy = CopyButton()
            self._copy.setFixedWidth(52)
            self._copy.clicked.connect(self.copy)
            lay.addWidget(self._copy)

    def set_value(self, value: str) -> None:
        self._value.setText(value or "—")

    def value(self) -> str:
        return self._value.text()

    def copy(self) -> None:
        from PySide6.QtWidgets import QApplication

        QApplication.clipboard().setText(self._value.text())


class SecretRow(QWidget):
    def __init__(self, label: str = "密码", parent: Optional[QWidget] = None):
        super().__init__(parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(10)
        self._name = QLabel(label)
        self._name.setObjectName("Muted")
        self._name.setFixedWidth(74)
        self._value = QLabel("••••••••")
        self._value.setObjectName("Mono")
        self._value.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self._value.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self._toggle = QPushButton("显示")
        self._toggle.setObjectName("IconButton")
        self._toggle.setFixedWidth(48)
        self._toggle.clicked.connect(self._toggle_show)
        self._copy = CopyButton()
        self._copy.setFixedWidth(52)
        self._copy.clicked.connect(self.copy)
        lay.addWidget(self._name)
        lay.addWidget(self._value, 1)
        lay.addWidget(self._toggle)
        lay.addWidget(self._copy)
        self._secret = ""
        self._shown = False

    def set_secret(self, secret: str) -> None:
        self._secret = secret
        self._update()

    def _update(self) -> None:
        self._value.setText(self._secret if self._shown else "•" * max(8, min(16, len(self._secret))))

    def _toggle_show(self) -> None:
        self._shown = not self._shown
        self._toggle.setText("隐藏" if self._shown else "显示")
        self._update()

    def copy(self) -> None:
        from PySide6.QtWidgets import QApplication

        QApplication.clipboard().setText(self._secret)


class CheckRow(QWidget):
    def __init__(self, title: str, detail: str = "", parent: Optional[QWidget] = None):
        super().__init__(parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(12)
        self._icon = QLabel("?")
        self._icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._icon.setFixedSize(22, 22)
        self._title = QLabel(title)
        self._title.setObjectName("Value")
        self._detail = QLabel(detail)
        self._detail.setObjectName("Muted")
        self._detail.setWordWrap(True)
        text = QVBoxLayout()
        text.setContentsMargins(0, 0, 0, 0)
        text.setSpacing(2)
        text.addWidget(self._title)
        text.addWidget(self._detail)
        self._pill = Pill("检查中", "neutral")
        lay.addWidget(self._icon)
        lay.addLayout(text, 1)
        lay.addWidget(self._pill)
        self.set_state(None, "检查中", detail)

    def set_state(self, ok: Optional[bool], pill_text: str, detail: Optional[str] = None) -> None:
        if ok is True:
            bg, fg, border = "rgba(52,211,153,0.12)", "#6ee7b7", "rgba(52,211,153,0.30)"
            self._icon.setText("✓")
            kind = "ok"
        elif ok is False:
            bg, fg, border = "rgba(251,113,133,0.12)", "#fda4b8", "rgba(251,113,133,0.30)"
            self._icon.setText("!")
            kind = "error"
        else:
            bg, fg, border = "rgba(148,163,184,0.10)", "#94a3b8", "rgba(148,163,184,0.25)"
            self._icon.setText("…")
            kind = "neutral"
        self._icon.setStyleSheet(
            f"QLabel {{ background: {bg}; color: {fg}; border: 1px solid {border};"
            f" border-radius: 11px; font-weight: 700; font-size: 12px; }}"
        )
        self._pill.set_kind(kind, pill_text)
        if detail is not None:
            self._detail.setText(detail)


class Toast(QLabel):
    """Small transient message anchored to a parent widget."""

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setStyleSheet(
            "QLabel { background: #132330; color: #dff7f2; border: 1px solid #2b4a52;"
            " border-radius: 10px; padding: 8px 18px; font-size: 12px; }"
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.hide()
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.hide)
        self._effect = QGraphicsOpacityEffect(self)
        self.setGraphicsEffect(self._effect)

    def show_message(self, text: str, ms: int = 1800) -> None:
        self.setText(text)
        self.adjustSize()
        parent = self.parentWidget()
        if parent:
            x = (parent.width() - self.width()) // 2
            y = parent.height() - self.height() - 30
            self.move(QPoint(x, y))
        self.show()
        self.raise_()
        self._effect.setOpacity(1.0)
        self._timer.start(ms)
