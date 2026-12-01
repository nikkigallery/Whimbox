# Whimbox 复刻 BetterGI「桌面分身（Child Session）」方案与清单

> 目标：弄清楚 BetterGI 的"后台运行"到底用了什么 Windows 机制，Whimbox 现在哪些能直接复用，哪些必须新写，按优先级排好落地顺序。
> 数据来源：BetterGI 源码 `BetterGenshinImpact/Service/ChildSession/*` + `View/Controls/ChildSession/RdpActiveXHost.cs` + 官方 DeepWiki 架构页（已逐项核对）。

---

## 0. 一句话结论（先给作者看）

BetterGI 的"后台运行"**不是连真远程机器**，而是用 Windows 远程桌面服务（RDS）在本机开一个**受限子会话**，游戏在那个会话里是**真正的前台窗口**。于是 UE 的 RawInput 鼠标/键盘走的是真实输入——**不注入、不抢你主桌面的前台、零闪烁**。

**好消息**：Whimbox 现有的 `InteractionBGD` + `PrintWindowCapture` + `interaction_normal` 在"同会话前台"下**几乎不用改**。要新写的只有四块：**会话管理（WTS API）+ 跨会话启动器 + 根↔子 IPC + 可选预览窗 + 虚拟显示器驱动**。本次 PR（区服判定 + 绑定 + RPC + 前端控件）正是"拿到游戏 hwnd"的地基，价值独立成立，可先合并。

---

## 1. BetterGI 实际用了哪些 API（已核对源码）

### 1.1 `ChildSessionNativeMethods.cs`（wtsapi32.dll 的 P/Invoke 封装）
| Windows API | 作用 |
|---|---|
| `WTSEnableChildSessions(true)` | 开启本机"子会话"能力（一次性开关） |
| `WTSIsChildSessionsEnabled()` | 查询是否已开启 |
| `WTSGetChildSessionId()` | 取当前子会话 ID（uint，无则返回特殊值 `0xFFFFFFFF`） |
| `WTSLogoffSession(server, id, wait)` | 注销/销毁子会话（清理） |
| 注册表 `RDP-Tcp\PortNumber` | 读 RDP 端口（默认 3389） |
| 注册表 `TermService\Parameters\ServiceDll` | 判断是否装了 rdpwrap（绕过并发限制） |
| `EnumChildWindows` 找 `"Input Capture Window"` | RDP 控件内的输入窗口，用于焦点管理（Game Mouse Mode 用） |

### 1.2 `ChildSessionProcessLauncher.cs`（**最关键的一环**）
BetterGI **没有用** `CreateProcessAsUser`/`WTSQueryUserToken` 那套拿 token 的麻烦办法，而是用 **Windows 任务计划程序 COM（`Schedule.Service`）**：
- 注册一个**临时隐藏任务**，`LogonType = InteractiveToken`、`RunLevel = Highest`（管理员提权）；
- 用 `registeredTask.RunEx(..., TaskRunUseSessionId, childSessionId)` 把进程**精准投到指定子会话**；
- 启动参数带 `--child-session`，让那个实例知道自己跑在子会话里；
- 用完 `DeleteTask` 删掉临时任务。

> 这就是"把游戏/工具丢进子会话"的工程落地方式——比直接拿 token 稳，且天然走交互式登录。

### 1.3 `RdpActiveXHost.cs` + DeepWiki（预览画面）
- 宿主控件：`MsRdpClient10` ActiveX（**CLSID `A0C63C30-F08D-4AB4-907C-34905D770C7D`**）；
- `Server = "localhost"`；
- **`ConnectToChildSession = true`**（这是连到"受限子会话"而非完整登录的关键属性）；
- `KeyboardHookMode`：是否把 Win+D 等系统快捷键发往远程会话；
- **两种鼠标模式**：
  - 普通模式：光标自由移动；
  - **Game Mouse Mode**：光标锁在窗口内，抓**相对位移 delta** 经 IPC 转发给子会话实例——专门对付原神这类吃相对鼠标位移的镜头转动。

### 1.4 编排（`ChildSessionService.cs`）
生命周期：**启用子会话 → 用 Task Scheduler 启动子实例(`--child-session`) → RDP ActiveX 连上去 → 等待就绪 → 退出时 `WTSLogoffSession` 清理 + 断开 IPC**。

---

## 2. 必须正视的架构差异：BetterGI 能 host ActiveX，Whimbox 不能

