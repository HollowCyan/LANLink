"""
LANLink native layer.

All network probing is done through the Windows IP Helper / WLAN APIs using
ctypes.  No external command line tools are used for the hot paths (adapter
enumeration, Wi-Fi state, ICMP sweep, ARP table, NetBIOS name lookup).  A few
system configuration steps (network category, adapter enable/disable) are
performed through PowerShell because Windows does not expose a stable public
Win32 API for them.
"""
from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import ipaddress
import os
import socket
import struct
import subprocess
import sys
import threading
import time
import uuid
from dataclasses import dataclass, field
from typing import Callable, Iterable, Optional

CREATE_NO_WINDOW = 0x08000000
IF_TYPE_ETHERNET_CSMACD = 6
IF_TYPE_IEEE80211 = 71
IF_OPER_STATUS_UP = 1

ERROR_BUFFER_OVERFLOW = 111
ERROR_INSUFFICIENT_BUFFER = 122
ERROR_SUCCESS = 0
NO_ERROR = 0

_AF_UNSPEC = 0
_AF_INET = 2
_GAA_FLAG_SKIP_ANYCAST = 0x0002
_GAA_FLAG_SKIP_MULTICAST = 0x0004
_GAA_FLAG_SKIP_DNS_SERVER = 0x0008
_GAA_FLAG_INCLUDE_PREFIX = 0x0010

iphlpapi = ctypes.WinDLL("iphlpapi", use_last_error=True)
wlanapi = ctypes.WinDLL("wlanapi", use_last_error=True)


# ---------------------------------------------------------------------------
# Structures
# ---------------------------------------------------------------------------
class SOCKET_ADDRESS(ctypes.Structure):
    _fields_ = [
        ("lpSockaddr", ctypes.c_void_p),
        ("iSockaddrLength", ctypes.c_int),
    ]


class SOCKADDR_IN(ctypes.Structure):
    _fields_ = [
        ("sin_family", ctypes.c_ushort),
        ("sin_port", ctypes.c_ushort),
        ("sin_addr", ctypes.c_ubyte * 4),
        ("sin_zero", ctypes.c_ubyte * 8),
    ]


class IP_ADAPTER_UNICAST_ADDRESS(ctypes.Structure):
    pass


IP_ADAPTER_UNICAST_ADDRESS._fields_ = [
    ("Length", wt.ULONG),
    ("Flags", wt.DWORD),
    ("Next", ctypes.POINTER(IP_ADAPTER_UNICAST_ADDRESS)),
    ("Address", SOCKET_ADDRESS),
    ("PrefixOrigin", ctypes.c_int),
    ("SuffixOrigin", ctypes.c_int),
    ("DadState", ctypes.c_int),
    ("ValidLifetime", wt.ULONG),
    ("PreferredLifetime", wt.ULONG),
    ("LeaseLifetime", wt.ULONG),
    ("OnLinkPrefixLength", ctypes.c_ubyte),
]


class IP_ADAPTER_ADDRESSES(ctypes.Structure):
    pass


IP_ADAPTER_ADDRESSES._fields_ = [
    ("Length", wt.ULONG),
    ("IfIndex", wt.DWORD),
    ("Next", ctypes.POINTER(IP_ADAPTER_ADDRESSES)),
    ("AdapterName", ctypes.c_char_p),
    ("FirstUnicastAddress", ctypes.POINTER(IP_ADAPTER_UNICAST_ADDRESS)),
    ("FirstAnycastAddress", ctypes.c_void_p),
    ("FirstMulticastAddress", ctypes.c_void_p),
    ("FirstDnsServerAddress", ctypes.c_void_p),
    ("FirstDnsSuffix", wt.LPWSTR),
    ("Description", wt.LPWSTR),
    ("FriendlyName", wt.LPWSTR),
    ("PhysicalAddress", ctypes.c_ubyte * 8),
    ("PhysicalAddressLength", wt.ULONG),
    ("Flags", wt.ULONG),
    ("Mtu", wt.ULONG),
    ("IfType", wt.ULONG),
    ("OperStatus", ctypes.c_int),
]


class MAC_ADDRESS(ctypes.Structure):
    _fields_ = [("b", ctypes.c_ubyte * 6)]


class DOT11_SSID(ctypes.Structure):
    _fields_ = [
        ("uSSIDLength", ctypes.c_ulong),
        ("ucSSID", ctypes.c_ubyte * 32),
    ]


class WLAN_ASSOCIATION_ATTRIBUTES(ctypes.Structure):
    _fields_ = [
        ("dot11Ssid", DOT11_SSID),
        ("dot11BssType", ctypes.c_int),
        ("dot11Bssid", ctypes.c_ubyte * 6),
        ("dot11PhyType", ctypes.c_int),
        ("uDot11PhyIndex", ctypes.c_ulong),
        ("wlanSignalQuality", ctypes.c_ulong),
        ("ulRxRate", ctypes.c_ulong),
        ("ulTxRate", ctypes.c_ulong),
    ]


