# 设计说明与关键约束

本文记录企业微信 5.0.13.8035 在私有 Wine 11.20（X11/XWayland）上的实现原理与适用条件。

窗口管理的共同根因、提交边界、角色范围与验收条件见 [共享外框设计与修复状态](window-management-refactor.md)。

## 1. 窗口合成、原生外框与窗口状态

### 共享原生外框（Owned Frame）
- 企微主窗口与装饰层（`PerryShadowWnd`、`TitleBarWindow`）在 Win32 侧是多个独立 HWND。开启 `WINE_X11_OWNED_FRAME=1` 后，Wine 为 owner 创建单个 ARGB 原生外框窗口，通过环境变量显式声明附属类（`WINE_X11_FRAME_ATTACHED_CLASSES`）和后方装饰类（`WINE_X11_FRAME_DECORATION_CLASSES`），避免把普通弹窗误并入外框。
- 附属层必须按 owner 的同一 Win32 逻辑坐标快照提交；若主体取新原生坐标、阴影取旧逻辑坐标，会在拖动或缩放时出现位移叠加与撕裂。
- 顶层窗口转为 `WS_CHILD` 后移除已销毁的 whole 及其 wm 属性。仅在独立 frame 仍存活时保留 frame 属性，供 whole 重建期间的跨进程读取使用。
- 手工合成使用 XComposite + XRender + XDamage + Shape：
  - `XDamageSubtract` 后必须 `XSync`，否则另一条 GDI 连接上的绘制会被延迟到达的清除吞掉，导致 `XDamageReportNonEmpty` 不再触发。
  - 跨连接对子窗口调用 `XCompositeNameWindowPixmap` 必须包在局部错误作用域内并同步确认成功，防止子窗口同时隐藏/销毁导致后续 `XRenderCreatePicture` 触发致命 `BadPixmap`/`BadMatch`；`Shape` 查询失败时释放资源跳过。
  - 重定向子窗口会裁剪外框背景，因此在 resize/Expose 时需用 `IncludeInferiors` 主动提交已完成缓冲；目标大于已有缓冲时使用 `PictOpSrc` 整幅提交，让超出部分保持透明而非黑边。
  - 嵌套 `WS_CHILD` 绘制完成时通过 `GA_ROOT` 通知顶层外框，外进程提交先 `XSync(gdi_display)` 再异步通知所有者。
  - 容器在直接绘制与内存表面间切换时，需在更换 DC backing 前保存有效像素，切换后通过 `move_window_bits_surface` 恢复，避免首次切文档出现侧栏白屏。

### 位置请求、宿主回执与刷新

`desired_state` 保存目标，`pending_state` 保存已发出的请求，`current_state` 保存宿主确认结果。
宿主回执经 `WINE_SWP_HOST_CONFIG` 更新 Win32 几何，不能把较旧回执重新变成目标。
应用在回调中主动改变位置时清除回执标记，保留新的合法请求。
显示 DPI 变化通过 `WINE_SWP_DISPLAY_DPI` 提交新的原生布局。
附属层已有待提交位置时，DPI 定位沿用该目标；组布局提交前，原生子窗口仍处于旧位置，不能覆盖新请求。

`apply_window_pos()` 统一分类位置变化、表面刷新和首次创建。矩形不变的更新、layered 纯绘制与
`update_window_state()` 使用 `WINE_SWP_NO_GEOMETRY`，保留目标位置和待同步的最大化、全屏状态。
X11 驱动同时保留这类刷新的原生矩形，只处理虚拟桌面原点的偏移。显示器 DPI 已更新而窗口尚未
处理 DPI 通知时，不能把同一逻辑矩形按新比例重算后覆盖原生位置，否则窗口可能被判为屏幕外并撤管。
`SWP_FRAMECHANGED` 可以只刷新边框；有无几何变化按窗口、客户区和可见矩形判断。
显式状态转换由 `SWP_STATECHANGED` 表达。否则，微盘在宿主还原期间刷新边框，可能按尚未更新的
`WS_MAXIMIZE` 再次请求最大化，引起反复还原和黑区。

