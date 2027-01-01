"""Pages shown in the LANLink main window."""
from __future__ import annotations

import io
import time
from typing import Optional

from PySide6.QtCore import QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView,
    QButtonGroup,
    QComboBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QTableWidget,
    QTableWidgetItem,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from ..config import (
    APP_AUTHOR,
    APP_EMAIL,
    APP_VERSION,
    PROJECT_URL,
    Config,
    generate_password,
    validate_password,
    validate_ssid,
)
from ..access import MODE_LABELS, MODE_OPEN, MODE_WHITELIST
from ..native import AdapterInfo, ScanHost, WlanInterface
from . import theme
from .widgets import (
    Card,
    CheckRow,
    CopyButton,
    Dot,
    HLine,
    InfoRow,
    Pill,
    SecretRow,
    StatusOrb,
    ToggleSwitch,
)


def _scroll(inner: QWidget) -> QScrollArea:
    sa = QScrollArea()
    sa.setWidgetResizable(True)
    sa.setFrameShape(QFrame.Shape.NoFrame)
    sa.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    sa.setWidget(inner)
    return sa


def _title_row(title: str, hint: str = "") -> QWidget:
    w = QWidget()
    lay = QHBoxLayout(w)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(10)
    t = QLabel(title)
    t.setObjectName("CardTitle")
    lay.addWidget(t)
    if hint:
        h = QLabel(hint)
        h.setObjectName("CardHint")
        lay.addWidget(h)
    lay.addStretch(1)
    return w


