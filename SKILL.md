---
name: cc-doit
description: Claude 专属网络安全基线与自检（纯工具版）。只保护 Claude 相关流量，不改系统 DNS、不启用 TUN。支持 Windows 和 macOS。脚本化执行：基线快照、v2rayN Claude 域名置顶路由、Chrome/Edge WebRTC 防护、官方桌面端版本与 WebRTC 能力评估、校验矩阵、周检计划任务、统一回滚。用户提到“加固 Claude 网络 / 隐藏 IP / WebRTC / 桌面端安全 / 校验 Claude 环境 / 周检”时使用。
license: MIT
metadata:
  version: "2.0.4"
  edition: "lite"
---

# cc-doit · Claude 网络安全基线与自检（纯工具版 v2.0.4）

## 何时用 / 边界

用：收紧 Claude 流量出口与泄露面、新机配置、桌面端升级后复评。
**只做三件事**：Claude 域名强制走代理；浏览器 WebRTC 防泄露；桌面端能力评估与可选 UDP 兜底。
不做：全系统匿名、改系统 DNS、开 TUN。

## macOS

在技能根目录用 `python3 macos/cc-doit.py` 调用，需要 Python 3.9+：

- 先运行 `setup detect` 和 `baseline` 获取只读结果。需要网络验证时运行 `verify --network`。
- 用 `route -- [Claude Code 参数]` 以当前探测到的 HTTP(S) 代理启动 Claude Code。独立 Mihomo 配置可用 `CC_DOIT_MIHOMO_CONFIG` 指定；Clash Verge Rev 可自动探测活动订阅。两者均可用 `routing apply --group "代理组名"`，重新应用订阅后用 `routing status` 查看运行状态。
- Chrome／Edge 完全退出后，用 `webrtc apply chrome` 或 `webrtc apply edge` 设置指定 profile，用对应的 `webrtc rollback` 恢复。加 `--profile "Profile 1"` 可指定非默认 profile。
- `desktop` 读取 Claude.app 的版本并扫描 WebRTC 关键字。用 `desktop --sample 30` 抽测运行进程。可选签名过滤组件及其系统授权见 README，使用 `firewall apply/status/rollback` 管理。用 `rollback` 统一撤销配置。完整卸载系统扩展、周检的联网范围及本地记录的保留方式见 [README](README.md)。
- 用 `schedule install` 注册每周检查，`schedule remove` 取消。需要探测外网时加 `--network`。状态默认保存在 `~/Library/Application Support/CC_Doit`。
- 用 `install` 将本仓库安装到 DSH 技能目录。完整命令见 README。

## Windows 兜底配置（首次建议先跑一次）

