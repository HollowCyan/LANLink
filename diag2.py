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


realtek_idx = 5
realtek_name = "WLAN"
restored = False


def restore():
    global restored
    if not restored:
        rc, o = native.set_adapter_enabled(realtek_idx, realtek_name, True)
        out(f"[restore] enable {realtek_name} rc={rc} {o[:120]}")
        restored = True


try:
    out(f"admin={native.is_admin()}")

    # ---- identify who owns UDP 67 while a WFD hotspot runs -----------------
    spec = HotspotSpec(
        ssid="LANLINK-DIAG2",
        password="lanlink1234",
        set_private=False,
        exclusive_wifi=False,  # keep both adapters alive for this phase
    )
    h = WiFiDirectHotspot(lambda lv, m: out(f"[wfd][{lv}] {m}"))
    t0 = time.time()
    rt = h.start(spec)
    out(f"== WFD 启动 {time.time() - t0:.2f}s · {rt.if_name} #{rt.if_index} ==")
    sh("(Get-Process -Id (Get-NetUDPEndpoint -LocalPort 67 -ErrorAction SilentlyContinue | "
       "Where-Object LocalAddress -eq '192.168.137.1').OwningProcess -ErrorAction SilentlyContinue | "
       "Select-Object -First 1 -ExpandProperty Id) -as [int] | ForEach-Object { Get-Process -Id $_ | "
       "Select-Object Id,ProcessName,Path | Format-List | Out-String }")
    sh("Get-NetUDPEndpoint -LocalPort 67 | Select-Object LocalAddress,OwningProcess | "
       "Format-Table -AutoSize | Out-String")
    h.stop()
    time.sleep(1.0)

    # ---- phase 2: only the Ralink USB adapter (Realtek disabled) ----------
    out("== 停用 Realtek WLAN，只留 Ralink USB ==")
    rc, o = native.set_adapter_enabled(realtek_idx, realtek_name, False)
    out(f"disable rc={rc} {o[:150]}")
    time.sleep(2.0)
    try:
        sh("Get-NetAdapter | Where-Object Status -ne 'Not Present' | "
           "Select-Object Name,Status,InterfaceDescription | Format-Table -AutoSize | Out-String")
        caps = native.host_wifi_adapters()
        out("host_wifi_adapters: " + ", ".join(f"#{a.if_index} {a.name} st={a.status}" for a in caps))

        # phase 2a: WFD publisher with only the Ralink present
        out("== 2a: WFD on Ralink-only ==")
        spec2 = HotspotSpec(
            ssid="LANLINK-DIAG2",
            password="lanlink1234",
            set_private=False,
            exclusive_wifi=False,
            if_index=17,
        )
        h2 = WiFiDirectHotspot(lambda lv, m: out(f"[wfd2][{lv}] {m}"))
        try:
            t0 = time.time()
            rt2 = h2.start(spec2)
            out(f"OK WFD-on-Ralink {time.time() - t0:.2f}s · {rt2.if_name} #{rt2.if_index} {rt2.ip}")
            h2.stop()
        except Exception as e:
            out(f"FAIL WFD-on-Ralink: {e}")
            try:
                h2.stop()
            except Exception:
                pass
        time.sleep(1.0)

        # phase 2b: legacy hosted network with only the Ralink present
        out("== 2b: Hosted Network on Ralink-only ==")
        rc, o = native._run(
            ["netsh", "wlan", "set", "hostednetwork", "mode=allow", "ssid=LANLINK-HN2",
             "key=lanlink1234", "keyUsage=persistent"],
            timeout=20,
        )
        out(f"set rc={rc} {o[:200]}")
        rc, o = native._run(["netsh", "wlan", "start", "hostednetwork"], timeout=40)
        out(f"start rc={rc} {o[:400]}")
        rc, o = native._run(["netsh", "wlan", "show", "hostednetwork"], timeout=15)
        out(f"status rc={rc}\n{o}")
        sh("Get-NetAdapter | Where-Object InterfaceDescription -like '*Hosted Network*' | "
           "Select-Object Name,Status,ifIndex | Format-Table -AutoSize | Out-String")
        sh("Get-NetIPAddress -AddressFamily IPv4 -ErrorAction SilentlyContinue | "
           "Where-Object IPAddress -like '192.168.137.*' | "
           "Select-Object IPAddress,InterfaceIndex,PrefixOrigin | Format-Table -AutoSize | Out-String")
        sh("Get-NetUDPEndpoint -LocalPort 67 -ErrorAction SilentlyContinue | "
           "Select-Object LocalAddress,OwningProcess | Format-Table -AutoSize | Out-String")
        if rc == 0:
            rc, o = native._run(["netsh", "wlan", "stop", "hostednetwork"], timeout=30)
            out(f"stop rc={rc} {o[:150]}")
        native._run(["netsh", "wlan", "set", "hostednetwork", "mode=disallow"], timeout=20)
    finally:
        restore()
        time.sleep(3.0)
        sh("Get-NetAdapter | Where-Object Name -in 'WLAN','WLAN 2' | "
           "Select-Object Name,Status | Format-Table -AutoSize | Out-String")

    out("== 完成 ==")
except Exception:
    out(traceback.format_exc())
    restore()

with open(r"C:\Users\Administrator\Desktop\新建文件夹\LANLink\diag2.out", "w", encoding="utf-8") as f:
    f.write("\n".join(LINES))