class WLAN_SECURITY_ATTRIBUTES(ctypes.Structure):
    _fields_ = [
        ("bSecurityEnabled", wt.BOOL),
        ("bOneXEnabled", wt.BOOL),
        ("dot11AuthAlgorithm", ctypes.c_int),
        ("dot11CipherAlgorithm", ctypes.c_int),
    ]


class WLAN_CONNECTION_ATTRIBUTES(ctypes.Structure):
    _fields_ = [
        ("isState", ctypes.c_int),
        ("wlanConnectionMode", ctypes.c_int),
        ("strProfileName", ctypes.c_wchar * 256),
        ("wlanAssociationAttributes", WLAN_ASSOCIATION_ATTRIBUTES),
        ("wlanSecurityAttributes", WLAN_SECURITY_ATTRIBUTES),
    ]


class GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", ctypes.c_ulong),
        ("Data2", ctypes.c_ushort),
        ("Data3", ctypes.c_ushort),
        ("Data4", ctypes.c_ubyte * 8),
    ]


class WLAN_INTERFACE_INFO(ctypes.Structure):
    _fields_ = [
        ("InterfaceGuid", GUID),
        ("strInterfaceDescription", ctypes.c_wchar * 256),
        ("isState", ctypes.c_int),
    ]


class MIB_IPNETROW(ctypes.Structure):
    _fields_ = [
        ("dwIndex", wt.DWORD),
        ("dwPhysAddrLen", wt.DWORD),
        ("bPhysAddr", ctypes.c_ubyte * 8),
        ("dwAddr", wt.DWORD),
        ("dwType", wt.DWORD),
    ]


class IP_OPTION_INFORMATION(ctypes.Structure):
    _fields_ = [
        ("Ttl", ctypes.c_ubyte),
        ("Tos", ctypes.c_ubyte),
        ("Flags", ctypes.c_ubyte),
        ("OptionsSize", ctypes.c_ubyte),
        ("OptionsData", ctypes.c_void_p),
    ]


class ICMP_ECHO_REPLY(ctypes.Structure):
    _fields_ = [
        ("Address", wt.ULONG),
        ("Status", wt.ULONG),
        ("RoundTripTime", wt.ULONG),
        ("DataSize", wt.USHORT),
        ("Reserved", wt.USHORT),
        ("Data", ctypes.c_void_p),
        ("Options", IP_OPTION_INFORMATION),
    ]


# ---------------------------------------------------------------------------
# Function prototypes
# ---------------------------------------------------------------------------
iphlpapi.GetAdaptersAddresses.argtypes = [
    wt.ULONG,
    wt.ULONG,
    ctypes.c_void_p,
    ctypes.POINTER(IP_ADAPTER_ADDRESSES),
    ctypes.POINTER(wt.ULONG),
]
iphlpapi.GetAdaptersAddresses.restype = wt.ULONG

iphlpapi.GetIpNetTable.argtypes = [ctypes.c_void_p, ctypes.POINTER(wt.ULONG), wt.BOOL]
iphlpapi.GetIpNetTable.restype = wt.DWORD

iphlpapi.IcmpCreateFile.argtypes = []
iphlpapi.IcmpCreateFile.restype = ctypes.c_void_p
iphlpapi.IcmpCloseHandle.argtypes = [ctypes.c_void_p]
iphlpapi.IcmpCloseHandle.restype = wt.BOOL
iphlpapi.IcmpSendEcho.argtypes = [
    ctypes.c_void_p,
    wt.ULONG,
    ctypes.c_void_p,
    wt.USHORT,
    ctypes.POINTER(IP_OPTION_INFORMATION),
    ctypes.c_void_p,
    wt.DWORD,
    wt.DWORD,
]
iphlpapi.IcmpSendEcho.restype = wt.DWORD

wlanapi.WlanOpenHandle.argtypes = [
    wt.DWORD,
    ctypes.c_void_p,
    ctypes.POINTER(wt.DWORD),
    ctypes.POINTER(ctypes.c_void_p),
]
wlanapi.WlanOpenHandle.restype = wt.DWORD
wlanapi.WlanCloseHandle.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
wlanapi.WlanCloseHandle.restype = wt.DWORD
wlanapi.WlanEnumInterfaces.argtypes = [
    ctypes.c_void_p,
    ctypes.c_void_p,
    ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p)),
]
wlanapi.WlanEnumInterfaces.restype = wt.DWORD
wlanapi.WlanQueryInterface.argtypes = [
    ctypes.c_void_p,
    ctypes.POINTER(GUID),
    ctypes.c_int,
    ctypes.c_void_p,
    ctypes.POINTER(wt.DWORD),
    ctypes.POINTER(ctypes.c_void_p),
    ctypes.POINTER(ctypes.c_int),
]
wlanapi.WlanQueryInterface.restype = wt.DWORD
wlanapi.WlanFreeMemory.argtypes = [ctypes.c_void_p]
wlanapi.WlanFreeMemory.restype = None


# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------
@dataclass
class AdapterInfo:
    if_index: int
    name: str
    description: str
    guid: str
    if_type: int
    status: int
    mac: str
    ipv4: list[str] = field(default_factory=list)
    prefixes: list[int] = field(default_factory=list)

    @property
    def is_wifi(self) -> bool:
        return self.if_type == IF_TYPE_IEEE80211

    @property
    def is_ethernet(self) -> bool:
        return self.if_type == IF_TYPE_ETHERNET_CSMACD

    @property
    def is_up(self) -> bool:
        return self.status == IF_OPER_STATUS_UP

    @property
    def status_text(self) -> str:
        return {
            1: "已连接",
            2: "已断开",
            3: "测试中",
            4: "未知",
            5: "休眠",
            6: "不存在",
            7: "下层断开",
        }.get(self.status, f"状态 {self.status}")

    @property
    def type_text(self) -> str:
        if self.is_wifi:
            return "无线"
        if self.is_ethernet:
            return "有线"
        return f"类型 {self.if_type}"

    @property
    def is_virtual(self) -> bool:
        d = (self.description or "").lower()
        return any(
            k in d
            for k in (
                "wi-fi direct",
                "hosted network",
                "virtual",
                "hyper-v",
                "vmware",
                "loopback",
                "bluetooth",
                "wan miniport",
                "kernel debug",
                "teredo",
                "tap-",
                "wireguard",
                "openvpn",
                "zerotier",
            )
        )


@dataclass
class WlanInterface:
    guid: str
    description: str
    state: int
    ssid: str = ""
    bssid: str = ""
    signal: int = 0
    channel: int = 0
    rx_mbps: float = 0.0
    tx_mbps: float = 0.0

    @property
    def state_text(self) -> str:
        return {
            0: "未就绪",
            1: "已连接",
            2: "已断开",
            3: "正在断开",
            4: "正在连接",
            5: "正在验证",
            6: "正在获取地址",
        }.get(self.state, f"状态 {self.state}")


@dataclass
class ScanHost:
    ip: str
    mac: str = ""
    name: str = ""
    rtt_ms: float = 0.0
    source: str = "icmp"


@dataclass
class IcsConnection:
    name: str
    sharing_enabled: bool
    sharing_type: int
    status: int


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def is_admin() -> bool:
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def _guid_from_struct(g: GUID) -> str:
    d4 = bytes(g.Data4)
    value = uuid.UUID(fields=(g.Data1, g.Data2, g.Data3, d4[0], d4[1], int.from_bytes(d4[2:8], "big")))
    return str(value).upper()


def _guid_from_adapter_name(name: str) -> str:
    try:
        return str(uuid.UUID(name.strip("{}"))).upper()
    except Exception:
        return name.strip("{}").upper()


def _mac_bytes(raw: Iterable[int], length: int) -> str:
    data = bytes(list(raw)[: max(0, min(length, 8))])
    return "-".join(f"{b:02X}" for b in data)


def _decode_ssid(raw: bytes) -> str:
    for enc in ("utf-8", "gbk", "latin-1"):
        try:
            return raw.decode(enc)
        except Exception:
            continue
    return raw.decode("utf-8", "replace")


# ---------------------------------------------------------------------------
# Adapter enumeration
# ---------------------------------------------------------------------------
def list_adapters() -> list[AdapterInfo]:
    flags = _GAA_FLAG_SKIP_ANYCAST | _GAA_FLAG_SKIP_MULTICAST | _GAA_FLAG_SKIP_DNS_SERVER
    size = wt.ULONG(16 * 1024)
    buf = ctypes.create_string_buffer(size.value)
    for _ in range(4):
        ret = iphlpapi.GetAdaptersAddresses(
            _AF_UNSPEC, flags, None, ctypes.cast(buf, ctypes.POINTER(IP_ADAPTER_ADDRESSES)), ctypes.byref(size)
        )
        if ret == ERROR_BUFFER_OVERFLOW:
            buf = ctypes.create_string_buffer(size.value)
            continue
        if ret != NO_ERROR:
            raise OSError(f"GetAdaptersAddresses failed: {ret}")
        break
    else:
        raise OSError("GetAdaptersAddresses: buffer overflow loop")

    result: list[AdapterInfo] = []
    node = ctypes.cast(buf, ctypes.POINTER(IP_ADAPTER_ADDRESSES))
    while node:
        a = node.contents
        ips: list[str] = []
        prefixes: list[int] = []
        ua = a.FirstUnicastAddress
        while ua:
            sa = ua.contents.Address
            if sa.lpSockaddr:
                family = ctypes.cast(sa.lpSockaddr, ctypes.POINTER(ctypes.c_ushort)).contents.value
                if family == _AF_INET:
                    sin = ctypes.cast(sa.lpSockaddr, ctypes.POINTER(SOCKADDR_IN)).contents
                    ip = socket.inet_ntoa(bytes(sin.sin_addr))
                    ips.append(ip)
                    prefixes.append(int(ua.contents.OnLinkPrefixLength) or 24)
            ua = ua.contents.Next

        guid = _guid_from_adapter_name(a.AdapterName.decode("ascii", "ignore") if a.AdapterName else "")
        result.append(
            AdapterInfo(
                if_index=int(a.IfIndex),
                name=a.FriendlyName or a.Description or "未知网卡",
                description=a.Description or "",
                guid=guid,
                if_type=int(a.IfType),
                status=int(a.OperStatus),
                mac=_mac_bytes(a.PhysicalAddress, int(a.PhysicalAddressLength)),
                ipv4=ips,
                prefixes=prefixes,
            )
        )
        node = a.Next
    result.sort(key=lambda x: (not x.is_wifi, not x.is_up, x.name.lower()))
    return result


