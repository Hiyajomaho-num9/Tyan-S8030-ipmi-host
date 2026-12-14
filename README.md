# Tyan-S8030-ipmi-host

面向 **TYAN S8030GM2NE（AMI MegaRAC BMC v4.11 ~ v6.02）** 的纯 Python Windows 桌面带外管理上位机，无需安装 `ipmitool`，内置完整 **IPMI 2.0 (RMCP+ UDP 623)**、**Redfish / Legacy REST**、**HTML5 KVM 本地免登录代理** 与 **原生 iUSB 本地 ISO 虚拟光驱** 引擎。

## 核心功能

- **总览与趋势曲线**：主机电源状态、DCMI 整机实时功耗、CPU / 内存 / MOSFET / 进风温度实时双曲线与快捷控制。
- **风扇与静音曲线**：
  - `0x00 ~ 0x05` 独立 PWM 手动/自动调速（拖动滑块不自动下发，防止误触高速暴力扇）。
  - 启动自动恢复已保存手动 PWM 记忆（持久化到 `%APPDATA%\TyanS8030IpmiHost\config.json`）。
  - 分通道 3 点自定义软件静音温控曲线（支持 `CPU / DIMM / MOSFET` 温度源与迟滞防抖）。
  - TYAN 底层 `FSC` 与全局 `Floor Duty`（写 EEPROM）。
- **远程 KVM 与虚拟介质**：
  - 本地 `127.0.0.1` 反向代理，一键免登录、无自签证书告警拉起独立 **HTML5 KVM** / **Web SOL** / **BMC 后台** 窗口。
  - 原生 `wss://BMC/cd-server` iUSB 协议直挂本地任意大小 `.iso` 文件为虚拟光驱，支持 UEFI/BIOS 远程装系统。
  - 支持 NAS（NFS / CIFS / HTTP）远程共享镜像挂载、在线会话踢出、崩溃前自动录屏开关与录像下载。
- **传感器与告警**：动态解析全机 SDR 传感器、在线改写 `LCR / UCR` 告警阈值、Windows 托盘气泡通知与 Webhook 推送（兼容飞书 / 钉钉 / 企微 / Discord）。
- **电源与硬件开关**：电源控制（二次确认）、前面板物理按键锁、来电策略、一次性/永久引导覆盖、UID 定位灯、TYAN OEM EEPROM 开关（蜂鸣器、机箱入侵、板载 VGA、开机 Logo、UPnP、PSU 数量与冷冗余）、CPU TDP 功耗墙、远程 Clear CMOS 与 BMC 冷重启。
- **远程 BIOS 设置**：通过 Redfish `/Systems/Self/Bios` + `/Bios/SD` + Registry 读取并搜索/分类编辑远程 BIOS 属性，支持批量队列提交（下次重启生效）。
- **日志与硬件资产**：SEL 硬件事件日志（校时/导出/清空）、BMC 审计与系统日志、Redfish 全机硬件资产清单（CPU / 内存 / NVMe & SATA 存储 / PCIe）。
- **系统与进阶工具**：网络接口 / NTP / SSL 证书上传、用户改密 / 服务端口 / IP 防火墙、配置备份 / 带外 `.ima` 固件升级向导、IPMI Raw 调试终端（含 I2C / GPIO / AST2500 模板）。
- **Windows 系统托盘**：动态绿/红状态图标、悬浮实时功耗温度转速、多级右键菜单与开机自启动管理。

## 目录结构

```text
Tyan-S8030-ipmi-host/
├── main.py                                   # 程序入口
├── requirements.txt                          # Python 依赖
├── scripts/
│   └── build_exe.ps1                         # PyInstaller 单文件 EXE 打包脚本
└── src/
    └── tyan_s8030_host/
        ├── app.py                            # 主窗口与侧边栏导航调度
        ├── core/
        │   ├── ipmi.py                       # 纯 Python IPMI 2.0 (RMCP+) 与 TYAN OEM 0x2E 协议
        │   ├── rest.py                       # Redfish + Legacy REST (/api/*) 客户端
        │   └── automation.py                 # 本地配置持久化、静音曲线引擎、告警通知
        ├── remote/
        │   ├── kvm_proxy.py                  # 本地回环免登录 HTML5 KVM / SOL 代理
        │   └── vmedia.py                     # 原生 iUSB Virtual CD-ROM 挂载引擎
        ├── desktop/
        │   └── tray.py                       # Windows 原生托盘图标、菜单与开机自启
        └── ui/
            ├── kit.py                        # 深色主题体系、滚动容器与实时折线图
            └── pages/                        # 8 个独立功能页面模块
                ├── dashboard.py
                ├── fans.py
                ├── remote_media.py
                ├── sensors_alerts.py
                ├── power_oem.py
                ├── bios.py
                ├── logs_inventory.py
                └── system_tools.py
```

## 快速开始

```powershell
pip install -r requirements.txt
python main.py
```

首次运行在顶部连接栏填入 BMC IP、用户名、密码并点击 **连接**，配置将自动保存在本机 `%APPDATA%\TyanS8030IpmiHost\config.json`（不进入仓库）。

## 打包为独立 Windows EXE

```powershell
pip install pyinstaller
.\scripts\build_exe.ps1
```

产物输出为 `dist\TyanS8030IpmiHost.exe`。
