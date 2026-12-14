# Tyan-S8030-ipmi-host

面向 **TYAN S8030GM2NE（AMI MegaRAC BMC v4.11 ~ v6.02）** 的纯 Python Windows 桌面带外管理上位机，支持 **简体中文 / English 实时热切换**，无需安装 `ipmitool`，内置完整 **IPMI 2.0 (RMCP+ UDP 623)**、**Redfish / Legacy REST**、**HTML5 KVM 本地免登录代理** 与 **原生 iUSB 本地 ISO 虚拟光驱** 引擎。

---

## UI 界面介绍 / UI Overview

界面采用 **顶部状态栏 + 左侧 8 模块导航栏 + 自适应深色卡片工作区 + 底部状态栏 + Windows 系统托盘** 的桌面工作台布局：

| 区域 | 作用说明 |
| :--- | :--- |
| **顶部栏 (Top Bar)** | BMC IP / 账号 / 密码连接与保存、4 枚实时遥测胶囊（电源 ON/OFF、整机功耗 W、CPU 温度 °C、蜂鸣器状态）、2 秒自动轮询、开机自启动、右上角 **`EN` / `中文`** 一键语言热切换（不中断连接与已挂载 ISO）。 |
| **左侧导航栏 (Sidebar)** | 分为 **监控与控制**（总览与趋势曲线、风扇与静音曲线、远程 KVM 与介质、传感器与告警）与 **平台与系统**（电源与硬件开关、远程 BIOS 设置、日志与硬件资产、系统与进阶工具）两组共 8 个页面；底部常驻 **一键打开 HTML5 KVM** 按钮、虚拟光驱挂载状态与 BMC 固件版本。 |
| **工作区 (Workspace)** | 深色圆角边框卡片分区，支持鼠标滚轮平滑滚动与树状表独立滚动；所有高危操作（电源控制、Clear CMOS、清空 SEL、刷写固件等）均内置二次或口令确认。 |
| **系统托盘 (Tray)** | 绿/红动态风扇图标、悬浮实时功耗温度与转速、多级右键菜单（直接调单路 PWM、切换蜂鸣器、控制 UID/电源、一键打开 KVM），同样随界面中英文实时切换。 |

### 1. 总览与趋势曲线（简体中文）
顶部 4 张核心指标卡片展示主机电源与 DCMI 整机功耗、CPU/内存/MOSFET/进风温度、风扇与双电源风扇转速、主板型号与固件版本；中部实时绘制整机功耗与核心温度双折线图；底部提供实时风扇快照条与高频快捷入口。

![总览与趋势曲线](docs/images/ui_dashboard_zh.png)

### 2. 风扇与静音曲线
独立控制 `0x00 ~ 0x05` 共 6 路 PWM 通道，**拖动滑块绝不自动下发**（点击「应用」才单路下发，避免误触高速暴力扇）；支持保存手动占空比并在启动时自动恢复、按单路配置 3 点自定义软件静音温控曲线（可选 CPU / DIMM / MOSFET 温度源 + 迟滞防抖），以及 TYAN 底层 `FSC` 与全局 `Floor Duty`（写 EEPROM）。

![风扇与静音曲线](docs/images/ui_fans_zh.png)

### 3. 远程 KVM 与虚拟介质
通过本机 `127.0.0.1` 回环反向代理一键免登录、无自签证书弹窗拉起独立 **HTML5 KVM / Web SOL / 完整 BMC 后台**；支持原生 `wss://BMC/cd-server` iUSB 协议直挂本机任意大小 `.iso` 文件作为虚拟光驱、配置 NAS（NFS / CIFS / HTTP）远程共享介质、查看并强踢在线 KVM/Web 会话，以及开关/下载崩溃前自动录屏（Pre-Event Video）。

![远程 KVM 与虚拟介质](docs/images/ui_remote_zh.png)

### 4. 中英文一键实时切换（English Mode）
点击右上角 **`EN` / `中文`** 按钮可即时热切换全部 8 个页面、顶栏状态与系统托盘菜单的显示语言，同时自动保留趋势图历史曲线、当前页面与已挂载的本地虚拟光驱会话，并将语言偏好持久化到本地配置。