class Stat(QWidget):
    def __init__(self, label: str, parent: Optional[QWidget] = None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(3)
        self._label = QLabel(label)
        self._label.setObjectName("Tiny")
        self._value = QLabel("—")
        self._value.setObjectName("Value")
        lay.addWidget(self._label)
        lay.addWidget(self._value)

    def set_value(self, text: str) -> None:
        self._value.setText(text or "—")


class SwitchRow(QWidget):
    def __init__(self, title: str, detail: str, checked: bool = False, parent: Optional[QWidget] = None):
        super().__init__(parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 2, 0, 2)
        lay.setSpacing(16)
        text = QVBoxLayout()
        text.setSpacing(3)
        t = QLabel(title)
        t.setObjectName("Value")
        d = QLabel(detail)
        d.setObjectName("Muted")
        d.setWordWrap(True)
        text.addWidget(t)
        text.addWidget(d)
        lay.addLayout(text, 1)
        self.switch = ToggleSwitch(checked=checked)
        lay.addWidget(self.switch, 0, Qt.AlignmentFlag.AlignVCenter)

    def value(self) -> bool:
        return self.switch.isChecked()

    def set_value(self, value: bool) -> None:
        self.switch.setChecked(value)


# ===========================================================================
class DashboardPage(QWidget):
    start_requested = Signal()
    stop_requested = Signal()
    refresh_requested = Signal()
    adapter_changed = Signal(str)
    copy_requested = Signal()
    settings_requested = Signal()
    recheck_requested = Signal()

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self._runtime = None
        self._loading = False
        self._adapters: list[AdapterInfo] = []
        self._wlan: dict[str, WlanInterface] = {}

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        inner = QWidget()
        body = QHBoxLayout(inner)
        body.setContentsMargins(0, 0, 6, 12)
        body.setSpacing(18)
        left = QVBoxLayout()
        left.setSpacing(16)
        right = QVBoxLayout()
        right.setSpacing(16)

        # ---- Hero -------------------------------------------------------
        self.hero = Card(object_name="Hero")
        h = QHBoxLayout(self.hero)
        h.setContentsMargins(24, 20, 26, 20)
        h.setSpacing(24)
        self.orb = StatusOrb()
        self.orb.clicked.connect(self._on_orb)
        h.addWidget(self.orb, 0, Qt.AlignmentFlag.AlignVCenter)

        hv = QVBoxLayout()
        hv.setSpacing(7)
        pill_row = QHBoxLayout()
        pill_row.setSpacing(8)
        self.status_pill = Pill("已停止", "neutral")
        self.iso_pill = Pill("纯局域网", "accent")
        pill_row.addWidget(self.status_pill)
        pill_row.addWidget(self.iso_pill)
        pill_row.addStretch(1)
        hv.addLayout(pill_row)

        self.hero_title = QLabel("准备就绪")
        self.hero_title.setObjectName("Huge")
        hv.addWidget(self.hero_title)
        self.hero_sub = QLabel("启动一个没有互联网的 Wi-Fi 局域网，和朋友直接联机。")
        self.hero_sub.setObjectName("Muted")
        self.hero_sub.setWordWrap(True)
        hv.addWidget(self.hero_sub)

        stats = QGridLayout()
        stats.setHorizontalSpacing(24)
        stats.setVerticalSpacing(8)
        self.st_ssid = Stat("网络名称")
        self.st_ip = Stat("本机地址")
        self.st_clients = Stat("在线设备")
        self.st_uptime = Stat("运行时间")
        stats.addWidget(self.st_ssid, 0, 0)
        stats.addWidget(self.st_ip, 0, 1)
        stats.addWidget(self.st_clients, 1, 0)
        stats.addWidget(self.st_uptime, 1, 1)
        stats.setColumnStretch(0, 1)
        stats.setColumnStretch(1, 1)
        hv.addLayout(stats)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(10)
        self.main_btn = QPushButton("启动局域网")
        self.main_btn.setObjectName("Primary")
        self.main_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.main_btn.setMinimumWidth(150)
        self.main_btn.clicked.connect(self._on_main)
        self.copy_btn = QPushButton("复制连接信息")
        self.copy_btn.setObjectName("Ghost")
        self.copy_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.copy_btn.clicked.connect(self.copy_requested)
        btn_row.addWidget(self.main_btn)
        btn_row.addWidget(self.copy_btn)
        btn_row.addStretch(1)
        hv.addLayout(btn_row)
        h.addLayout(hv, 1)

        left.addWidget(self.hero)

        # ---- Adapter ----------------------------------------------------
        adapter_card = Card()
        av = QVBoxLayout(adapter_card)
        av.setContentsMargins(22, 18, 22, 18)
        av.setSpacing(10)
        top = _title_row("无线网卡", "Wi-Fi Direct 宿主")
        self.refresh_btn = QPushButton("刷新")
        self.refresh_btn.setObjectName("IconButton")
        self.refresh_btn.clicked.connect(self.refresh_requested)
        top.layout().addWidget(self.refresh_btn)
        av.addWidget(top)
        self.adapter_combo = QComboBox()
        self.adapter_combo.setMinimumHeight(38)
        self.adapter_combo.currentIndexChanged.connect(self._combo_changed)
        av.addWidget(self.adapter_combo)
        self.adapter_detail = QLabel("正在检测无线网卡…")
        self.adapter_detail.setObjectName("Muted")
        self.adapter_detail.setWordWrap(True)
        av.addWidget(self.adapter_detail)
        self.adapter_note = QLabel("")
        self.adapter_note.setObjectName("Tiny")
        self.adapter_note.setWordWrap(True)
        av.addWidget(self.adapter_note)
        left.addWidget(adapter_card)

        # ---- Isolation checks ------------------------------------------
        check_card = Card()
        cv = QVBoxLayout(check_card)
        cv.setContentsMargins(22, 18, 22, 16)
        cv.setSpacing(12)
        top = _title_row("运行保障", "隔离检查与性能优化")
        self.recheck = QPushButton("重新检测")
        self.recheck.setObjectName("IconButton")
        self.recheck.clicked.connect(self.recheck_requested)
        top.layout().addWidget(self.recheck)
        cv.addWidget(top)
        self.chk_forward = CheckRow("IPv4 转发", "禁用后客户端无法把本机当作网关")
        self.chk_ics = CheckRow("Internet 连接共享", "确保没有把网络连接共享给热点")
        self.chk_fw = CheckRow("热点入站规则", "只允许热点子网访问本机")
        self.chk_perf = CheckRow("网络性能优化", "关闭网卡省电 · 高性能电源 · TCP 调优")
        self.chk_admin = CheckRow("管理员权限", "配置防火墙与网卡需要")
        for row in (self.chk_forward, self.chk_ics, self.chk_fw, self.chk_perf, self.chk_admin):
            cv.addWidget(row)
        left.addWidget(check_card)
        left.addStretch(1)

        # ---- QR ---------------------------------------------------------
        qr_card = Card()
        qv = QVBoxLayout(qr_card)
        qv.setContentsMargins(22, 18, 22, 18)
        qv.setSpacing(12)
        qv.addWidget(_title_row("扫码加入", "Wi-Fi 二维码"))
        self.qr_holder = QLabel()
        self.qr_holder.setFixedSize(206, 206)
        self.qr_holder.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.qr_holder.setStyleSheet(
            "QLabel { background: #0b131c; border: 1px dashed #2a3d52; border-radius: 14px;"
            " color: #5d7085; font-size: 12px; }"
        )
        self.qr_holder.setText("启动后生成\n连接二维码")
        qrow = QHBoxLayout()
        qrow.addStretch(1)
        qrow.addWidget(self.qr_holder)
        qrow.addStretch(1)
        qv.addLayout(qrow)
        qhint = QLabel("手机相机扫码即可加入（Android / iOS）")
        qhint.setObjectName("Tiny")
        qhint.setWordWrap(True)
        qhint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        qv.addWidget(qhint)
        right.addWidget(qr_card)

        # ---- Connection info -------------------------------------------
        info_card = Card()
        iv = QVBoxLayout(info_card)
        iv.setContentsMargins(22, 18, 22, 16)
        iv.setSpacing(12)
        top = _title_row("连接信息")
        edit = QPushButton("编辑")
        edit.setObjectName("IconButton")
        edit.clicked.connect(self.settings_requested)
        top.layout().addWidget(edit)
        iv.addWidget(top)
        self.row_ssid = InfoRow("网络名称")
        self.row_pwd = SecretRow("密码")
        self.row_ip = InfoRow("本机地址")
        self.row_clients = InfoRow("在线设备", "0", copyable=False)
        iv.addWidget(self.row_ssid)
        iv.addWidget(self.row_pwd)
        iv.addWidget(self.row_ip)
        iv.addWidget(self.row_clients)
        right.addWidget(info_card)

        # ---- Hint -------------------------------------------------------
        tip = Card(object_name="CardSoft")
        tv = QVBoxLayout(tip)
        tv.setContentsMargins(18, 15, 18, 15)
        tv.setSpacing(6)
        t = QLabel("局域网联机提示")
        t.setObjectName("Value")
        d = QLabel("让朋友连接上方 Wi-Fi，在游戏中选择「局域网 / LAN」模式即可。此网络没有互联网访问，也无法通过本机上网。")
        d.setObjectName("Muted")
        d.setWordWrap(True)
        tv.addWidget(t)
        tv.addWidget(d)
        right.addWidget(tip)
        right.addStretch(1)

        body.addLayout(left, 3)
        body.addLayout(right, 2)
        root.addWidget(_scroll(inner))

    # ------------------------------------------------------------------
    def _on_main(self) -> None:
        if self._runtime is None:
            self.start_requested.emit()
        else:
            self.stop_requested.emit()

    def _on_orb(self) -> None:
        if not self.main_btn.isEnabled():
            return
        self._on_main()

    def _combo_changed(self, index: int) -> None:
        if self._loading or index < 0:
            return
        guid = self.adapter_combo.itemData(index) or ""
        self.adapter_changed.emit(str(guid))
        self._show_detail(str(guid))

    def _show_detail(self, guid: str) -> None:
        ad = next((a for a in self._adapters if a.guid == guid), None)
        if ad is None:
            self.adapter_detail.setText("未选择网卡")
            return
        w = self._wlan.get(ad.guid)
        parts = [f"#{ad.if_index}", ad.status_text, f"MAC {ad.mac or '—'}"]
        if ad.ipv4:
            parts.append(f"IP {', '.join(ad.ipv4)}")
        if w and w.ssid:
            parts.append(f"已连接「{w.ssid}」")
            if w.channel:
                parts.append(f"{w.channel} 信道")
            if w.signal:
                parts.append(f"信号 {w.signal}%")
        self.adapter_detail.setText("  ·  ".join(parts))
        self.adapter_combo.setToolTip(f"{ad.name}\n{ad.description}\n{ad.guid}")

    def set_adapters(self, adapters: list[AdapterInfo], wlan: dict[str, WlanInterface], selected_guid: str) -> None:
        self._adapters = adapters
        self._wlan = wlan
        self._loading = True
        self.adapter_combo.clear()
        for a in adapters:
            w = wlan.get(a.guid)
            extra = ""
            if w and w.ssid:
                extra = f" · 已连接 {w.ssid}"
            elif a.is_up:
                extra = " · 已启用"
            else:
                extra = f" · {a.status_text}"
            self.adapter_combo.addItem(f"{a.name} — {a.description}{extra}", a.guid)
        if not adapters:
            self.adapter_combo.addItem("未发现可用的无线网卡", "")
            self.adapter_combo.setEnabled(False)
            self.adapter_detail.setText("请确认 Wi-Fi 硬件已启用，并安装了支持 Wi-Fi Direct 的驱动。")
            self.adapter_note.setText("")
        else:
            self.adapter_combo.setEnabled(self._runtime is None)
            idx = next((i for i, a in enumerate(adapters) if a.guid == selected_guid), 0)
            self.adapter_combo.setCurrentIndex(idx)
            self._show_detail(adapters[idx].guid if adapters else "")
            if len(adapters) > 1:
                self.adapter_note.setText(
                    "检测到多块无线网卡：启动热点时会临时停用未选中的网卡，停止后自动恢复。"
                )
            else:
                self.adapter_note.setText("仅检测到 1 块可用无线网卡。")
        self._loading = False
        self.main_btn.setEnabled(bool(adapters))

    def selected_guid(self) -> str:
        return str(self.adapter_combo.currentData() or "")

    def set_selected_guid(self, guid: str) -> None:
        for i in range(self.adapter_combo.count()):
            if str(self.adapter_combo.itemData(i) or "") == guid:
                self.adapter_combo.blockSignals(True)
                self.adapter_combo.setCurrentIndex(i)
                self.adapter_combo.blockSignals(False)
                self._show_detail(guid)
                return

    def set_running(self, runtime, uptime: str = "00:00:00", clients: int = 0) -> None:
        self._runtime = runtime
        if runtime is None:
            self.hero.setObjectName("Hero")
            self.hero.setStyleSheet("")
            self.hero.style().unpolish(self.hero)
            self.hero.style().polish(self.hero)
            self.orb.set_running(False)
            self.status_pill.set_kind("neutral", "已停止")
            self.hero_title.setText("准备就绪")
            self.hero_sub.setText("启动一个没有互联网的 Wi-Fi 局域网，和朋友直接联机。")
            self.main_btn.setText("启动局域网")
            self.main_btn.setObjectName("Primary")
            self.main_btn.setEnabled(bool(self._adapters))
            self.copy_btn.setEnabled(False)
            self.st_ssid.set_value("—")
            self.st_ip.set_value("—")
            self.st_clients.set_value("0")
            self.st_uptime.set_value("—")
            self.row_ssid.set_value("—")
            self.row_pwd.set_secret("")
            self.row_ip.set_value("—")
            self.row_clients.set_value("0")
            self.adapter_combo.setEnabled(bool(self._adapters))
            self.refresh_btn.setEnabled(True)
            self.qr_holder.setPixmap(QPixmap())
            self.set_qr(None)
            self.main_btn.style().unpolish(self.main_btn)
            self.main_btn.style().polish(self.main_btn)
        else:
            self.hero.setObjectName("HeroRunning")
            self.hero.style().unpolish(self.hero)
            self.hero.style().polish(self.hero)
            self.orb.set_running(True)
            self.status_pill.set_kind("ok", "运行中")
            self.hero_title.setText("局域网已开启")
            self.hero_sub.setText("朋友可以连接此 Wi-Fi 进行局域网联机。该热点不提供互联网访问。")
            self.main_btn.setText("停止热点")
            self.main_btn.setObjectName("Danger")
            self.main_btn.setEnabled(True)
            self.copy_btn.setEnabled(True)
            self.st_ssid.set_value(runtime.ssid)
            self.st_ip.set_value(runtime.ip)
            self.st_clients.set_value(str(clients))
            self.st_uptime.set_value(uptime)
            self.row_ssid.set_value(runtime.ssid)
            self.row_pwd.set_secret(runtime.password)
            self.row_ip.set_value(runtime.ip)
            self.row_clients.set_value(str(clients))
            self.adapter_combo.setEnabled(False)
            self.refresh_btn.setEnabled(False)
            self.main_btn.style().unpolish(self.main_btn)
            self.main_btn.style().polish(self.main_btn)

    def set_busy(self, busy: bool, text: str = "正在启动…") -> None:
        self.orb.set_busy(busy)
        self.main_btn.setEnabled(not busy)
        self.adapter_combo.setEnabled(not busy and self._runtime is None)
        self.refresh_btn.setEnabled(not busy and self._runtime is None)
        self.copy_btn.setEnabled(not busy and self._runtime is not None)
        if busy:
            self.status_pill.set_kind("blue", text.replace("…", "").replace("...", "") or "处理中")
            self.main_btn.setText(text)
        else:
            self.main_btn.setText("停止热点" if self._runtime else "启动局域网")
            if self._runtime:
                self.status_pill.set_kind("ok", "运行中")
            else:
                self.status_pill.set_kind("neutral", "已停止")
            self.adapter_combo.setEnabled(self._runtime is None)
            self.refresh_btn.setEnabled(self._runtime is None)

    def set_uptime(self, uptime: str) -> None:
        self.st_uptime.set_value(uptime)

    def set_clients(self, count: int) -> None:
        self.st_clients.set_value(str(count))
        self.row_clients.set_value(str(count))

    def set_qr(self, pixmap: Optional[QPixmap]) -> None:
        if pixmap is None:
            self.qr_holder.setPixmap(QPixmap())
            self.qr_holder.setStyleSheet(
                "QLabel { background: #0b131c; border: 1px dashed #2a3d52; border-radius: 14px;"
                " color: #5d7085; font-size: 12px; }"
            )
            self.qr_holder.setText("启动后生成\n连接二维码")
        else:
            self.qr_holder.setStyleSheet("QLabel { background: #ffffff; border-radius: 14px; }")
            self.qr_holder.setText("")
            self.qr_holder.setPixmap(pixmap)

    def set_checks(
        self,
        forwarding: Optional[bool],
        ics_shared: Optional[bool],
        firewall: bool,
        admin: bool,
        idle: bool = False,
        perf: Optional[tuple] = None,
    ) -> None:
        if idle:
            self.chk_forward.set_state(None, "未运行", "启动热点后检查")
            self.chk_ics.set_state(None, "未运行", "启动热点后检查")
            self.chk_fw.set_state(None, "未运行", "启动热点后检查")
            self.chk_perf.set_state(None, "未运行", "启动热点后自动优化网络延迟")
            self.chk_admin.set_state(bool(admin), "管理员" if admin else "受限", "可配置防火墙与网卡" if admin else "请以管理员身份运行")
            return
        if perf is None:
            self.chk_perf.set_state(None, "未启用", "可在设置中开启网络性能优化")
        else:
            ok, text, detail = perf
            self.chk_perf.set_state(ok, text, detail)
        if forwarding is None:
            self.chk_forward.set_state(None, "未知", "未运行或无法读取接口状态")
        elif forwarding:
            self.chk_forward.set_state(False, "未禁用", "IPv4 转发已开启，客户端可能可以上网")
        else:
            self.chk_forward.set_state(True, "已禁用", "客户端无法把本机当作上网网关")

        if ics_shared is None:
            self.chk_ics.set_state(None, "未知", "无法读取 ICS 状态")
        elif ics_shared:
            self.chk_ics.set_state(False, "共享中", "检测到 Internet 连接共享")
        else:
            self.chk_ics.set_state(True, "已关闭", "Internet 连接共享未启用")

        self.chk_fw.set_state(bool(firewall), "已生效" if firewall else "未生效", "仅热点子网可访问本机" if firewall else "未检测到 LANLink 入站规则")
        self.chk_admin.set_state(bool(admin), "管理员" if admin else "受限", "可配置防火墙与网卡" if admin else "请以管理员身份运行")


# ===========================================================================
class DevicesPage(QWidget):
    scan_requested = Signal()
    auto_changed = Signal(bool)

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self._running = False
        self._ssid = ""
        self._hosts: list[ScanHost] = []
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 6, 12)
        root.setSpacing(16)

        bar = Card()
        bh = QHBoxLayout(bar)
        bh.setContentsMargins(20, 14, 20, 14)
        bh.setSpacing(12)
        self.count_pill = Pill("0 台设备", "neutral")
        self.scan_btn = QPushButton("扫描设备")
        self.scan_btn.setObjectName("Primary")
        self.scan_btn.setMinimumWidth(120)
        self.scan_btn.clicked.connect(self.scan_requested)
        self.auto_switch = ToggleSwitch(checked=True)
        self.auto_switch.toggled.connect(self.auto_changed)
        auto_label = QLabel("自动刷新")
        auto_label.setObjectName("Muted")
        self.last_scan = QLabel("尚未扫描")
        self.last_scan.setObjectName("Tiny")
        bh.addWidget(self.count_pill)
        bh.addWidget(self.last_scan)
        bh.addStretch(1)
        bh.addWidget(auto_label)
        bh.addWidget(self.auto_switch)
        bh.addWidget(self.scan_btn)
        root.addWidget(bar)

        table_card = Card()
        tv = QVBoxLayout(table_card)
        tv.setContentsMargins(18, 12, 18, 14)
        tv.setSpacing(4)
        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["状态", "IP 地址", "设备名称", "MAC 地址", "延迟"])
        self.table.verticalHeader().setVisible(False)
        self.table.setShowGrid(False)
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.table.horizontalHeader().setStretchLastSection(False)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Fixed)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.Fixed)
        self.table.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeMode.Fixed)
        self.table.setColumnWidth(0, 78)
        self.table.setColumnWidth(1, 150)
        self.table.setColumnWidth(3, 170)
        self.table.setColumnWidth(4, 86)
        self.table.verticalHeader().setDefaultSectionSize(46)
        tv.addWidget(self.table, 1)
        self.empty = QWidget()
        ev = QVBoxLayout(self.empty)
        ev.setContentsMargins(24, 24, 24, 24)
        ev.setSpacing(10)
        ev.addStretch(1)
        self.empty_icon = QLabel()
        self.empty_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        from ..config import resource_path

        pm = QPixmap(str(resource_path("assets/logo.png")))
        if not pm.isNull():
            self.empty_icon.setPixmap(
                pm.scaled(64, 64, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
            )
        ev.addWidget(self.empty_icon)
        self.empty_title = QLabel("等待朋友加入")
        self.empty_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty_title.setStyleSheet("color: #dbe7f3; font-size: 18px; font-weight: 600;")
        ev.addWidget(self.empty_title)
        self.empty_text = QLabel("启动局域网后，朋友连接 Wi-Fi 即可出现在这里")
        self.empty_text.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty_text.setWordWrap(True)
        self.empty_text.setStyleSheet("color: #7f92a8; font-size: 13px;")
        ev.addWidget(self.empty_text)
        steps = QLabel("① 连接 Wi-Fi     ② 打开游戏     ③ 选择「局域网 / LAN」")
        steps.setAlignment(Qt.AlignmentFlag.AlignCenter)
        steps.setStyleSheet("color: #5d7085; font-size: 12px; padding-top: 6px;")
        ev.addWidget(steps)
        ev.addStretch(1)
        tv.addWidget(self.empty, 1)
        self.table.hide()
        root.addWidget(table_card, 1)

        note = QLabel(
            "提示：部分设备会禁用 ICMP 或 NetBIOS，可能无法被发现，但不影响实际联机。"
        )
        note.setObjectName("Tiny")
        root.addWidget(note)

    def set_running(self, running: bool, ssid: str = "") -> None:
        self._running = running
        self._ssid = ssid
        self.scan_btn.setEnabled(running)
        if not running:
            self.last_scan.setText("热点未启动")

    def set_auto(self, value: bool) -> None:
        self.auto_switch.blockSignals(True)
        self.auto_switch.setChecked(value)
        self.auto_switch.blockSignals(False)

    def auto_enabled(self) -> bool:
        return self.auto_switch.isChecked()

    def set_hosts(self, hosts: list[ScanHost], elapsed: float, when: str) -> None:
        self._hosts = hosts
        self.count_pill.set_kind("accent" if hosts else "neutral", f"{len(hosts)} 台设备")
        self.last_scan.setText(f"上次扫描 {when} · {elapsed * 1000:.0f} ms")
        self.table.setRowCount(len(hosts))
        for r, h in enumerate(hosts):
            status = QTableWidgetItem("● 在线")
            status.setForeground(QColor(theme.OK))
            name = QTableWidgetItem(h.name or "—")
            if h.name:
                name.setForeground(QColor(theme.TEXT))
            else:
                name.setForeground(QColor(theme.MUTED2))
            mac = QTableWidgetItem(h.mac or "—")
            mac.setForeground(QColor(theme.TEXT2))
            rtt = QTableWidgetItem(f"{h.rtt_ms:.0f} ms" if h.rtt_ms else "—")
            rtt.setForeground(QColor(theme.MUTED))
            ip = QTableWidgetItem(h.ip)
            ip.setForeground(QColor(theme.ACCENT))
            f = ip.font()
            f.setFamily("Cascadia Mono")
            f.setPointSize(9)
            for item in (status, ip, name, mac, rtt):
                item.setFont(f)
            self.table.setItem(r, 0, status)
            self.table.setItem(r, 1, ip)
            self.table.setItem(r, 2, name)
            self.table.setItem(r, 3, mac)
            self.table.setItem(r, 4, rtt)
        if hosts:
            self.table.show()
            self.empty.hide()
        else:
            self.table.hide()
            self.empty.show()
            if self._running:
                self.empty_title.setText("等待朋友加入")
                self.empty_text.setText(
                    f"让朋友连接「{self._ssid}」，然后点击「扫描设备」\n暂未发现设备，稍后会自动刷新"
                )
            else:
                self.empty_title.setText("热点未启动")
                self.empty_text.setText("启动局域网后，朋友连接 Wi-Fi 即可出现在这里")

    def count(self) -> int:
        return len(self._hosts)


# ===========================================================================
class SettingsPage(QWidget):
    save_requested = Signal()
    open_config = Signal()
    open_logs = Signal()

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 6, 12)
        inner = QWidget()
        lay = QVBoxLayout(inner)
        lay.setContentsMargins(0, 0, 0, 12)
        lay.setSpacing(16)
        lay.setAlignment(Qt.AlignmentFlag.AlignTop)

        # network card
        c1 = Card()
        v1 = QVBoxLayout(c1)
        v1.setContentsMargins(22, 18, 22, 20)
        v1.setSpacing(12)
        v1.addWidget(_title_row("网络名称与密码", "修改后将在下次启动生效"))
        form = QGridLayout()
        form.setHorizontalSpacing(14)
        form.setVerticalSpacing(10)
        l1 = QLabel("网络名称 (SSID)")
        l1.setObjectName("Muted")
        self.ssid = QLineEdit()
        self.ssid.setPlaceholderText("例如 LANLINK-A1B2")
        self.ssid.setMaxLength(32)
        l2 = QLabel("密码")
        l2.setObjectName("Muted")
        self.pwd = QLineEdit()
        self.pwd.setPlaceholderText("8–63 位 ASCII 字符")
        self.pwd.setEchoMode(QLineEdit.EchoMode.Password)
        self.pwd.setMaxLength(63)
        self.show_pwd = QPushButton("显示")
        self.show_pwd.setObjectName("IconButton")
        self.show_pwd.setCheckable(True)
        self.show_pwd.toggled.connect(self._toggle_pwd)
        self.gen_pwd = QPushButton("随机生成")
        self.gen_pwd.setObjectName("Ghost")
        self.gen_pwd.clicked.connect(self._gen)
        rowp = QHBoxLayout()
        rowp.setSpacing(8)
        rowp.addWidget(self.pwd, 1)
        rowp.addWidget(self.show_pwd)
        rowp.addWidget(self.gen_pwd)
        form.addWidget(l1, 0, 0)
        form.addWidget(self.ssid, 0, 1)
        form.addWidget(l2, 1, 0)
        form.addLayout(rowp, 1, 1)
        form.setColumnStretch(1, 1)
        v1.addLayout(form)
        self.err = QLabel("")
        self.err.setObjectName("ErrText")
        self.err.setVisible(False)
        v1.addWidget(self.err)
        lay.addWidget(c1)

        # options
        c2 = Card()
        v2 = QVBoxLayout(c2)
        v2.setContentsMargins(22, 18, 22, 18)
        v2.setSpacing(12)
        v2.addWidget(_title_row("运行选项", "在启动热点时生效"))
        self.sw_exclusive = SwitchRow("独占无线网卡", "多块无线网卡时，临时停用未选中的网卡，确保热点绑定到所选网卡。", True)
        self.sw_forward = SwitchRow("禁用 IPv4 转发", "阻止客户端把本机当作上网网关（推荐）。", True)
        self.sw_ics = SwitchRow("关闭 Internet 连接共享", "若检测到 ICS 已开启，自动关闭共享。", True)
        self.sw_fw = SwitchRow("开放热点子网入站", "仅为热点子网创建入站规则，适合局域网联机。", True)
        self.sw_scan = SwitchRow("自动扫描设备", "在设备页中定时刷新在线设备。", True)
        self.sw_tray = SwitchRow("关闭窗口时最小化到托盘", "保留热点在后台运行。", True)
        self.sw_private = SwitchRow("尝试设为专用网络（高级）", "部分系统无法识别 Wi-Fi Direct 网络，通常无需开启；开启后启动会变慢。", False)
        for w in (self.sw_exclusive, self.sw_forward, self.sw_ics, self.sw_fw, self.sw_scan, self.sw_tray, self.sw_private):
            v2.addWidget(w)
            v2.addWidget(HLine())
        lay.addWidget(c2)

        # performance / gaming
        c2b = Card()
        v2b = QVBoxLayout(c2b)
        v2b.setContentsMargins(22, 18, 22, 18)
        v2b.setSpacing(12)
        v2b.addWidget(_title_row("性能优化", "针对游戏联机的低延迟设置，启动热点时生效"))
        self.sw_perf_wireless = SwitchRow(
            "无线网卡性能优化",
            "关闭网卡省电、UAPSD 与驱动级省电，启用吞吐加速——这是防止「卡出去 / 超时掉线」最关键的一项，停止热点后自动还原。",
            True,
        )
        self.sw_perf_power = SwitchRow(
            "高性能电源计划",
            "热点运行期间切换到 Windows 高性能电源计划，避免 CPU / 网卡降频，停止热点后自动还原。",
            True,
        )
        self.sw_perf_tcp = SwitchRow(
            "TCP 协议栈调优",
            "自动调节接收窗口、启用 CTCP 拥塞控制与 RSS，降低局域网传输延迟。",
            True,
        )
        self.sw_autostart = SwitchRow(
            "开机自动启动",
            "登录 Windows 后自动最小化到托盘运行；需要时在设置中关闭。",
            False,
        )
        for w in (self.sw_perf_wireless, self.sw_perf_power, self.sw_perf_tcp, self.sw_autostart):
            v2b.addWidget(w)
            v2b.addWidget(HLine())
        lay.addWidget(c2b)

        # actions
        c3 = Card()
        v3 = QHBoxLayout(c3)
        v3.setContentsMargins(22, 16, 22, 16)
        v3.setSpacing(10)
        save = QPushButton("保存设置")
        save.setObjectName("Primary")
        save.clicked.connect(self.save_requested)
        open_cfg = QPushButton("打开配置目录")
        open_cfg.setObjectName("Ghost")
        open_cfg.clicked.connect(self.open_config)
        open_log = QPushButton("打开日志目录")
        open_log.setObjectName("Ghost")
        open_log.clicked.connect(self.open_logs)
        v3.addWidget(save)
        v3.addWidget(open_cfg)
        v3.addWidget(open_log)
        v3.addStretch(1)
        lay.addWidget(c3)

        lay.addStretch(1)
        outer.addWidget(_scroll(inner))

    def _toggle_pwd(self, checked: bool) -> None:
        self.pwd.setEchoMode(QLineEdit.EchoMode.Normal if checked else QLineEdit.EchoMode.Password)
        self.show_pwd.setText("隐藏" if checked else "显示")

    def _gen(self) -> None:
        self.pwd.setText(generate_password())
        self.pwd.setEchoMode(QLineEdit.EchoMode.Normal)
        self.show_pwd.setChecked(True)

    def load(self, cfg: Config) -> None:
        self.ssid.setText(cfg.ssid)
        self.pwd.setText(cfg.password)
        self.sw_exclusive.set_value(cfg.exclusive_wifi)
        self.sw_forward.set_value(cfg.disable_forwarding)
        self.sw_ics.set_value(cfg.ensure_no_ics)
        self.sw_fw.set_value(cfg.open_firewall)
        self.sw_scan.set_value(cfg.auto_scan)
        self.sw_tray.set_value(cfg.close_to_tray)
        self.sw_private.set_value(cfg.set_private)
        self.sw_perf_wireless.set_value(cfg.perf_wireless)
        self.sw_perf_power.set_value(cfg.perf_power)
        self.sw_perf_tcp.set_value(cfg.perf_tcp)
        self.sw_autostart.set_value(cfg.auto_start)
        self.err.setVisible(False)

    def validate(self) -> Optional[tuple[str, str]]:
        ssid = self.ssid.text().strip()
        pwd = self.pwd.text()
        e = validate_ssid(ssid) or validate_password(pwd)
        if e:
            self.err.setText(e)
            self.err.setVisible(True)
            return None
        self.err.setVisible(False)
        return ssid, pwd

    def apply_to(self, cfg: Config) -> None:
        cfg.ssid = self.ssid.text().strip()
        cfg.password = self.pwd.text()
        cfg.exclusive_wifi = self.sw_exclusive.value()
        cfg.disable_forwarding = self.sw_forward.value()
        cfg.ensure_no_ics = self.sw_ics.value()
        cfg.open_firewall = self.sw_fw.value()
        cfg.auto_scan = self.sw_scan.value()
        cfg.close_to_tray = self.sw_tray.value()
        cfg.set_private = self.sw_private.value()
        cfg.perf_wireless = self.sw_perf_wireless.value()
        cfg.perf_power = self.sw_perf_power.value()
        cfg.perf_tcp = self.sw_perf_tcp.value()
        cfg.auto_start = self.sw_autostart.value()


