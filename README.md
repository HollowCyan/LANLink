# LANLink · 局域网直连

> 一键创建 **没有互联网** 的 Wi-Fi 局域网，和朋友在同一房间直接联机。
> 内置 **游戏级低延迟优化**，联机不再「卡出去」。

[![License: MIT](https://img.shields.io/badge/License-MIT-2dd4bf.svg)](LICENSE)
![Platform](https://img.shields.io/badge/platform-Windows%2010%2F11%20x64-5b9dff.svg)
![Version](https://img.shields.io/badge/version-1.2.0-34d399.svg)

**作者：fly_space_why　·　fly_space_why@163.com**

LANLink 是一个 Windows 桌面工具：它把电脑的无线网卡变成独立的 Wi-Fi 热点，
客户端之间可以互相发现、联机、传文件，但**无法通过本机上网**。适合宿舍、聚会、
展会等需要“纯局域网”的场景。

![控制台](docs/screenshots/dashboard.png)

---

## 下载

**[⬇ LANLink v1.2.0 · LANLink.exe](https://github.com/HollowCyan/LANLink/releases/download/v1.2.0/LANLink.exe)**

单文件绿色版（70 MB），Windows 10/11 x64，双击运行、无需安装，需管理员权限。
全部版本见 [Releases](https://github.com/HollowCyan/LANLink/releases)。

---

## 演示视频

完整功能演示（1080p，含背景音乐）：

**[LANLink v1.1.0 演示视频](docs/video/LANLink_v1.1.0.mp4)** · 时长 80 秒 · 10.4 MB · H.264/AAC

> 也可[从 Releases 直接下载](https://github.com/HollowCyan/LANLink/releases/download/v1.1.0/LANLink_v1.1.0.mp4)，
> 或拖入浏览器 / B 站播放器观看。

---

## 功能特性

- **真·纯局域网**：不共享任何互联网连接，客户端拿不到公网网关。
- **Wi-Fi Direct 组主引擎**：使用 Windows 原生 Wi-Fi Direct 虚拟热点，
  不依赖已被淘汰的 Hosted Network。
- **游戏级性能优化**（v1.1.0 新增）：启动热点时自动关闭无线网卡省电、启用驱动
  吞吐加速、切换高性能电源计划、调优 TCP 协议栈——直接解决 Minecraft 等游戏
  联机「玩着玩着被踢出 / Timed out」的问题，停止热点后自动还原。
- **权限管理**（v1.2.0 新增）：开放 / 白名单 / 黑名单三种访问模式，按设备
  （优先 MAC，跨 DHCP 变更依然有效）一键禁止或允许；禁止规则通过 Windows
  防火墙入站拦截生效，文件分享服务在应用层二次校验，双保险。
- **文件传输**（v1.2.0 新增）：内置局域网 HTTP 文件共享，任何设备用浏览器打开
  `http://主机:8765/` 即可拖拽上传、批量下载、删除文件——无需安装客户端；
  自动生成访问二维码，支持随热点自动启动、自定义共享目录。
- **多网卡选择**：检测到多块无线网卡时可在界面中选择；启动时自动临时停用
  其它无线网卡，确保热点绑定到所选网卡，停止后自动恢复。
- **三层隔离保障**：
  1. 禁用热点网卡的 IPv4 转发；
  2. 检查并关闭 Internet 连接共享（ICS）；
  3. 只为热点子网创建入站防火墙规则。
- **设备发现**：原生 ICMP 并发扫描 + ARP + NetBIOS。手动扫描全网段约 1–2 秒；
  运行中的自动刷新改为「ARP 邻居探测」，**仅需约 30 ms**，不再每 10 秒打扰无线电。
- **扫码加入**：自动生成标准 Wi-Fi 二维码，手机相机扫码即可连接。
- **开机自启**：可选登录 Windows 后自动最小化到托盘运行。
- **专业界面**：深色主题、实时状态环、托盘运行、关闭到托盘、可导出日志。
- **完整日志**：界面内实时显示 native/netsh/WinRT 调用与结果（含每一步耗时），
  按级别过滤、复制、导出；同时写入本地日志文件；崩溃时自动生成 crash 报告。
- **单文件 EXE**：`dist/LANLink.exe` 开箱即用，无需安装 Python 或运行库。

| 在线设备 | 设置 |
| --- | --- |
| ![设备](docs/screenshots/devices.png) | ![设置](docs/screenshots/settings.png) |

| 权限管理 | 文件传输 |
| --- | --- |
| ![权限](docs/screenshots/access.png) | ![传输](docs/screenshots/transfer.png) |

| 运行日志 | 帮助 |
| --- | --- |
| ![日志](docs/screenshots/logs.png) | ![帮助](docs/screenshots/help.png) |

---

## 游戏联机优化（防掉线）

用热点联机时最常见的故障是：**Minecraft 服务器玩着玩着把人踢出去（Timed out）**。
根因几乎总是下面几条，LANLink 在启动热点时会一次性处理：

| 问题 | LANLink 的做法 | 是否还原 |
| --- | --- | --- |
| Windows 周期性把无线网卡切入省电模式，数据包延迟几百毫秒 | 写入驱动 `PnPCapabilities=24`，关闭 `*UAPSD` / `*PowerSaveMode` | ✅ 停止时还原原值 |
| 省电导致的延迟抖动（延迟尖峰） | 启用 `*ThroughputBooster`、关闭 `*InterruptModeration` | ✅ 停止时还原原值 |
| CPU / 网卡降频带来抖动 | 热点运行期间切换到「高性能」电源计划 | ✅ 停止时还原原电源计划 |
| TCP 收发参数不理想 | 接收窗口自动调节 = normal、CTCP 拥塞控制、RSS 开、RSC 关 | 保持（Windows 推荐值） |
| 每 10 秒全网段 ping 254 个地址抢占空口 | 自动刷新只探测 ARP 邻居（约 30 ms），全量扫描仅在手动/首次进行 | — |

所有开关都在 **设置 → 性能优化**，控制台的「运行保障」卡片实时显示已启用的项。
停止热点后，网卡与电源计划的改动**全部自动还原**，不会留下系统后遗症。

> 提示：热点频段与信道由无线网卡驱动决定。若周边 2.4 GHz 网络很多，
> 可以让热点跟随一个空闲信道（通常断开拥挤的 Wi-Fi 后再启动热点即可）。

---

## 系统要求

- Windows 10 1809+ / Windows 11，64 位。
- 管理员权限（用于配置网卡、防火墙与热点）。
- 无线网卡驱动需支持 **Wi-Fi Direct Group Owner**（2015 年后的绝大多数
  Intel / Realtek / Qualcomm / MediaTek 网卡均支持）。
- 建议使用厂商最新驱动。

> Windows 的「移动热点」功能在部分老驱动上依赖 Hosted Network 而不可用；
> LANLink 改用 Wi-Fi Direct，兼容性更好。

---

## 使用步骤

1. 双击 `dist/LANLink.exe`，在 UAC 提示中允许管理员权限。
2. 在「控制台」确认无线网卡，点击 **启动局域网**（约 3–6 秒）。
3. 朋友用手机 / 电脑连接界面显示的 Wi-Fi（也可直接扫码）。
4. 打开游戏，选择「局域网 / LAN」模式，即可看到彼此的房间。
5. 结束后点击 **停止热点**；程序会恢复临时停用的网卡、还原性能优化并移除防火墙规则。

本机地址通常为 `192.168.137.1`，客户端会自动获得 `192.168.137.x` 地址。

---

## 为什么没有互联网？

LANLink 创建的是 Windows **Wi-Fi Direct 自主组主（Autonomous Group Owner）**
热点。它本身不绑定任何上行连接，因此天然没有互联网出口。启动时程序还会：

- 执行 `netsh interface ipv4 set interface <热点网卡> forwarding=disabled`，
  客户端无法把本机当作路由器；
- 通过 `HNetCfg.HNetShare` 检查并关闭所有 Internet 连接共享；
- 通过 `netsh advfirewall` 仅对热点子网 `192.168.137.0/24` 放行入站，
  不向公网放开端口。

> 注意：如果本机同时连接着互联网，客户端仍然**不能**经本机上网；但本机自己
> 可以正常上网。这是有意设计。

---

## 多网卡

界面会列出所有物理无线网卡。选择其中一块后启动：

- 若所选网卡被禁用，程序会自动启用并等待就绪；
- 若所选网卡只是“未连接”，程序不会强行改电源状态，而是直接尝试创建热点；
- 若存在其它已启用的无线网卡，程序会临时停用它们，避免 Wi-Fi Direct 绑定错误；
- 停止热点时自动恢复所有被临时停用的无线网卡。

如果所选网卡未连接、而系统里恰好只有另一块已连接的无线网卡，启动时程序会
自动改用已连接的那块，并在日志中说明。

---

## 常见问题

**看不到 SSID？**  
确认无线网卡支持 Wi-Fi Direct；关闭投屏 / 无线显示（Miracast 会占用无线电）；
更新驱动后重试。

**连接后没有 IP / 黄色感叹号？**  
Windows DHCP 需要几秒钟分配地址。若长时间没有地址，断开重连，或在客户端手动
设置同网段静态 IP（例如 `192.168.137.20 / 255.255.255.0`）。

**游戏里找不到房间？**  
确认游戏使用「局域网 / LAN」模式；Windows 防火墙首次询问时允许「专用网络」。
LANLink 已为热点子网放行入站，但个别游戏还会检查网络位置。

**玩着玩着被踢出去（Timed out）？**  
先到「设置 → 性能优化」确认三项优化已开启，然后在控制台点「重新检测」查看
「网络性能优化」状态；仍掉线时，试着把手机 / 电脑靠近热点，或改用 5 GHz 信道
（断开拥挤的 2.4 GHz 网络后启动热点）。

**5 GHz 还是 2.4 GHz？**  
频段由网卡与驱动决定，通常跟随当前连接。只支持 2.4 GHz 的老设备可先断开
5 GHz 网络再启动热点。

**关闭窗口后热点还在？**  
这是「关闭到托盘」功能，热点会继续在后台运行。可在托盘菜单退出，或在设置中
关闭该选项。

---

## 开发与构建

项目结构：

```
LANLink/
├─ app.py                     入口（命令行参数、单实例、自检、崩溃报告、截图）
├─ lanlink/
│  ├─ native.py               Win32 ctypes 核心（网卡/ICMP/ARP/NetBIOS/防火墙/ICS）
│  ├─ wifi.py                 Wi-Fi Direct 热点引擎与隔离、优化步骤编排
│  ├─ perf.py                 性能优化（省电/电源计划/TCP，全部可还原）
│  ├─ config.py               配置、校验、开机自启
│  ├─ access.py               权限管理（开放/白名单/黑名单、规则、防火墙拦截）
│  ├─ transfer.py             文件传输（内置 HTTP 共享服务与网页端）
│  ├─ logbus.py               线程安全日志总线
│  └─ ui/                     PySide6 界面（主题、组件、页面、主窗口）
├─ build_tools/
│  ├─ build_exe.py            PyInstaller 打包脚本
│  ├─ make_icon.py            图标生成
│  ├─ make_video.py           演示视频生成（Pillow 逐帧渲染 + ffmpeg 编码）
│  └─ version_info.txt        EXE 版本资源
├─ assets/                    图标与下拉箭头
├─ docs/screenshots/          README 截图
├─ docs/video/                演示视频（LANLink_v1.1.0.mp4）
└─ dist/LANLink.exe           成品
```

生成演示视频（需 `pip install pillow numpy imageio-ffmpeg`）：

```powershell
python build_tools/make_video.py                 # 渲染 docs/video/LANLink_v1.1.0.mp4
python build_tools/make_video.py --preview       # 只渲染 8 个场景的预览帧
python build_tools/make_video.py --selftest      # 快速自检（5 秒小样 + 编码探测）
```

运行开发版：

```powershell
pip install -r requirements.txt
python app.py
```

常用命令行参数：

```powershell
python app.py --version        # 打印版本与作者
python app.py --minimized      # 启动后最小化到托盘（开机自启使用）
python app.py --no-elevate     # 跳过管理员检查（仅调试界面）
```

构建单文件 EXE：

```powershell
python build_tools/build_exe.py
```

构建产物：`dist/LANLink.exe`（约 70 MB，包含 Python 运行时、Qt、WinRT 投影）。

### 自检与截图（开发用）

```powershell
# 以管理员身份运行，启动热点、执行性能优化、检查隔离项、扫描、停止并输出 JSON 报告
LANLink.exe --self-test report.json

# 启动演示热点并把 7 个页面截图到目录
LANLink.exe --shots shots --demo
```

---

## 实现说明

- 热路径全部使用 Windows 原生 API：`iphlpapi`（网卡枚举、ARP、ICMP）、
  `wlanapi`（无线状态/信道）、WinRT `Windows.Devices.WiFiDirect`（热点）。
- 系统配置通过 `netsh` / `powercfg` 完成（防火墙、转发、网卡启停、TCP 调优），
  单次约 0.1–0.2 秒；避免在热路径上启动 PowerShell。
- ICS 检查在独立线程中进行并带 5 秒超时，任何情况下都不会卡住启动流程。
- 设备扫描为并发 ICMP；自动刷新只探测 ARP 邻居（约 30 ms），NetBIOS 名称带
  10 分钟缓存，避免重复查询。
- 性能优化的每一处改动都会记录原值并在停止热点时回滚（注册表 + 电源计划）。
- 单实例互斥体、托盘图标、深色标题栏、窗口几何持久化、崩溃日志。

---

## 隐私

- 不联网、不上传任何数据。
- Wi-Fi 密码仅保存在 `%APPDATA%\LANLink\config.json`。
- 日志保存在 `%APPDATA%\LANLink\logs\`，崩溃报告为 `crash-*.log`，可随时删除。

---

## 作者与许可证

- **作者**：fly_space_why　·　[fly_space_why@163.com](mailto:fly_space_why@163.com)
- **仓库**：https://github.com/HollowCyan/LANLink
- **许可证**：[MIT](LICENSE) © 2026 fly_space_why

**LANLink v1.2.0** · Windows 10/11 · PySide6 + Win32 + Wi-Fi Direct
