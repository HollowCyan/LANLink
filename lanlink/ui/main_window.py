"""Main window, orchestration and background workers."""
from __future__ import annotations

import io
import os
import platform
import sys
import time
import traceback
from pathlib import Path
from typing import Optional

from PySide6.QtCore import QByteArray, QSize, Qt, QThread, QTimer, Signal
from PySide6.QtGui import QAction, QCloseEvent, QGuiApplication, QIcon, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QSystemTrayIcon,
    QVBoxLayout,
    QWidget,
)

from .. import native
from ..access import AccessManager
from ..config import APP_BUILD, APP_CN, APP_NAME, APP_VERSION, Config, resource_path
from ..logbus import LogBus
from ..transfer import FileShareServer, _first_lan_ip
from ..wifi import HotspotRuntime, HotspotSpec, WiFiDirectHotspot
from . import theme
from .pages import AccessPage, DashboardPage, DevicesPage, HelpPage, LogsPage, SettingsPage, TransferPage
from .widgets import Dot, FadeStack, HLine, NavItem, Pill, Toast, set_dark_titlebar

PAGE_META = [
    ("控制台", "创建并管理没有互联网的局域网热点"),
    ("在线设备", "查看已加入局域网的朋友设备"),
    ("权限管理", "允许或禁止指定设备访问本机"),
    ("文件传输", "局域网内互传文件，无需安装客户端"),
    ("设置", "网络名称、密码与运行选项"),
    ("运行日志", "完整的原生命令与事件记录"),
    ("帮助", "使用说明、原理与故障排查"),
]
NAV_EN = ["DASHBOARD", "DEVICES", "ACCESS", "TRANSFER", "SETTINGS", "LOGS", "HELP"]


class StartWorker(QThread):
    done = Signal(object)
    failed = Signal(str, str)

    def __init__(self, hotspot: WiFiDirectHotspot, spec: HotspotSpec, parent=None):
        super().__init__(parent)
        self._hotspot = hotspot
        self._spec = spec

    def run(self) -> None:
        try:
            self.done.emit(self._hotspot.start(self._spec))
        except Exception as e:  # noqa: BLE001
            self.failed.emit(str(e), traceback.format_exc())


class StopWorker(QThread):
    done = Signal()

    def __init__(self, hotspot: WiFiDirectHotspot, parent=None):
        super().__init__(parent)
        self._hotspot = hotspot

    def run(self) -> None:
        try:
            self._hotspot.stop()
        except Exception:
            pass
        self.done.emit()


class ScanWorker(QThread):
    done = Signal(object, float)
    failed = Signal(str)

    def __init__(self, ip: str, prefix: int, full: bool = True, parent=None):
        super().__init__(parent)
        self._ip = ip
        self._prefix = prefix
        self._full = full

    def run(self) -> None:
        try:
            t0 = time.perf_counter()
            hosts = native.scan_hosts(self._ip, self._prefix, full=self._full)
            self.done.emit(hosts, time.perf_counter() - t0)
        except Exception as e:  # noqa: BLE001
            self.failed.emit(str(e))


class CheckWorker(QThread):
    done = Signal(object)

    def __init__(self, if_index: int, parent=None):
        super().__init__(parent)
        self._if_index = if_index

    def run(self) -> None:
        result = {
            "forwarding": None,
            "ics_shared": None,
            "firewall": False,
            "admin": native.is_admin(),
        }
        try:
            if self._if_index:
                result["forwarding"] = native.get_forwarding(self._if_index)
        except Exception:
            pass
        try:
            ics = native.get_ics_state()
            if ics is not None:
                result["ics_shared"] = any(c.sharing_enabled for c in ics)
        except Exception:
            pass
        try:
            result["firewall"] = native.lan_firewall_exists()
        except Exception:
            pass
        self.done.emit(result)