# ===========================================================================
class LogsPage(QWidget):
    export_requested = Signal()

    LEVEL_NAMES = {"debug": "调试", "info": "信息", "ok": "成功", "warn": "警告", "error": "错误", "cmd": "命令"}
    COLORS = {
        "debug": "#6b7c93",
        "info": "#a9b8c9",
        "ok": "#34d399",
        "warn": "#fbbf24",
        "error": "#f87171",
        "cmd": "#60a5fa",
    }

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self._entries: list[tuple[float, str, str]] = []
        self._filter = "all"
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 6, 12)
        root.setSpacing(14)

        bar = Card()
        bh = QHBoxLayout(bar)
        bh.setContentsMargins(18, 12, 18, 12)
        bh.setSpacing(10)
        self.filter_combo = QComboBox()
        self.filter_combo.addItem("全部日志", "all")
        for key in ("cmd", "info", "warn", "error", "debug"):
            self.filter_combo.addItem(self.LEVEL_NAMES[key], key)
        self.filter_combo.currentIndexChanged.connect(self._on_filter)
        self.count_label = QLabel("0 条")
        self.count_label.setObjectName("Tiny")
        self.auto = ToggleSwitch(checked=True)
        auto_label = QLabel("自动滚动")
        auto_label.setObjectName("Muted")
        clear = QPushButton("清空")
        clear.setObjectName("Ghost")
        clear.clicked.connect(self.clear)
        export = QPushButton("导出")
        export.setObjectName("Ghost")
        export.clicked.connect(self.export_requested)
        copy = QPushButton("复制全部")
        copy.setObjectName("Ghost")
        copy.clicked.connect(self._copy_all)
        bh.addWidget(self.filter_combo)
        bh.addWidget(self.count_label)
        bh.addStretch(1)
        bh.addWidget(auto_label)
        bh.addWidget(self.auto)
        bh.addWidget(clear)
        bh.addWidget(copy)
        bh.addWidget(export)
        root.addWidget(bar)

        self.view = QPlainTextEdit()
        self.view.setObjectName("Log")
        self.view.setReadOnly(True)
        self.view.setUndoRedoEnabled(False)
        self.view.setMaximumBlockCount(6000)
        root.addWidget(self.view, 1)

    def _on_filter(self, index: int) -> None:
        self._filter = str(self.filter_combo.itemData(index) or "all")
        self._rebuild()

    def _line_html(self, ts: float, level: str, msg: str) -> str:
        t = time.strftime("%H:%M:%S", time.localtime(ts)) + f".{int(ts * 1000) % 1000:03d}"
        color = self.COLORS.get(level, "#a9b8c9")
        tag = level.upper()
        safe = (
            msg.replace("&", "&amp;")
            .replace("<", "&lt;")
            .replace(">", "&gt;")
            .replace(" ", "&nbsp;")
            .replace("\n", "<br>&nbsp;&nbsp;&nbsp;&nbsp;")
        )
        prefix = "&gt; " if level == "cmd" else ""
        return (
            f'<span style="color:#4d6075">[{t}]</span>&nbsp;'
            f'<span style="color:{color};font-weight:600">{tag:<5}</span>&nbsp;&nbsp;'
            f'<span style="color:{color if level in ("cmd","error","warn") else "#b9c8d8"}">{prefix}{safe}</span>'
        )

    def _append_one(self, ts: float, level: str, msg: str) -> None:
        self.view.appendHtml(self._line_html(ts, level, msg))

    def add_entries(self, entries: list[tuple[float, str, str]]) -> None:
        if not entries:
            return
        self._entries.extend(entries)
        if len(self._entries) > 6000:
            self._entries = self._entries[-6000:]
        scroll = self.auto.isChecked()
        for ts, level, msg in entries:
            if self._filter == "all" or level == self._filter:
                self._append_one(ts, level, msg)
        self.count_label.setText(f"{len(self._entries)} 条")
        if scroll:
            sb = self.view.verticalScrollBar()
            sb.setValue(sb.maximum())

    def _rebuild(self) -> None:
        self.view.clear()
        for ts, level, msg in self._entries:
            if self._filter == "all" or level == self._filter:
                self._append_one(ts, level, msg)
        if self.auto.isChecked():
            sb = self.view.verticalScrollBar()
            sb.setValue(sb.maximum())

    def clear(self) -> None:
        self._entries.clear()
        self.view.clear()
        self.count_label.setText("0 条")

    def _copy_all(self) -> None:
        from PySide6.QtWidgets import QApplication

        QApplication.clipboard().setText(self.view.toPlainText())

    def plain_text(self) -> str:
        return self.view.toPlainText()