任务栏 AddTab/DeleteTab 只更新任务栏、分页器和切换器字段，其他状态沿用当前目标。
首次映射确认尚未返回时，同样记录应用新请求；底层状态设置函数先保存目标，再延迟原生提交。
否则显示后紧接着最大化会丢失目标，映射确认返回后又被普通状态覆盖。
应用暂缓 `SC_RESTORE` 时，解锁不因矩形不同反复投递该命令；几何补投仅在没有状态命令待处理时执行。
`window_resume_state_updates()` 只恢复原生请求；X11 回执由事件入口投递一次状态通知。
位置事务、样式和绘制提交结束时通过 `window_resume_client_config()` 接续此前推迟的正文几何。
首次映射尚未确认时，附属布局不把 WM 重挂使用的临时位置读回为应用目标。

驱动先更新窗口是否位于屏外，再比较宿主原生矩形；完全相同时不提交几何更新，避免桌面 DPI 缓存先更新时
重新解释同一位置和尺寸。宿主把窗口移回原位置时仍须清除屏外标记，使后续 DPI 更新能够保持原生位置。
原生矩形有变化时，由 `win32u` 转换到目标窗口的 DPI，再与 Win32 矩形比较。
布局门禁与解锁补投共用 `NtUserGetHostWindowPosFlags()` 的结果；状态消息也在目标窗口的 DPI 上下文执行。
例如 192 DPI 的物理位置 `-21` 会在 96 DPI 窗口中取整成 `-11`，该结果已经提交，
不能因反向映射得到 `-22` 而重复投递位置更新。宿主原生目标保持原值，后续实际变化继续处理。

共享外框的 `SetWindowPos` 事务覆盖位置回调、嵌套消息和失败退出，复用既有状态锁延迟附属布局。
布局先测量主体和附属层快照，再提交组内位置、准备 resize 缓冲，最后发布宿主几何。
布局和绘制使用独立合并通知；Damage 与表面上传只标记画面变化，合成路径只消费已提交布局。

### 连续外框输入区域与原生缩放

可调整大小的受管窗口以主体矩形加系统缩放边框构成连续 `ShapeInput`，并合入可交互附属层的形状。
边框宽度取显示器物理 DPI 下的系统尺寸。已附着且声明为装饰角色的层使用空 `ShapeInput`，
也不参与外框输入区合并；标题栏仍按自身形状接收输入。角色处理保留应用的 Win32 样式。
主体和附属控件先走原有命中测试；仅当应用形状没有命中时，驱动补充外沿及圆角缺口的八方向命中。
命中结果进入正常的 `WM_SETCURSOR`、`WM_NCLBUTTONDOWN` 和 `WM_SYSCOMMAND(SC_SIZE)` 链路，
保留真实按键状态及应用拒绝缩放的权利。默认处理仍经 `X11DRV_SysCommand()` 请求宿主缩放，
复用 Wine 的进入、退出与释放处理，不另建鼠标按下或移动缩放消息。
最大化、最小化、全屏和禁用时不补充缩放命中；已有 Win32 捕获继续走捕获路径。

服务端的 `is_window_visible()` 检查祖先可见性，到达可见根窗口时返回成功。
上游 `07e54d10` 修复了此处丢弃原生事件目标的问题。外框边缘事件应保持原有窗口归属。

孤立的四角输入小区域曾触发 Mutter 指针约束区域算法断言，并依赖 owner 返回合适的 `WM_NCHITTEST`。
现实现删除该区域及 `HWMSG_NC_HIT_MASK` 消息编码。当前使用服务端协议 993。

### 最大化、全屏与工作区状态

