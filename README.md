# Tyan-S8030-ipmi-host

面向 **TYAN S8030GM2NE（AMI MegaRAC BMC v4.11 ~ v6.02）** 的纯 Python Windows 桌面带外管理上位机，支持 **简体中文 / English 实时热切换**，无需安装 `ipmitool`，内置完整 **IPMI 2.0 (RMCP+ UDP 623)**、**Redfish / Legacy REST**、**HTML5 KVM 本地免登录代理** 与 **原生 iUSB 本地 ISO 虚拟光驱** 引擎。

---

## UI 界面介绍 / UI Overview

界面采用 **顶部状态栏 + 左侧 8 模块导航栏 + 自适应深色卡片工作区 + 底部状态栏 + Windows 系统托盘** 的桌面工作台布局：

| 区域 | 作用说明 |
| :--- | :--- |
| **顶部栏 (Top Bar)** | BMC IP / 账号 / 密码连接与保存、4 枚实时遥测胶囊（电源 ON/OFF、整机功耗 W、CPU 温度 °C、蜂鸣器状态）、2 秒自动轮询、开机自启动、右上角 **`EN` / `中文`** 一键语言热切换（不中断连接与已挂载 ISO）。 |
| **左侧导航栏 (Sidebar)** | 分为 **监控与控制**（总览、风扇控制、远程 KVM、传感器）与 **平台与系统**（电源开关、BIOS 设置、日志资产、系统工具）两组共 8 个页面；底部常驻 **打开 KVM** 按钮、虚拟光驱挂载状态与 BMC 固件版本。 |
| **工作区 (Workspace)** | 深色圆角边框卡片分区，支持鼠标滚轮平滑滚动与树状表独立滚动；所有高危操作（电源控制、Clear CMOS、清空 SEL、刷写固件等）均内置二次或口令确认。 |
| **系统托盘 (Tray)** | 绿/红动态风扇图标、悬浮实时功耗温度与转速、多级右键菜单（直接调单路 PWM、切换蜂鸣器、控制 UID/电源、一键打开 KVM），同样随界面中英文实时切换。 |

### 1. 总览（简体中文）
顶部 4 张核心指标卡片展示主机功耗、CPU 温度、风扇状态、主板固件；中部实时绘制实时功耗与温度双折线图；底部提供实时风扇快照条与快捷操作。

![总览](docs/images/ui_dashboard_zh.png)

### 2. 风扇控制
独立控制 `0x00 ~ 0x05` 共 6 路 PWM 通道，**拖动滑块不自动下发**（点击「应用」才生效，避免误触高速暴力扇）；支持启动自动恢复 PWM、按通道独立启用 3 点自定义温控曲线（CPU / DIMM / MOSFET + 迟滞防抖），以及底层 `FSC` 与 `Floor Duty`（写 EEPROM）。

![风扇控制](docs/images/ui_fans_zh.png)

### 3. 远程 KVM 与虚拟介质
通过本机 `127.0.0.1` 代理免登录拉起独立 **HTML5 KVM / Web SOL / Web 后台**；支持原生 `wss://BMC/cd-server` iUSB 协议直连流式挂载本地 `.iso`、配置 NAS（NFS / CIFS / HTTP）远程共享介质、查看并踢出在线会话，以及崩溃录屏开关与录像下载。

![远程 KVM](docs/images/ui_remote_zh.png)

### 4. 中英文一键热切换（English Mode）
点击右上角 **`EN` / `中文`** 按钮可即时切换全部 8 个页面、顶栏状态与系统托盘右键菜单语言，切换时保留趋势曲线历史与已挂载的虚拟光驱会话。

![English UI Mode](docs/images/ui_dashboard_en.png)

---

## 全部 8 大模块能力一览

1. **总览**：主机功耗、CPU / DIMM / MOSFET / 进风温度实时双曲线与快捷操作。
2. **风扇控制**：`0x00 ~ 0x05` 独立 PWM 调速、启动恢复 PWM、分通道 3 点温控曲线、底层 `FSC` 与 `Floor Duty`。
3. **远程 KVM**：免登录 HTML5 KVM / SOL / Web 后台、本地 `.iso` 虚拟光驱、NAS 远程介质、在线会话踢出、崩溃录屏。
4. **传感器**：动态解析全机 53 路 SDR 传感器、在线修改 `LCR / UCR` 阈值、桌面气泡与 Webhook 告警推送。
5. **电源开关**：5 种电源控制（均二次确认）、前面板按键锁（IPMI + REST）、来电策略、引导覆盖、UID 灯、OEM EEPROM 开关（蜂鸣器、机箱入侵、VGA、Logo、UPnP、PSU 数量与冷冗余）、CPU TDP、Clear CMOS 与重启 BMC。
6. **BIOS 设置**：Redfish 读取 170+ 项 BIOS 属性，支持搜索、分类筛选、批量队列提交（重启生效）。
7. **日志资产**：SEL 日志（校时 / 导出 / 清空）、审计与系统日志、Redfish 完整硬件资产（CPU / 内存 / 存储 / PCIe）。
8. **系统工具**：BMC 网络 / NTP / SSL 证书、用户改密 / 服务端口 / IP 防火墙、配置备份 / `.ima` 固件升级、IPMI Raw 调试终端。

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