# ===========================================================================
class HelpPage(QWidget):
    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 6, 12)
        inner = QWidget()
        lay = QVBoxLayout(inner)
        lay.setContentsMargins(0, 0, 0, 12)
        lay.setSpacing(16)

        def card(title: str, html: str) -> QWidget:
            c = Card()
            v = QVBoxLayout(c)
            v.setContentsMargins(24, 18, 24, 20)
            v.setSpacing(10)
            t = QLabel(title)
            t.setObjectName("CardTitle")
            b = QLabel(html)
            b.setWordWrap(True)
            b.setTextFormat(Qt.TextFormat.RichText)
            b.setStyleSheet("color: #aebdd0; font-size: 13px; line-height: 180%;")
            v.addWidget(t)
            v.addWidget(b)
            return c

        lay.addWidget(
            card(
                "三步开始",
                """
                <ol style="margin-left:-16px; line-height:190%">
                <li>在「控制台」选择无线网卡，点击 <b style="color:#2dd4bf">启动局域网</b>。</li>
                <li>朋友打开 Wi-Fi，连接显示的 SSID，输入密码（也可以直接扫码）。</li>
                <li>进入游戏，选择「局域网 / LAN」模式，即可看到彼此的房间。</li>
                </ol>
                本机地址通常为 <code style="color:#5eead4">192.168.137.1</code>，客户端会自动获得
                <code style="color:#5eead4">192.168.137.x</code> 地址。
                """,
            )
        )
        lay.addWidget(
            card(
                "为什么没有互联网？",
                """
                LANLink 使用 Windows 的 <b>Wi-Fi Direct 组主（Group Owner）</b> 能力创建独立热点，
                它本身不绑定任何互联网连接。启动时程序还会：
                <ul style="line-height:185%">
                <li>禁用热点网卡的 <b>IPv4 转发</b>，客户端无法把本机当作路由器；</li>
                <li>检查并关闭 <b>Internet 连接共享（ICS）</b>；</li>
                <li>只对热点子网创建入站防火墙规则，不放开公网。</li>
                </ul>
                因此客户端能互相联机，但无法通过本机上网。这正是「局域网聚会」需要的模式。
                """,
            )
        )
        lay.addWidget(
            card(
                "权限管理与文件传输",
                """
                <b>权限管理</b>：在「权限管理」页可切换三种访问模式——
                <b style="color:#2dd4bf">开放加入</b>（默认）、<b style="color:#2dd4bf">白名单</b>（只允许名单内设备）、
                <b style="color:#2dd4bf">黑名单</b>（只拦截名单内设备）。扫描到的设备可一键禁止 / 允许，
                也可手动输入 IP 或 MAC 添加规则。规则按 <b>MAC 优先</b>匹配，设备换 IP 后依然有效；
                禁止规则通过 Windows 防火墙入站拦截生效（需要管理员权限），停止热点时自动清理。<br><br>
                <b>文件传输</b>：在「文件传输」页启动共享服务后，同一局域网内任何设备用浏览器打开
                <code style="color:#5eead4">http://主机IP:8765/</code>（或扫二维码）即可
                <b>拖拽上传、批量下载、删除</b>文件，无需安装任何客户端。共享目录可自定义，
                支持「随热点自动启动」；被权限管理禁止的设备访问时会看到 403 拦截页。
                """,
            )
        )
        lay.addWidget(
            card(
                "常见问题",
                """
                <b>看不到 SSID？</b><br>
                确认无线网卡驱动支持 Wi-Fi Direct（大多数 2015 年后的网卡都支持）。某些旧驱动只支持
                Hosted Network。可先关闭投屏 / 无线显示，再重启热点。<br><br>
                <b>连接后没有 IP / 黄色感叹号？</b><br>
                Windows 的 DHCP 服务需要几秒钟分配地址。若长时间没有地址，请断开重连，或在客户端手动设置
                同网段静态 IP（例如 192.168.137.20 / 255.255.255.0）。<br><br>
                <b>朋友能看到热点但游戏里找不到房间？</b><br>
                确认游戏使用「局域网」模式；Windows 防火墙首次询问时选择「专用网络」允许。LANLink 已为热点子网
                放行入站，但个别游戏还会检查网络位置。<br><br>
                <b>5GHz / 2.4GHz？</b><br>
                热点频段由无线网卡和驱动自动决定（通常跟随当前连接）。老设备只支持 2.4GHz 时，可暂时断开 5GHz
                网络再启动热点，让系统选择 2.4GHz。<br><br>
                <b>多块无线网卡？</b><br>
                在控制台选择目标网卡。启动时程序会临时停用其它无线网卡，停止后自动恢复。这样能确保热点绑定到你选的网卡。
                """,
            )
        )
        lay.addWidget(
            card(
                "游戏联机优化（防掉线）",
                """
                在宿舍 / 聚会场景用 Minecraft、泰拉瑞亚等游戏联机时，最常见的问题是
                <b>玩着玩着被踢出（Timed out）</b>。原因是 Windows 会周期性地把无线网卡切入省电模式，
                数据包被延迟几百毫秒，游戏判定超时。<br><br>
                LANLink 在启动热点时会自动完成以下优化（可在「设置 → 性能优化」中逐项开关）：
                <ul style="line-height:185%">
                <li><b>关闭无线网卡省电</b>：PnPCapabilities、UAPSD、驱动级省电；</li>
                <li><b>吞吐加速 / 关闭中断合并</b>：驱动支持时启用，降低延迟抖动；</li>
                <li><b>高性能电源计划</b>：运行期间 CPU 与网卡不降频；</li>
                <li><b>TCP 协议栈调优</b>：接收窗口自动调节、CTCP 拥塞控制、RSS 开启；</li>
                <li><b>轻量扫描</b>：周期刷新只探测 ARP 邻居，不再每 10 秒全网段 ping 一遍。</li>
                </ul>
                网卡与电源计划的改动在<b>停止热点后自动还原</b>；TCP 调优是 Windows 的推荐配置，保持生效。
                控制台的「运行保障」卡片会实时显示已启用的优化项。
                """,
            )
        )
        lay.addWidget(
            card(
                "系统要求",
                """
                Windows 10 1809 及以上 / Windows 11（64 位）。<br>
                需要管理员权限（用于防火墙、网卡与 ICS 配置）。<br>
                无线网卡需支持 Wi-Fi Direct Group Owner；建议使用厂商最新驱动。<br><br>
                核心网络调用直接使用 Windows 原生 API（iphlpapi / wlanapi / Wi-Fi Direct WinRT），
                无外部命令行轮询，扫描 254 个地址通常在 1 秒左右完成。
                """,
            )
        )
        lay.addWidget(
            card(
                "关于",
                f"""
                <b>LANLink · 局域网直连</b>　版本 {APP_VERSION}<br>
                一个专注于「无互联网局域网」的 Windows 桌面工具。<br>
                界面：Qt / PySide6　·　网络核心：Python + Windows 原生 C API　·　打包：PyInstaller<br><br>
                <b>作者</b>：{APP_AUTHOR}　·　<span style="color:#5eead4">{APP_EMAIL}</span><br>
                <b>开源地址</b>：<a href="{PROJECT_URL}" style="color:#5eead4">{PROJECT_URL}</a><br><br>
                <span style="color:#5d7085">热点密码仅保存在本机配置文件中；不会上传任何数据。</span>
                """,
            )
        )
        lay.addStretch(1)
        outer.addWidget(_scroll(inner))