def find_adapter(if_index: int) -> Optional[AdapterInfo]:
    for a in list_adapters():
        if a.if_index == if_index:
            return a
    return None


def find_adapter_by_guid(guid: str) -> Optional[AdapterInfo]:
    guid = (guid or "").upper()
    for a in list_adapters():
        if a.guid == guid:
            return a
    return None


def physical_adapters() -> list[AdapterInfo]:
    """Real (non virtual) Ethernet / Wi-Fi adapters, including disconnected ones."""
    return [a for a in list_adapters() if a.if_type in (IF_TYPE_ETHERNET_CSMACD, IF_TYPE_IEEE80211) and not a.is_virtual]


def host_wifi_adapters() -> list[AdapterInfo]:
    """Wireless adapters that can act as a Wi-Fi Direct group owner."""
    out = []
    for a in list_adapters():
        if a.if_type != IF_TYPE_IEEE80211 or a.is_virtual:
            continue
        if a.status == 6:  # not present
            continue
        out.append(a)
    return out


def wfd_adapter() -> Optional[AdapterInfo]:
    """Return the active Wi-Fi Direct virtual adapter (the AP interface)."""
    for a in list_adapters():
        if "wi-fi direct" in (a.description or "").lower() and a.is_up and a.ipv4:
            return a
    for a in list_adapters():
        if a.is_up and any(ip.startswith("192.168.137.") for ip in a.ipv4):
            return a
    return None


# ---------------------------------------------------------------------------
# WLAN API
# ---------------------------------------------------------------------------
def _wlan_open() -> Optional[int]:
    negotiated = wt.DWORD()
    handle = ctypes.c_void_p()
    for version in (2, 1):
        ret = wlanapi.WlanOpenHandle(version, None, ctypes.byref(negotiated), ctypes.byref(handle))
        if ret == NO_ERROR:
            return handle.value
    return None


def list_wlan_interfaces() -> list[WlanInterface]:
    handle = _wlan_open()
    if not handle:
        return []
    plist = ctypes.POINTER(ctypes.c_void_p)()
    try:
        ret = wlanapi.WlanEnumInterfaces(handle, None, ctypes.byref(plist))
        if ret != NO_ERROR or not plist:
            return []
        base = ctypes.addressof(plist.contents)
        count = ctypes.cast(base, ctypes.POINTER(wt.DWORD)).contents.value
        items = (WLAN_INTERFACE_INFO * count).from_address(base + 8)
        result: list[WlanInterface] = []
        for info in items:
            wi = WlanInterface(guid=_guid_from_struct(info.InterfaceGuid), description=info.strInterfaceDescription, state=int(info.isState))
            _fill_wlan_connection(handle, info.InterfaceGuid, wi)
            result.append(wi)
        return result
    finally:
        if plist:
            wlanapi.WlanFreeMemory(plist)
        wlanapi.WlanCloseHandle(handle, None)


def _query_wlan(handle: int, guid: GUID, opcode: int) -> Optional[ctypes.c_void_p]:
    size = wt.DWORD()
    data = ctypes.c_void_p()
    opcode_type = ctypes.c_int()
    ret = wlanapi.WlanQueryInterface(handle, ctypes.byref(guid), opcode, None, ctypes.byref(size), ctypes.byref(data), ctypes.byref(opcode_type))
    if ret != NO_ERROR or not data:
        return None
    return data


