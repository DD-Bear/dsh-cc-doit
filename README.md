# CC_Doit · Claude 网络安全基线与自检（DSH Skill）

<p align="center">
  <img src="assets/social-preview.png" alt="CC_Doit banner" width="100%">
</p>

> 一个面向 **DeepSeek Harness (DSH)** 的 Windows / macOS 技能：把「Claude 相关流量」的出口与浏览器泄露面收紧，并做持续自检。
> 以 Claude 相关网络检查为主，不改系统 DNS 或 TUN。浏览器 WebRTC 首选项对所选 profile 内的网站生效。

[![validate](https://github.com/DD-Bear/dsh-skill-cc-doit/actions/workflows/validate.yml/badge.svg)](https://github.com/DD-Bear/dsh-skill-cc-doit/actions/workflows/validate.yml)

## macOS 快速开始

需要 Python 3.9+。在仓库根目录运行：

```sh
python3 macos/cc-doit.py setup detect
python3 macos/cc-doit.py baseline
python3 macos/cc-doit.py verify --network
```

| 命令 | 作用 |
|---|---|
| `setup detect / save / show / clear` | 探测、保存、查看或清除配置 |
| `baseline [--network]` | 记录代理来源、DNS、IPv6、浏览器首选项和 Claude 状态 |
| `verify [--network]` | 写入校验报告。退出码 0 表示 PASS 或 WARN，1 表示 FAIL，2 表示执行错误 |
| `route -- [Claude Code 参数]` | 以探测到的 HTTP(S) 代理启动 Claude Code，只修改此次进程及其子进程的代理环境，并清除这次启动的代理绕过变量 |
| `webrtc status / apply / rollback chrome\|edge [--profile "Profile 1"]` | 查看、设置或恢复指定 Chromium profile 的 WebRTC 首选项。默认 profile 为 `Default`，写入前须完全退出对应浏览器 |
| `routing apply --group "代理组名"`、`routing status`、`routing rollback` | 向所选 Mihomo 配置或 Verge 规则扩展置顶 Claude 域名规则。写入或恢复后，用代理客户端重新加载配置，再用 status 检查运行中的规则 |
| `desktop [--sample 30]` | 读取版本与 WebRTC 关键字。对正在运行的 Claude Desktop 及其辅助进程按秒抽查 UDP 套接字 |
| `firewall apply / status / rollback` | 启用、查看或移除 Claude 出站 UDP 内容过滤配置，需要安装签名的可选组件 |
| `rollback` | 恢复本工具记录的浏览器 profile、Verge 规则，移除周检和过滤配置，逐项报告结果 |
| `schedule status / install / remove` | 管理当前用户每周一 10:00 运行的 LaunchAgent。可用 `schedule install --network` 启用网络探测。周检保留环境指定的无凭据代理和期望国家；含凭据的环境代理会阻止安装。移动脚本前请先移除任务 |
| `install [--force]` | 安装为 DSH 技能到 `~/.dsh/skills/cc-doit`。安装后可使用 `python3 ~/.dsh/skills/cc-doit/macos/cc-doit.py` |

代理探测顺序为 `CC_DOIT_PROXY`、已保存的代理、macOS 系统 HTTP(S) 代理、HTTP(S) 代理环境变量。可以用 `CC_DOIT_EXPECT_COUNTRY` 设置期望出口国家，默认不校验国家。报告和配置保存在 `~/Library/Application Support/CC_Doit`，可用 `CC_DOIT_STATE` 覆盖。

普通 HTTP(S) 代理可直接使用基线、校验和 Claude Code 会话代理。自动写入域名规则支持以下两种配置：

- **独立 Mihomo 配置**：用 `CC_DOIT_MIHOMO_CONFIG` 指向当前使用的可写 YAML，再用 `routing apply --group` 指定该配置已有的代理组。订阅生成的文件可能在更新时被覆盖。
- **Clash Verge Rev**：自动读取当前用户的活动订阅。非默认数据目录可用 `CC_DOIT_VERGE_DIR` 指定。
- 运行状态检查优先采用 `CC_DOIT_MIHOMO_SOCKET`，其次读取配置声明的 Unix socket。其他代理客户端的域名分流由客户端管理，报告中显示为未验证。规则命中后，工具沿代理组的当前选择检查最终出口；直连或无法确定出口时会告警。

Claude Desktop 按应用标识发现，非标准位置可通过 `CC_DOIT_DESKTOP_APP` 指定 .app 路径。安装周检时会保存上述路径设置。过滤器中的签名要求用于验证官方 Claude Desktop 的发布者和产品身份。

传入 `verify --network` 后，经代理探测 Anthropic 和 Cloudflare，并分别经代理和强制直连访问国内出口查询服务。出口一致仅表示这两次请求观测到相同 IP。浏览器检查逐个读取 Chrome 和 Edge 用户数据目录中具有 Preferences 文件的 profile。UDP 采样记录采样窗口内的套接字，不产生测试流量。

### 周检与本地记录

周检需显式执行 `schedule install`。这会在当前用户的图形登录会话中加载 `~/Library/LaunchAgents/io.github.dd-bear.cc-doit.plist`，每周一 10:00 执行 `verify`，并在后续登录时由 launchd 加载。默认只做本地校验；安装时加 `--network` 才会执行上文的外部网络探测。运行 `schedule status` 查看状态。用原安装位置的 CLI 执行 `schedule remove` 后，再查状态应为 `missing`，对应 plist 也应已移除。

| 记录 | 内容与保留方式 |
|---|---|
| 基线和校验报告 | 状态目录中的 `baseline-latest.json`、`verify-latest.json` 分别在下次同类检查时覆盖。可能包含代理地址、出口 IP 和国家、DNS、IPv6 地址、浏览器配置状态及软件版本。没有定期过期策略，可按需手动删除这两个文件；再次运行会重新生成。 |
| 配置和回滚记录 | `config.json` 保存用户设置，可用 `setup clear` 清除。路由回滚文件 `verge-route.json` 包含修改前后的完整 YAML，可能含原代理配置中的凭据；浏览器回滚文件保存原 WebRTC 首选项。请保留到对应回滚成功并核实结果，再清理剩余状态文件。分享诊断信息时仅选取必要的已脱敏字段。 |
| UDP 采样和过滤日志 | `desktop --sample` 将进程 ID 和观测到的 UDP 端点输出到终端。签名过滤器的丢弃事件进入 macOS 统一日志，消息正文只说明已丢弃经身份验证的 Claude 出站 UDP 流。历史事件的保留与轮转由 macOS 管理，项目没有设定固定保留天数。停用周检或卸载扩展后，已有报告和系统日志仍按各自方式保留。 |

### 可选桌面端 UDP 过滤组件

在仓库根目录运行 `python3 macos/firewall/build.py /tmp/cc-doit-build` 可编译原生宿主和 Network Extension，需要 Xcode Command Line Tools。部署需要为宿主和系统扩展分别准备匹配 bundle ID 的 Developer ID provisioning profile，并包含 Network Extension 权限，宿主还需要 System Extension 安装权限。

签名身份及其私钥保存在 macOS 钥匙串中。将两个描述文件放在下方的仓库外目录，每次构建使用独立的临时输出目录。

```sh
profile_dir="$HOME/Library/Application Support/CC_Doit/signing"
signed_output=$(mktemp -d /tmp/cc-doit-sign.XXXXXXXX) || exit 1
python3 macos/firewall/build.py "$signed_output" --team "$TEAM_ID" --identity "$SIGNING_IDENTITY" \
  --host-profile "$profile_dir/host.provisionprofile" --filter-profile "$profile_dir/filter.provisionprofile"
```

对外分发时还需完成 Apple 公证。将签名的 CCDoitFirewall.app 安装到 /Applications，运行 `firewall apply` 并完成 macOS 系统授权。过滤器根据源应用的签名身份识别 Claude Desktop 及其 Electron 辅助进程，只丢弃匹配的出站 UDP。`status` 读取系统过滤配置；实际拦截效果需要在部署后以真实 UDP 流量验证。

#### 签名组件的实机验收

在测试 Mac 上记录系统版本、Claude 版本和每次操作的时间。在启用过滤前，选取能稳定触发 Claude 出站 UDP 的操作，以抓包或受控接收端确认有数据到达。若基线没有观测到 UDP，该场景的阻断结论为「未验证」。

1. 运行 `firewall apply`，完成系统授权。确认 `systemextensionsctl list` 中过滤扩展已启用且活动，再检查 `firewall status`。
2. 在终端运行以下命令观察过滤器的丢弃判定。重复基线操作，核对同一时段出现 Claude 的丢弃事件，且网络观测点没有收到对应 UDP。同时使用另一个应用向可达的受控端点发送 UDP，确认能够收到。
3. 运行 `firewall rollback`，确认 `firewall status` 为 disabled，再次触发相同操作，确认 Claude 的 UDP 恢复。将三个时段的观察结果记录在验收报告中。

```sh
/usr/bin/log stream --style compact --predicate 'subsystem == "io.github.dd-bear.cc-doit.firewall.filter" AND category == "verdict"'
```

#### 回滚过滤配置与完整卸载

1. **停用过滤**。在宿主仍安装时执行 `firewall rollback`，再运行 `firewall status`，预期为 `disabled`。这一步移除本工具的网络过滤配置，宿主和已注册的系统扩展仍可能存在。
2. **完整卸载组件**。通过 Finder 将 `/Applications/CCDoitFirewall.app` 移到废纸篓，按 macOS 提示授权；若系统提示等待重启，重启后再复核。macOS 随宿主应用的删除处理其系统扩展。[Apple 系统扩展说明](https://developer.apple.com/documentation/systemextensions)
3. **复核两个状态**。运行 `firewall status` 确认宿主为 `not-installed`，再运行 `systemextensionsctl list` 确认已无 `io.github.dd-bear.cc-doit.firewall.filter` 条目。若仍显示等待卸载，记录当前状态，待系统完成后复查。要同时取消周检，另行执行 `schedule remove`。

## Windows 功能（S0 → S6）

| 阶段 | 命令 | 作用 |
|---|---|---|
| S0 | `scripts/cc-baseline.ps1` | 只读基线：代理、出口、DNS、IPv6、浏览器 WebRTC、桌面端 |
| S1 | `scripts/cc-claude-route.ps1` | v2rayN 中把 Claude 域名置顶走代理（apply 会重启 v2rayN） |
| S2 | `scripts/cc-browser-webrtc.ps1` | Chrome / Edge WebRTC 防泄露（disable_non_proxied_udp） |
| S3 | `scripts/cc-desktop-audit.ps1` | 官方桌面端版本 + WebRTC 代码扫描；`-Sample` 做 30 秒 UDP 抽测 |
| S3.1 | `scripts/cc-firewall-udp.ps1` | 可选兜底：桌面端出站 UDP 全阻断（需管理员） |
| S4 | `scripts/cc-verify.ps1` | 校验矩阵 → PASS / WARN / FAIL（FAIL 退出码 1） |
| S5 | `scripts/cc-schedule.ps1` | 周检计划任务（每周一 10:00 静默） |
| S6 | `scripts/cc-rollback.ps1` | 统一回滚 |

## Windows 安装

### 方式一：作为 DSH 技能安装（推荐）

```powershell
git clone https://github.com/DD-Bear/dsh-skill-cc-doit.git "$env:USERPROFILE\.dsh\skills\cc-doit"
```

或下载 Release 中的 zip：

```powershell
Expand-Archive .\CC_Doit-*-lite.zip -DestinationPath . -Force
.\cc-doit\安装.ps1 -Force
```

### 方式二：直接使用脚本

克隆后直接运行 `scripts\*.ps1`，无需 DSH。

## Windows 快速开始

```powershell
$SK = "$env:USERPROFILE\.dsh\skills\cc-doit"
powershell -NoProfile -ExecutionPolicy Bypass -File "$SK\scripts\cc-setup.ps1" -Action Detect
powershell -NoProfile -ExecutionPolicy Bypass -File "$SK\scripts\cc-setup.ps1" -Action Save
powershell -NoProfile -ExecutionPolicy Bypass -File "$SK\scripts\cc-verify.ps1"
```

## 兜底配置

探测优先级：环境变量 → 本地 `config.json` → 系统代理 → v2rayN 配置 → 代理环境变量 → 本地正在监听的代理客户端进程。

| 变量 | 作用 | 默认 |
|---|---|---|
| `CC_DOIT_PROXY` | 本地代理地址 | 自动检测 |
| `CC_DOIT_V2DIR` | v2rayN 目录 | 自动扫描 |
| `CC_DOIT_STATE` | 状态目录 | %LOCALAPPDATA%\CC_Doit |
| `CC_DOIT_EXPECT_COUNTRY` | 期望出口国家 | 自动 / JP |

状态目录 `%LOCALAPPDATA%\CC_Doit`：state/ logs/ reports/ backups/ config.json（不在仓库内）。

## 校验阈值（摘要）

本地代理可用 / 出口国家符合期望 / 国内直连分流 / Chrome+Edge WebRTC / Claude 域名走代理 / 专属路由规则 / Claude Code 登录 / 桌面端版本与 WebRTC 能力 / 桌面端 UDP 阻断 / TUN 状态。

## 已知限制

1. 不改系统 DNS：Claude 域名通常由代理出口解析。
2. 无 TUN：Electron 应用自行产生的非代理 UDP 无法拦截，只能检测。
3. 出口 IP 会漂移（节点固定、国家稳定）。
4. 新版桌面端可能引入 WebRTC 能力，以 S3 扫描为准。
5. 校验只证明已知泄露面已关闭，不代表平台侧的整体观测视角。
6. 路由规则自动改库依赖运行环境的 python；无 python 时输出 GUI 步骤。

## 目录

```
SKILL.md            技能入口（DSH）
安装.ps1            一键安装
scripts/            10 个 PowerShell 脚本
macos/cc-doit.py     macOS 命令入口
tests/smoke-test.ps1  Windows 包自检（解析脚本 + 只读基线）
tests/test-macos.py   macOS 离线测试
```

## 免责声明

- 本项目为个人工具，与 Anthropic 无任何关联；“Claude”“Anthropic” 为其各自所有者的商标。
- 脚本会修改本地网络/浏览器/防火墙设置（部分操作需管理员权限），请先阅读脚本再执行；误用可能导致断网或应用异常，作者不承担任何责任。
- 请遵守你所在地区的法律法规以及所用服务的使用条款。
- 本项目按 “AS IS” 提供，不提供任何明示或暗示的担保。

## License

[MIT](LICENSE)