# ===========================================================================
def _mode_btn_style(checked: bool) -> str:
    if checked:
        return (
            "QPushButton{background:rgba(45,212,191,.14);color:#5eead4;"
            "border:1px solid rgba(45,212,191,.45);border-radius:8px;"
            "padding:8px 18px;font-weight:600}"
        )
    return (
        "QPushButton{background:#1a2634;color:#93a7bd;border:1px solid #26384c;"
        "border-radius:8px;padding:8px 18px}"
        "QPushButton:hover{border-color:#33506b;color:#cbd8e6}"
    )


class AccessPage(QWidget):
    """Per-device allow / block rules (局域网权限管理)."""

    notice = Signal(str, str)  # level, message -> LogBus
    rules_changed = Signal()

    def __init__(self, access, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.access = access
        self._hosts: list[ScanHost] = []
        self._active = False

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 6, 12)
        inner = QWidget()
        lay = QVBoxLayout(inner)
        lay.setContentsMargins(0, 0, 0, 12)
        lay.setSpacing(16)
        lay.setAlignment(Qt.AlignmentFlag.AlignTop)

        # ---------------------------------------------------------- mode
        c1 = Card()
        v1 = QVBoxLayout(c1)
        v1.setContentsMargins(22, 18, 22, 20)
        v1.setSpacing(12)
        v1.addWidget(_title_row("访问模式", "决定哪些设备可以访问本机服务"))
        row = QHBoxLayout()
        row.setSpacing(10)
        self.mode_group = QButtonGroup(self)
        self.mode_group.setExclusive(True)
        self.mode_btns: dict[str, QPushButton] = {}
        for mode in (MODE_OPEN, MODE_WHITELIST, "blacklist"):
            btn = QPushButton(MODE_LABELS[mode])
            btn.setCheckable(True)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda _=False, m=mode: self._on_mode(m))
            self.mode_group.addButton(btn)
            self.mode_btns[mode] = btn
            row.addWidget(btn)
        row.addStretch(1)
        v1.addLayout(row)
        self.mode_desc = QLabel()
        self.mode_desc.setObjectName("Muted")
        self.mode_desc.setWordWrap(True)
        v1.addWidget(self.mode_desc)
        st = QHBoxLayout()
        st.setSpacing(8)
        self.enforce_pill = Pill("拦截规则 0 条", "neutral")
        self.admin_pill = Pill("检查权限…", "neutral")
        st.addWidget(self.enforce_pill)
        st.addWidget(self.admin_pill)
        st.addStretch(1)
        v1.addLayout(st)
        lay.addWidget(c1)

        # -------------------------------------------------------- devices
        c2 = Card()
        v2 = QVBoxLayout(c2)
        v2.setContentsMargins(18, 12, 18, 14)
        v2.setSpacing(4)
        v2.addWidget(_title_row("在线设备权限", "扫描到的设备可一键禁止 / 允许"))
        self.dev_table = QTableWidget(0, 5)
        self.dev_table.setHorizontalHeaderLabels(["设备名称", "IP 地址", "MAC 地址", "当前权限", "操作"])
        self.dev_table.verticalHeader().setVisible(False)
        self.dev_table.setShowGrid(False)
        self.dev_table.setAlternatingRowColors(True)
        self.dev_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.dev_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.dev_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.dev_table.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        hdr = self.dev_table.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for col, w in ((1, 140), (2, 165), (3, 92), (4, 120)):
            hdr.setSectionResizeMode(col, QHeaderView.ResizeMode.Fixed)
            self.dev_table.setColumnWidth(col, w)
        self.dev_table.verticalHeader().setDefaultSectionSize(44)
        v2.addWidget(self.dev_table, 1)
        self.dev_empty = QLabel("启动热点并扫描后，已加入的设备会出现在这里")
        self.dev_empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.dev_empty.setObjectName("Muted")
        v2.addWidget(self.dev_empty)
        lay.addWidget(c2, 1)

        # ---------------------------------------------------------- rules
        c3 = Card()
        v3 = QVBoxLayout(c3)
        v3.setContentsMargins(18, 12, 18, 16)
        v3.setSpacing(10)
        v3.addWidget(_title_row("规则列表", "按 MAC 优先匹配，IP 作为兜底"))
        self.rule_table = QTableWidget(0, 5)
        self.rule_table.setHorizontalHeaderLabels(["规则（IP / MAC）", "类型", "动作", "备注", "操作"])
        self.rule_table.verticalHeader().setVisible(False)
        self.rule_table.setShowGrid(False)
        self.rule_table.setAlternatingRowColors(True)
        self.rule_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.rule_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.rule_table.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        rh = self.rule_table.horizontalHeader()
        rh.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for col, w in ((1, 70), (2, 76), (3, 160), (4, 80)):
            rh.setSectionResizeMode(col, QHeaderView.ResizeMode.Fixed)
            self.rule_table.setColumnWidth(col, w)
        self.rule_table.verticalHeader().setDefaultSectionSize(40)
        v3.addWidget(self.rule_table)

        add_row = QHBoxLayout()
        add_row.setSpacing(8)
        self.key_input = QLineEdit()
        self.key_input.setPlaceholderText("IP 地址或 MAC 地址")
        self.key_input.setClearButtonEnabled(True)
        self.name_input = QLineEdit()
        self.name_input.setPlaceholderText("备注（可选）")
        self.name_input.setClearButtonEnabled(True)
        self.name_input.setMaximumWidth(180)
        self.action_combo = QComboBox()
        self.action_combo.addItem("禁止")
        self.action_combo.addItem("允许")
        self.action_combo.setMinimumWidth(84)
        add_btn = QPushButton("添加规则")
        add_btn.setObjectName("Primary")
        add_btn.setFixedHeight(34)
        add_btn.clicked.connect(self._on_add_rule)
        add_row.addWidget(self.key_input, 2)
        add_row.addWidget(self.name_input, 1)
        add_row.addWidget(self.action_combo)
        add_row.addWidget(add_btn)
        v3.addLayout(add_row)
        lay.addWidget(c3)

        note = QLabel(
            "说明：禁止规则通过 Windows 防火墙生效（需要管理员权限），被禁止的设备无法访问本机；"
            "文件分享服务会在应用层再次校验，双保险。"
        )
        note.setObjectName("Tiny")
        note.setWordWrap(True)
        lay.addWidget(note)

        outer.addWidget(_scroll(inner))
        self.set_mode(self.access.mode)
        self.refresh()

    # ------------------------------------------------------------------
    def _on_mode(self, mode: str) -> None:
        self.access.set_mode(mode)
        self.set_mode(mode)
        self.notice.emit("info", f"权限模式已切换为「{MODE_LABELS[mode]}」。")
        self.rules_changed.emit()

    def set_mode(self, mode: str) -> None:
        for m, btn in self.mode_btns.items():
            on = m == mode
            btn.setChecked(on)
            btn.setStyleSheet(_mode_btn_style(on))
        descs = {
            MODE_OPEN: "所有设备都可以自由加入并访问本机（游戏、文件分享等）。",
            MODE_WHITELIST: "只有「允许」名单中的设备可以访问本机，其余设备一律拦截。",
            "blacklist": "所有设备都可以访问，除非它出现在「禁止」名单中。",
        }
        self.mode_desc.setText(descs.get(mode, ""))

    # ------------------------------------------------------------------
    def set_hosts(self, hosts: list[ScanHost], active: bool) -> None:
        self._hosts = list(hosts)
        self._active = active
        self._render_devices()

    def _render_devices(self) -> None:
        hosts = self._hosts
        self.dev_table.setRowCount(len(hosts))
        for r, h in enumerate(hosts):
            status = self.access.status_of(h.ip, h.mac or "")
            name = QTableWidgetItem(h.name or "—")
            name.setForeground(QColor(theme.TEXT if h.name else theme.MUTED2))
            ip = QTableWidgetItem(h.ip)
            ip.setForeground(QColor(theme.ACCENT))
            mac = QTableWidgetItem(h.mac or "—")
            mac.setForeground(QColor(theme.TEXT2))
            perm = QTableWidgetItem("● 允许" if status == "allow" else "● 禁止")
            perm.setForeground(QColor(theme.OK if status == "allow" else theme.ERR))
            mono = QFont("Cascadia Mono", 9)
            ip.setFont(mono)
            mac.setFont(mono)
            self.dev_table.setItem(r, 0, name)
            self.dev_table.setItem(r, 1, ip)
            self.dev_table.setItem(r, 2, mac)
            self.dev_table.setItem(r, 3, perm)
            btn = QPushButton("禁止此设备" if status == "allow" else "允许此设备")
            btn.setObjectName("Danger" if status == "allow" else "Ghost")
            btn.setFixedHeight(28)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(
                lambda _=False, hh=h: self._toggle_device(hh.ip, hh.mac or "", hh.name or "")
            )
            wrap = QWidget()
            wl = QHBoxLayout(wrap)
            wl.setContentsMargins(8, 0, 8, 0)
            wl.addWidget(btn)
            self.dev_table.setCellWidget(r, 4, wrap)
        has = bool(hosts)
        self.dev_table.setVisible(has)
        self.dev_empty.setVisible(not has)
        if not has:
            self.dev_empty.setText(
                "启动热点并扫描后，已加入的设备会出现在这里"
                if self._active
                else "热点未启动"
            )

    def _toggle_device(self, ip: str, mac: str, name: str) -> None:
        current = self.access.status_of(ip, mac)
        key = mac or ip
        label = name or ip
        if current == "allow":
            self.access.add(key, "block", name=name, ip=ip)
            self.notice.emit("warn", f"权限：已禁止 {label}（{ip}）访问本机。")
        else:
            if self.access.mode == MODE_WHITELIST:
                self.access.add(key, "allow", name=name, ip=ip)
            else:
                self.access.remove(key)
            self.notice.emit("ok", f"权限：已允许 {label}（{ip}）访问本机。")
        self.refresh()
        self.rules_changed.emit()

    def _on_add_rule(self) -> None:
        from ..access import looks_like_key

        key = self.key_input.text().strip()
        if not looks_like_key(key):
            self.notice.emit("warn", "权限：请输入有效的 IP 地址或 MAC 地址。")
            return
        action = "block" if self.action_combo.currentIndex() == 0 else "allow"
        name = self.name_input.text().strip()
        self.access.add(key, action, name=name)
        self.key_input.clear()
        self.name_input.clear()
        self.notice.emit(
            "ok", f"权限：已添加{'禁止' if action == 'block' else '允许'}规则 {key}。"
        )
        self.refresh()
        self.rules_changed.emit()

    def remove_rule(self, key: str) -> None:
        if self.access.remove(key):
            self.notice.emit("info", f"权限：已移除规则 {key}。")
            self.refresh()
            self.rules_changed.emit()

    # ------------------------------------------------------------------
    def refresh(self) -> None:
        rules = self.access.rules
        self.rule_table.setRowCount(len(rules))
        mono = QFont("Cascadia Mono", 9)
        for r, rule in enumerate(rules):
            key = QTableWidgetItem(rule.key)
            key.setFont(mono)
            key.setForeground(QColor(theme.ACCENT))
            kind = QTableWidgetItem("MAC" if rule.kind == "mac" else "IP")
            kind.setForeground(QColor(theme.MUTED))
            action = QTableWidgetItem("禁止" if rule.action == "block" else "允许")
            action.setForeground(QColor(theme.ERR if rule.action == "block" else theme.OK))
            name = QTableWidgetItem(rule.name or "—")
            name.setForeground(QColor(theme.TEXT if rule.name else theme.MUTED2))
            self.rule_table.setItem(r, 0, key)
            self.rule_table.setItem(r, 1, kind)
            self.rule_table.setItem(r, 2, action)
            self.rule_table.setItem(r, 3, name)
            rm = QPushButton("移除")
            rm.setFixedHeight(26)
            rm.setCursor(Qt.CursorShape.PointingHandCursor)
            rm.clicked.connect(lambda _=False, k=rule.key: self.remove_rule(k))
            wrap = QWidget()
            wl = QHBoxLayout(wrap)
            wl.setContentsMargins(8, 0, 8, 0)
            wl.addWidget(rm)
            self.rule_table.setCellWidget(r, 4, wrap)
        self.rule_table.setVisible(bool(rules))

        applied = self.access.applied_count()
        self.enforce_pill.set_kind(
            "error" if applied else "neutral",
            f"已拦截 {applied} 台设备" if applied else "拦截规则 0 条",
        )
        from .. import native

        admin = native.is_admin()
        self.admin_pill.set_kind("ok" if admin else "warn", "管理员权限" if admin else "需要管理员")
        self._render_devices()