最大化与全屏分别同步。当最大化矩形恰好等于显示器工作区时，不据此产生全屏状态。
宿主请求取消最大化时采用保存的普通矩形；退出全屏期间，应用已明确提交的普通几何保持待确认，
直到宿主消费该请求，防止过渡 ConfigureNotify 覆盖还原位置。
已准备的布局尺寸可能早于宿主退出全屏后的实际尺寸，因此还原请求提交完整的位置和宽高。
共享外框与普通原生窗口采用同一约束；仅比较布局缓存会漏发宽高，随后把宿主保留的最大化尺寸写回普通窗口。

`_MOTIF_WM_HINTS` 中允许的窗口操作先于 `_NET_WM_STATE` 提交。
不带 `WS_MAXIMIZEBOX` 的窗口仍可主动调用 `ShowWindow(SW_MAXIMIZE)`；
只有先发布允许最大化的提示，宿主才会接受同一事务中的最大化请求。

`HWND_NOTOPMOST` 先确定置顶层与普通层的边界，再约束 owned popup 与 owner 的相对顺序。
若先按相邻 owner 限制位置，请求会变成插入到自身之后，导致成功返回却未清除 `WS_EX_TOPMOST`。

- **工作区切换**：GNOME 对非当前工作区设置 `WM_STATE=IconicState` 但不设 `_NET_WM_STATE_HIDDEN`。Wine 区分只读 `HIDDEN` 状态与客户端请求，避免将切工作区误转成 `WS_MINIMIZE`。
- **首次最大化与锁屏恢复**：窗口直接以 `WS_MAXIMIZE` 映射时，先按保存的普通几何映射、待映射确认后再请求最大化，确保 WM 保存正确的还原尺寸；`sync_window_position` 按当前 Win32 `WS_MINIMIZE` 而非上一轮 Iconic 状态判断是否跳过同步；`WM_SIZE` 中重报当前矩形不凭整屏尺寸误判为全屏。
- **非受管弹窗焦点**：`_NET_ACTIVE_WINDOW` 只跟踪受 WM 管理的窗口。`X11DRV_GetWindowStateUpdates` 在发现同线程非受管弹窗实际持有 `XGetInputFocus` 时保留其前台身份，避免会议菜单等 Qt override-redirect 弹窗被立即关闭。
- **Mutter 200% 全屏选屏限制**：原版 Mutter 50.1 在 200% 缩放下比较逻辑矩形与 Xinerama 协议像素会算错索引。Wine 在窗口已位于目标单屏且此前未指定屏号时改发默认全屏消息以规避；显式跨屏/横跨双屏全屏仍受宿主 Mutter 限制。
- **96 DPI 奇数尺寸菜单**：200% 缩放下奇数逻辑尺寸会被 Mutter 取整为偶数。需先消费宿主接受的尺寸回执再合并附属边距，避免外框固定尺寸提示在奇偶间震荡卡死 XSync。

### 动态桌面 DPI

- XRandR 布局与 `RESOURCE_MANAGER` 中的 `Xft.dpi` 分别到达。Wine 发布显示器表后通知窗口线程按当前原生位置重算坐标，系统 DPI 感知窗口保留自己的 Win32 逻辑尺寸。
- 每显示器 DPI 感知窗口在收到 `WM_DPICHANGED` 前先更新自身及子窗口的 DPI，应用按建议矩形重建资源和布局。
  窗口单独记录创建时或上次通知的 DPI；显示器缓存已更新不代表应用已经收到通知。
  最大化、最小化窗口同时缩放保存的还原尺寸；最小化窗口按正常位置选屏，最大化建议沿用当前显示器的尺寸约束。