def _fill_wlan_connection(handle: int, guid: GUID, wi: WlanInterface) -> None:
    data = _query_wlan(handle, guid, 7)  # wlan_intf_opcode_current_connection
    if data:
        try:
            attrs = ctypes.cast(data, ctypes.POINTER(WLAN_CONNECTION_ATTRIBUTES)).contents
            assoc = attrs.wlanAssociationAttributes
            raw = bytes(assoc.dot11Ssid.ucSSID)[: int(assoc.dot11Ssid.uSSIDLength)]
            wi.ssid = _decode_ssid(raw) if raw else ""
            wi.bssid = "-".join(f"{b:02X}" for b in bytes(assoc.dot11Bssid))
            wi.signal = int(assoc.wlanSignalQuality)
            wi.rx_mbps = round(int(assoc.ulRxRate) / 1000.0, 1)
            wi.tx_mbps = round(int(assoc.ulTxRate) / 1000.0, 1)
            if attrs.isState in (1, 5, 6):
                wi.state = 1
        finally:
            wlanapi.WlanFreeMemory(data)
    cdata = _query_wlan(handle, guid, 8)  # channel_number
    if cdata:
        try:
            wi.channel = int(ctypes.cast(cdata, ctypes.POINTER(wt.ULONG)).contents.value)
        finally:
            wlanapi.WlanFreeMemory(cdata)


def wifi_adapter_details() -> dict[str, WlanInterface]:
    return {w.guid: w for w in list_wlan_interfaces()}


def wlan_radio_present() -> bool:
    return bool(list_wlan_interfaces())


# ---------------------------------------------------------------------------
# ARP table
# ---------------------------------------------------------------------------
def arp_table() -> dict[str, str]:
    size = wt.ULONG(0)
    ret = iphlpapi.GetIpNetTable(None, ctypes.byref(size), False)
    if ret != ERROR_INSUFFICIENT_BUFFER or size.value == 0:
        return {}
    buf = ctypes.create_string_buffer(size.value)
    ret = iphlpapi.GetIpNetTable(buf, ctypes.byref(size), False)
    if ret != NO_ERROR:
        return {}
    count = ctypes.cast(buf, ctypes.POINTER(wt.DWORD)).contents.value
    rows = (MIB_IPNETROW * count).from_address(ctypes.addressof(buf) + 4)
    out: dict[str, str] = {}
    for row in rows:
        if row.dwAddr == 0 or row.dwPhysAddrLen == 0:
            continue
        ip = socket.inet_ntoa(struct.pack("<I", int(row.dwAddr)))
        mac = _mac_bytes(row.bPhysAddr, int(row.dwPhysAddrLen))
        if mac and mac != "00-00-00-00-00-00":
            out[ip] = mac
    return out


# ---------------------------------------------------------------------------
# ICMP + NetBIOS discovery
# ---------------------------------------------------------------------------
def ping(ip: str, timeout_ms: int = 200, payload: bytes = b"LANLink-probe-0123456789abcdef") -> Optional[float]:
    handle = iphlpapi.IcmpCreateFile()
    if not handle:
        return None
    try:
        dest = struct.unpack("<I", socket.inet_aton(ip))[0]
        reply_buf = ctypes.create_string_buffer(ctypes.sizeof(ICMP_ECHO_REPLY) + len(payload) + 32)
        ret = iphlpapi.IcmpSendEcho(
            handle,
            dest,
            payload,
            len(payload),
            None,
            reply_buf,
            len(reply_buf),
            timeout_ms,
        )
        if not ret:
            return None
        reply = ctypes.cast(reply_buf, ctypes.POINTER(ICMP_ECHO_REPLY)).contents
        if reply.Status == 0:
            return float(reply.RoundTripTime)
        return None
    finally:
        iphlpapi.IcmpCloseHandle(handle)


def _netbios_packet() -> bytes:
    tid = int.from_bytes(os.urandom(2), "big")
    header = struct.pack(">HHHHHH", tid, 0x0000, 1, 0, 0, 0)
    # NBSTAT query for "*" (encoded as CK + 30 x A)
    qname = b"\x20CK" + b"A" * 30 + b"\x00"
    return header + qname + struct.pack(">HH", 0x0021, 0x0001)


def netbios_name(ip: str, timeout: float = 0.25) -> str:
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.settimeout(timeout)
        try:
            sock.sendto(_netbios_packet(), (ip, 137))
            data, _ = sock.recvfrom(2048)
        finally:
            sock.close()
    except Exception:
        return ""
    try:
        if len(data) < 57:
            return ""
        pos = 12
        # skip question name
        pos += 1 + data[pos]  # length byte + encoded name
        pos += 1  # terminating zero
        pos += 4  # type + class
        # answer name (usually a 0xC00C compression pointer)
        if pos >= len(data):
            return ""
        if data[pos] & 0xC0 == 0xC0:
            pos += 2
        else:
            pos += 1 + data[pos] + 1
        pos += 2 + 2 + 4  # type, class, ttl
        if pos + 2 > len(data):
            return ""
        rdlength = struct.unpack(">H", data[pos : pos + 2])[0]
        pos += 2
        if pos >= len(data) or data[pos] == 0:
            return ""
        rd = data[pos : pos + rdlength]
        num = rd[0]
        for i in range(num):
            entry = rd[1 + i * 18 : 1 + (i + 1) * 18]
            if len(entry) < 18:
                break
            nm = entry[:15].decode("ascii", "ignore").strip()
            suffix = entry[15]
            flags = struct.unpack(">H", entry[16:18])[0]
            if nm and suffix == 0x00 and not (flags & 0x8000):
                return nm
        # fallback: first non blank unique name
        for i in range(num):
            entry = rd[1 + i * 18 : 1 + (i + 1) * 18]
            if len(entry) >= 18:
                nm = entry[:15].decode("ascii", "ignore").strip()
                if nm:
                    return nm
    except Exception:
        return ""
    return ""