# ===========================================================================
class TransferPage(QWidget):
    """LAN file sharing control surface (文件传输)."""

    notice = Signal(str, str)  # level, message -> LogBus
    start_requested = Signal()
    stop_requested = Signal()
    folder_changed = Signal(str)
    auto_changed = Signal(bool)

    def __init__(self, cfg: Config, share, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.cfg = cfg
        self.share = share
        self._url = ""
        self._timer = QTimer(self)
        self._timer.setInterval(5000)
        self._timer.timeout.connect(self.refresh_files)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 6, 12)
        inner = QWidget()
        lay = QVBoxLayout(inner)
        lay.setContentsMargins(0, 0, 0, 12)
        lay.setSpacing(16)
        lay.setAlignment(Qt.AlignmentFlag.AlignTop)

        # -------------------------------------------------------- service
        c1 = Card()
        v1 = QVBoxLayout(c1)
        v1.setContentsMargins(22, 18, 22, 20)
        v1.setSpacing(12)
        head = QHBoxLayout()
        head.addWidget(_title_row("共享服务", "同一局域网内浏览器即可访问，无需安装客户端"))
        head.addStretch(1)
        self.state_pill = Pill("未启动", "neutral")
        head.addWidget(self.state_pill)
        v1.addLayout(head)

        self.url_row = InfoRow("访问地址", "—", copyable=True, mono=True)
        v1.addWidget(self.url_row)

        ctl = QHBoxLayout()
        ctl.setSpacing(10)
        self.toggle_btn = QPushButton("启动共享")
        self.toggle_btn.setObjectName("Primary")
        self.toggle_btn.setFixedHeight(36)
        self.toggle_btn.setMinimumWidth(130)
        self.toggle_btn.clicked.connect(self._on_toggle)
        self.open_btn = QPushButton("打开共享目录")
        self.open_btn.setObjectName("Ghost")
        self.open_btn.setFixedHeight(36)
        self.open_btn.clicked.connect(self._on_open_folder)
        self.pick_btn = QPushButton("更换目录")
        self.pick_btn.setObjectName("Ghost")
        self.pick_btn.setFixedHeight(36)
        self.pick_btn.clicked.connect(self._on_pick_folder)
        ctl.addWidget(self.toggle_btn)
        ctl.addWidget(self.open_btn)
        ctl.addWidget(self.pick_btn)
        ctl.addStretch(1)
        self.qr = QLabel()
        self.qr.setFixedSize(132, 132)
        self.qr.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.qr.setStyleSheet(
            "background:#ffffff;border:1px solid #1d2b3a;border-radius:10px;padding:6px"
        )
        self.qr.hide()
        ctl.addWidget(self.qr, 0, Qt.AlignmentFlag.AlignTop)
        v1.addLayout(ctl)

        self.folder_row = InfoRow("共享目录", str(self.share.folder), copyable=False, mono=False)
        v1.addWidget(self.folder_row)

        auto_row = QHBoxLayout()
        auto_row.setSpacing(10)
        auto_label = QLabel("随热点自动启动")
        auto_label.setObjectName("Muted")
        self.auto_switch = ToggleSwitch(checked=bool(getattr(self.cfg, "share_enabled", False)))
        self.auto_switch.toggled.connect(self._on_auto)
        auto_hint = QLabel("启动局域网时自动开启文件分享")
        auto_hint.setObjectName("Tiny")
        auto_row.addWidget(auto_label)
        auto_row.addWidget(self.auto_switch)
        auto_row.addWidget(auto_hint)
        auto_row.addStretch(1)
        v1.addLayout(auto_row)
        lay.addWidget(c1)

        # ---------------------------------------------------------- files
        c2 = Card()
        v2 = QVBoxLayout(c2)
        v2.setContentsMargins(18, 12, 18, 14)
        v2.setSpacing(8)
        bar = QHBoxLayout()
        bar.setSpacing(10)
        bar.addWidget(_title_row("共享文件"))
        bar.addStretch(1)
        self.add_btn = QPushButton("添加文件")
        self.add_btn.setObjectName("Primary")
        self.add_btn.setFixedHeight(30)
        self.add_btn.clicked.connect(self._on_add_files)
        self.refresh_btn = QPushButton("刷新")
        self.refresh_btn.setObjectName("Ghost")
        self.refresh_btn.setFixedHeight(30)
        self.refresh_btn.clicked.connect(self.refresh_files)
        bar.addWidget(self.refresh_btn)
        bar.addWidget(self.add_btn)
        v2.addLayout(bar)

        self.file_table = QTableWidget(0, 4)
        self.file_table.setHorizontalHeaderLabels(["文件名", "大小", "修改时间", "操作"])
        self.file_table.verticalHeader().setVisible(False)
        self.file_table.setShowGrid(False)
        self.file_table.setAlternatingRowColors(True)
        self.file_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.file_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.file_table.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        fh = self.file_table.horizontalHeader()
        fh.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for col, w in ((1, 96), (2, 140), (3, 170)):
            fh.setSectionResizeMode(col, QHeaderView.ResizeMode.Fixed)
            self.file_table.setColumnWidth(col, w)
        self.file_table.verticalHeader().setDefaultSectionSize(42)
        v2.addWidget(self.file_table, 1)

        self.file_empty = QLabel("共享目录还是空的 — 点击「添加文件」，或让朋友从网页上传")
        self.file_empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.file_empty.setObjectName("Muted")
        v2.addWidget(self.file_empty)
        lay.addWidget(c2, 1)

        note = QLabel(
            "提示：网页端支持拖拽上传、批量下载与删除；被权限管理禁止的设备会看到 403 页面。"
        )
        note.setObjectName("Tiny")
        note.setWordWrap(True)
        lay.addWidget(note)

        outer.addWidget(_scroll(inner))
        self.set_stopped()
        self.refresh_files()

    # ------------------------------------------------------------------
    def _on_toggle(self) -> None:
        if self.share.running:
            self.stop_requested.emit()
        else:
            self.start_requested.emit()

    def _on_auto(self, value: bool) -> None:
        self.cfg.share_enabled = value
        try:
            self.cfg.save()
        except Exception:
            pass
        self.auto_changed.emit(value)

    def _on_open_folder(self) -> None:
        try:
            import os

            os.startfile(str(self.share.folder))
        except Exception as exc:  # noqa: BLE001
            self.notice.emit("error", f"无法打开目录：{exc}")

    def _on_pick_folder(self) -> None:
        path = QFileDialog.getExistingDirectory(self, "选择共享目录", str(self.share.folder))
        if path:
            self.folder_changed.emit(path)

    def _on_add_files(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(self, "选择要共享的文件", "")
        if not paths:
            return
        n = self.share.add_files(paths)
        if n:
            self.notice.emit("ok", f"文件分享：已加入 {n} 个文件。")
        self.refresh_files()

    # ------------------------------------------------------------------
    def set_running(self, url: str) -> None:
        self._url = url
        self.state_pill.set_kind("ok", "● 运行中")
        self.toggle_btn.setText("停止共享")
        self.toggle_btn.setObjectName("Danger")
        self.toggle_btn.style().unpolish(self.toggle_btn)
        self.toggle_btn.style().polish(self.toggle_btn)
        self.url_row.set_value(url)
        self._show_qr(url)
        self.qr.show()
        self.folder_row.set_value(str(self.share.folder))
        self._timer.start()
        self.refresh_files()

    def set_stopped(self) -> None:
        self._url = ""
        self._timer.stop()
        self.state_pill.set_kind("neutral", "未启动")
        self.toggle_btn.setText("启动共享")
        self.toggle_btn.setObjectName("Primary")
        self.toggle_btn.style().unpolish(self.toggle_btn)
        self.toggle_btn.style().polish(self.toggle_btn)
        self.url_row.set_value("—")
        self.qr.hide()
        self.refresh_files()

    def set_folder(self, path: str) -> None:
        self.folder_row.set_value(path)

    def _show_qr(self, url: str) -> None:
        try:
            import io as _io

            import qrcode
            from PIL import Image
            from qrcode.image.pil import PilImage

            qr = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_M, box_size=8, border=2)
            qr.add_data(url)
            qr.make(fit=True)
            img = qr.make_image(image_factory=PilImage, fill_color="#0b1220", back_color="#ffffff").convert("RGB")
            img = img.resize((116, 116), Image.Resampling.NEAREST)
            buf = _io.BytesIO()
            img.save(buf, format="PNG")
            pm = QPixmap()
            pm.loadFromData(buf.getvalue(), "PNG")
            self.qr.setPixmap(pm)
        except Exception:
            self.qr.clear()

    # ------------------------------------------------------------------
    def refresh_files(self) -> None:
        files = self.share.list_files()
        self.file_table.setRowCount(len(files))
        mono = QFont("Cascadia Mono", 9)
        for r, f in enumerate(files):
            name = QTableWidgetItem(f["name"])
            name.setForeground(QColor(theme.TEXT))
            size = QTableWidgetItem(f["human"])
            size.setForeground(QColor(theme.MUTED))
            when = QTableWidgetItem(f["mtime"])
            when.setForeground(QColor(theme.MUTED2))
            self.file_table.setItem(r, 0, name)
            self.file_table.setItem(r, 1, size)
            self.file_table.setItem(r, 2, when)
            ops = QWidget()
            ol = QHBoxLayout(ops)
            ol.setContentsMargins(8, 0, 8, 0)
            ol.setSpacing(6)
            link = QPushButton("复制链接")
            link.setFixedHeight(26)
            link.setCursor(Qt.CursorShape.PointingHandCursor)
            link.clicked.connect(lambda _=False, n=f["name"]: self._copy_link(n))
            rm = QPushButton("删除")
            rm.setFixedHeight(26)
            rm.setCursor(Qt.CursorShape.PointingHandCursor)
            rm.clicked.connect(lambda _=False, n=f["name"]: self._delete_file(n))
            ol.addWidget(link)
            ol.addWidget(rm)
            self.file_table.setCellWidget(r, 3, ops)
        has = bool(files)
        self.file_table.setVisible(has)
        self.file_empty.setVisible(not has)
        if not has:
            self.file_empty.setText(
                "共享目录还是空的 — 点击「添加文件」，或让朋友从网页上传"
                if self.share.running
                else "启动共享服务后，局域网设备即可上传 / 下载文件"
            )

    def _copy_link(self, name: str) -> None:
        if not self._url:
            self.notice.emit("warn", "文件分享尚未启动。")
            return
        import urllib.parse

        from PySide6.QtWidgets import QApplication

        link = self._url.rstrip("/") + "/d/" + urllib.parse.quote(name)
        QApplication.clipboard().setText(link)
        self.notice.emit("ok", f"已复制下载链接：{name}")

    def _delete_file(self, name: str) -> None:
        ans = QMessageBox.question(
            self,
            "删除文件",
            f"确定从共享目录删除「{name}」吗？\n局域网内所有设备都将无法再下载它。",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if ans == QMessageBox.StandardButton.Yes:
            if self.share.remove_file(name):
                self.notice.emit("info", f"文件分享：已删除 {name}。")
            self.refresh_files()
