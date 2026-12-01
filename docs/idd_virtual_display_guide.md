# 虚拟显示器驱动（IDD）参考指南 — Whimbox 后台运行前置

> 适用场景：无限暖暖在 RDP / 独立会话里卡在“进入奇迹大陆”、登录页 CEF 报 `gpu_init.cc: Passthrough is not supported, GL is disabled`。
> 结论：客户端 Windows 的 RDP 会话**不向应用暴露硬件 3D 加速**（只有“Microsoft Remote Display Adapter”软渲染），所以游戏登录页（CEF 内核）拿不到 GL。必须用**虚拟显示器驱动（IDD）**给会话虚拟出一块带硬件 D3D 的真实显示面，游戏跑在它上面即可恢复 GL。

## 一、BetterGI 官方用的是哪款

BetterGI 官方“小主机远程桌面自动挂机教程”明确使用的开源虚拟显卡：

- **项目**：`Virtual-Display-Driver`（作者 itsmikethetech）
- **仓库**：<https://github.com/itsmikethetech/Virtual-Display-Driver/releases>
- **winget**：`winget install --id=VirtualDrivers.Virtual-Display-Driver -e`

它基于 Windows **Indirect Display Driver（IDD / IddCx）** 框架，创建的是“功能完整的显示栈”（含 Direct3D 渲染、交换链、硬件光标），不是模拟屏。BetterGI 官方明确指出：装虚拟屏后设 1080p，断开 RDP 后游戏会“跳转到虚拟屏幕上继续运行”，从而解决掉到 800×600 的问题。

> 官方还提示：**“桌面分身（子会话）”本身也是一种 RDP 方式，会与“本地远程多用户”冲突**——二者二选一，不能同时用。

## 二、为什么它能解决我们的 CEF 报错

| 显示面 | 应用看到的 GPU | CEF/UE 表现 |
|---|---|---|
| RDP 显示（会话内唯一屏） | Microsoft Remote Display Adapter（软渲染，无 3D） | `GL is disabled`，登录页出不来 |
| **虚拟显示器（IDD）** | 系统真实 GPU（NVIDIA/核显，走 WDDM，含 D3D12） | GL 正常，登录页渲染 |

要点：**游戏窗口必须落在虚拟显示器上**，而不在 RDP 显示上——只要渲染目标换成虚拟屏，CEF 的 GPU 进程就能拿到硬件 GL。

## 三、前置条件

- Windows 10/11（IDD 需要 IddCx 1.10，建议 Win11 24H2+；本机 26H1 满足）。
- 管理员权限。
- 可能需要**测试签名模式**：若安装时报“驱动未签名/第三方签名”，以管理员 CMD 执行 `bcdedit /set testsigning on` 并重启；装好且确认可用后可再关掉。
  - 该驱动发布版通常已带签名，多数机器直接装即可；失败再走测试签名。

## 四、安装步骤

### 方式 A：winget（最简单，但只装“管理程序”）
```
winget install --id=VirtualDrivers.Virtual-Display-Driver -e
```
> ⚠️ **winget 这一步只装了 `VDD Control`（VDC）这个管理程序，并不安装驱动本身！** 装完“设备管理器 → 显示适配器”里**不会**出现虚拟显卡，这是正常的。必须再打开 VDC 点 **Install** 按钮才会注册驱动（见下方“安装后必做”）。

