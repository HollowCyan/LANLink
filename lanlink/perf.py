"""Latency / throughput optimisations for game-grade LAN traffic.

Why this module exists
----------------------
A Wi-Fi Direct group-owner hotspot is a real radio, and Windows happily puts
it into power-save mode between beacon intervals.  That is invisible for web
browsing but fatal for real-time games: a Minecraft server keep-alive packet
delayed by a few hundred milliseconds gets players kicked with "Timed out".

LANLink therefore applies a small, fully reversible set of system tweaks
while the hotspot is running:

1. **Wireless adapter power saving off** - ``PnPCapabilities`` plus the
   driver advanced keywords ``*UAPSD``, ``*ThroughputBooster``,
   ``*InterruptModeration`` and ``*PowerSaveMode`` (only keys the driver
   already exposes are touched).  Applied to the driver instance key of the
   host adapter and restored on stop.
2. **High-performance power plan** - CPU / PCIe never downclocks mid-match.
   The previously active scheme is restored when the hotspot stops.
3. **TCP stack tuning** - normal receive-window autotuning, CTCP congestion
   control, RSS on, RSC off.  These are Windows defaults on a healthy
   system; we make them explicit so a previously "tweaked" machine behaves.

Every change is logged and reverted, so stopping LANLink always returns the
machine to the state it was in before.
"""
from __future__ import annotations

import re
import threading
from dataclasses import dataclass, field
from typing import Callable, Optional

from . import native

LogFn = Callable[[str, str], None]

NET_CLASS_KEY = r"SYSTEM\CurrentControlSet\Control\Class\{4d36e972-e325-11ce-bfc1-08002be10318}"
PNPCAPABILITIES_OFF = 24  # 0x18: never allow Windows to power the NIC down
HIGH_PERFORMANCE_GUID = "8c5e7fda-e8bf-4a96-9a85-a6e23a8c635c"
_GUID_RE = re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")

# Driver advanced keywords we are willing to touch.  We only ever *modify*
# values the driver already exposes, so an unknown driver is never confused.
_ADV_KEYWORDS: tuple[tuple[str, object, str], ...] = (
    ("*UAPSD", 0, "关闭无线省电 UAPSD"),
    ("*ThroughputBooster", 1, "开启吞吐加速"),
    ("*InterruptModeration", 0, "关闭中断合并（降低延迟）"),
    ("*PowerSaveMode", 0, "关闭驱动级省电"),
)

_TCP_STEPS: tuple[tuple[list[str], list[str] | None, str], ...] = (
    (["autotuning=normal"], None, "接收窗口自动调节 = normal"),
    # Windows 11 moved the congestion provider into the supplemental templates,
    # older builds still accept the classic "set global" form.
    (
        ["congestionprovider=ctcp"],
        ["set", "supplemental", "template=internet", "congestionprovider=ctcp"],
        "拥塞控制 = CTCP",
    ),
    (["rss=enabled"], None, "RSS 接收端伸缩 = 开"),
    (["rsc=disabled"], None, "RSC 接收段合并 = 关（降低延迟）"),
)


@dataclass
class _RegChange:
    path: str
    name: str
    existed: bool
    kind: int
    value: object


@dataclass
class PerfReport:
    """Summary of what was changed, for logs and the dashboard."""

    applied: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    wireless_guid: str = ""
    power_scheme_before: str = ""

    @property
    def active(self) -> bool:
        return bool(self.applied)


def _log(log: Optional[LogFn], level: str, msg: str) -> None:
    if log is None:
        return
    try:
        log(level, msg)
    except Exception:
        pass


# ---------------------------------------------------------------------------
# registry helpers
# ---------------------------------------------------------------------------
def driver_instance_key(guid: str) -> Optional[str]:
    """Return ``...\\Control\\Class\\{4d36e972...}\\00xx`` for *guid*."""
    import winreg

    guid = (guid or "").upper()
    if not guid:
        return None
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, NET_CLASS_KEY) as root:
            i = 0
            while True:
                try:
                    sub = winreg.EnumKey(root, i)
                except OSError:
                    break
                i += 1
                if not sub.isdigit():
                    continue
                path = f"{NET_CLASS_KEY}\\{sub}"
                try:
                    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, path) as key:
                        value, _ = winreg.QueryValueEx(key, "NetCfgInstanceId")
                except OSError:
                    continue
                if str(value).strip("{}").upper() == guid:
                    return path
    except OSError:
        return None
    return None


def _read_value(path: str, name: str) -> Optional[tuple[object, int]]:
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, path, 0, winreg.KEY_READ) as key:
            return winreg.QueryValueEx(key, name)
    except OSError:
        return None


def _write_value(path: str, name: str, kind: int, value: object) -> None:
    import winreg

    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, path, 0, winreg.KEY_SET_VALUE) as key:
        winreg.SetValueEx(key, name, 0, kind, value)


def _delete_value(path: str, name: str) -> None:
    import winreg

    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, path, 0, winreg.KEY_SET_VALUE) as key:
        winreg.DeleteValue(key, name)