_NAME_CACHE: dict[str, tuple[float, str]] = {}
_NAME_CACHE_TTL = 600.0
_NAME_LOCK = threading.Lock()


def scan_hosts(
    base_ip: str,
    prefix: int = 24,
    slow_ms: int = 150,
    workers: int = 64,
    full: bool = True,
    resolve_names: bool = True,
) -> list[ScanHost]:
    """Discover live hosts on the hotspot subnet.

    ``full=True`` sweeps every address (first scan / manual refresh).
    ``full=False`` only probes addresses the ARP table already knows, which
    is enough for periodic refreshes and costs a few dozen packets instead
    of 254 - far kinder to the radio while a game is running.
    """
    t0 = time.perf_counter()
    try:
        net = ipaddress.IPv4Network(f"{base_ip}/{prefix}", strict=False)
    except Exception:
        return []
    self_ip = base_ip

    arp = arp_table()
    arp_hosts = [
        ip
        for ip in arp
        if _in_subnet(ip, net) and ip != self_ip and not ip.endswith(".255") and not ip.endswith(".0")
    ]

    if full:
        targets = [str(h) for h in net.hosts()]
    else:
        # No ARP neighbours yet (brand new network): fall back to a sweep so
        # a device that just joined is still discovered.
        targets = arp_hosts or [str(h) for h in net.hosts()]
    if len(targets) > 512:
        targets = targets[:512]

    found: dict[str, float] = {}
    lock = threading.Lock()

    def _one(ip: str) -> None:
        rtt = ping(ip, timeout_ms=slow_ms)
        if rtt is not None:
            with lock:
                found[ip] = rtt

    from concurrent.futures import ThreadPoolExecutor

    with ThreadPoolExecutor(max_workers=min(workers, max(1, len(targets))), thread_name_prefix="lanlink-ping") as pool:
        list(pool.map(_one, targets))

    # ICMP replies populate the neighbour table - refresh so MACs are filled in.
    try:
        arp.update(arp_table())
    except Exception:
        pass

    result: list[ScanHost] = []
    for ip, rtt in sorted(found.items(), key=lambda kv: ipaddress.IPv4Address(kv[0])):
        if ip == self_ip:
            continue
        result.append(ScanHost(ip=ip, mac=arp.get(ip, ""), rtt_ms=rtt, source="icmp"))

    # Devices that block ICMP but already appear in ARP are still useful.
    known = {h.ip for h in result}
    for ip in arp_hosts:
        if ip in known or ip == self_ip:
            continue
        result.append(ScanHost(ip=ip, mac=arp.get(ip, ""), source="arp"))

    # Name resolution: cached, only for hosts we have not named before.
    if resolve_names and result:
        stale: list[ScanHost] = []
        now = time.time()
        with _NAME_LOCK:
            for host in result:
                cached = _NAME_CACHE.get(host.ip)
                if cached and now - cached[0] < _NAME_CACHE_TTL and cached[1]:
                    host.name = cached[1]
                else:
                    stale.append(host)
        if stale:

            def _name(host: ScanHost) -> None:
                host.name = netbios_name(host.ip, 0.2)

            with ThreadPoolExecutor(max_workers=min(16, len(stale)), thread_name_prefix="lanlink-name") as pool:
                list(pool.map(_name, stale))
            with _NAME_LOCK:
                for host in stale:
                    if host.name:
                        _NAME_CACHE[host.ip] = (time.time(), host.name)
                if len(_NAME_CACHE) > 512:
                    for ip, (ts, _val) in list(_NAME_CACHE.items()):
                        if now - ts > _NAME_CACHE_TTL:
                            _NAME_CACHE.pop(ip, None)

    result.sort(key=lambda h: ipaddress.IPv4Address(h.ip))
    _ = time.perf_counter() - t0
    return result


def _in_subnet(ip: str, net: ipaddress.IPv4Network) -> bool:
    try:
        return ipaddress.IPv4Address(ip) in net
    except Exception:
        return False


