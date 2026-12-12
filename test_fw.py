import ctypes
import sys
import traceback

sys.path.insert(0, r"C:\Users\Administrator\Desktop\新建文件夹\LANLink")
from lanlink import native  # noqa: E402

lines = []


def out(msg=""):
    lines.append(str(msg))


try:
    out(f"admin={ctypes.windll.shell32.IsUserAnAdmin()}")
    rc, o = native.ensure_lan_firewall("192.168.137.0/24")
    out(f"add rc={rc} out={o[:300]}")
    out(f"exists={native.lan_firewall_exists()}")
    rc2, o2 = native._run(
        ["netsh", "advfirewall", "firewall", "show", "rule", "name=LANLink LAN (Wi-Fi Direct)"]
    )
    out(f"show rc={rc2} out={o2[:400]!r}")
    # how does netsh behave when the rule truly does not exist?
    rc4, o4 = native._run(
        ["netsh", "advfirewall", "firewall", "show", "rule", "name=NoSuchRuleXYZ"]
    )
    out(f"show-missing rc={rc4} out={o4[:200]!r}")
    native.remove_lan_firewall()
    out(f"after remove exists={native.lan_firewall_exists()}")
except Exception:
    out(traceback.format_exc())

with open(r"C:\Users\Administrator\Desktop\新建文件夹\LANLink\test_fw.out", "w", encoding="utf-8") as f:
    f.write("\n".join(lines))
