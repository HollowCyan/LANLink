"""LAN access control: per-device allow / block rules with firewall enforcement.

The hotspot itself (Wi-Fi Direct GO) cannot deauthenticate peers, so
enforcement happens at two layers:

1. **Host firewall** - a per-IP inbound block rule stops a banned device
   from reaching *this* computer (game server, file share, discovery…).
   Block rules always win over the subnet-wide allow rule in Windows
   Firewall, so a blocked IP is cut off even though the LAN rule exists.
2. **Application gate** - the file share server consults
   :meth:`AccessManager.is_allowed` directly, which also covers devices
   whose IP the firewall could not be applied to (non-admin session).

Rules are keyed by MAC when known (stable across DHCP renewals) and fall
back to IP.  The last-seen IP is remembered so the firewall rule can be
(re)applied every scan cycle even after an address change.
"""
from __future__ import annotations

import ipaddress
import time
from dataclasses import asdict, dataclass, field
from typing import Callable, Iterable, Optional

from . import native

LogFn = Callable[[str, str], None]

MODE_OPEN = "open"  # everyone may join / talk to the host
MODE_WHITELIST = "whitelist"  # only explicitly allowed devices
MODE_BLACKLIST = "blacklist"  # everyone except explicitly blocked devices

MODE_LABELS = {
    MODE_OPEN: "开放加入",
    MODE_WHITELIST: "白名单模式",
    MODE_BLACKLIST: "黑名单模式",
}


@dataclass
class AccessRule:
    key: str  # MAC (preferred) or IP
    kind: str  # "mac" | "ip"
    action: str  # "allow" | "block"
    name: str = ""  # friendly label (device name / note)
    ip: str = ""  # last seen IPv4
    created_at: float = field(default_factory=time.time)

    def matches(self, ip: str, mac: str) -> bool:
        if self.kind == "mac" and mac:
            return self.key.lower() == mac.lower()
        return self.key == ip or (self.ip and self.ip == ip)