| 维度 | BetterGI | Whimbox |
|---|---|---|
| 前端 | WPF/.NET（原生 Win32，能直接 host ActiveX 控件） | Electron + Chromium（**无法宿主 Win32 ActiveX**） |
| 截图 | 子实例在子会话内，普通窗口截图即可 | 根实例在另一个会话，**PrintWindow 截不到子会话里的游戏窗口** |
| 输入 | 子实例在子会话内，真实输入天然生效 | 同上，子实例内真实输入生效；根实例跨会话无效 |

**两个由此而来的硬结论**：
1. **RDP 实时预览窗**在 Whimbox 里必须由一个**原生 Win32 窗口**承载（用 `pywin32`/`ctypes` 建一个窗口包 `AxHost(MsRdpClient10)`），Electron 干不了。或者干脆不要实时预览，只显示状态文字。
2. **截图/输入必须放在子会话里的那个 Whimbox 实例去做**（它和游戏同会话，PrintWindow + 真实光标都正常）。根实例只负责编排 + 收结果。这正是 BetterGI 的 **Root / Child 双实例 + IPC** 模式。

---

## 3. Whimbox 现有可复用资产（几乎零改）

- `whimbox/interaction/interaction_core.py` → `InteractionBGD`：在子会话里游戏是前台，其 `before_operation` 里的 `set_foreground()` 多余但不会出错；加一个 `is_in_child_session` 开关跳过即可。
- `whimbox/interaction/interaction_normal.py` → `move_to`（`SetCursorPos`+`mouse_event`）、`keybd_event`：**真实输入，在子会话前台天然生效**，无需 PostMessage、无需注入——这正是 BetterGI 想要的效果。
- `whimbox/interaction/capture.py` → `PrintWindowCapture`：按 hwnd 截窗口，同会话可用。
- `whimbox/platform/windows/input.py`、`window.py`：坐标/句柄/几何，直接复用。
- `whimbox/common/handle_lib.py` + `server.py`：**区服判定 + 绑定**，本次 PR 已写，正是"拿到 hwnd"的地基，直接复用。
- `whimbox/rpc_server.py`：WebSocket RPC，可作为根↔子 IPC 的传输（或另起命名管道 `\\.\pipe\Whimbox.child`，二选一）。

---

## 4. 需要新写的模块（复刻清单，按优先级/难度排序）

### A. 会话管理 `whimbox/platform/windows/child_session.py` —— 难度：低 ⭐
`ctypes` 包装 `wtsapi32.dll`：
- `enable_child_sessions()` → `WTSEnableChildSessions(True)`
- `is_child_sessions_enabled()`
- `get_child_session_id()` → `WTSGetChildSessionId`（返回 uint 或 None）
- `logoff_child_session(wait)` → `WTSLogoffSession`
- `get_rdp_port()` → 读注册表 `RDP-Tcp\PortNumber`
- `detect_rdpwrap()` → 读 `TermService\Parameters\ServiceDll` 是否含 `rdpwrap.dll`
- （可选）输入窗口焦点管理：仿 `FindRdpInputWindow` 找 `"Input Capture Window"` 子窗口（Game Mouse Mode 用）

### B. 跨会话启动器 `whimbox/launcher/child_session_launcher.py` —— 难度：中 ⭐⭐
二选一：
- **B1（对齐 BetterGI，推荐）**：用 `win32com.taskscheduler` COM，注册临时任务，`LogonType=InteractiveToken`、`RunLevel=Highest`、`RunEx` 带 `childSessionId`，把 `python -m whimbox.main --child-session` 精准投到子会话。Python 自带 `win32com.taskscheduler` 模块。
- **B2（更底层）**：`win32ts.WTSQueryUserToken(session_id)` + `win32profile.CreateEnvironmentBlock` + `win32process.CreateProcessAsUser`。需管理员且 token 可交互，坑更多。

### C. 子实例身份 + IPC —— 难度：中 ⭐⭐
- 启动加 `--child-session` 标记：该实例跳过前台抢焦点，把游戏当普通前台窗口操作（直接复用 `InteractionBGD`）。
- 根↔子通信：复用现有 WebSocket（换端口）或新增命名管道。传输：任务指令、状态、**可选帧流**。命名沿用 BetterGI 的 Root / Child。

### D. 实时预览（体验项，可选） —— 难度：高 ⭐⭐⭐
- 原生 Win32 窗口承载 `MsRdpClient10`（`ConnectToChildSession=true`, `Server=localhost`），属性对齐 `RdpActiveXHost.cs`。
- 或替代方案：子实例把截帧经 IPC 推给前端，前端 Canvas 显示（绕开 ActiveX，但要多写视频流）。
- **建议**：第一版不做实时预览，只给"后台运行中"状态；日后补。玩家要的是"不挡我干活"，不是一定要看画面。