# ---------------------------------------------------------------------------
# System configuration helpers
# ---------------------------------------------------------------------------
def _run(cmd: list[str], timeout: int = 30) -> tuple[int, str]:
    try:
        p = subprocess.run(
            cmd,
            capture_output=True,
            timeout=timeout,
            creationflags=CREATE_NO_WINDOW,
        )
        out = (p.stdout or b"") + (p.stderr or b"")
        for enc in ("utf-8", "gbk", "mbcs"):
            try:
                return p.returncode, out.decode(enc).strip()
            except Exception:
                continue
        return p.returncode, out.decode("utf-8", "replace").strip()
    except Exception as e:
        return -1, str(e)


def run_command(cmd: list[str], timeout: int = 30) -> tuple[int, str]:
    """Public wrapper around the silent subprocess runner (no console window)."""
    return _run(cmd, timeout)


def powershell(command: str, timeout: int = 30) -> tuple[int, str]:
    full = (
        "$ProgressPreference='SilentlyContinue';"
        "[Console]::OutputEncoding=[System.Text.Encoding]::UTF8;"
        "$ErrorActionPreference='Continue';" + command
    )
    return _run(
        [
            "powershell.exe",
            "-NoProfile",
            "-NonInteractive",
            "-ExecutionPolicy",
            "Bypass",
            "-Command",
            full,
        ],
        timeout=timeout,
    )


def set_network_private(if_index: int) -> tuple[int, str]:
    return powershell(
        "$ErrorActionPreference='Stop';"
        "try {"
        f"  Set-NetConnectionProfile -InterfaceIndex {if_index} -NetworkCategory Private;"
        f"  'PRIVATE:' + (Get-NetConnectionProfile -InterfaceIndex {if_index}).Name"
        "} catch { 'NO_PROFILE' }",
        timeout=15,
    )


def ensure_lan_firewall(subnet: str) -> tuple[int, str]:
    """Allow inbound traffic from the isolated AP subnet only (netsh, ~0.15 s)."""
    rule = "LANLink LAN (Wi-Fi Direct)"
    remove_lan_firewall()
    return _run(
        [
            "netsh",
            "advfirewall",
            "firewall",
            "add",
            "rule",
            f"name={rule}",
            "dir=in",
            "action=allow",
            f"remoteip={subnet}",
            "profile=any",
            "enable=yes",
            "description=LANLink isolated LAN inbound",
        ],
        timeout=15,
    )


def remove_lan_firewall() -> tuple[int, str]:
    rule = "LANLink LAN (Wi-Fi Direct)"
    return _run(
        ["netsh", "advfirewall", "firewall", "delete", "rule", f"name={rule}"],
        timeout=15,
    )


def lan_firewall_exists() -> bool:
    rc, _ = _run(
        ["netsh", "advfirewall", "firewall", "show", "rule", "name=LANLink LAN (Wi-Fi Direct)"],
        timeout=10,
    )
    return rc == 0


# ---------------------------------------------------------------------------
# Per-device access control (deny rules).  Windows Firewall gives block
# rules precedence over allow rules, so a denied IP is cut off even though
# the subnet-wide "LANLink LAN" allow rule exists.
_BLOCK_RULE_PREFIX = "LANLink Block "


def block_ip(ip: str) -> tuple[int, str]:
    """Add an inbound deny rule for a single peer address."""
    if not ip or any(ch not in "0123456789." for ch in ip):
        return 1, f"invalid ip: {ip!r}"
    return _run(
        [
            "netsh",
            "advfirewall",
            "firewall",
            "add",
            "rule",
            f"name={_BLOCK_RULE_PREFIX}{ip}",
            "dir=in",
            "action=block",
            f"remoteip={ip}",
            "profile=any",
            "enable=yes",
            "description=LANLink access control deny",
        ],
        timeout=15,
    )


def unblock_ip(ip: str) -> tuple[int, str]:
    """Remove the per-device deny rule (idempotent)."""
    if not ip:
        return 1, "empty ip"
    return _run(
        ["netsh", "advfirewall", "firewall", "delete", "rule", f"name={_BLOCK_RULE_PREFIX}{ip}"],
        timeout=15,
    )


def list_block_rules() -> list[str]:
    """Return the IPs currently denied by LANLink rules."""
    rc, out = _run(
        ["netsh", "advfirewall", "firewall", "show", "rule", "name=all"],
        timeout=30,
    )
    if rc != 0:
        return []
    ips: list[str] = []
    lines = out.splitlines()
    for i, line in enumerate(lines):
        if _BLOCK_RULE_PREFIX in line:
            # rule name is on the line itself: "... : LANLink Block 192.168.137.5"
            tail = line.split(_BLOCK_RULE_PREFIX, 1)[-1].strip()
            if tail and all(c in "0123456789." for c in tail):
                ips.append(tail)
            else:  # localized output: look for RemoteIP in the following lines
                for j in range(i + 1, min(i + 14, len(lines))):
                    if "RemoteIP" in lines[j] or "远程 IP" in lines[j]:
                        cand = lines[j].split(":")[-1].strip()
                        if cand and all(c in "0123456789.," for c in cand):
                            ips.extend(cand.split(","))
                        break
    return sorted(set(ips))