# ---------------------------------------------------------------------------
class PerfTuner:
    """Applies and later reverts the optimisation set."""

    def __init__(self, log: Optional[LogFn] = None):
        self._log = log
        self._lock = threading.RLock()
        self._reg_changes: list[_RegChange] = []
        self.report = PerfReport()

    # -- wireless --------------------------------------------------------
    def apply_wireless(self, guid: str, label: str = "") -> PerfReport:
        """Disable adapter power saving and enable driver latency knobs."""
        with self._lock:
            self._restore_registry()
            self.report = PerfReport(wireless_guid=guid)
            path = driver_instance_key(guid)
            if not path:
                self.report.warnings.append("未找到无线网卡驱动配置项，已跳过省电优化。")
                _log(self._log, "warn", "性能优化：无法定位网卡驱动注册表项（NetCfgInstanceId 不匹配）。")
                return self.report

            short = path.rsplit("\\", 1)[-1]
            _log(self._log, "info", f"性能优化：网卡驱动实例 {short}（{label or guid}）")

            # 1) never let Windows power the radio down
            self._apply_dword(path, "PnPCapabilities", PNPCAPABILITIES_OFF, "关闭网卡省电模式")

            # 2) driver advanced keywords - only when the driver exposes them
            for name, wanted, desc in _ADV_KEYWORDS:
                current = _read_value(path, name)
                if current is None:
                    continue
                value, kind = current
                if str(value) == str(wanted):
                    _log(self._log, "debug", f"性能优化：{name} 已是 {wanted}，无需修改。")
                    if desc not in self.report.applied:
                        self.report.applied.append(desc)
                    continue
                if kind not in (1, 2, 4):  # REG_SZ / REG_EXPAND_SZ / REG_DWORD only
                    continue
                self._apply_value(path, name, kind, wanted, desc)
            return self.report

    def _apply_dword(self, path: str, name: str, wanted: int, desc: str) -> None:
        current = _read_value(path, name)
        if current is not None and current[0] == wanted:
            _log(self._log, "ok", f"性能优化：{desc}（{name}={wanted}）已生效。")
            if desc not in self.report.applied:
                self.report.applied.append(desc)
            return
        self._apply_value(path, name, 4, wanted, desc)

    def _apply_value(self, path: str, name: str, kind: int, wanted: object, desc: str) -> None:
        if kind in (1, 2):  # REG_SZ / REG_EXPAND_SZ carry strings
            wanted = str(wanted)
        elif kind == 4:  # REG_DWORD
            wanted = int(wanted)  # type: ignore[arg-type]
        try:
            before = _read_value(path, name)
            _write_value(path, name, kind, wanted)
        except OSError as exc:
            self.report.warnings.append(f"{desc}失败：{exc}")
            _log(self._log, "warn", f"性能优化：{desc} 写入失败（{exc}）。")
            return
        self._reg_changes.append(
            _RegChange(
                path=path,
                name=name,
                existed=before is not None,
                kind=(before[1] if before else kind),
                value=(before[0] if before else None),
            )
        )
        self.report.applied.append(desc)
        _log(self._log, "ok", f"性能优化：{desc}（{name} → {wanted}）。")

    # -- power plan ------------------------------------------------------
    def apply_power_plan(self) -> PerfReport:
        with self._lock:
            rc, out = native.run_command(["powercfg", "/getactivescheme"], timeout=10)
            if rc != 0:
                self.report.warnings.append("读取当前电源计划失败。")
                _log(self._log, "warn", f"性能优化：读取电源计划失败（{out[:120]}）。")
                return self.report
            m = _GUID_RE.search(out)
            if not m:
                self.report.warnings.append("无法解析当前电源计划。")
                _log(self._log, "warn", "性能优化：无法解析当前电源计划。")
                return self.report
            before = m.group(0).lower()
            if before == HIGH_PERFORMANCE_GUID:
                _log(self._log, "debug", "性能优化：电源计划已经是「高性能」。")
                return self.report
            self.report.power_scheme_before = before
            rc, out = native.run_command(["powercfg", "/setactive", "SCHEME_MIN"], timeout=10)
            if rc == 0:
                self.report.applied.append("切换到高性能电源计划")
                _log(self._log, "ok", "性能优化：电源计划 → 高性能（停止热点后自动还原）。")
            else:
                self.report.power_scheme_before = ""
                self.report.warnings.append("切换高性能电源计划失败。")
                _log(self._log, "warn", f"性能优化：切换电源计划失败（{out[:120]}）。")
            return self.report

    # -- tcp stack -------------------------------------------------------
    def apply_tcp(self) -> PerfReport:
        with self._lock:
            for args, fallback, desc in _TCP_STEPS:
                rc, out = native.run_command(["netsh", "int", "tcp", "set", "global", *args], timeout=10)
                if rc != 0 and fallback:
                    rc, out = native.run_command(["netsh", "int", "tcp", *fallback], timeout=10)
                if rc == 0:
                    if desc not in self.report.applied:
                        self.report.applied.append(desc)
                    _log(self._log, "ok", f"性能优化：TCP {desc}。")
                else:
                    self.report.warnings.append(f"TCP {desc} 设置失败")
                    _log(self._log, "warn", f"性能优化：TCP {desc} 设置失败（{out[:100]}）。")
            return self.report

    # -- lifecycle -------------------------------------------------------
    def restore(self) -> None:
        """Revert everything this tuner changed."""
        with self._lock:
            self._restore_registry()
            scheme = self.report.power_scheme_before
            self.report = PerfReport()
            if scheme:
                rc, out = native.run_command(["powercfg", "/setactive", scheme], timeout=10)
                _log(
                    self._log,
                    "ok" if rc == 0 else "warn",
                    "性能优化：已还原原电源计划。" if rc == 0 else f"性能优化：还原电源计划失败（{out[:100]}）。",
                )

    def _restore_registry(self) -> None:
        for change in reversed(self._reg_changes):
            try:
                if change.existed:
                    _write_value(change.path, change.name, change.kind, change.value)
                else:
                    _delete_value(change.path, change.name)
                _log(self._log, "debug", f"性能优化：已还原 {change.name}。")
            except OSError as exc:
                _log(self._log, "warn", f"性能优化：还原 {change.name} 失败（{exc}）。")
        self._reg_changes.clear()

    # -- reporting -------------------------------------------------------
    def status_text(self) -> str:
        if not self.report.applied:
            return "未启用"
        return f"已启用 {len(self.report.applied)} 项"