class MainWindow(QMainWindow):
    def __init__(self, cfg: Config, bus: LogBus, shots_dir: str = "", demo: bool = False):
        super().__init__()
        self.cfg = cfg
        self.bus = bus
        self.shots_dir = shots_dir
        self.demo = demo
        self.runtime: Optional[HotspotRuntime] = None
        self.hotspot = WiFiDirectHotspot(bus.log)
        self.access = AccessManager(cfg, bus.log)
        self.share = FileShareServer(bus.log, access_cb=self.access.is_allowed)
        self._share_auto = False  # started automatically with the hotspot
        self._last_hosts: list = []
        self._busy = False
        self._scanning = False
        self._quitting = False
        self._close_hint_shown = False
        self._worker = None
        self._scan_worker = None
        self._check_worker = None
        self._toast: Optional[Toast] = None
        self._selected_page = 0
        self._scan_tick = 0

        self.setWindowTitle(f"{APP_NAME} · {APP_CN}")
        self.setWindowIcon(QIcon(str(resource_path("assets/icon.ico"))))
        self.setMinimumSize(980, 600)
        try:
            avail = QGuiApplication.primaryScreen().availableGeometry()
            target_w = min(1280, max(980, avail.width() - 40))
            target_h = min(840, max(600, avail.height() - 40))
            self.resize(target_w, target_h)
        except Exception:
            self.resize(1240, 800)

        if cfg.window_geometry:
            try:
                self.restoreGeometry(QByteArray.fromBase64(cfg.window_geometry.encode("ascii")))
            except Exception:
                pass

        self._build_ui()
        self._build_tray()
        self._load_adapters(initial=True)
        self._restore_page()
        self._apply_idle()
        self._log_banner()

        self._log_timer = QTimer(self)
        self._log_timer.setInterval(70)
        self._log_timer.timeout.connect(self._drain_logs)
        self._log_timer.start()

        self._uptime_timer = QTimer(self)
        self._uptime_timer.setInterval(1000)
        self._uptime_timer.timeout.connect(self._tick_uptime)
        self._uptime_timer.start()

        self._scan_timer = QTimer(self)
        self._scan_timer.setInterval(10_000)
        self._scan_timer.timeout.connect(self._auto_scan_tick)

        if self.demo:
            QTimer.singleShot(700, lambda: self.start_hotspot(auto=True))
        if self.shots_dir and not self.demo:
            QTimer.singleShot(1200, lambda: self._capture_next(0))

    # ------------------------------------------------------------------
    def _build_ui(self) -> None:
        root = QWidget()
        root.setObjectName("Root")
        self.setCentralWidget(root)
        outer = QHBoxLayout(root)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        sidebar = QFrame()
        sidebar.setObjectName("Sidebar")
        sidebar.setFixedWidth(228)
        sv = QVBoxLayout(sidebar)
        sv.setContentsMargins(14, 22, 14, 16)
        sv.setSpacing(4)

        brand = QHBoxLayout()
        brand.setContentsMargins(10, 0, 0, 0)
        brand.setSpacing(11)
        logo = QLabel()
        pm = QPixmap(str(resource_path("assets/logo.png")))
        if not pm.isNull():
            logo.setPixmap(pm.scaled(40, 40, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
        brand.addWidget(logo)
        names = QVBoxLayout()
        names.setSpacing(0)
        b1 = QLabel(APP_NAME)
        b1.setObjectName("Brand")
        b2 = QLabel("ISOLATED LAN")
        b2.setObjectName("BrandSub")
        names.addWidget(b1)
        names.addWidget(b2)
        brand.addLayout(names)
        brand.addStretch(1)
        sv.addLayout(brand)
        sv.addSpacing(26)

        self.nav_group = QButtonGroup(self)
        self.nav_group.setExclusive(True)
        self.nav_items: list[NavItem] = []
        for i, (title, _sub) in enumerate(PAGE_META):
            en = NAV_EN[i]
            item = NavItem(title, en)
            self.nav_group.addButton(item, i)
            self.nav_items.append(item)
            sv.addWidget(item)
            item.clicked.connect(lambda _=False, idx=i: self.navigate(idx))
        sv.addStretch(1)

        foot = QFrame()
        foot.setObjectName("CardSoft")
        fv = QVBoxLayout(foot)
        fv.setContentsMargins(13, 11, 13, 11)
        fv.setSpacing(7)
        row = QHBoxLayout()
        row.setSpacing(7)
        self.admin_dot = Dot(theme.WARN, 7)
        self.admin_text = QLabel("正在检查权限…")
        self.admin_text.setObjectName("Tiny")
        row.addWidget(self.admin_dot)
        row.addWidget(self.admin_text)
        row.addStretch(1)
        fv.addLayout(row)
        row2 = QHBoxLayout()
        row2.setSpacing(7)
        row2.addWidget(Dot(theme.ACCENT, 7))
        eng = QLabel("Wi-Fi Direct 引擎")
        eng.setObjectName("Tiny")
        row2.addWidget(eng)
        row2.addStretch(1)
        fv.addLayout(row2)
        ver = QLabel(f"v{APP_VERSION} · build {APP_BUILD}")
        ver.setObjectName("Tiny")
        fv.addWidget(ver)
        sv.addWidget(foot)
        outer.addWidget(sidebar)

        content = QWidget()
        content.setObjectName("Content")
        cv = QVBoxLayout(content)
        cv.setContentsMargins(30, 20, 30, 0)
        cv.setSpacing(0)

        header = QHBoxLayout()
        header.setContentsMargins(2, 0, 2, 14)
        header.setSpacing(12)
        hv = QVBoxLayout()
        hv.setSpacing(2)
        self.page_title = QLabel("控制台")
        self.page_title.setObjectName("PageTitle")
        self.page_sub = QLabel(PAGE_META[0][1])
        self.page_sub.setObjectName("PageSub")
        hv.addWidget(self.page_title)
        hv.addWidget(self.page_sub)
        header.addLayout(hv)
        header.addStretch(1)
        self.uptime_pill = Pill("00:00:00", "neutral")
        self.uptime_pill.hide()
        self.header_pill = Pill("已停止", "neutral")
        self.quick_stop = QPushButton("停止热点")
        self.quick_stop.setObjectName("Danger")
        self.quick_stop.setFixedHeight(32)
        self.quick_stop.setVisible(False)
        self.quick_stop.clicked.connect(self.stop_hotspot)
        header.addWidget(self.uptime_pill)
        header.addWidget(self.header_pill)
        header.addWidget(self.quick_stop)
        cv.addLayout(header)
        cv.addWidget(HLine())

        self.stack = FadeStack()
        self.dashboard = DashboardPage()
        self.devices = DevicesPage()
        self.access_page = AccessPage(self.access)
        self.transfer_page = TransferPage(self.cfg, self.share)
        self.settings = SettingsPage()
        self.logs = LogsPage()
        self.help = HelpPage()
        for p in (
            self.dashboard,
            self.devices,
            self.access_page,
            self.transfer_page,
            self.settings,
            self.logs,
            self.help,
        ):
            self.stack.addWidget(p)
        cv.addWidget(self.stack, 1)

        # bottom status bar
        bar = QWidget()
        bar.setFixedHeight(34)
        bl = QHBoxLayout(bar)
        bl.setContentsMargins(4, 0, 4, 0)
        bl.setSpacing(8)
        self.bar_dot = Dot(theme.MUTED2, 7)
        bl.addWidget(self.bar_dot)
        self.bar_state = QLabel("纯局域网 · 未启动")
        self.bar_state.setObjectName("Tiny")
        bl.addWidget(self.bar_state)
        bl.addWidget(self._sep())
        self.bar_engine = QLabel("引擎 Wi-Fi Direct")
        self.bar_engine.setObjectName("Tiny")
        bl.addWidget(self.bar_engine)
        bl.addStretch(1)
        self.bar_clients = QLabel("设备 0")
        self.bar_clients.setObjectName("Tiny")
        self.bar_uptime = QLabel("运行 00:00:00")
        self.bar_uptime.setObjectName("Tiny")
        bl.addWidget(self.bar_clients)
        bl.addWidget(self._sep())
        bl.addWidget(self.bar_uptime)
        bl.addWidget(self._sep())
        v = QLabel(f"v{APP_VERSION}")
        v.setObjectName("Tiny")
        bl.addWidget(v)
        cv.addWidget(bar)
        outer.addWidget(content, 1)

        self.dashboard.start_requested.connect(self.start_hotspot)
        self.dashboard.stop_requested.connect(self.stop_hotspot)
        self.dashboard.refresh_requested.connect(self._load_adapters)
        self.dashboard.adapter_changed.connect(self._on_adapter_changed)
        self.dashboard.copy_requested.connect(self._copy_connection)
        self.dashboard.settings_requested.connect(lambda: self.navigate(4))
        self.dashboard.recheck_requested.connect(self._run_checks)
        self.devices.scan_requested.connect(lambda: self.scan_now(manual=True))
        self.devices.auto_changed.connect(self._on_auto_changed)
        self.access_page.notice.connect(self.bus.log)
        self.access_page.rules_changed.connect(self._on_access_changed)
        self.transfer_page.notice.connect(self.bus.log)
        self.transfer_page.start_requested.connect(self._start_share)
        self.transfer_page.stop_requested.connect(self._stop_share)
        self.transfer_page.folder_changed.connect(self._on_share_folder)
        self.settings.save_requested.connect(self._save_settings)
        self.settings.open_config.connect(lambda: self._open_dir(self.cfg.config_path.parent))
        self.settings.open_logs.connect(lambda: self._open_dir(self.bus.path.parent if self.bus.path else self.cfg.config_path.parent))
        self.logs.export_requested.connect(self._export_logs)
        self.settings.load(self.cfg)

        self._toast = Toast(self)

    def _sep(self) -> QLabel:
        s = QLabel("·")
        s.setObjectName("Tiny")
        return s

    # ------------------------------------------------------------------
    def _build_tray(self) -> None:
        self.tray = QSystemTrayIcon(QIcon(str(resource_path("assets/icon.ico"))), self)
        self.tray.setToolTip(f"{APP_NAME} · 已停止")
        menu = QMenu()
        self.act_show = QAction("显示主界面", self)
        self.act_show.triggered.connect(self._show_window)
        self.act_toggle = QAction("启动热点", self)
        self.act_toggle.triggered.connect(self._tray_toggle)
        act_settings = QAction("设置", self)
        act_settings.triggered.connect(lambda: (self._show_window(), self.navigate(4)))
        act_about = QAction("关于 LANLink", self)
        act_about.triggered.connect(lambda: (self._show_window(), self.navigate(6)))
        act_quit = QAction("退出", self)
        act_quit.triggered.connect(self._quit)
        menu.addAction(self.act_show)
        menu.addAction(self.act_toggle)
        menu.addAction(act_settings)
        menu.addSeparator()
        menu.addAction(act_about)
        menu.addAction(act_quit)
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(self._tray_activated)
        if QSystemTrayIcon.isSystemTrayAvailable():
            self.tray.show()

    def _tray_toggle(self) -> None:
        if self.runtime:
            self.stop_hotspot()
        else:
            self.start_hotspot()

    def _tray_activated(self, reason) -> None:
        if reason in (QSystemTrayIcon.ActivationReason.DoubleClick, QSystemTrayIcon.ActivationReason.Trigger):
            self._show_window()

    def _show_window(self) -> None:
        self.showNormal()
        self.raise_()
        self.activateWindow()

    # ------------------------------------------------------------------
    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        set_dark_titlebar(self)
        try:
            self.dashboard.orb.set_paused(False)
        except Exception:
            pass

    def hideEvent(self, event) -> None:  # noqa: N802
        super().hideEvent(event)
        try:
            self.dashboard.orb.set_paused(True)
        except Exception:
            pass

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802
        if not self._quitting and self.cfg.close_to_tray and self.tray.isVisible():
            event.ignore()
            self.hide()
            if not self._close_hint_shown:
                self._close_hint_shown = True
                self.tray.showMessage(APP_NAME, "程序仍在后台运行，热点会继续工作。", QSystemTrayIcon.MessageIcon.Information, 2500)
            return
        self._shutdown()
        event.accept()
        QApplication.instance().quit()

    def _quit(self) -> None:
        self._quitting = True
        self.close()

    def _shutdown(self) -> None:
        if self._quitting and getattr(self, "_shutdown_done", False):
            return
        self._shutdown_done = True
        self._quitting = True
        try:
            self._log_timer.stop()
            self._uptime_timer.stop()
            self._scan_timer.stop()
        except Exception:
            pass
        for worker in (self._scan_worker, self._check_worker, self._worker):
            try:
                if worker is not None and worker.isRunning():
                    worker.wait(6000)
            except Exception:
                pass
        if self.runtime:
            self.bus.log("info", "退出程序：正在停止热点…")
            try:
                self.hotspot.stop()
            except Exception:
                pass
            self.runtime = None
        # file sharing + access control cleanup
        try:
            self.share.stop()
        except Exception:
            pass
        try:
            self.access.clear_all()
        except Exception:
            pass
        try:
            self.cfg.window_geometry = bytes(self.saveGeometry().toBase64()).decode("ascii")
        except Exception:
            pass
        self.cfg.save()
        self.bus.log("info", "配置已保存，LANLink 退出。")
        try:
            self.tray.hide()
        except Exception:
            pass
        try:
            self.bus.close()
        except Exception:
            pass

    # ------------------------------------------------------------------
    def navigate(self, index: int) -> None:
        if not (0 <= index < self.stack.count()):
            return
        self._selected_page = index
        self.stack.fade_to(index)
        for i, item in enumerate(self.nav_items):
            item.setChecked(i == index)
        title, sub = PAGE_META[index]
        self.page_title.setText(title)
        self.page_sub.setText(sub)
        self.cfg.last_page = index
        if index == 1 and self.runtime:
            self.scan_now()

    def _restore_page(self) -> None:
        idx = max(0, min(len(PAGE_META) - 1, int(self.cfg.last_page or 0)))
        self.navigate(idx)

    def _open_dir(self, path) -> None:
        try:
            os.startfile(str(path))
        except Exception as e:
            self._show_error("无法打开目录", str(e))

    # ------------------------------------------------------------------
    def _log_banner(self) -> None:
        self.bus.log("info", "──────────────────────────────────────────────")
        self.bus.log("info", f"{APP_NAME} {APP_CN} v{APP_VERSION} · build {APP_BUILD}")
        self.bus.log("info", f"系统：{platform.platform()}")
        self.bus.log("info", f"Python：{sys.version.split()[0]} · 管理员权限：{'是' if native.is_admin() else '否'}")
        self.bus.log("info", f"配置文件：{self.cfg.config_path}")
        self.bus.log("info", "──────────────────────────────────────────────")
        if native.is_admin():
            self.admin_text.setText("管理员权限")
            self.admin_dot.set_color(theme.OK)
        else:
            self.admin_text.setText("权限受限")
            self.admin_dot.set_color(theme.ERR)

    def _drain_logs(self) -> None:
        entries = self.bus.drain()
        if entries:
            self.logs.add_entries(entries)

    # ------------------------------------------------------------------
    def _load_adapters(self, initial: bool = False) -> None:
        try:
            adapters = native.host_wifi_adapters()
            wlan = native.wifi_adapter_details()
        except Exception as e:
            self.bus.log("error", f"枚举网卡失败：{e}")
            adapters, wlan = [], {}
        if initial:
            self.bus.log("info", f"枚举到 {len(adapters)} 块可用的无线网卡。")
            for a in adapters:
                w = wlan.get(a.guid)
                extra = f" · 已连接 {w.ssid}" if w and w.ssid else ""
                self.bus.log("debug", f"  #{a.if_index} {a.name} · {a.description} · {a.status_text}{extra} · {a.mac}")
            if not adapters:
                self.bus.log("warn", "未找到可创建热点的无线网卡。")
        selected = self.cfg.adapter_guid
        if not any(a.guid == selected for a in adapters):
            up = next((a for a in adapters if a.is_up), None)
            selected = (up or (adapters[0] if adapters else None)).guid if adapters else ""
        self.dashboard.set_adapters(adapters, wlan, selected)
        if selected and selected != self.cfg.adapter_guid:
            self.cfg.adapter_guid = selected
            try:
                self.cfg.save()
            except Exception:
                pass

    def _on_adapter_changed(self, guid: str) -> None:
        self.cfg.adapter_guid = guid
        try:
            self.cfg.save()
        except Exception:
            pass
        ad = native.find_adapter_by_guid(guid)
        if ad:
            self.bus.log("info", f"已选择宿主网卡：{ad.name} (#{ad.if_index})")

    # ------------------------------------------------------------------
    def _set_busy(self, busy: bool, text: str = "") -> None:
        self._busy = busy
        self.dashboard.set_busy(busy, text or "正在启动…")
        self.quick_stop.setEnabled(not busy)
        if busy:
            self.header_pill.set_kind("blue", text.replace("…", "") or "处理中")
            QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        else:
            QApplication.restoreOverrideCursor()
            self._update_header()

    def start_hotspot(self, auto: bool = False) -> None:
        if self._busy or self.runtime:
            return
        if len(self.cfg.ssid.encode("utf-8")) > 32 or not self.cfg.ssid.strip():
            self._show_error("网络名称无效", "请到「设置」中填写有效的 SSID。")
            self.navigate(4)
            return
        guid = self.dashboard.selected_guid()
        ad = native.find_adapter_by_guid(guid) if guid else None
        if ad is None:
            self._show_error("没有可用网卡", "未找到可用于创建热点的无线网卡。")
            return
        if ad.status != 1:
            ups = [a for a in native.host_wifi_adapters() if a.is_up and a.guid != ad.guid]
            if len(ups) == 1:
                self.bus.log(
                    "warn",
                    f"所选网卡「{ad.name}」当前未连接，自动改用已连接的「{ups[0].name}」创建热点。",
                )
                ad = ups[0]
                self.cfg.adapter_guid = ad.guid
                self.dashboard.set_selected_guid(ad.guid)
                try:
                    self.cfg.save()
                except Exception:
                    pass
        spec = HotspotSpec(
            ssid=self.cfg.ssid,
            password=self.cfg.password,
            if_index=ad.if_index,
            if_guid=ad.guid,
            exclusive_wifi=self.cfg.exclusive_wifi,
            set_private=self.cfg.set_private,
            disable_forwarding=self.cfg.disable_forwarding,
            ensure_no_ics=self.cfg.ensure_no_ics,
            open_firewall=self.cfg.open_firewall,
            perf_wireless=self.cfg.perf_wireless,
            perf_power=self.cfg.perf_power,
            perf_tcp=self.cfg.perf_tcp,
        )
        self.bus.log("info", "──────────── 启动局域网 ────────────")
        self._set_busy(True, "正在启动…")
        worker = StartWorker(self.hotspot, spec, self)
        worker.done.connect(self._on_started)
        worker.failed.connect(self._on_start_failed)
        worker.finished.connect(self._on_start_worker_finished)
        self._worker = worker
        worker.start()

    def _on_start_worker_finished(self) -> None:
        self._worker = None

    def _on_started(self, runtime: HotspotRuntime) -> None:
        self.runtime = runtime
        self.cfg._self_ip = runtime.ip  # excluded from access-control decisions
        self._busy = False
        self._set_busy(False)
        self.dashboard.set_running(runtime, "00:00:00", 0)
        self.devices.set_running(True, runtime.ssid)
        self.devices.set_auto(self.cfg.auto_scan)
        self.quick_stop.setVisible(True)
        self.uptime_pill.setVisible(True)
        self.bar_dot.set_color(theme.OK)
        self.bar_state.setText("纯局域网 · 运行中")
        self.bar_engine.setText(f"Wi-Fi Direct · {runtime.ip}")
        self._update_tray()
        self._update_header()
        self._make_qr(runtime)
        self._run_checks()
        self.bus.log("ok", f"局域网已就绪：{runtime.ssid} · {runtime.ip} · 客户端无法访问互联网。")
        self._toast_message("局域网已开启")
        self._scan_timer.start()
        self.scan_now()
        # file sharing: auto-start with the hotspot when enabled
        if getattr(self.cfg, "share_enabled", False) and not self.share.running:
            self._start_share(auto=True)
        if self.shots_dir and self.demo:
            QTimer.singleShot(1400, lambda: self._capture_next(0))

    def _on_start_failed(self, message: str, tb: str) -> None:
        self._busy = False
        self._set_busy(False)
        self.bus.log("error", f"启动失败：{message}")
        self.bus.log("debug", tb.replace("\n", " | ")[:1200])
        self._apply_idle()
        if not self.demo:
            self._show_error("无法启动局域网", message, tb)
        if self.shots_dir and self.demo:
            QTimer.singleShot(800, lambda: self._capture_next(0))

    def stop_hotspot(self) -> None:
        if self._busy or not self.runtime:
            return
        self.bus.log("info", "──────────── 停止局域网 ────────────")
        self._scan_timer.stop()
        self._set_busy(True, "正在停止…")
        worker = StopWorker(self.hotspot, self)
        worker.done.connect(self._on_stopped)
        worker.finished.connect(self._on_stop_worker_finished)
        self._worker = worker
        worker.start()

    def _on_stop_worker_finished(self) -> None:
        self._worker = None

    def _on_stopped(self) -> None:
        self.runtime = None
        self._busy = False
        self._set_busy(False)
        self.quick_stop.setVisible(False)
        self.uptime_pill.setVisible(False)
        self.bar_dot.set_color(theme.MUTED2)
        self.bar_state.setText("纯局域网 · 未启动")
        self.bar_engine.setText("引擎 Wi-Fi Direct")
        self.bar_uptime.setText("运行 00:00:00")
        self.dashboard.set_running(None)
        self._refresh_idle_info()
        self.devices.set_running(False)
        self.devices.set_hosts([], 0.0, "—")
        self.dashboard.set_clients(0)
        # access control: release firewall block rules when the LAN is gone
        try:
            self.access.clear_all()
        except Exception as e:  # noqa: BLE001
            self.bus.log("warn", f"权限：清理防火墙规则失败：{e}")
        self._last_hosts = []
        self.access_page.set_hosts([], False)
        self.access_page.refresh()
        # file sharing: stop the auto-started share with the hotspot
        if self._share_auto:
            self._stop_share()
        elif self.share.running:
            # manually started share survives; refresh its URL (host IP may change)
            self.transfer_page.set_running(self._share_url())
        self._update_tray()
        self._update_header()
        self._set_checks_idle()
        self._toast_message("热点已停止")
        QTimer.singleShot(400, self._load_adapters)

    def _apply_idle(self) -> None:
        self.dashboard.set_running(None)
        self._refresh_idle_info()
        self.devices.set_running(False)
        self.quick_stop.setVisible(False)
        self.uptime_pill.setVisible(False)
        self.bar_dot.set_color(theme.MUTED2)
        self.bar_state.setText("纯局域网 · 未启动")
        self._update_tray()
        self._update_header()
        self._set_checks_idle()

    def _refresh_idle_info(self) -> None:
        self.dashboard.st_ssid.set_value(self.cfg.ssid)
        self.dashboard.row_ssid.set_value(self.cfg.ssid)
        self.dashboard.row_pwd.set_secret(self.cfg.password)

    def _set_checks_idle(self) -> None:
        self.dashboard.set_checks(None, None, False, native.is_admin(), idle=True)

    # ------------------------------------------------------------------
    def _update_header(self) -> None:
        if self._busy:
            return
        if self.runtime:
            self.header_pill.set_kind("ok", "● 运行中")
            self.uptime_pill.set_kind("accent", self._uptime_text())
        else:
            self.header_pill.set_kind("neutral", "● 已停止")
        self.bar_clients.setText(f"设备 {self.devices.count()}")
        self.dashboard.set_clients(self.devices.count())
        self.bar_uptime.setText(f"运行 {self._uptime_text() if self.runtime else '00:00:00'}")

    def _update_tray(self) -> None:
        if self.runtime:
            self.tray.setToolTip(f"{APP_NAME} · {self.runtime.ssid} · 运行中")
            self.act_toggle.setText("停止热点")
        else:
            self.tray.setToolTip(f"{APP_NAME} · 已停止")
            self.act_toggle.setText("启动热点")

    def _uptime_text(self) -> str:
        if not self.runtime:
            return "00:00:00"
        sec = max(0, int(time.time() - self.runtime.started_at))
        h, rem = divmod(sec, 3600)
        m, s = divmod(rem, 60)
        return f"{h:02d}:{m:02d}:{s:02d}"

    def _tick_uptime(self) -> None:
        if not self.runtime:
            return
        text = self._uptime_text()
        self.uptime_pill.set_kind("accent", text)
        self.dashboard.set_uptime(text)
        self.bar_uptime.setText(f"运行 {text}")

    # ------------------------------------------------------------------
    def _make_qr(self, runtime: HotspotRuntime) -> None:
        try:
            import qrcode
            from PIL import Image
            from qrcode.image.pil import PilImage

            def esc(s: str) -> str:
                out = []
                for ch in s:
                    if ch in "\\;,:\"":
                        out.append("\\")
                    out.append(ch)
                return "".join(out)

            payload = f"WIFI:T:WPA;S:{esc(runtime.ssid)};P:{esc(runtime.password)};;"
            qr = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_M, box_size=10, border=2)
            qr.add_data(payload)
            qr.make(fit=True)
            img = qr.make_image(image_factory=PilImage, fill_color="#0b1220", back_color="#ffffff").convert("RGB")
            side = 190
            img = img.resize((side, side), Image.Resampling.NEAREST)
            buf = io.BytesIO()
            img.save(buf, format="PNG")
            pm = QPixmap()
            pm.loadFromData(buf.getvalue(), "PNG")
            self.dashboard.set_qr(pm)
            self.bus.log("debug", "已生成 Wi-Fi 连接二维码。")
        except Exception as e:
            self.bus.log("warn", f"生成二维码失败：{e}")
            self.dashboard.set_qr(None)

    def _copy_connection(self) -> None:
        if not self.runtime:
            return
        text = f"网络名称: {self.runtime.ssid}\n密码: {self.runtime.password}\n本机地址: {self.runtime.ip}\n"
        QApplication.clipboard().setText(text)
        self._toast_message("连接信息已复制")

    # ------------------------------------------------------------------
    def _worker_alive(self, worker) -> bool:
        try:
            return worker is not None and worker.isRunning()
        except RuntimeError:
            return False

    def scan_now(self, manual: bool = False) -> None:
        if not self.runtime or self._scanning:
            return
        if not manual and not self.devices.auto_enabled():
            return
        if self._worker_alive(self._scan_worker):
            return
        self._scanning = True
        self._scan_tick += 1
        # First tick and manual refreshes sweep the whole subnet; the ticks
        # in between only probe ARP neighbours so a running game is not
        # disturbed by 254 pings every 10 seconds.
        full = manual or (self._scan_tick - 1) % 3 == 0
        self.devices.scan_btn.setEnabled(False)
        self.devices.scan_btn.setText("扫描中…")
        worker = ScanWorker(self.runtime.ip, self.runtime.prefix, full=full, parent=self)
        worker.done.connect(self._on_scanned)
        worker.failed.connect(self._on_scan_failed)
        worker.finished.connect(self._on_scan_finished)
        self._scan_worker = worker
        worker.start()

    def _on_scan_finished(self) -> None:
        self._scanning = False
        self._scan_worker = None

    def _on_scanned(self, hosts, elapsed: float) -> None:
        self._scanning = False
        self.devices.scan_btn.setEnabled(True)
        self.devices.scan_btn.setText("扫描设备")
        when = time.strftime("%H:%M:%S")
        self.devices.set_hosts(hosts, elapsed, when)
        self.dashboard.set_clients(len(hosts))
        self.bar_clients.setText(f"设备 {len(hosts)}")
        # access control: refresh the permission page and reconcile firewall rules
        self._last_hosts = list(hosts)
        self.access_page.set_hosts(hosts, bool(self.runtime))
        try:
            self.access.sync(hosts, active=bool(self.runtime))
            self.access_page.refresh()
        except Exception as e:  # noqa: BLE001
            self.bus.log("warn", f"权限：同步防火墙规则失败：{e}")
        self.bus.log(
            "info",
            f"扫描完成：{len(hosts)} 台设备 · {elapsed * 1000:.0f} ms · {self.runtime.ip if self.runtime else ''}",
        )
        for h in hosts:
            self.bus.log("debug", f"  {h.ip:<15} {h.mac or '—':<18} {h.name or '—'}  {h.rtt_ms:.0f} ms" if h.rtt_ms else f"  {h.ip:<15} {h.mac or '—':<18} {h.name or '—'}")

    def _on_scan_failed(self, message: str) -> None:
        self._scanning = False
        self.devices.scan_btn.setEnabled(True)
        self.devices.scan_btn.setText("扫描设备")
        self.bus.log("warn", f"扫描失败：{message}")

    def _auto_scan_tick(self) -> None:
        if self.runtime and self._selected_page == 1:
            self.scan_now()

    def _on_auto_changed(self, value: bool) -> None:
        self.cfg.auto_scan = value
        try:
            self.cfg.save()
        except Exception:
            pass
        if value and self.runtime and self._selected_page == 1:
            self.scan_now(manual=True)

    # ------------------------------------------------------------------
    # access control (权限管理)
    def _on_access_changed(self) -> None:
        try:
            self.access.sync(self._last_hosts, active=bool(self.runtime))
        except Exception as e:  # noqa: BLE001
            self.bus.log("warn", f"权限：同步防火墙规则失败：{e}")
        self.access_page.refresh()

    # ------------------------------------------------------------------
    # file sharing (文件传输)
    def _share_url(self) -> str:
        host = self.runtime.ip if self.runtime else _first_lan_ip()
        return self.share.url(host)

    def _start_share(self, auto: bool = False) -> None:
        if self.share.running:
            return
        try:
            folder = self.cfg.share_dir or None
            port = int(self.cfg.share_port or 8765)
            self.share.start(port=port, folder=folder)
        except Exception as e:  # noqa: BLE001
            self.bus.log("error", f"文件分享启动失败：{e}")
            if not auto:
                self._show_error("无法启动文件分享", str(e))
            self.transfer_page.set_stopped()
            return
        self._share_auto = auto
        self.transfer_page.set_running(self._share_url())

    def _stop_share(self) -> None:
        if not self.share.running:
            return
        self.share.stop()
        self._share_auto = False
        self.transfer_page.set_stopped()

    def _on_share_folder(self, path: str) -> None:
        was_running = self.share.running
        if was_running:
            self.share.stop()
        self.cfg.share_dir = path
        try:
            self.cfg.save()
        except Exception:
            pass
        self.share.set_folder(Path(path))
        self.transfer_page.set_folder(path)
        self.bus.log("info", f"文件分享目录已更换：{path}")
        if was_running:
            self._start_share(auto=self._share_auto)
        else:
            self.transfer_page.refresh_files()

    # ------------------------------------------------------------------
    def _run_checks(self) -> None:
        if not self.runtime:
            self._set_checks_idle()
            return
        if self._worker_alive(self._check_worker):
            return
        self.dashboard.chk_forward.set_state(None, "检查中")
        self.dashboard.chk_ics.set_state(None, "检查中")
        self.dashboard.chk_fw.set_state(None, "检查中")
        worker = CheckWorker(self.runtime.if_index, self)
        worker.done.connect(self._on_checked)
        worker.finished.connect(self._on_check_worker_finished)
        self._check_worker = worker
        worker.start()

    def _on_check_worker_finished(self) -> None:
        self._check_worker = None

    def _on_checked(self, result: dict) -> None:
        perf = None
        report = getattr(self.hotspot, "perf_report", None)
        if report is not None:
            if report.applied:
                head = "、".join(report.applied[:2])
                tail = "…" if len(report.applied) > 2 else ""
                perf = (True, f"已优化 {len(report.applied)} 项", f"{head}{tail}")
            elif report.warnings:
                perf = (False, "部分失败", report.warnings[0][:48])
            else:
                perf = (None, "未启用", "可在「设置 → 性能优化」中开启")
        self.dashboard.set_checks(
            result.get("forwarding"),
            result.get("ics_shared"),
            bool(result.get("firewall")),
            bool(result.get("admin")),
            perf=perf,
        )
        fwd = result.get("forwarding")
        ics = result.get("ics_shared")
        self.bus.log(
            "info",
            f"局域网保障检查：转发={'禁用' if fwd is False else ('开启' if fwd else '未知')} · "
            f"ICS={'共享中' if ics else ('关闭' if ics is False else '未知')} · "
            f"防火墙规则={'已生效' if result.get('firewall') else '未生效'} · "
            f"性能优化={(f'已启用 {len(report.applied)} 项' if report and report.applied else '未启用')}",
        )

    # ------------------------------------------------------------------
    def _save_settings(self) -> None:
        res = self.settings.validate()
        if res is None:
            return
        old_ssid, old_pwd = self.cfg.ssid, self.cfg.password
        old_autostart = self.cfg.auto_start
        self.settings.apply_to(self.cfg)
        try:
            self.cfg.save()
        except Exception as e:
            self._show_error("保存失败", str(e))
            return
        if old_autostart != self.cfg.auto_start:
            from ..config import set_auto_start

            ok, detail = set_auto_start(self.cfg.auto_start)
            if ok:
                self.bus.log(
                    "ok",
                    "开机自动启动已开启。" if self.cfg.auto_start else "开机自动启动已关闭。",
                )
            else:
                self.bus.log("warn", f"设置开机自动启动失败：{detail}")
                self.settings.sw_autostart.set_value(old_autostart)
                self.cfg.auto_start = old_autostart
        self._refresh_idle_info()
        if self.runtime:
            self._toast_message("设置已保存，将在下次启动生效" if (old_ssid, old_pwd) != (self.cfg.ssid, self.cfg.password) else "设置已保存")
        else:
            self._toast_message("设置已保存")
        self.bus.log("ok", f"设置已保存：SSID={self.cfg.ssid} · 密码长度={len(self.cfg.password)}")

    def _export_logs(self) -> None:
        default = f"LANLink-{time.strftime('%Y%m%d-%H%M%S')}.txt"
        path, _ = QFileDialog.getSaveFileName(self, "导出运行日志", default, "文本文件 (*.txt);;所有文件 (*.*)")
        if not path:
            return
        try:
            with open(path, "w", encoding="utf-8") as f:
                f.write(self.logs.plain_text())
            self._toast_message("日志已导出")
        except Exception as e:
            self._show_error("导出失败", str(e))

    # ------------------------------------------------------------------
    def _toast_message(self, text: str) -> None:
        if self._toast is not None:
            self._toast.show_message(text)

    def _show_error(self, title: str, message: str, details: str = "") -> None:
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Critical)
        box.setWindowTitle(title)
        box.setText(title)
        box.setInformativeText(message if len(message) < 1200 else message[:1200] + "…")
        if details:
            box.setDetailedText(details)
        box.setStandardButtons(QMessageBox.StandardButton.Ok)
        box.exec()

    # ------------------------------------------------------------------
    def _capture_next(self, index: int) -> None:
        pages = [
            (0, "dashboard"),
            (1, "devices"),
            (2, "access"),
            (3, "transfer"),
            (4, "settings"),
            (5, "logs"),
            (6, "help"),
        ]
        if index >= len(pages):
            self.bus.log("debug", "[shots] 全部截图完成，退出。")
            self._quitting = True
            self.close()
            return
        idx, name = pages[index]
        try:
            self.bus.log("debug", f"[shots] 切换到页面 {idx} ({name})")
            self.navigate(idx)
            delay = 1800 if idx == 1 else 700
            QTimer.singleShot(delay, lambda: self._grab_and_next(idx, name, index))
        except Exception:
            self.bus.log("error", "[shots] 切换页面失败：" + traceback.format_exc())

    def _grab_and_next(self, idx: int, name: str, index: int) -> None:
        try:
            os.makedirs(self.shots_dir, exist_ok=True)
            path = os.path.join(self.shots_dir, f"{name}.png")
            pm = QGuiApplication.primaryScreen().grabWindow(int(self.winId()))
            if pm.isNull():
                pm = self.grab()
            pm.save(path, "PNG")
            self.bus.log("debug", f"截图已保存：{path}")
        except Exception:
            self.bus.log("error", "[shots] 截图失败：" + traceback.format_exc())
        self._capture_next(index + 1)
