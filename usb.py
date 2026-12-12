import sys
import traceback

sys.path.insert(0, r"C:\Users\Administrator\Desktop\新建文件夹\LANLink")
from lanlink import native  # noqa: E402

L = []


def out(x=""):
    L.append(str(x))


def sh(cmd, timeout=30):
    out(f"$ {cmd}")
    rc, o = native.powershell(cmd, timeout=timeout)
    out(f"  rc={rc}")
    for line in (o or "").splitlines():
        out(f"  {line}")


try:
    out(f"admin={native.is_admin()}")
    iid = "USB\\VID_148F&PID_7601\\1.0"
    sh("Get-PnpDeviceProperty -InstanceId 'USB\\VID_148F&PID_7601\\1.0' -KeyName "
       "'DEVPKEY_Device_ProblemCode','DEVPKEY_Device_ProblemStatus','DEVPKEY_Device_IsPresent',"
       "'DEVPKEY_Device_DriverVersion','DEVPKEY_Device_DriverDate' -ErrorAction SilentlyContinue | "
       "Select-Object KeyName,Data | Format-Table -AutoSize | Out-String")
    sh(f"pnputil /scan-devices")
    sh("Start-Sleep -Seconds 3; Get-PnpDevice -InstanceId 'USB\\VID_148F&PID_7601\\1.0' | "
       "Select-Object Status | Format-Table -AutoSize | Out-String")
    sh("Get-NetAdapter | Where-Object InterfaceDescription -like '*USB Wireless*' | "
       "Select-Object Name,Status,ifIndex | Format-Table -AutoSize | Out-String")

    out("== USB 设备事件（近 48 小时） ==")
    sh("Get-WinEvent -FilterHashtable @{LogName='System'; StartTime=(Get-Date).AddHours(-48)} -ErrorAction SilentlyContinue | "
       "Where-Object { $_.ProviderName -match 'USB|Kernel-PnP|ndis|netr' -and $_.Message -match '148F|7601|Wireless LAN|WLAN 2' } | "
       "Select-Object -First 25 TimeCreated,Id,ProviderName,@{n='M';e={($_.Message -split \"`n\")[0]}} | "
       "Format-Table -AutoSize | Out-String -Width 220")

    out("== 各无线网卡驱动能力 ==")
    rc, o = native._run(["netsh", "wlan", "show", "drivers"], timeout=20)
    out(f"rc={rc}")
    out(o)
except Exception:
    out(traceback.format_exc())

with open(r"C:\Users\Administrator\Desktop\新建文件夹\LANLink\usb.out", "w", encoding="utf-8") as f:
    f.write("\n".join(L))
