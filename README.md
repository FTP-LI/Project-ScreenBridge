# 屏桥计划 Project ScreenBridge

让鸿蒙平板通过普通 USB 数据线成为 Windows 电脑的扩展屏，同时将支持 PD 和不支持 PD 的电脑 USB 数据接口纳入兼容目标。

2026-11-28已在MRO-W00上通过USB显示独立Windows扩展桌面，完成平板停止与原线重连实测。结果见[USB扩展桌面真机联调](docs/validation/G4_USB_DESKTOP_2026-11-28.md)。

**此前状态：M0 技术验证进行中，尚无扩展屏或发布版本。** 2026-11-02 完成配件握手和模式切换；2026-11-04 在配件身份 `18d1:2d00` 上完成 100 帧、140 帧边界和 60 秒连续双向回传，屏桥 IDD 曾以非主屏接入本机桌面。2026-11-13 关闭 USB 调试后先观察到 `12d1:107e` 的 Huawei 过滤驱动问题码 39，随后用当前用户 SID 限定的临时开发包完成标准用户 WinUSB 控制、AOA START 和配件重枚举；IDD 也已向标准用户连续发布 1920×1080 帧。公开签名、自动 ready、USB 视频、平板解码、完整画面链路和跨端口保留仍未通过。证据见 [G1 USB 访问验证](docs/validation/G1_USB_ACCESS.md)、[G3 屏桥显示器验证](docs/validation/G3_IDD_2026-11-04.md) 和 [11 月 2 日验证报告](docs/validation/M0_USB_2026-11-02.md)。下文的完整产品能力仍是目标。

2026-11-28已完成Windows x64开发包和鸿蒙arm64未签名HAP的本地构建。Windows包内组件已用本地生成的1920×1080画面验证帧读取、H.264编码和回读解码；平板实显与USB端到端帧率待真机验收。构建命令和产物校验值见[本地构建验证记录](docs/validation/LOCAL_BUILD_2026-11-28.md)。

## 产品与命名

| 用途 | 当前工作名称 |
| --- | --- |
| 项目 | 屏桥计划 / Project ScreenBridge |
| 鸿蒙平板应用 | 屏桥 / ScreenBridge |
| Windows 配套程序 | 屏桥助手 / ScreenBridge Helper |

软件名称暂用，商标、应用市场及域名重名情况尚未核查。

## 核心目标

- 通过有线连接实现真正的扩展桌面，电脑与平板可以显示不同窗口。
- 同时支持有 PD 和无 PD 的 USB 数据接口，不把 PD 当作画面传输的必要条件。
- 优先使用普通 USB 数据线，不将额外采集卡或转接硬件作为当前方案前提。
- 平板可安装原生鸿蒙应用；日常使用尽量接线即可连接。
- 电脑首次安装和配置必要组件，之后允许低占用后台监测；用户日常连接数据线并打开平板应用，电脑应自动建立扩展桌面。
- 以未来可公开发布为目标，先验证底层能力，再开发完整产品。

PD 主要涉及供电协商。USB 数据带宽、接口供电方向和是否支持视频输出是不同能力。没有 PD 不应成为软件拒绝连接的理由，但可能无法在使用时维持平板电量。

## 从哪里开始

| 文档 | 内容 |
| --- | --- |
| [项目目标](docs/PROJECT_GOALS.md) | 用户明确需求、当前设备、首版建议范围和未决问题 |
| [阶段路线图](docs/ROADMAP.md) | 技术验证、个人可用、公开测试、正式发布及验收目标 |
| [开发交接](docs/HANDOFF.md) | 换电脑后的恢复步骤、下一步任务和研究资料 |
| [协作说明](AGENTS.md) | 后续开发者与 AI 助手应保留的项目边界 |
| [USB 实验原型](prototypes/usb/README.md) | 构建、部署、握手和回传测试命令 |
| [首轮验证记录](docs/validation/M0_USB_2026-11-02.md) | 早期环境、真实结果、失败记录和后续关口 |
| [G1 USB 访问验证](docs/validation/G1_USB_ACCESS.md) | WinUSB 安装、真机回传、边界包长、只读复查和未通过项 |
| [G3 屏桥显示器验证](docs/validation/G3_IDD_2026-11-04.md) | IDD 接入、EDID、图像采样与限制 |
| [推荐实现方案](docs/RECOMMENDED_APPROACH.md) | 一次配置、低占用后台、自动扩展及硬件输入备选 |
| [实现目标规划](docs/IMPLEMENTATION_PLAN.md) | G1–G6 里程碑、交付物、依赖和验收门槛 |
| [下一轮 USB 实施计划](docs/superpowers/plans/2026-11-02-usb-foundation.md) | U1–U5 执行清单与勾选状态 |

## 当前技术方向

推荐链路为：屏桥助手监听插拔 → 自动建立 USB 会话 → 平板就绪 → Windows IDD 创建独立显示器 → GPU 编码 → USB 数据通道 → 鸿蒙应用解码显示。无显示会话时仅保留事件监测。

用户已接受电脑一次配置和低占用后台，并选定该主线开展实现规划。G1 的 U1/U2 有证据，U4 已在临时开发绑定下完成正常模式起连，U3 拔线/停止恢复和 U5 汇总仍未完成；G3 已有标准用户连续帧证据，G4 仍未形成完整画面链路。规划完成和软件测试通过不代表产品已实现。OpenHarmony 文档中的接口不能直接视为目标 HarmonyOS 平板已验证可用。

## 换电脑继续开发

首次获取工程：

`g1-usb-access` 的最新工作已于 2026-11-06 快进合入 `main`，并清理了误入库的构建产物。换电脑前先确认远端 `main` 已同步，再从主分支继续：

```powershell
git clone --branch main https://github.com/FTP-LI/Project-ScreenBridge.git
cd Project-ScreenBridge
git status --short --branch
```

已有克隆且工作区干净时切换并更新（已有本地分支时直接切换，只有远程分支时 Git 会建立跟踪）：

```powershell
git fetch origin
git switch main
git pull --ff-only
```

然后按上表顺序阅读文档。M0 原型依赖和构建命令见[原型说明](prototypes/usb/README.md)。本地签名配置不会随 Git 迁移，新电脑先运行构建脚本生成配置，再在 DevEco 配置自己的开发签名；USB 与 IDD 驱动包目前都是本机自签，不能当作可发布签名。

## 许可证

仓库已有 [GNU AGPL v3 许可证](LICENSE)。本次文档整理保留原许可证。依赖选型和发布方式应与仓库许可证一起评估。

记录日期：2026-11-06。
