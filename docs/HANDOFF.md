# 换电脑开发交接

最后整理于2026-11-30。

参考机使用1.0.9.0显示驱动，主屏2560×1600@165，平板在左侧以2800×1840@60工作。新版平板单独绘制USB指针，Windows通过Windows Graphics Capture采集无指针视频，保留旧版桌面复制和驱动共享帧读取路径。真机帧率、分辨率切换、显示位置和鼠标指针的分项测试见[扩展桌面与帧率验证](validation/G4_USB_DESKTOP_2026-11-29.md)。换电脑的安装步骤见[屏桥安装与显示排列](PACKAGE_GUIDE.md)。当前交付使用开发签名，普通电脑的正式签名和干净系统部署仍待验证。

2026-11-28已在MRO-W00上通过USB显示独立Windows扩展桌面，完成平板停止与原线重连实测。复现条件和剩余工作见[USB扩展桌面真机联调](validation/G4_USB_DESKTOP_2026-11-28.md)。

## 先读什么

1. 根目录 `AGENTS.md` 和 `README.md`。
2. [项目目标](PROJECT_GOALS.md)，特别是用户明确要求和未决问题。
3. [阶段路线图](ROADMAP.md)，从 M0 开始。
4. [推荐实现方案](RECOMMENDED_APPROACH.md)，包括最新接受的电脑部署原则和两条 USB 验证关口。
5. [G1 USB 访问验证](validation/G1_USB_ACCESS.md) 与 [G3 屏桥显示器验证](validation/G3_IDD_2026-11-04.md)，先按真机证据判断进度。
6. [实现目标规划](IMPLEMENTATION_PLAN.md)及[当前 USB 实施清单](superpowers/plans/2026-11-02-usb-foundation.md)，从 U3 收尾与 U4 继续。

2026-11-13 软件轨进展见[G2 软件验证](validation/G2_SOFTWARE_2026-11-13.md)：运行时编排、WinUSB bulk/control 原生后端、正常身份分支、控制帧读循环和 U3 软件恢复已完成；U4 在当前用户 SID 限定的临时开发绑定下通过标准用户 `GET_PROTOCOL`、AOA START 和配件重枚举；正式签名、平板 SBC1 ready、拔线恢复和画面链路仍需真机。

仓库已有 M0 最小 USB 实验源码、WinUSB 包、屏桥 IDD、连接状态机、视频协议和正式鸿蒙工程，位于 `prototypes/usb/`、`drivers/windows/`、`apps/windows/`、`apps/harmony/screenbridge/` 与 `shared/protocol/`。详见[运行说明](../prototypes/usb/README.md)、[首轮验证报告](validation/M0_USB_2026-11-02.md)和上述 G1/G3 报告。11月28日已在上述基础上通过原生USB传输独立Windows桌面，仍需验证正常身份下的跨端口自动起连。

## 在另一台电脑获取工程

2026-11-06的开发分支已合入`main`。11月28日的本地代码、签名开发包和真机记录须分别核对是否已同步。新电脑获取远端分支可执行以下命令。

```powershell
git clone --branch main https://github.com/FTP-LI/Project-ScreenBridge.git
cd Project-ScreenBridge
git status --short --branch
```

若已有克隆，先查看工作区；本地改动妥善保存后，再执行：

```powershell
git fetch origin
git switch main
git pull --ff-only
```

提交和推送需要在新电脑配置自己的 Git 身份及仓库访问权限。设备配对、开发者登录、SDK 路径和签名材料不会随 Git 克隆迁移，需要在新电脑单独配置。

## 下一次开发先做什么

**最新用户要求：** 已接受电脑一次配置后日常免配置，允许低占用后台监测。平板打开应用/启用后，电脑应自动出现扩展显示器；`start` / `echo` 仅留作诊断工具。见目标 R05/R08/R09。不要再次把首次电脑配置视为尚未获接受的原则问题，实际驱动包仍需合法签名和实测。

参考机曾在1.0.4.0显示驱动上验证1400×920、2100×1380和2800×1840等比全屏，1920×1080的60Hz变化桌面经USB传至平板后实测56.10次表面更新/秒。显示位置已通过Windows坐标读回验证。1.0.5.0在显存耗尽时曾无法恢复画面，显存恢复后两轮强制退出均可重新解码。当前安装1.0.6.0，扩展屏运行在主屏左侧。[画面、位置与重连记录](validation/G4_USB_DESKTOP_2026-11-29.md)

1.0.6.0及配套平板应用、Windows助手已通过两轮正常停止与重连。两轮都保留主屏左侧位置，并恢复硬件解码；平板截图已核对。下一步为物理拔线、换口、PD能力、数据速率、长测、1080p稳定60帧及正式签名分发。

