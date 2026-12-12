"""Wi-Fi Direct soft-AP engine used by LANLink."""
from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from typing import Callable, Optional

from . import native
from .perf import PerfTuner

LogFn = Callable[[str, str], None]


@dataclass
class HotspotSpec:
    ssid: str
    password: str
    if_index: int = 0
    if_guid: str = ""
    exclusive_wifi: bool = True
    set_private: bool = True
    disable_forwarding: bool = True
    ensure_no_ics: bool = True
    open_firewall: bool = True
    perf_wireless: bool = True
    perf_power: bool = True
    perf_tcp: bool = True


@dataclass
class HotspotRuntime:
    ssid: str
    password: str
    if_index: int
    if_name: str
    ip: str
    prefix: int
    wfd_description: str
    started_at: float


class HotspotError(RuntimeError):
    pass


class WiFiDirectHotspot:
    """Owns the Wi-Fi Direct advertisement publisher.

    Wi-Fi Direct creates a real group-owner AP, hands out 192.168.137.x
    addresses through the Windows DHCP service and does **not** route traffic
    to the Internet.  That is exactly the "LAN without Internet" behaviour we
    want.
    """

    def __init__(self, log: LogFn):
        self._log = log
        self._publisher = None
        self._handler = None
        self._token = None
        self._runtime: Optional[HotspotRuntime] = None
        self._disabled: list[tuple[int, str]] = []
        self._firewall_rule = False
        self._lock = threading.RLock()
        self.tuner = PerfTuner(log)
        self.perf_report = None

    # ------------------------------------------------------------------
    @property
    def running(self) -> bool:
        return self._runtime is not None

    @property
    def runtime(self) -> Optional[HotspotRuntime]:
        return self._runtime

    def _say(self, level: str, message: str) -> None:
        try:
            self._log(level, message)
        except Exception:
            pass

    # ------------------------------------------------------------------
    def start(self, spec: HotspotSpec) -> HotspotRuntime:
        with self._lock:
            if self._runtime is not None:
                return self._runtime
            self._disabled.clear()
            started = time.time()
            self._validate(spec)
            if spec.perf_power:
                self.tuner.apply_power_plan()
            self._prepare_adapter(spec)

            self._say("info", "正在启动 Wi-Fi Direct 组主设备（autonomous group owner）…")
            self._say(
                "cmd",
                f"WiFiDirectAdvertisementPublisher: SSID=\"{spec.ssid}\"  "
                f"auth=WPA2-PSK  passphrase=({len(spec.password)} chars)  legacy=on",
            )

            publisher = None
            try:
                last_error: Optional[Exception] = None
                for attempt in range(3):
                    publisher = self._create_publisher(spec)
                    self._publisher = publisher
                    self._say("info", "已注册状态事件，等待无线电就绪…")
                    publisher.start()
                    try:
                        self._wait_status(publisher, started)
                        last_error = None
                        break
                    except HotspotError as exc:
                        last_error = exc
                        if attempt >= 2:
                            raise
                        wait = 1.5 * (attempt + 1)
                        self._say(
                            "warn",
                            f"无线驱动暂时拒绝了热点启动，{wait:.1f}s 后重试（第 {attempt + 1}/3 次）…",
                        )
                        try:
                            publisher.stop()
                        except Exception:
                            pass
                        self._publisher = None
                        time.sleep(wait)
                if last_error is not None:
                    raise last_error
                wfd = self._wait_adapter()
                self._runtime = HotspotRuntime(
                    ssid=spec.ssid,
                    password=spec.password,
                    if_index=wfd.if_index,
                    if_name=wfd.name,
                    ip=native.ipv4_of(wfd),
                    prefix=(wfd.prefixes[0] if wfd.prefixes else 24),
                    wfd_description=wfd.description,
                    started_at=started,
                )
                self._say("ok", f"虚拟热点网卡已就绪：{wfd.name} · {native.ipv4_of(wfd)}/{self._runtime.prefix}")
                self._post_start(spec)
                self._say("ok", f"局域网已开启，用时 {time.time() - started:.2f}s。")
                return self._runtime
            except Exception:
                self._say("error", "启动过程中发生错误，正在回滚…")
                self._cleanup_failed_start()
                raise

    # ------------------------------------------------------------------
    def stop(self) -> None:
        with self._lock:
            self._say("info", "正在停止 Wi-Fi Direct 热点…")
            pub = self._publisher
            if pub is not None:
                try:
                    if self._token is not None and self._handler is not None:
                        try:
                            pub.remove_status_changed(self._token)
                        except Exception:
                            pass
                    pub.stop()
                    self._say("cmd", "WiFiDirectAdvertisementPublisher.Stop() → 已请求停止")
                except Exception as e:
                    self._say("warn", f"停止发布器时出现异常：{e}")
            self._publisher = None
            self._handler = None
            self._token = None
            self._runtime = None
            self._restore_adapters()
            try:
                self.tuner.restore()
            except Exception as e:  # noqa: BLE001
                self._say("warn", f"还原性能优化设置时出现异常：{e}")
            if self._firewall_rule:
                native.remove_lan_firewall()
                self._firewall_rule = False
                self._say("debug", "已移除 LANLink 热点防火墙规则。")
            self._say("ok", "热点已停止。")

    # ------------------------------------------------------------------
    def _validate(self, spec: HotspotSpec) -> None:
        if not spec.ssid or len(spec.ssid.encode("utf-8")) > 32:
            raise HotspotError("SSID 不能为空，且 UTF-8 编码后不能超过 32 字节。")
        if not (8 <= len(spec.password) <= 63):
            raise HotspotError("Wi-Fi 密码长度必须为 8–63 个字符。")
        if any(ord(ch) < 32 or ord(ch) > 126 for ch in spec.password):
            raise HotspotError("为保证兼容性，密码仅支持 ASCII 可见字符（字母、数字、符号）。")
        if not native.host_wifi_adapters():
            raise HotspotError("没有找到可用于创建热点的无线网卡。")
        if not native.wlan_radio_present():
            raise HotspotError("无线服务未就绪。请确认 Wi-Fi 已启用，且 WLAN AutoConfig 服务正在运行。")

    def _prepare_adapter(self, spec: HotspotSpec) -> None:
        adapters = native.host_wifi_adapters()
        chosen = None
        if spec.if_guid:
            for a in adapters:
                if a.guid == spec.if_guid.upper():
                    chosen = a
                    break
        if chosen is None and spec.if_index:
            for a in adapters:
                if a.if_index == spec.if_index:
                    chosen = a
                    break
        if chosen is None:
            chosen = next((a for a in adapters if a.is_up), adapters[0])

        self._say("info", f"宿主无线网卡：{chosen.name} ({chosen.description}) · #{chosen.if_index}")
        if chosen.status != 1:
            admin = native.adapter_admin_enabled(chosen.name)
            if admin is False:
                self._say("warn", f"所选网卡当前处于禁用状态（{chosen.status_text}），正在启用…")
                rc, out = native.set_adapter_enabled(chosen.if_index, chosen.name, True)
                self._say("cmd", f"netsh interface set interface name=\"{chosen.name}\" admin=enable")
                if out:
                    self._say("debug", out.replace("\n", " | ")[:500])
                if rc != 0:
                    raise HotspotError(
                        f"无法启用无线网卡「{chosen.name}」：{out or '未知错误'}。"
                        "请在网络连接面板中手动启用，或改选其它无线网卡。"
                    )
                for _ in range(20):
                    time.sleep(0.35)
                    cur = native.find_adapter(chosen.if_index)
                    if cur and cur.is_up:
                        chosen = cur
                        break
                else:
                    raise HotspotError("无线网卡启用超时，请检查设备管理器。")
            else:
                self._say(
                    "info",
                    f"所选网卡当前状态为「{chosen.status_text}」，保持系统当前电源状态，直接创建热点。",
                )

        if spec.perf_wireless:
            t_step = time.perf_counter()
            self.tuner.apply_wireless(chosen.guid, chosen.name)
            self._say(
                "debug",
                f"无线性能优化用时 {(time.perf_counter() - t_step) * 1000:.0f} ms · {self.tuner.status_text()}",
            )

        if spec.exclusive_wifi:
            candidates = [a for a in adapters if a.if_index != chosen.if_index]
            others = [a for a in candidates if a.is_up or native.adapter_admin_enabled(a.name) is True]
            if others:
                self._say("info", f"检测到 {len(others)} 块其它无线网卡，为保证热点绑定到所选网卡，将临时停用它们。")
            for a in others:
                self._say("cmd", f"Disable-NetAdapter -InterfaceIndex {a.if_index}  # {a.name}")
                rc, out = native.set_adapter_enabled(a.if_index, a.name, False)
                if rc == 0:
                    self._disabled.append((a.if_index, a.name))
                    self._say("debug", f"已临时停用 #{a.if_index} {a.name}")
                else:
                    self._say("warn", f"临时停用 {a.name} 失败：{out[:200] or '未知错误'}")

    # ------------------------------------------------------------------
    def _create_publisher(self, spec: HotspotSpec):
        try:
            from winrt.windows.devices.wifidirect import (
                WiFiDirectAdvertisementListenStateDiscoverability,
                WiFiDirectAdvertisementPublisher,
            )
            from winrt.windows.security.credentials import PasswordCredential
        except Exception as e:
            raise HotspotError(
                "无法加载 Windows Wi-Fi Direct 运行时。请确认系统为 Windows 10 1809 或更高版本。\n"
                f"详细信息：{e}"
            ) from e

        pub = WiFiDirectAdvertisementPublisher()
        ls = pub.advertisement.legacy_settings
        ls.is_enabled = True
        ls.ssid = spec.ssid
        cred = PasswordCredential()
        cred.password = spec.password
        ls.passphrase = cred
        pub.advertisement.is_autonomous_group_owner_enabled = True
        pub.advertisement.listen_state_discoverability = WiFiDirectAdvertisementListenStateDiscoverability.NORMAL

        def _on_status(sender, args):
            try:
                status = int(args.status)
                names = {0: "CREATED", 1: "STARTED", 2: "STOPPED", 3: "ABORTED"}
                errs = {0: "SUCCESS", 1: "RADIO_NOT_AVAILABLE", 2: "RESOURCE_IN_USE"}
                lvl = "ok" if status == 1 else ("error" if status == 3 else "info")
                self._say(
                    lvl,
                    f"发布器状态事件：{names.get(status, status)} · error={errs.get(int(args.error), int(args.error))}",
                )
            except Exception:
                pass

        self._handler = _on_status
        self._token = pub.add_status_changed(_on_status)
        return pub

    def _wait_status(self, pub, t0: float) -> None:
        deadline = time.time() + 7.0
        last = None
        while time.time() < deadline:
            st = int(pub.status)
            if st != last:
                self._say("debug", f"publisher.status = {st} ({'CREATED/STARTED/STOPPED/ABORTED'})")
                last = st
            if st == 1:
                self._say("ok", f"Wi-Fi Direct 发布器已启动（{(time.time() - t0) * 1000:.0f} ms）。")
                return
            if st == 3:
                raise HotspotError(
                    "无线驱动拒绝了热点启动（ABORTED）。常见原因：另一项 Wi-Fi Direct/Miracast 会话正在占用无线电，"
                    "或驱动不支持组主模式。请关闭投屏/无线显示后重试。"
                )
            time.sleep(0.08)
        raise HotspotError("等待 Wi-Fi Direct 发布器启动超时（7 秒）。请检查无线网卡驱动。")

    def _wait_adapter(self) -> native.AdapterInfo:
        deadline = time.time() + 10.0
        attempt = 0
        last_desc = ""
        while time.time() < deadline:
            attempt += 1
            wfd = native.wfd_adapter()
            if wfd is not None and wfd.ipv4:
                ip = wfd.ipv4[0]
                last_desc = f"{wfd.name} · {ip}"
                if not ip.startswith("169.254."):
                    return wfd
                self._say("debug", f"虚拟网卡已出现，等待 DHCP 地址…（{ip}）")
            elif attempt % 10 == 1:
                self._say("debug", f"等待 Wi-Fi Direct 虚拟网卡出现… ({attempt})")
            time.sleep(0.2)
        raise HotspotError(f"虚拟热点网卡未在 10 秒内就绪（最后状态：{last_desc or '未出现'}）。")

    # ------------------------------------------------------------------
    def _post_start(self, spec: HotspotSpec) -> None:
        rt = self._runtime
        if rt is None:
            return
        t_all = time.perf_counter()

        def step(label: str, fn: Callable[[], None]) -> None:
            t0 = time.perf_counter()
            try:
                fn()
            except Exception as exc:  # noqa: BLE001
                self._say("warn", f"{label}异常：{exc}")
            self._say("debug", f"{label} 用时 {(time.perf_counter() - t0) * 1000:.0f} ms")

        if spec.disable_forwarding:
            step("禁用 IPv4 转发", lambda: self._disable_forwarding(rt))

        if spec.set_private:
            step("设置网络位置", lambda: self._set_network_private(rt))

        if spec.open_firewall:
            step("创建入站防火墙规则", lambda: self._open_firewall(rt))

        if spec.ensure_no_ics:
            step("检查 Internet 连接共享", self._check_ics)
        else:
            self._say("debug", "已跳过 ICS 检查（设置中关闭）。")

        if spec.perf_tcp:
            step("TCP 协议栈优化", self.tuner.apply_tcp)

        self.perf_report = self.tuner.report
        if self.perf_report.applied:
            self._say(
                "ok",
                f"性能优化已启用 {len(self.perf_report.applied)} 项："
                + "、".join(self.perf_report.applied[:4])
                + ("…" if len(self.perf_report.applied) > 4 else ""),
            )
        if self.perf_report.warnings:
            for w in self.perf_report.warnings:
                self._say("warn", f"性能优化：{w}")
        self._say("debug", f"启动后置处理总用时 {(time.perf_counter() - t_all) * 1000:.0f} ms")

    def _disable_forwarding(self, rt: HotspotRuntime) -> None:
        self._say("cmd", f"netsh interface ipv4 set interface {rt.if_index} forwarding=disabled")
        rc, out = native.set_forwarding_disabled(rt.if_index)
        if rc == 0:
            self._say("ok", "IPv4 转发已禁用：客户端无法把本机当作上网网关。")
        else:
            self._say("warn", f"禁用 IPv4 转发失败：{out[:300] or '未知错误'}")

    def _set_network_private(self, rt: HotspotRuntime) -> None:
        self._say("cmd", f"Set-NetConnectionProfile -InterfaceIndex {rt.if_index} -NetworkCategory Private")
        rc, out = native.set_network_private(rt.if_index)
        if "PRIVATE:" in out:
            self._say("ok", f"网络位置已设为「专用」：{out.split(':', 1)[1]}")
        else:
            self._say(
                "debug",
                "Wi-Fi Direct 虚拟网络暂未生成 NLA 配置文件（通常在首台设备加入后才出现），跳过网络位置设置。",
            )

    def _open_firewall(self, rt: HotspotRuntime) -> None:
        try:
            import ipaddress

            subnet = str(ipaddress.IPv4Network(f"{rt.ip}/{rt.prefix}", strict=False))
        except Exception:
            subnet = "192.168.137.0/24"
        self._say(
            "cmd",
            f"netsh advfirewall firewall add rule name=\"LANLink LAN (Wi-Fi Direct)\" "
            f"dir=in action=allow remoteip={subnet} profile=any enable=yes",
        )
        rc, out = native.ensure_lan_firewall(subnet)
        if rc == 0:
            self._firewall_rule = True
            self._say("ok", f"已为热点子网 {subnet} 创建专用入站规则（仅该子网可访问本机）。")
        else:
            self._say("warn", f"创建热点防火墙规则失败：{out[:250] or '未知错误'}")

    def _check_ics(self) -> None:
        """Read ICS state without ever blocking startup on a slow COM call."""
        result: list = []
        error: list = []

        def _read() -> None:
            try:
                result.append(native.get_ics_state())
            except Exception as exc:  # noqa: BLE001
                error.append(str(exc))

        worker = threading.Thread(target=_read, name="lanlink-ics", daemon=True)
        worker.start()
        worker.join(5.0)
        if worker.is_alive():
            self._say("warn", "读取 Internet 连接共享状态超时（5 秒），跳过本次 ICS 检查。")
            return
        if error:
            self._say("debug", f"无法读取 Internet 连接共享状态：{error[0][:160]}")
            return
        ics = result[0] if result else None
        if ics is None:
            self._say("debug", "无法读取 Internet 连接共享状态（需要管理员权限）。")
            return
        enabled = [c for c in ics if c.sharing_enabled]
        if enabled:
            self._say("warn", "检测到 Internet 连接共享（ICS）处于开启状态，客户端可能通过本机上网。")
            n = native.disable_ics_sharing()
            self._say("ok" if n else "warn", f"已关闭 ICS 共享（{n} 个连接）。")
        else:
            self._say("ok", "Internet 连接共享（ICS）未启用：热点为纯局域网。")

    # ------------------------------------------------------------------
    def _restore_adapters(self) -> None:
        for idx, name in list(self._disabled):
            self._say("info", f"恢复先前停用的无线网卡 #{idx} {name}…")
            rc, out = native.set_adapter_enabled(idx, name, True)
            if rc != 0:
                self._say("warn", f"恢复网卡 #{idx} 失败：{out[:200]}")
        self._disabled.clear()

    def _cleanup_failed_start(self) -> None:
        pub = self._publisher
        if pub is not None:
            try:
                pub.stop()
            except Exception:
                pass
        self._publisher = None
        self._handler = None
        self._token = None
        self._runtime = None
        self._restore_adapters()
        try:
            self.tuner.restore()
        except Exception:
            pass
        if self._firewall_rule:
            native.remove_lan_firewall()
            self._firewall_rule = False
