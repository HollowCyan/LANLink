"""Configuration and app-wide constants."""
from __future__ import annotations

import json
import os
import random
import secrets
import string
import sys
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path

APP_NAME = "LANLink"
APP_CN = "局域网直连"
APP_VERSION = "1.2.0"
APP_BUILD = "2027.01"
APP_ID = "LANLink.IsolatedLan"
APP_AUTHOR = "fly_space_why"
APP_EMAIL = "fly_space_why@163.com"
PROJECT_URL = "https://github.com/HollowCyan/LANLink"

_PW_ALPHABET = "abcdefghjkmnpqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ23456789"


def appdata_dir() -> Path:
    base = os.environ.get("APPDATA") or str(Path.home())
    p = Path(base) / "LANLink"
    p.mkdir(parents=True, exist_ok=True)
    return p


def log_dir() -> Path:
    p = appdata_dir() / "logs"
    p.mkdir(parents=True, exist_ok=True)
    return p


def resource_path(relative: str) -> Path:
    base = getattr(sys, "_MEIPASS", None)
    if base:
        return Path(base) / relative
    return Path(__file__).resolve().parents[1] / relative


def generate_password(length: int = 12) -> str:
    return "".join(secrets.choice(_PW_ALPHABET) for _ in range(length))


def default_ssid() -> str:
    suffix = "".join(random.choice("ABCDEFGHJKLMNPQRSTUVWXYZ23456789") for _ in range(4))
    return f"LANLINK-{suffix}"


@dataclass
class Config:
    ssid: str = ""
    password: str = ""
    adapter_guid: str = ""
    exclusive_wifi: bool = True
    disable_forwarding: bool = True
    ensure_no_ics: bool = True
    open_firewall: bool = True
    set_private: bool = False
    auto_scan: bool = True
    close_to_tray: bool = True
    start_minimized: bool = False
    perf_wireless: bool = True
    perf_power: bool = True
    perf_tcp: bool = True
    auto_start: bool = False
    # access control (per-device allow / block)
    access_mode: str = "open"  # open | whitelist | blacklist
    access_rules: list = field(default_factory=list)  # list[dict], see access.py
    # LAN file sharing
    share_enabled: bool = False  # start the file server with the hotspot
    share_port: int = 8765
    share_dir: str = ""  # empty -> %APPDATA%\\LANLink\\share
    window_geometry: str = ""
    window_state: str = ""
    last_page: int = 0
    nav_version: int = 2  # page layout revision; used to migrate last_page
    first_run: bool = True

    def __post_init__(self) -> None:
        if not self.ssid:
            self.ssid = default_ssid()
        if not self.password:
            self.password = generate_password()

    @property
    def config_path(self) -> Path:
        return appdata_dir() / "config.json"

    @classmethod
    def load(cls) -> "Config":
        path = appdata_dir() / "config.json"
        data: dict = {}
        try:
            if path.exists():
                data = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            data = {}
        known = {f.name for f in fields(cls)}
        cfg = cls(**{k: v for k, v in data.items() if k in known})
        # migrate last_page from the 5-page layout (v1.1) to the 7-page layout
        if "nav_version" not in data and cfg.last_page >= 2:
            cfg.last_page = {2: 4, 3: 5, 4: 6}.get(cfg.last_page, cfg.last_page)
        return cfg

    def save(self) -> None:
        path = self.config_path
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(asdict(self), ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(path)

    def to_dict(self) -> dict:
        return asdict(self)


AUTO_START_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
AUTO_START_VALUE = APP_NAME


def set_auto_start(enabled: bool) -> tuple[bool, str]:
    """Add / remove the current executable from the Windows logon list."""
    import winreg

    try:
        exe = sys.executable if getattr(sys, "frozen", False) else sys.executable
        if getattr(sys, "frozen", False):
            cmd = f'"{exe}" --minimized'
        else:
            cmd = f'"{exe}" "{os.path.abspath(sys.argv[0])}" --minimized'
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER, AUTO_START_KEY, 0, winreg.KEY_SET_VALUE | winreg.KEY_QUERY_VALUE
        ) as key:
            if enabled:
                winreg.SetValueEx(key, AUTO_START_VALUE, 0, winreg.REG_SZ, cmd)
                return True, cmd
            try:
                winreg.DeleteValue(key, AUTO_START_VALUE)
            except FileNotFoundError:
                pass
            return True, ""
    except Exception as exc:  # noqa: BLE001
        return False, str(exc)


def auto_start_enabled() -> bool:
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, AUTO_START_KEY, 0, winreg.KEY_READ) as key:
            winreg.QueryValueEx(key, AUTO_START_VALUE)
        return True
    except OSError:
        return False


def validate_ssid(ssid: str) -> str | None:
    if not ssid.strip():
        return "网络名称不能为空。"
    if len(ssid.encode("utf-8")) > 32:
        return "网络名称过长：UTF-8 编码后最多 32 字节。"
    return None


def validate_password(password: str) -> str | None:
    if len(password) < 8 or len(password) > 63:
        return "密码长度必须为 8–63 个字符。"
    if any(ord(ch) < 32 or ord(ch) > 126 for ch in password):
        return "密码仅支持 ASCII 可见字符（字母、数字、常见符号）。"
    return None