### E. 虚拟显示器驱动（IDD） —— 难度：外部依赖 · **客户端 Windows 下为“必须”**
- **BetterGI 官方用的正是**开源 `Virtual-Display-Driver`（itsmikethetech，<https://github.com/itsmikethetech/Virtual-Display-Driver/releases>；`winget install --id=VirtualDrivers.Virtual-Display-Driver -e`）。
- **为什么必须**：客户端 Windows 的 RDP / 子会话**不向应用暴露硬件 3D 加速**，只有“Microsoft Remote Display Adapter”软渲染。实测无限暖暖在 RDP 会话里卡登录页，游戏日志报 `gpu_init.cc: Passthrough is not supported, GL is disabled`——这是 CEF 登录页拿不到 GL。必须把游戏窗口放到 IDD 虚拟屏（真实 WDDM + D3D）上才能恢复 GL。详见 `docs/idd_virtual_display_guide.md`。
- 额外收益：断开 RDP / 锁屏后游戏停在虚拟屏 1080p 继续渲染，不再掉到 800×600。
- 系统级改动，需在安装器/文档说明；可能需 `bcdedit /set testsigning on`（测试签名）才能加载未 WHQL 驱动。

---

## 5. 对"玩家点一下就后台跑"的落地建议

- 在绑定/启动界面加一个 **"后台运行"开关**。打开 → Whimbox 自动：`enable_child_sessions` → 启动子实例 →（可选）连 RDP 预览 → 把游戏拉进子会话 → 玩家只看到开关 + 小状态窗。
- **不要向玩家暴露**"前台/后台/类型/会话"等概念。失败时透明回退到"借前台"方案（记录并恢复先前前台窗口 + 鼠标位置），玩家无感。
- 借前台方案（半后台）仍作为 fallback 保留，覆盖"不想开 RDP / 家庭版"的用户。

---

## 6. 必须前置验证的两道闸门（任何代码之前先测）

1. **反作弊闸门（最高优先级）**：无限暖暖的反作弊（叠纸一般接腾讯 ACE / TenProtect 一类）**是否放行 RDP / 独立会话**。先手动把游戏丢进一个子会话或本地 RDP，看 AC 会不会拒绝启动。**不过这关，整套子会话方案对这游戏就作废**，退回借前台。
2. **系统能力**：你已是 **Windows 11 IoT 企业版**，RDS 多会话原生支持；仍需确认 TermService 已开启、组策略允许。

---

## 7. 工作量与风险小结

| 模块 | 难度 | 风险 | 能否立即动手 |
|---|---|---|---|
| A 会话管理（WTS ctypes） | 低 | 低 | ✅ 可立即 |
| B 跨会话启动器（Task Scheduler） | 中 | 低 | ✅ 可立即 |
| C 子实例身份 + IPC | 中 | 低 | ✅ 可立即 |
| D 实时预览（ActiveX 宿主） | 高 | 中（Electron 限制） | ⚠️ 建议后置 |
| E 虚拟显示器驱动 | 外部 | 中（系统改动） | ✅ **必须**（客户端Win RDP 无硬件 GL，实测 CEF 报 GL disabled） |
| 反作弊 | — | 高 | ⛔ 必须先测 |

**与本次 PR 的关系**：本次 PR（区服判定 + 绑定 + RPC + 前端控件）是地基，独立成立，先合并；子会话是**独立后续大特性**，建议单独提 PR。

---

## 8. 建议的下一步（互不阻塞，可并行）

1. **Whimbox 侧**：先写一个最小 PoC —— `child_session.py`（模块 A）+ 用任务计划程序把 `notepad` 投到子会话，验证"能在子会话里跑一个进程、且能在主桌面看到它"。过这关再谈游戏。
2. **你（或作者）侧**：手动把无限暖暖连进一个本地 RDP / 子会话，确认 AC 放行 + 进游戏 + 挂机 + 断连后是否掉分辨率（验证虚拟显示器是否必需）。
3. PoC 跑通 + 反作弊过关后，再决定 D/E 是否要做、何时做。

---

## 附：BetterGI 关键源码路径（如需逐行对照）
- `BetterGenshinImpact/Service/ChildSession/ChildSessionNativeMethods.cs`
- `BetterGenshinImpact/Service/ChildSession/ChildSessionProcessLauncher.cs`
- `BetterGenshinImpact/Service/ChildSession/ChildSessionService.cs`
- `BetterGenshinImpact/View/Controls/ChildSession/RdpActiveXHost.cs`
- `BetterGenshinImpact/ViewModel/Windows/ChildSessionWindowViewModel.cs`（鼠标模式/相对位移转发）