![English UI Mode](docs/images/ui_dashboard_en.png)

---

## 全部 8 大模块能力一览

1. **总览与趋势曲线**：主机电源状态、DCMI 整机功耗、CPU / DIMM / MOSFET / 进风温度实时双曲线与快捷控制。
2. **风扇与静音曲线**：`0x00 ~ 0x05` 独立 PWM 调速、启动自动恢复手动 PWM、分通道 3 点软件静音温控曲线、TYAN `FSC` 与全局 `Floor Duty`。
3. **远程 KVM 与介质**：免登录独立窗口 HTML5 KVM / SOL / BMC 后台、本地 `.iso` 流式虚拟光驱、NAS 远程共享挂载、在线会话强踢、崩溃前录屏与下载。
4. **传感器与告警**：动态解析全机 53 路 SDR 传感器、按类别筛选、在线改写 `LCR / UCR` 阈值、Windows 托盘气泡与 Webhook 推送（兼容飞书 / 钉钉 / 企微 / Discord）。
5. **电源与硬件开关**：5 种电源控制（均二次确认）、前面板物理按键锁（IPMI + REST 双支持）、来电策略、一次性/永久引导覆盖、UID 定位灯、TYAN OEM EEPROM 开关（蜂鸣器、机箱入侵、板载 VGA、开机 Logo、UPnP、PSU 数量与冷冗余）、CPU TDP 功耗墙、远程 Clear CMOS 与 BMC 冷重启。
6. **远程 BIOS 设置**：Redfish `/Systems/Self/Bios` + `/Bios/SD` + Registry 读取 170+ 项 BIOS 属性，支持关键词搜索、分类筛选、批量加入队列并提交（下次重启生效）。
7. **日志与硬件资产**：SEL 硬件事件日志（校时 / 导出 / 清空）、BMC 安全审计与系统日志、Redfish 全机硬件资产清单（CPU / 内存 / NVMe & SATA 存储 / 在位 PCIe，支持一键导出）。
8. **系统与进阶工具**：网络接口 / NTP 时钟与时区 / HTTPS SSL 证书上传、用户改密 / 服务端口 / IP 防火墙、配置备份 / 带外 `.ima` 固件升级向导、IPMI Raw 调试终端（内置 I2C / GPIO / AST2500 等模板）。

---

## 目录结构

```text
Tyan-S8030-ipmi-host/
├── main.py                                   # 程序入口
├── requirements.txt                          # Python 依赖
├── docs/images/                              # README 界面展示截图
├── scripts/
│   └── build_exe.ps1                         # PyInstaller 单文件 EXE 打包脚本
└── src/
    └── tyan_s8030_host/
        ├── app.py                            # 主窗口、顶栏语言热切换与侧边栏调度
        ├── core/
        │   ├── i18n.py                       # 中英文双语国际化词典与运行时切换
        │   ├── ipmi.py                       # 纯 Python IPMI 2.0 (RMCP+) 与 TYAN OEM 0x2E 协议
        │   ├── rest.py                       # Redfish + Legacy REST (/api/*) 客户端
        │   └── automation.py                 # 本地配置持久化、静音曲线引擎、告警通知
        ├── remote/
        │   ├── kvm_proxy.py                  # 本地回环免登录 HTML5 KVM / SOL 代理
        │   └── vmedia.py                     # 原生 iUSB Virtual CD-ROM 挂载引擎
        ├── desktop/
        │   └── tray.py                       # Windows 原生托盘图标、双语菜单与开机自启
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

首次运行在顶部连接栏填入 BMC IP、用户名、密码并点击 **连接**，配置与语言偏好会自动保存在本机 `%APPDATA%\TyanS8030IpmiHost\config.json`（不进入仓库）。

## 打包为独立 Windows EXE

```powershell
pip install pyinstaller
.\scripts\build_exe.ps1
```

产物输出为 `dist\TyanS8030IpmiHost.exe`。