- 父子窗口同步显示器参数，逻辑 DPI 以整数存储，物理绘制坐标按独立的比例换算。
- 外框缓存记录 WM 回执的尺寸，正文尺寸按实际 drawable 减去 `frame_extents` 计算。
  外框和正文尺寸分开计算，避免外扩标题层的边距再次计入客户区。
  普通布局按回执尺寸同步 WM 几何，DPI 事务另检查实际分配是否达到目标。
  WM 的逻辑几何与 drawable 都需完成调整，否则原生像素尺寸正确时，合成器的窗口及输入区域仍可能过小。
  合成回执与实际分配的差异不单独触发布局，正文与外框的实际差异才需要协调。
  这避免 1×1 辅助窗口收到 2×2 合成回执时反复请求配置，也保留最小化恢复时必要的宽高请求。
- DPI 请求单独保存外框目标尺寸。宿主先发移动回执、实际 drawable 仍是旧尺寸时，驱动在 frame sync 期间
  请求一次相邻宽度，再返回目标尺寸。中间回执由原生外框处理，最终尺寸沿用正常布局流程。
  每轮只发送一次相邻尺寸和一次目标尺寸，按实际分配完成阶段，迟到回执不提前结束补偿。
  最小化期间到达的 DPI 变化保留排队状态，恢复普通窗口时再按新的还原尺寸完成分配。
  宿主激活最小化窗口时，驱动通过 `SWP_NOSIZE` 标记尚未完成 DPI 分配的恢复通知。
  `win32u` 接受宿主位置并保留应用保存的逻辑还原宽高，避免把旧 drawable 尺寸写回还原位置。
- 缩放表面可能先把像素转存到目标缓冲，首帧同步推迟目标上传。绘制完成后补交该目标缓冲，避免客户区变黑。
- 子窗口的 `EndPaint` 按实际写入的 surface 通知所属父窗口，再结束自身绘制事务。
  父窗口替换缓冲后，即使只有子窗口重绘，也能完成上传并显示新内容。

原版 Mutter 50.1 的原生 X11 小窗口在 200% → 100% 时可收到 `220×170` 的合成回执，
实际 drawable 仍为 `440×340`；单次 `XConfigureWindow` 或 `_NET_MOVERESIZE_WINDOW` 请求也未完成该次分配。
该复现不依赖 Wine 或共享外框。私有 Wine 使用上述相邻尺寸 workaround 触发实际分配。
运行中缩放的真实企业微信与会议场景按实机清单验收。

## 2. 输入法（XIM / IMM32 / CEF / RichEdit）

- **跨进程组合输入（邮件 CEF 107）**：正文 `Chrome_WidgetWin_0` 与外层 Qt 主窗分属不同进程，原生 XIC 在外层线程。Wine 将 UTF-16 组合载荷按当前焦点转发至同 `GA_ROOT` 的外进程子窗，候选坐标回到 XIC 所属线程设置；启动器传 `--disable-features=TSFImeSupport` 让 CEF 107 走 IMM32 路径。
- **独立 XIC 状态与重连**：每个 XIC 独立持有 `comp_str`、游标与重置标志并做引用计数，失焦或切窗口时重置旧 XIC 避免串词。取消使用 Xlib 进程级 `XRegisterIMInstantiateCallback`（会跨线程回调并引发 `_XAllocID` 崩溃），改为各线程监听自己显示连接的 `XIM_SERVERS` 属性变化重连。
- **GNOME Wayland `ibus-x11` 生命周期**：桌面自带的 `ibus-x11` 随 IBus 退出后不会自动拉起。启动器通过 `runtime/compat/ibus-xim.py` 为企微维护具名 XIM 前端并在 IBus 重启时自动恢复。
- **RichEdit 服务**：`msftedit.CreateTextServices` 采用上游标准导出转发，由 `riched20` 实现服务。聊天与搜索共用 HWND/HIMC 时的组合输入切换仍需按真实客户端行为验证。
- **私有 `libX11` 同步派发回调**：系统 libX11 在同步 `SetICValues`/`ResetIC` 期间会把预编辑回调留在 `pending_callbacks` 队列，直到下一次输入到达才派发，导致快速输入切焦点时提交旧词。私有 `libX11` 在同步请求返回前排空队列，并用栈上 `alive` 标记防回调重入销毁 IC 导致 UAF。
- **候选框定位优先级**：应用可先后调用 `ImmSetCandidateWindow`、`ImmSetCompositionWindow` 与 `SetCaretPos`。`win32u` 通过 USER32 dispatch callback 读取当前 HIMC 的显式 `CANDIDATEFORM`，优先于后续 composition/caret 通知；无显式 candidate 时使用当前焦点线程的真实光标高度；`CFS_RECT` 遵循 Windows 规范按 `rcArea` 定位。