class AccessManager:
    """Holds the rule list, evaluates decisions and syncs firewall state."""

    RULE_PREFIX = "LANLink Block"

    def __init__(self, cfg, log: Optional[LogFn] = None):
        self.cfg = cfg
        self._log = log or (lambda _lvl, _msg: None)
        self.rules: list[AccessRule] = []
        self._applied: dict[str, str] = {}  # ip -> rule key that blocked it
        self._load()

    # ------------------------------------------------------------------
    def _load(self) -> None:
        self.rules = []
        for raw in getattr(self.cfg, "access_rules", None) or []:
            try:
                self.rules.append(
                    AccessRule(
                        key=str(raw["key"]),
                        kind=str(raw.get("kind", "ip")),
                        action=str(raw.get("action", "block")),
                        name=str(raw.get("name", "")),
                        ip=str(raw.get("ip", "")),
                        created_at=float(raw.get("created_at", time.time())),
                    )
                )
            except Exception:
                continue

    def save(self) -> None:
        self.cfg.access_rules = [asdict(r) for r in self.rules]
        try:
            self.cfg.save()
        except Exception:
            pass

    # ------------------------------------------------------------------
    @property
    def mode(self) -> str:
        return getattr(self.cfg, "access_mode", MODE_OPEN) or MODE_OPEN

    def set_mode(self, mode: str) -> None:
        if mode in MODE_LABELS:
            self.cfg.access_mode = mode
            self.save()

    # ------------------------------------------------------------------
    def add(self, key: str, action: str, name: str = "", ip: str = "") -> AccessRule:
        key = key.strip()
        mac = key if _looks_like_mac(key) else ""
        ip_val = key if _looks_like_ip(key) else ip
        kind = "mac" if mac else "ip"
        norm = mac.lower() if mac else (ip_val or key)
        # Replace an existing rule for the same device.
        self.remove(norm)
        rule = AccessRule(key=norm, kind=kind, action=action, name=name, ip=ip_val)
        self.rules.append(rule)
        self.save()
        return rule

    def remove(self, key: str) -> bool:
        key = key.strip().lower()
        before = len(self.rules)
        self.rules = [r for r in self.rules if r.key.lower() != key]
        if len(self.rules) == before:
            return False
        self.save()
        return True

    def find(self, ip: str, mac: str = "") -> Optional[AccessRule]:
        for r in self.rules:
            if r.matches(ip, mac):
                return r
        return None

    # ------------------------------------------------------------------
    def is_allowed(self, ip: str, mac: str = "") -> bool:
        """Decide whether ``ip``/``mac`` may talk to this host."""
        mode = self.mode
        rule = self.find(ip, mac)
        if mode == MODE_WHITELIST:
            return rule is not None and rule.action == "allow"
        # open / blacklist: explicit block wins
        if rule is not None and rule.action == "block":
            return False
        return True

    def status_of(self, ip: str, mac: str = "") -> str:
        """Return 'allow' | 'block' for display (what the gate will do)."""
        rule = self.find(ip, mac)
        if self.mode == MODE_WHITELIST:
            return "allow" if (rule and rule.action == "allow") else "block"
        if rule and rule.action == "block":
            return "block"
        return "allow"

    # ------------------------------------------------------------------
    def sync(self, hosts: Iterable, active: bool) -> None:
        """Reconcile firewall block rules with the current decision set.

        ``hosts``  - ScanHost objects from the last scan.
        ``active`` - whether the hotspot is running (no-op when stopped).
        """
        want: dict[str, str] = {}  # ip -> rule key
        if active:
            for h in hosts:
                ip = h.ip
                if not _looks_like_ip(ip):
                    continue
                if ip == getattr(self.cfg, "_self_ip", ""):
                    continue
                mac = getattr(h, "mac", "") or ""
                if not self.is_allowed(ip, mac):
                    rule = self.find(ip, mac)
                    # Remember the IP against the rule so MAC-keyed rules
                    # follow the device across DHCP renewals.
                    if rule is not None and not rule.ip:
                        rule.ip = ip
                    want[ip] = rule.key if rule else ip

        # Drop rules that are no longer wanted.
        for ip in list(self._applied):
            if ip not in want:
                self._unblock(ip)
        # Add missing rules.
        for ip, key in want.items():
            if self._applied.get(ip) != key:
                if self._block(ip):
                    self._applied[ip] = key

    def clear_all(self) -> None:
        """Remove every firewall block rule we applied (hotspot stop)."""
        for ip in list(self._applied):
            self._unblock(ip)

    def applied_count(self) -> int:
        return len(self._applied)

    # ------------------------------------------------------------------
    def _block(self, ip: str) -> bool:
        rc, out = native.block_ip(ip)
        if rc == 0:
            self._log("ok", f"权限：已禁止 {ip} 访问本机（防火墙规则生效）。")
            return True
        self._log("warn", f"权限：为 {ip} 创建拦截规则失败：{(out or '未知错误')[:200]}")
        return False

    def _unblock(self, ip: str) -> bool:
        rc, out = native.unblock_ip(ip)
        self._applied.pop(ip, None)
        if rc == 0:
            self._log("info", f"权限：已解除对 {ip} 的拦截。")
            return True
        if "No rules" in (out or "") or "找不到" in (out or ""):
            return True  # already gone
        self._log("warn", f"权限：移除 {ip} 的拦截规则失败：{(out or '')[:160]}")
        return False


def _looks_like_ip(value: str) -> bool:
    try:
        ipaddress.IPv4Address(value)
        return True
    except Exception:
        return False


def _looks_like_mac(value: str) -> bool:
    v = value.replace("-", ":").strip()
    parts = v.split(":")
    if len(parts) != 6:
        return False
    return all(len(p) == 2 and all(c in "0123456789abcdefABCDEF" for c in p) for p in parts)


def looks_like_key(value: str) -> bool:
    """True if ``value`` is a plausible device key (IPv4 or MAC address)."""
    v = (value or "").strip()
    return bool(v) and (_looks_like_ip(v) or _looks_like_mac(v))