自动探测失败时，用 `cc-setup.ps1` 检测并固化该机器的实际配置：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File "$SK\scripts\cc-setup.ps1" -Action Detect
powershell -NoProfile -ExecutionPolicy Bypass -File "$SK\scripts\cc-setup.ps1" -Action Save
```
| 动作 | 作用 |
|---|---|
| `-Action Detect` | 只显示探测结果（代理地址/来源、v2rayN 目录、期望国家） |
| `-Action Save` | 写入 `%LOCALAPPDATA%\CC_Doit\config.json`，后续脚本自动读取 |
| `-Action Show` | 查看已保存配置 |
| `-Action Clear` | 清除配置，回到纯自动探测 |

探测优先级：环境变量 → 本地 config.json → 系统代理 → v2rayN 配置 → 代理环境变量 → **目标机器正在监听的代理客户端进程**。

## 安装

```powershell
Expand-Archive .\CC_Doit-*-lite.zip -DestinationPath . -Force
.\cc-doit\安装.ps1 -Force                 # 覆盖安装
.\cc-doit\安装.ps1 -Force -InstallSchedule  # 顺带装周检任务
```

约定 `$SK = "$env:USERPROFILE\.dsh\skills\cc-doit"`；状态在 `%LOCALAPPDATA%\CC_Doit`（技能包只读）。

环境变量（可选，自动探测失败时使用）：

| 变量 | 作用 | 默认 |
|---|---|---|
| `CC_DOIT_V2DIR` | v2rayN 目录（含 guiConfigs\guiNConfig.json） | 自动探测各盘 |
| `CC_DOIT_PROXY` | 本地代理地址 | 自动检测（系统代理 → v2rayN 配置 → HTTPS_PROXY 等） |
| `CC_DOIT_STATE` | 状态目录 | `%LOCALAPPDATA%\CC_Doit` |
| `CC_DOIT_EXPECT_COUNTRY` | 期望出口国家（两位代码） | 自动（config.json）或 JP |

## 命令速查

| 阶段 | 命令 | 作用 / 期望 |
|---|---|---|
| S0 | `cc-baseline.ps1` | 只读基线（出口/代理/DNS/IPv6/浏览器/桌面端） |
| S1 | `cc-claude-route.ps1 -Action status` / `apply` | Claude 域名置顶走代理；apply 会重启 v2rayN（断网数秒） |
| S2 | `cc-browser-webrtc.ps1 -Action status` / `apply` / `rollback` | Chrome+Edge 设 `disable_non_proxied_udp`（先退出浏览器） |
| S3 | `cc-desktop-audit.ps1` | 官方桌面端版本 + WebRTC 代码扫描；`-Sample` 做 30 秒空闲 UDP 抽测 |
| S3.1 | `cc-firewall-udp.ps1 -Action apply` | 可选兜底：桌面端出站 UDP 全阻断（需管理员；同时开公用防火墙） |
| S4 | `cc-verify.ps1` | 校验矩阵 → `PASS/WARN/FAIL`，FAIL 退出码 1 |
| S5 | `cc-schedule.ps1 -Action install` / `status` / `remove` | 周检任务（每周一 10:00 静默） |
| S6 | `cc-rollback.ps1 -What all` | 统一回滚（或单项 schedule/webrtc/route/firewall） |

执行示例：

```powershell
$SK = "$env:USERPROFILE\.dsh\skills\cc-doit"
powershell -NoProfile -ExecutionPolicy Bypass -File "$SK\scripts\cc-baseline.ps1"
powershell -NoProfile -ExecutionPolicy Bypass -File "$SK\scripts\cc-verify.ps1"
```

## 校验阈值

| 检查 | 期望 | 级别 |
|---|---|---|
| 本地代理 | 自动检测到可用地址（来源写入报告） | critical |
| 代理出口 | countryCode=JP | critical |
| 国内直连 | 经代理访问国内站点=直连结果 | warn |
| Chrome / Edge WebRTC | disable_non_proxied_udp | critical |
| Claude 域名走代理 | api.anthropic.com=401 | critical |
| Claude 专属路由 | xray 配置或 v2rayN DB 中存在规则 | warn |
| Claude Code 登录 | loggedIn + claude.ai + pro | critical |
| 桌面端版本变化 | 与上次一致（变化需重跑 S3） | warn |
| 桌面端 WebRTC 能力 | 无关键字，或已有 UDP 阻断兜底 | warn |
| 桌面端 UDP 阻断 | 规则≥1 且公用防火墙开启 | warn |

## 已知限制

1. DNS 未隐藏：系统 DNS 不改；Claude 域名通常由代理出口端解析（本地一般无解析记录）。
2. 无 TUN：Electron 应用自行产生的非代理 UDP 不能拦截，只能靠 S3 扫描 + S4 周检发现。
3. 出口 IP 会漂移（节点固定、国家稳定）。
4. 新版桌面端可能引入 WebRTC 能力（以 S3 扫描为准）；空闲态通常无 UDP，语音/实时功能按“能力存在”处理。
5. 校验只证明已知泄露面已关闭，不代表平台侧的整体观测视角。
6. `cc-claude-route.ps1` 自动改库依赖运行环境的 python；无 python 时输出 GUI 步骤。

## 回滚

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File "$SK\scripts\cc-rollback.ps1" -What all
```