## 3. 文件对话框、剪贴板与托盘通知

- **原生文件对话框（XDG Portal）**：`comdlg32` 补齐初始目录通知，当 COM 回调请求 `IShellBrowser`（如企微图片选择）或使用旧式接口时自动回退 Wine 窗口；普通 `IFileDialog` 走 `org.freedesktop.portal.FileChooser`。保存对话框同时带 `FOS_PICKFOLDERS` 时保留文件名并在目录内导航。
- **OLE 剪贴板跨位数兼容**：`CF_BITMAP` 同时声明多个介质时固定按 `TYMED_GDI` 渲染；`Ole Private Data` 解码同时识别 32/64 位 `FORMATETC` 布局与发布端对象窗口句柄宽度。
- **原生 SNI 托盘与通知**：`winex11.drv` 内置独立 D-Bus 线程实现 `StatusNotifierItem` 与 `org.freedesktop.Notifications`。空图标句柄输出透明像素避免黑块；菜单文案依据 `setlocale(LC_MESSAGES, NULL)` 选择中英文；GUI 事件通过独立 `worker_display` 的 `InputOnly` 窗口桥接回 Explorer 线程。通知桥接依赖应用发送 `NIF_INFO`，普通来信尚未观察到该调用，#14 保持未解决。

## 4. 会议组件、WeMail 与共享内存

- **会议（WeMeet）加载与 DPI**：补充双架构内建 `slwga.dll`（导出 `SLIsGenuineLocal` 返回 `E_NOTIMPL`）解决 `wemeet_platform.dll` 静态导入失败；`qcap/v4l.c` 补齐 32 位 `AM_MEDIA_TYPE.pUnk` 初始化修复视频设置崩溃；User32 通过 IFEO `wineInitialThreadDpiAwareness` 让 `wwmapp.exe` 在建首窗前处于正确 DPI 上下文，避免 200% 下二次缩放；负坐标 DPI 换算使用有符号 64 位中间值；`win32u` 补齐 `WM_DPICHANGED` 跨进程矩形封送。
- **WeMail 焦点补丁**：`WeMail.exe` 的 1×1 `MonitorWidget` 未设不接受焦点标志。`patch-wemail.py` 校验 `WeMail.exe` 与 `platforms/qwindows.dll` 指纹后注入 `Qt::WindowDoesNotAcceptFocus` → `WS_EX_NOACTIVATE`，空闲启动时扫描所有版本号缓存目录并以 `renameat2(RENAME_EXCHANGE)` 原子替换。因 `WeMail.exe` 导入 `WinVerifyTrust`，补丁暂不清除其 PE 签名目录。
- **PE/CEF 共享只读缓存**：`server/mapping.c` 先按文件名区分 CEF 和其他 PE，再按各自的开关决定是否缓存。共享的只读节完成重定位后以 COW 方式映射到各进程。磁盘缓存（`O_TMPFILE`）在建立可写映射前必须用 `posix_fallocate` 预留缓存头与所有只读节空间（含零填充），避免空间不足时写入稀疏页触发 `SIGBUS` 拖垮 wineserver。 CEF 优先用该文件后端，文件后端不可用时使用带封印的 memfd。缓存复用上游的重定位目录和分配逻辑。可重定位 EXE 与 DLL 都在建缓存前取得映射基址，保证缓存头与加载器使用同一地址。

## 5. 升级、前缀隔离与已知未解根因

