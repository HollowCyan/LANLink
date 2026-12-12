"""LANLink entry point."""
from __future__ import annotations

import argparse
import ctypes
import json
import os
import sys
import time
import traceback
from pathlib import Path


def _parse() -> argparse.Namespace:
    p = argparse.ArgumentParser(add_help=True)
    p.add_argument("--self-test", metavar="JSON", default="", help="run a hotspot self test and write a JSON report")
    p.add_argument("--shots", metavar="DIR", default="", help="capture UI screenshots to DIR and exit")
    p.add_argument("--demo", action="store_true", help="start the hotspot automatically (for screenshots)")
    p.add_argument("--no-elevate", action="store_true", help="continue without administrator rights (development)")
    p.add_argument("--minimized", action="store_true", help="start hidden in the system tray (auto-start mode)")
    p.add_argument("--version", action="store_true", help="print the version and exit")
    return p.parse_args()


def _install_crash_handler() -> None:
    """Write a crash report next to the logs instead of dying silently."""
    from lanlink.config import log_dir

    def _hook(exc_type, exc, tb) -> None:
        try:
            text = "".join(traceback.format_exception(exc_type, exc, tb))
            path = Path(log_dir()) / f"crash-{time.strftime('%Y%m%d-%H%M%S')}.log"
            path.write_text(
                f"LANLink crash report\n{time.strftime('%Y-%m-%d %H:%M:%S')}\n\n{text}",
                encoding="utf-8",
            )
            sys.__excepthook__(exc_type, exc, tb)
        except Exception:
            sys.__excepthook__(exc_type, exc, tb)

    sys.excepthook = _hook


def _self_test(path: str) -> int:
    from lanlink import native
    from lanlink.config import APP_VERSION, log_dir
    from lanlink.wifi import HotspotSpec, WiFiDirectHotspot

    report: dict = {
        "app": "LANLink",
        "version": APP_VERSION,
        "time": time.strftime("%Y-%m-%d %H:%M:%S"),
        "admin": native.is_admin(),
        "ok": False,
        "log": [],
    }

    def log(level: str, msg: str) -> None:
        report["log"].append(f"[{level}] {msg}")

    hotspot = None
    try:
        adapters = native.list_adapters()
        report["adapters"] = [
            {
                "index": a.if_index,
                "name": a.name,
                "description": a.description,
                "guid": a.guid,
                "type": a.if_type,
                "status": a.status,
                "mac": a.mac,
                "ipv4": a.ipv4,
            }
            for a in adapters
        ]
        report["host_wifi"] = [a.name for a in native.host_wifi_adapters()]
        report["wlan"] = [
            {
                "guid": w.guid,
                "description": w.description,
                "state": w.state,
                "ssid": w.ssid,
                "channel": w.channel,
                "signal": w.signal,
            }
            for w in native.list_wlan_interfaces()
        ]
        ics = native.get_ics_state()
        report["ics"] = None if ics is None else [
            {"name": c.name, "sharing": c.sharing_enabled, "type": c.sharing_type} for c in ics
        ]
        report["firewall_before"] = native.lan_firewall_exists()

        spec = HotspotSpec(
            ssid="LANLINK-SELFTEST",
            password="lanlink1234",
            set_private=False,
            disable_forwarding=True,
            ensure_no_ics=True,
            open_firewall=True,
        )
        hotspot = WiFiDirectHotspot(log)
        t0 = time.time()
        rt = hotspot.start(spec)
        report["start_seconds"] = round(time.time() - t0, 2)
        report["runtime"] = {
            "ssid": rt.ssid,
            "ip": rt.ip,
            "prefix": rt.prefix,
            "if_index": rt.if_index,
            "if_name": rt.if_name,
        }
        time.sleep(0.8)
        report["forwarding"] = native.get_forwarding(rt.if_index)
        report["firewall_after"] = native.lan_firewall_exists()
        report["ics_after"] = [
            {"name": c.name, "sharing": c.sharing_enabled} for c in (native.get_ics_state() or [])
        ]
        t1 = time.time()
        hosts = native.scan_hosts(rt.ip, rt.prefix)
        report["scan_seconds"] = round(time.time() - t1, 2)
        report["scan_hosts"] = [h.ip for h in hosts]
        report["wfd_adapter"] = (
            lambda a: {"index": a.if_index, "name": a.name, "ipv4": a.ipv4} if a else None
        )(native.wfd_adapter())
        hotspot.stop()
        report["stopped"] = True
        report["after_stop_wfd"] = native.wfd_adapter() is not None
        report["firewall_after_stop"] = native.lan_firewall_exists()
        report["ok"] = True
    except Exception as e:  # noqa: BLE001
        report["error"] = str(e)
        report["traceback"] = traceback.format_exc()
        if hotspot is not None:
            try:
                hotspot.stop()
            except Exception:
                pass
    out = Path(path)
    try:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception:
        pass
    return 0 if report.get("ok") else 1


_MUTEX = None


def _single_instance() -> bool:
    global _MUTEX
    try:
        kernel32 = ctypes.windll.kernel32
        _MUTEX = kernel32.CreateMutexW(None, False, "Local\\LANLink.SingleInstance")
        return kernel32.GetLastError() != 183
    except Exception:
        return True


def main() -> int:
    args = _parse()
    if args.version:
        from lanlink.config import APP_BUILD, APP_NAME, APP_VERSION, APP_AUTHOR, APP_EMAIL

        print(f"{APP_NAME} {APP_VERSION} (build {APP_BUILD})")
        print(f"Author: {APP_AUTHOR} <{APP_EMAIL}>")
        return 0
    if args.self_test:
        return _self_test(args.self_test)

    _install_crash_handler()

    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication, QMessageBox

    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("LANLink.IsolatedLan.1")
    except Exception:
        pass

    app = QApplication(sys.argv)
    app.setApplicationName("LANLink")
    app.setApplicationDisplayName("LANLink · 局域网直连")
    app.setOrganizationName("LANLink")
    app.setQuitOnLastWindowClosed(False)

    from lanlink import native
    from lanlink.config import Config, appdata_dir, log_dir
    from lanlink.logbus import LogBus
    from lanlink.ui import theme
    from lanlink.ui.main_window import MainWindow

    theme.apply_theme(app)

    if not native.is_admin() and not args.no_elevate:
        box = QMessageBox()
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle("需要管理员权限")
        box.setText("LANLink 需要管理员权限来配置防火墙、网卡与热点。")
        box.setInformativeText("是否以管理员身份重新启动？")
        yes = box.addButton("以管理员身份重启", QMessageBox.ButtonRole.AcceptRole)
        box.addButton("退出", QMessageBox.ButtonRole.RejectRole)
        box.exec()
        if box.clickedButton() is yes:
            if native.run_elevated(sys.argv[1:]):
                return 0
        return 1

    if not args.shots and not _single_instance():
        box = QMessageBox()
        box.setIcon(QMessageBox.Icon.Information)
        box.setWindowTitle("LANLink 已在运行")
        box.setText("LANLink 已经在运行。")
        box.setInformativeText("请在系统托盘或任务栏中切换到已有窗口。")
        box.exec()
        return 0

    cfg = Config.load()
    bus = LogBus(log_dir())
    window = MainWindow(cfg, bus, shots_dir=args.shots, demo=args.demo)
    if (cfg.start_minimized or args.minimized) and not args.shots and window.tray.isVisible():
        window.hide()
    else:
        window.show()
    code = app.exec()
    try:
        bus.close()
    except Exception:
        pass
    return int(code)


if __name__ == "__main__":
    sys.exit(main())