> ⚠️ **winget 装的是“便携版”，不会出现在开始菜单，也没有 `C:\VirtualDisplayDriver` 目录**（那是老版安装器的路径）。25.7.23 版实际落盘位置（本机已实测）：
> - 启动器（快捷方式）：`%LOCALAPPDATA%\Microsoft\WinGet\Links\VDD Control.exe`
> - 完整包（含驱动）：`%LOCALAPPDATA%\Microsoft\WinGet\Packages\VirtualDrivers.Virtual-Display-Driver_Microsoft.Winget.Source_8wekyb3d8bbwe\`
>   - `VDD Control.exe`（管理程序）
>   - `SignedDrivers\x86\VDD\MttVDD.inf` ← **注意：这个 "x86" 目录名是打包误导，里面的 inf 声明的是 `[Standard.NTamd64]`，实际就是给 x64（AMD/Intel 64 位）用的驱动**
>   - `SignedDrivers\ARM64\VDD\`（ARM 平台用，x64 机器无视）
>   - `Dependencies\devcon.exe`、`Dependencies\vdd_settings.xml`（手动安装/配置备用）

### 安装后必做：在 VDC 里点 Install 装驱动
1. 以**管理员**打开 `VDD Control`：
   - 开始菜单**搜不到**（便携版无开始菜单项），正确打开方式：
   - **Win+R** 输入：`%LOCALAPPDATA%\Microsoft\WinGet\Links\VDD Control.exe` 回车；
   - 或**新开一个**终端（winget 改过 PATH，旧终端不认）输入 `vdd control` / `vddcontrol`；
2. 在 VDC 主界面点 **“Install”** 按钮 → 弹出 Windows 安全提示 “是否安装此设备软件” → 点 **安装**；
3. 装完“设备管理器 → 显示适配器”出现 **“MttVDD Display Adapter”**（或 Virtual Display Driver 字样），说明驱动已注册、虚拟监视器已生成。
> 该驱动**已自带微软签名**（无需 `bcdedit /set testsigning on`）；仅个别 ARM64 / 极新系统才可能要测试签名。
> 若 VDC 的 Install 按钮失败，可手动兜底：管理员 CMD 执行 `pnputil /add-driver "%LOCALAPPDATA%\Microsoft\WinGet\Packages\VirtualDrivers.Virtual-Display-Driver_Microsoft.Winget.Source_8wekyb3d8bbwe\SignedDrivers\x86\VDD\MttVDD.inf" /install`，或用 `Dependencies\devcon.exe install`。

### 方式 B：手动（若 winget 不通）
1. 到 <https://github.com/itsmikethetech/Virtual-Display-Driver/releases> 下载最新 zip；
2. 设备管理器 → 操作 → 添加过时硬件 / 或显示适配器 → 更新驱动 → “浏览我的电脑” → “从磁盘安装” → 选解压目录里的 `.inf`；
3. 重启生效。

## 五、配置虚拟屏参数

配置文件（视版本路径可能为 `C:\VirtualDisplayDriver\vdd_settings.xml` 或驱动安装目录）：

```xml
<Resolution>1920</Resolution>
<Resolution>1080</Resolution>
<RefreshRate>60</RefreshRate>
<Primary>true</Primary>   <!-- 设为首选/主显示器 -->
```

- 分辨率：建议 **1920×1080**（16:9，与 BetterGI/暖暖兼容性最佳）。若想贴合你之前的 1280×832 窗口，可改，但先按 1080p 验证最稳。
- 改完**重启**（或重跑驱动安装脚本）让配置生效。

## 六、⚠️ 重要修正：在「RDP 会话」里拿不到虚拟屏的 GL（RDP 架构限制）

> **本段推翻此前“在 RDP 会话里把游戏移到虚拟屏”的说法——实测证明那条路走不通，向你致歉。** 包内也**没有** `primary-VDD.ps1`（已全盘核实），VDC 也没有“设主显示器”按钮。

根因（不是漏装，是 RDP 的限制）：
- **RDP 会话的显示拓扑由 RDP 客户端控制**，会话内只有一块“Microsoft Remote Display Adapter”软渲染屏。虚拟显卡（MttVDD）是**机器级 PnP 设备**，但它**不会被纳入 RDP 会话的显示器拓扑**——你在 RDP 里既看不到它、也改不了排列、更没法把窗口拖到它上面。
- 所以游戏在 RDP 会话里**永远渲染在 RDP 软显示上** → 仍然 `GL is disabled`。VDC 或任何脚本都无法在 RDP 会话内把游戏“搬”到 MttVDD 上。

**结论**：把“新建用户 + RDP 连 localhost”作为后台方案，是个**弯路**——它解决了“独立会话/不抢前台”，但解决不了“给游戏硬件 GL”。BetterGI 真正用的是另一条路（见第九节）。

## 七、正确的两条路

### 路径 A：先在控制台会话验证 IDD 本身可用（快速证明 GL 能通）
1. 退出 WhimBot 的 RDP 窗口（或另开一个 Administrator 的**物理/控制台**桌面会话，不是 RDP）；
2. 在 **console 会话**里打开 Windows“显示设置”——这里**可以**正常排列/设主屏（RDP 限制只作用于 RDP 会话）；
3. 把 MttVDD 虚拟屏设为“扩展”或“主显示器”，分辨率 1920×1080；
4. 在此会话启动无限暖暖 → CEF 应拿到真实 GL，**登录页正常出现**。
   - 这一步只是验证“IDD + 真实 GPU → GL 通路 OK”。游戏此时在控制台可见（非真正后台），仅用于排障确认。

### 路径 B：真正的“全后台”（BetterGI 式「桌面分身/子会话 + 桌面复制」）
- **不在 RDP 里跑游戏**，而是用一个 **Windows 受限子会话（child session）**：游戏跑在子会话里，它**继承控制台的真实显示拓扑**（NVIDIA + MttVDD 都是激活状态），因此 GL 正常；主程序用 **DXGI 桌面复制（Desktop Duplication）** 抓取画面，用真实输入驱动——**全程不碰 RDP、不抢你前台、零闪烁**。
- 这正是 HARO 最初说的“bettergi 那套远程桌面的方式”，也是 BetterGI 官方主推方案；此前我们试的“本地多用户 RDP”只是其官方教程里*另一种*更重、且对 GL 不友好的变体。
- 工程实现见 `docs/child_session_replication.md`（会话管理 + 跨会话启动器 + 子实例 + 实时预览 + 虚拟显卡）。

## 八、断开 RDP 不掉分辨率（仅当游戏落在 MttVDD 上时成立）

游戏真正渲染在 MttVDD 虚拟屏时，即便你断开/锁屏，游戏仍停在虚拟屏 1080p 上继续渲染，不会掉到 800×600——这正是 BetterGI 装它的最核心原因。**前提**：游戏必须在 MttVDD 上（路径 A 的 console 验证 / 路径 B 的子会话），而不是 RDP 软显示上。

## 九、验证清单（按路径 A / B 分别适用）

- [ ] 设备管理器出现 `Virtual Display Driver`（MttVDD）适配器 ✅ 本机已确认（×2）
- [ ] **[路径 A]** console 会话“显示设置”里能看到 MttVDD 虚拟屏，可设主屏/扩展；任务管理器 GPU 显示 **NVIDIA** 而非“Microsoft 基本显示适配器”
- [ ] **[路径 A]** console 会话里启动游戏，CEF 不再报 `GL is disabled`，登录页能进
- [ ] **[路径 B]** 子会话里游戏继承真实显示拓扑，GL 正常；主程序用桌面复制抓取画面
- [ ] 游戏落在 MttVDD 上时，断开/锁屏后仍停在虚拟屏 1080p 运行、不掉落

## 十、对 Whimbox 复刻的意义（更新自 child_session_replication.md）

- **Phase E（虚拟显示器驱动）在客户端 Windows 上是“必须”，不是可选**：RDP/子会话只负责“独立桌面 + 输入焦点”，硬件 3D 显示面必须由 IDD 提供，否则 CEF/UE 的 GL 初始化必失败。
- **关键修正**：此前“本地 RDP + IDD 即可”是错的——RDP 会话并不把 IDD 纳入显示拓扑，游戏在其中仍走软渲染。因此“本地远程多用户（RDP）”这条路**不能**作为 Whimbox 后台方案，必须走 **child session（桌面分身/桌面复制）**。
- BetterGI 的“桌面分身（子会话）”与“本地远程多用户（RDP）”**互斥**，二选一；Whimbox 应选前者。
- 本机已确认：RDP 回环 127.0.0.2 可用、反作弊未拦截游戏启动、MttVDD 驱动已成功安装（设备管理器可见 `Virtual Display Driver` ×2）。**下一步验证重点**应改为：① 在 console 会话确认 IDD→GL 通路（路径 A）；② 或直接在子会话里跑（路径 B）。