- `prefix_processes.py` 供启动、修复和注册表配置共用。等待超时后，仅在确认目标前缀只剩后台服务时请求退出，再检查一次。进程信息不可读时停止升级。
- `configure-prefix.py` 核对清单内的私有 PE。同版文件内容不符时也会替换。修改模块或字体前使对应的成功标记失效，保留手工 DPI。应用复制前移除 `.wecom-application`。配置、应用和邮件更新都完成后，`start.sh` 依次原子替换两份标记。中断后由下次空闲启动重新同步未完成的部分。
- 首个 Wine 进程通过上游 `run_wineboot()` 执行 `wineboot --init`，按 `wine.inf` 的时间戳更新内置模块和注册表。恢复缺失的 `system.reg` 时清除 Wine 自有时间戳，使其重新初始化。
- **运行库来源**由 `assemble-wine.py` 从同一份 Wine 源码完整装配，核对源码树后写入构建信息。
  `package.py` 验证运行库来源、文件内容、权限和符号链接。未登录模板和运行库单独取材。
- DEB 冷启动时在配置锁内清理失效的 WineBth 远端设备记录。清理用适配器地址确认当前 BlueZ 设备，再按 Wine 的 `ParentIdPrefix` 匹配生成的设备实例。BlueZ 清单里的设备和其他适配器的记录保留。
- **当前仍待解决的场景**：
  1. **切屏/变分辨率后主窗尺寸漂移**：100% 阶段外框按原像素重提交几何后，切回 200% 并降分辨率时原版 GNOME Shell/Mutter 会向共享外框发出错误的 `4464×2240` `ConfigureNotify`，隔离复现中外框事件先于窗口线程收到 RandR 通知，Wine 随即把变化写回客户窗口。布局过渡与用户主动缩放仍需可靠区分。
  2. **副屏发起会议仍落主屏**：WeMeet 内部存在 `QPointFromNative → screenAt → primaryScreen` 回退，实机中复用的 `wwmapp` 调用 `GetHomeScreenRect` 得到无效矩形，`wemeet_migration.dll` 随即取主屏工作区。稍后的 `screenAt(1440, 210)` 调用成功。
  3. **会中动态切换缩放**：已开的每显示器 DPI 感知会议窗需要 DPI 通知和真实 drawable 同步。
     GNOME Wayland 登录态采样中，切回 200% 时窗口先读到旧的 96 DPI，合成器保留 `1924×1284` drawable。
  4. Wayland 截图和会议共享见 [#23 功能待办](issue-review.md#功能待办)。

固定的 WeMail、Flutter 和会议 DPI 设置与桌面 DPI 一起由 `configure-prefix.py` 比较并批量导入，
仅配置变化时启动注册表进程。运行入口使用包内 Wine 11.20 与对应 wineserver。

候选代码、上游复用范围与各 Issue 的证据边界见 [Issue 复核](issue-review.md)。


## Wayland 取帧路径

[#23](issue-review.md#功能待办) 按三个入口分别追踪，既有记录来自旧包。需要在目标包上关联调用栈、目标窗口、返回值和实际帧。

- **截图**从企微截图工具的框选、取帧跟到 PNG 落盘。先确认是否调用 Xlib 的 `XGetImage`。
- **选择器预览**曾观察到 `BitBlt` 和 `PrintWindow`。桌面和单窗分别追到实际像素来源，检查是否走到附件拦截点。
- **正式共享**曾观察到 32 位 `xcast.dll` 调用 `IDXGIOutput1::DuplicateOutput`。
  [当前上游实现](https://github.com/wine-mirror/wine/blob/a2dbe4e6354dfa797077a08d9674ddd274530a98/dlls/dxgi/output.c#L542-L548)
  返回 `E_NOTIMPL`。先追踪失败后的取帧调用和数据来源，再判断附件能覆盖的入口。
  选择器显示缩略图、出现共享边框和接收端收到新画面是三个独立结果。