1. 读取报告：开发机为七彩虹 B850M、Windows 11 10.0.26200。MSVC 14.44、WDK/SDK 10.0.26100、InfVerif/Inf2Cat/SignTool 已于 11-04 补齐；`oem121.inf`（USB）与 `oem138.inf`（IDD）由本机自签证书 `CN=ScreenBridge Development` 签名。历史问题码 28 属于 11-02，本轮未复测。
2. 参考机已实测平板启用、停止、同线重连、原生USB视频传输与鸿蒙硬件解码。待验项目包括U3物理拔线、U5汇总、跨端口或重启后的配置保留，以及正式发布签名。U4 的第一次观察记录了 Huawei `oem46.inf` 问题码 39；随后临时开发绑定已完成标准用户控制传输和 AOA 重枚举，不能把临时包写成发布兼容结论。
3. 平板应用已签名安装，11-04 真机 echo 已通过；2026-11-13 平板关闭 USB 调试并保持接线，Windows 看到 `12d1:107e`，但 PyUSB/WinUSB 无可用子接口。U4 脱敏记录见 `docs/validation/G1_USB_ACCESS.md`。
4. 新电脑按原型 README 建立 Python 虚拟环境、运行测试与构建脚本。SDK 使用 DevEco 内置 API 26；鸿蒙侧只用 DevEco Studio 及其内置 SDK，本地签名配置被忽略，不能通过 Git 迁移。
5. 100 帧、边界帧和 60 秒连测已有证据；下一步先补拔线/停止恢复与正常模式起连，30 分钟长测和两类端口各 20 次插拔统一留到 G6，不重复计算。当前端口 PD 与线速仍未知。
6. G3 已加入用户态 `FrameBridge` 并接入 IDD 逐帧发布；`oem142.inf` 管理员宿主 + 标准用户监视器已读到 3 帧（1920×1080，序列 224→244），宿主退出后显示器断开。不能借用机器已有的 Todesk/GameViewer 虚拟显示适配器认定屏桥实现扩展显示。驱动库里还堆着旧版本 IDD 包，清理和正式签名仍需单独处理。

需要用户协助的部分是连接平板、切换端口、设备授权和确认实机显示效果。2026-11-06 时平板未连接，开始 U3/U4 前需先接线并在平板上打开应用。S0 的废弃 IDD 包清理当前会话不是管理员，请在管理员 PowerShell 中运行 `powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\windows\Clean-OldDisplayDrivers.ps1 -Apply`（本机执行策略为 Restricted，进程级 Bypass 不改系统配置；不带 `-Apply` 只预览，默认保留 `oem121.inf` 与 `oem138.inf`）；清理后按 G3 计划回归显示器接入。不能用模拟输出替代这些结果。

## 给下一次开发会话的上下文

> 先读 AGENTS.md、README.md、目标、路线图、HANDOFF、方案、IMPLEMENTATION_PLAN.md、G1_USB_ACCESS.md、G3_IDD_2026-11-04.md 和首轮验证报告。用户已选定一次电脑配置、低占用后台、USB 扩展主线，目标 R01–R09 未变，无需重新选方案。2026-11-13 软件轨通过 helper 56、streaming 9、USB 23、Node 8 项测试；真机已有配件态回传、临时开发绑定下的 U4 正常模式起连、G3 标准用户连续帧证据；正式签名、SBC1 ready/stop、USB 视频、平板解码、完整画面链路和跨端口保留仍未通过。PD/非 PD、低占用、1080p60 都是待验收目标。USB 与 IDD 包仍是本机自签，公开发布签名未解决；不提交签名材料或设备个人标识。

## 前期研究线索

以下链接来自本项目讨论中的技术调研，供后续核对。接口和发布规则可能变化，实际实现需要按选定 SDK 和目标设备重新确认。

| 资料 | 用途与限制 |
| --- | --- |
| [微软间接显示驱动模型 IDD](https://learn.microsoft.com/en-us/windows-hardware/drivers/display/indirect-display-driver-model-overview) | Windows 虚拟显示器的候选实现基础，不能据此推导电脑端免安装 |
| [微软 IndirectDisplay 示例](https://github.com/microsoft/Windows-driver-samples/tree/main/video/IndirectDisplay) | 驱动结构与实现参考；示例不是可直接发布的成品 |
| [OpenHarmony USB 管理接口](https://github.com/openharmony/docs/blob/master/zh-cn/application-dev/reference/apis-basic-services-kit/js-apis-usbManager.md) | 包含配件授权和通信接口；不等于 HarmonyOS 7 平板实测支持 |
| [华为受限开放权限说明](https://developer.huawei.com/consumer/cn/doc/harmonyos-guides/restricted-permissions) | 核对 API/权限是否允许目标设备使用和发布；尤其关注 USB DDK 的设备类别限制 |
| [华为应用审核指南](https://developer.huawei.com/consumer/cn/doc/app/50104) | 正式发布前按实际分发场景核对 |
| [Moonlight V+ 鸿蒙版](https://github.com/AlkaidLab/moonlight-harmony) | 原生鸿蒙视频接收的调研对象，非本工程已选依赖 |
| [Foundation Sunshine](https://github.com/AlkaidLab/foundation-sunshine) | 虚拟显示和串流体验的调研对象，非本工程已选依赖 |

前期曾制作第三方软件操作指南，但它不构成本项目的实现方案或运行依赖。后续开发应以本仓库的目标和实测记录为依据。

## 仓库与本地材料

- 应提交：源码、项目文档、可复现的构建说明、脱敏后的验证记录。
- 留在本机：账号凭证、签名私钥、设备个人数据、临时抓取内容、未经整理的调试日志和本地工作笔记。
- 构建产物（`*.obj`、`*.dll`、`*.exe`、TMH、MAP 等）由 `.gitignore` 排除，不入库；`.workbuddy/` 属于本地工作笔记，同样不入库。
- 原有 `LICENSE` 为 GNU AGPL v3，本次整理未更改；引入代码或依赖时记录来源与许可证。