def clear_block_rules() -> int:
    """Remove every LANLink per-device deny rule; returns count removed."""
    n = 0
    for ip in list_block_rules():
        rc, _ = unblock_ip(ip)
        if rc == 0:
            n += 1
    return n


def set_forwarding_disabled(if_index: int) -> tuple[int, str]:
    return _run(
        ["netsh", "interface", "ipv4", "set", "interface", str(if_index), "forwarding=disabled"],
        timeout=15,
    )


def set_adapter_enabled(if_index: int, name: str, enabled: bool) -> tuple[int, str]:
    """Toggle an adapter through netsh (far faster than the NetAdapter module)."""
    action = "admin=enable" if enabled else "admin=disable"
    return _run(["netsh", "interface", "set", "interface", f"name={name}", action], timeout=20)


def adapter_admin_enabled(name: str) -> Optional[bool]:
    """Read the adapter administrative state (~0.1 s) or None if unknown."""
    rc, out = _run(["netsh", "interface", "show", "interface", f"name={name}"], timeout=10)
    if rc != 0:
        return None
    low = out.lower()
    # Chinese: 已启用 / 已禁用, English: Enabled / Disabled
    if "已禁用" in out or "disabled" in low:
        return False
    if "已启用" in out or "enabled" in low:
        return True
    return None


def get_forwarding(if_index: int) -> Optional[bool]:
    rc, out = _run(["netsh", "interface", "ipv4", "show", "interface", str(if_index)], timeout=10)
    if rc != 0:
        return None
    for line in out.splitlines():
        low = line.lower()
        if ("转发" in line or "forwarding" in low) and ":" in line:
            if "disabled" in low:
                return False
            if "enabled" in low:
                return True
    return None


def enable_network_discovery() -> tuple[int, str]:
    # Language neutral firewall group resource strings.
    return powershell(
        "Set-NetFirewallRule -Group '@FirewallAPI.dll,-32752' -Profile Private -Enabled True -ErrorAction SilentlyContinue;"
        "Set-NetFirewallRule -Group '@FirewallAPI.dll,-28502' -Profile Private -Enabled True -ErrorAction SilentlyContinue;"
        "'OK'",
        timeout=25,
    )


def get_ics_state() -> Optional[list[IcsConnection]]:
    try:
        import pythoncom  # type: ignore
        import win32com.client  # type: ignore
    except Exception:
        return None
    try:
        pythoncom.CoInitialize()
    except Exception:
        pass
    try:
        ns = win32com.client.Dispatch("HNetCfg.HNetShare")
        result: list[IcsConnection] = []
        for conn in ns.EnumEveryConnection:
            props = ns.NetConnectionProps(conn)
            cfg = ns.INetSharingConfigurationForINetConnection(conn)
            result.append(
                IcsConnection(
                    name=str(props.Name),
                    sharing_enabled=bool(cfg.SharingEnabled),
                    sharing_type=int(cfg.SharingConnectionType),
                    status=int(props.Status),
                )
            )
        return result
    except Exception:
        return None
    finally:
        try:
            pythoncom.CoUninitialize()
        except Exception:
            pass


def disable_ics_sharing() -> int:
    """Disable all Internet Connection Sharing. Returns the number disabled."""
    try:
        import pythoncom  # type: ignore
        import win32com.client  # type: ignore
    except Exception:
        return 0
    try:
        pythoncom.CoInitialize()
    except Exception:
        pass
    count = 0
    try:
        ns = win32com.client.Dispatch("HNetCfg.HNetShare")
        for conn in ns.EnumEveryConnection:
            cfg = ns.INetSharingConfigurationForINetConnection(conn)
            if cfg.SharingEnabled:
                cfg.DisableSharing()
                count += 1
    except Exception:
        pass
    finally:
        try:
            pythoncom.CoUninitialize()
        except Exception:
            pass
    return count


def ipv4_of(adapter: AdapterInfo) -> str:
    return adapter.ipv4[0] if adapter.ipv4 else ""


def local_ipv4_addresses() -> list[tuple[int, str, str]]:
    out = []
    for a in list_adapters():
        if a.if_type in (IF_TYPE_ETHERNET_CSMACD, IF_TYPE_IEEE80211) and not a.is_virtual:
            for ip in a.ipv4:
                out.append((a.if_index, a.name, ip))
    return out


def run_elevated(args: list[str]) -> bool:
    """Relaunch the current executable with the runas verb."""
    if getattr(sys, "frozen", False):
        exe = sys.executable
        params = subprocess.list2cmdline(args)
    else:
        exe = sys.executable
        params = subprocess.list2cmdline([os.path.abspath(sys.argv[0])] + args)
    try:
        rc = ctypes.windll.shell32.ShellExecuteW(None, "runas", exe, params, None, 1)
        return rc > 32
    except Exception:
        return False
