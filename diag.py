import subprocess
import sys
import time
import traceback

sys.path.insert(0, r"C:\Users\Administrator\Desktop\新建文件夹\LANLink")
from lanlink import native  # noqa: E402
from lanlink.wifi import HotspotSpec, WiFiDirectHotspot  # noqa: E402

LINES = []


def out(x=""):
    LINES.append(str(x))


def sh(cmd, timeout=30):
    out(f"$ {cmd}")
    rc, o = native.powershell(cmd, timeout=timeout)
    out(f"  rc={rc}")
    for line in (o or "").splitlines():
        out(f"  {line}")


try:
    out(f"admin={native.is_admin()}")
    out("== 服务状态 ==")
    sh("Get-Service SharedAccess,WlanSvc | Format-Table Name,Status,StartType -AutoSize | Out-String")

    out("== 启动前 UDP 67/68 监听 ==")
    sh("Get-NetUDPEndpoint -LocalPort 67,68 -ErrorAction SilentlyContinue | "
       "Select-Object LocalAddress,LocalPort | Format-Table -AutoSize | Out-String")

    spec = HotspotSpec(
        ssid="LANLINK-DIAG",
        password="lanlink1234",
        set_private=False,
        disable_forwarding=True,
        ensure_no_ics=True,
        open_firewall=True,
    )
    h = WiFiDirectHotspot(lambda lv, m: out(f"[{lv}] {m}"))
    t0 = time.time()
    rt = h.start(spec)
    out(f"== 启动完成 {time.time() - t0:.2f}s · {rt.if_name} #{rt.if_index} {rt.ip}/{rt.prefix} ==")

    out("== 热点网卡 IP 来源 ==")
    sh(f"Get-NetIPAddress -AddressFamily IPv4 -InterfaceIndex {rt.if_index} | "
       "Select-Object IPAddress,PrefixOrigin,SuffixOrigin,AddressState | Format-Table -AutoSize | Out-String")

    out("== UDP 67/68 监听（热点运行中） ==")
    sh("Get-NetUDPEndpoint -LocalPort 67,68 -ErrorAction SilentlyContinue | "
       "Select-Object LocalAddress,LocalPort | Format-Table -AutoSize | Out-String")
    rc, o = native.powershell("netstat -ano | findstr \":67 \"", timeout=20)
    out(f"netstat:67 rc={rc}\n{o}")

    out("== ICS/SharedAccess 是否在跑 ==")
    sh("Get-Service SharedAccess | Format-Table Name,Status -AutoSize | Out-String")

    out("== hostednetwork 状态 ==")
    rc, o = native._run(["netsh", "wlan", "show", "hostednetwork"], timeout=15)
    out(f"rc={rc}\n{o}")

    h.stop()
    out("== 已停止 ==")

    out("== 尝试传统托管热点（不改网卡启用状态） ==")
    rc, o = native._run(
        ["netsh", "wlan", "set", "hostednetwork", "mode=allow", "ssid=LANLINK-HN", "key=lanlink1234",
         "keyUsage=persistent"],
        timeout=20,
    )
    out(f"set rc={rc} {o[:300]}")
    rc, o = native._run(["netsh", "wlan", "start", "hostednetwork"], timeout=30)
    out(f"start rc={rc} {o[:400]}")
    rc, o = native._run(["netsh", "wlan", "show", "hostednetwork"], timeout=15)
    out(f"status rc={rc}\n{o}")
    rc, o = native._run(["netsh", "wlan", "stop", "hostednetwork"], timeout=30)
    out(f"stop rc={rc} {o[:200]}")
    native._run(["netsh", "wlan", "set", "hostednetwork", "mode=disallow"], timeout=20)

    out("== 完成 ==")
except Exception:
    out(traceback.format_exc())

with open(r"C:\Users\Administrator\Desktop\新建文件夹\LANLink\diag.out", "w", encoding="utf-8") as f:
    f.write("\n".join(LINES))
