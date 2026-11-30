# 设计说明与关键约束

本文记录企业微信 5.0.13.8035 在私有 Wine 11.20（X11/XWayland）上的实现原理与适用条件。

## 1. 窗口合成、原生外框与窗口状态

### 共享原生外框（Owned Frame）
- 企微主窗口与装饰层（`PerryShadowWnd`、`TitleBarWindow`）在 Win32 侧是多个独立 HWND。开启 `WINE_X11_OWNED_FRAME=1` 后，Wine 为 owner 创建单个 ARGB 原生外框窗口，通过环境变量显式声明附属类（`WINE_X11_FRAME_ATTACHED_CLASSES`）和后方装饰类（`WINE_X11_FRAME_DECORATION_CLASSES`），避免把普通弹窗误并入外框。
- 附属层必须按 owner 的同一 Win32 逻辑坐标快照提交；若主体取新原生坐标、阴影取旧逻辑坐标，会在拖动或缩放时出现位移叠加与撕裂。
- 手工合成使用 XComposite + XRender + XDamage + Shape：
  - `XDamageSubtract` 后必须 `XSync`，否则另一条 GDI 连接上的绘制会被延迟到达的清除吞掉，导致 `XDamageReportNonEmpty` 不再触发。
  - 跨连接对子窗口调用 `XCompositeNameWindowPixmap` 必须包在局部错误作用域内并同步确认成功，防止子窗口同时隐藏/销毁导致后续 `XRenderCreatePicture` 触发致命 `BadPixmap`/`BadMatch`；`Shape` 查询失败时释放资源跳过。
  - 重定向子窗口会裁剪外框背景，因此在 resize/Expose 时需用 `IncludeInferiors` 主动提交已完成缓冲；目标大于已有缓冲时使用 `PictOpSrc` 整幅提交，让超出部分保持透明而非黑边。
  - 嵌套 `WS_CHILD` 绘制完成时通过 `GA_ROOT` 通知顶层外框，外进程提交先 `XSync(gdi_display)` 再异步通知所有者。
  - 容器在直接绘制与内存表面间切换时，需在更换 DC backing 前保存有效像素，切换后通过 `move_window_bits_surface` 恢复，避免首次切文档出现侧栏白屏。

### 四角缩放命中与服务端协议 964
- 主窗口的顶角常被 `TitleBarWindow` 覆盖，底角常被圆角 Shape 裁掉。对 `WINE_X11_FRAME_RESIZE_CLASSES` 对应的外框开放四个小角输入区域，在 `init_win_context` 和 `alloc_win_data` 缓存类别匹配，仅当 owner 的 `WM_NCHITTEST` 返回四角 `HT*` 时将输入路由给 owner。
- 命中码复用现有硬件鼠标消息标志位的高字节（`HWMSG_NC_HIT_MASK`），并在投递 `WH_MOUSE_LL` 前清除。这样无需扩展 wineserver 协议（保持 **964**），确保新版启动器在旧实例运行期间仍能正常唤回与剪贴板互通。

### 最大化、全屏与工作区状态
- **工作区切换**：GNOME 对非当前工作区设置 `WM_STATE=IconicState` 但不设 `_NET_WM_STATE_HIDDEN`。Wine 区分只读 `HIDDEN` 状态与客户端请求，避免将切工作区误转成 `WS_MINIMIZE`。
- **首次最大化与锁屏恢复**：窗口直接以 `WS_MAXIMIZE` 映射时，先按保存的普通几何映射、待映射确认后再请求最大化，确保 WM 保存正确的还原尺寸；`sync_window_position` 按当前 Win32 `WS_MINIMIZE` 而非上一轮 Iconic 状态判断是否跳过同步；`WM_SIZE` 中重报当前矩形不凭整屏尺寸误判为全屏。
- **非受管弹窗焦点**：`_NET_ACTIVE_WINDOW` 只跟踪受 WM 管理的窗口。`X11DRV_GetWindowStateUpdates` 在发现同线程非受管弹窗实际持有 `XGetInputFocus` 时保留其前台身份，避免会议菜单等 Qt override-redirect 弹窗被立即关闭。
- **Mutter 200% 全屏选屏限制**：原版 Mutter 50.1 在 200% 缩放下比较逻辑矩形与 Xinerama 协议像素会算错索引。Wine 在窗口已位于目标单屏且此前未指定屏号时改发默认全屏消息以规避；显式跨屏/横跨双屏全屏仍受宿主 Mutter 限制。
- **96 DPI 奇数尺寸菜单**：200% 缩放下奇数逻辑尺寸会被 Mutter 取整为偶数。需先消费宿主接受的尺寸回执再合并附属边距，避免外框固定尺寸提示在奇偶间震荡卡死 XSync。

### 动态桌面 DPI

- XRandR 布局与 `RESOURCE_MANAGER` 中的 `Xft.dpi` 分别到达。Wine 发布显示器表后通知窗口线程按当前原生位置重算坐标，系统 DPI 感知窗口保留自己的 Win32 逻辑尺寸。
- 顶层窗口切换显示器 DPI 时，wineserver 同步更新其子窗的有效及物理 DPI。输入转换和客户区原点使用同一比例。
- Mutter 在逻辑尺寸等价时可能发送 synthetic `ConfigureNotify`，原生 drawable 仍停在旧尺寸。共享外框用 X11 实际尺寸确认请求。若合成器保留旧尺寸，借助 XSync 挂起呈现，等原生尺寸确认后提交目标外框和新缓冲。
- 缩放表面可能先把像素转存到目标缓冲，首帧同步推迟目标上传。绘制完成后补交该目标缓冲，避免客户区变黑。

## 2. 输入法（XIM / IMM32 / CEF / RichEdit）

- **跨进程组合输入（邮件 CEF 107）**：正文 `Chrome_WidgetWin_0` 与外层 Qt 主窗分属不同进程，原生 XIC 在外层线程。Wine 将 UTF-16 组合载荷按当前焦点转发至同 `GA_ROOT` 的外进程子窗，候选坐标回到 XIC 所属线程设置；启动器传 `--disable-features=TSFImeSupport` 让 CEF 107 走 IMM32 路径。
- **独立 XIC 状态与重连**：每个 XIC 独立持有 `comp_str`、游标与重置标志并做引用计数，失焦或切窗口时重置旧 XIC 避免串词。取消使用 Xlib 进程级 `XRegisterIMInstantiateCallback`（会跨线程回调并引发 `_XAllocID` 崩溃），改为各线程监听自己显示连接的 `XIM_SERVERS` 属性变化重连。
- **GNOME Wayland `ibus-x11` 生命周期**：桌面自带的 `ibus-x11` 随 IBus 退出后不会自动拉起。启动器通过 `runtime/compat/ibus-xim.py` 为企微维护具名 XIM 前端并在 IBus 重启时自动恢复。
- **聊天与搜索同窗串词**：两者共用同一个 HWND 和 HIMC，DuiLib 的 `CRichEditUI` 仅在 `IsFixRichEditImeContext` 开启时发送 `WM_KILLFOCUS` 与提供 host HIMC。`msftedit` 仅在 `AppDefaults\WXWork.exe\RichEdit\DuiLibIMEContext=1` 时通过 COM 聚合调用 DuiLib 导出的 `SetFixRichEditImeContext(TRUE)`。
- **私有 `libX11` 同步派发回调**：系统 libX11 在同步 `SetICValues`/`ResetIC` 期间会把预编辑回调留在 `pending_callbacks` 队列，直到下一次输入到达才派发，导致快速输入切焦点时提交旧词。私有 `libX11` 在同步请求返回前排空队列，并用栈上 `alive` 标记防回调重入销毁 IC 导致 UAF。
- **候选框定位优先级**：应用可先后调用 `ImmSetCandidateWindow`、`ImmSetCompositionWindow` 与 `SetCaretPos`。`win32u` 通过 USER32 dispatch callback 读取当前 HIMC 的显式 `CANDIDATEFORM`，优先于后续 composition/caret 通知；无显式 candidate 时使用当前焦点线程的真实光标高度；`CFS_RECT` 遵循 Windows 规范按 `rcArea` 定位。

## 3. 文件对话框、剪贴板与托盘通知

- **原生文件对话框（XDG Portal）**：`comdlg32` 补齐初始目录通知，当 COM 回调请求 `IShellBrowser`（如企微图片选择）或使用旧式接口时自动回退 Wine 窗口；普通 `IFileDialog` 走 `org.freedesktop.portal.FileChooser`。保存对话框同时带 `FOS_PICKFOLDERS` 时保留文件名并在目录内导航。
- **OLE 剪贴板跨位数兼容**：`CF_BITMAP` 同时声明多个介质时固定按 `TYMED_GDI` 渲染；`Ole Private Data` 解码同时识别 32/64 位 `FORMATETC` 布局与发布端对象窗口句柄宽度。
- **原生 SNI 托盘与通知**：`winex11.drv` 内置独立 D-Bus 线程实现 `StatusNotifierItem` 与 `org.freedesktop.Notifications`。空图标句柄输出透明像素避免黑块；菜单文案依据 `setlocale(LC_MESSAGES, NULL)` 选择中英文；GUI 事件通过独立 `worker_display` 的 `InputOnly` 窗口桥接回 Explorer 线程。

## 4. 会议组件、WeMail 与共享内存

- **邮件预加载**由 `WECOM_MAIL_PRELOAD` 控制。设为 `0` 后，5.0.13.8035 跳过指定的邮件、话题和文档窗口预加载入口。
  启动器校验原始 EXE 指纹，32 位 Wine 加载器校验映像及入口指令，改动只作用于进程内的私有页。
  邮件话题查询和功能首次打开继续使用企微的异步启动与 IPC。
- **会议（WeMeet）加载与 DPI**：补充双架构内建 `slwga.dll`（导出 `SLIsGenuineLocal` 返回 `E_NOTIMPL`）解决 `wemeet_platform.dll` 静态导入失败；`qcap/v4l.c` 补齐 32 位 `AM_MEDIA_TYPE.pUnk` 初始化修复视频设置崩溃；User32 通过 IFEO `wineInitialThreadDpiAwareness` 让 `wwmapp.exe` 在建首窗前处于正确 DPI 上下文，避免 200% 下二次缩放；`server/user.h` 用 64 位有符号整数修复负坐标 DPI 缩放溢出；`win32u` 补齐 `WM_DPICHANGED` 跨进程矩形封送。
- **WeMail 焦点补丁**：`WeMail.exe` 的 1×1 `MonitorWidget` 未设不接受焦点标志。`patch-wemail.py` 校验 `WeMail.exe` 与 `platforms/qwindows.dll` 指纹后注入 `Qt::WindowDoesNotAcceptFocus` → `WS_EX_NOACTIVATE`，空闲启动时扫描所有版本号缓存目录并以 `renameat2(RENAME_EXCHANGE)` 原子替换。因 `WeMail.exe` 导入 `WinVerifyTrust`，补丁暂不清除其 PE 签名目录。
- **PE/CEF 共享只读缓存**：`server/mapping.c` 将 `libcef.dll` 及未页对齐只读 PE 节重定位后封存为只读缓存共享给各进程以 COW 映射。磁盘缓存（`O_TMPFILE`）在建立可写映射前必须用 `posix_fallocate` 预留缓存头与所有只读节空间（含零填充），避免空间不足时写入稀疏页触发 `SIGBUS` 拖垮 wineserver。 CEF 优先用该文件后端，文件后端不可用时使用带封印的 memfd。

## 5. 升级、前缀隔离与已知未解根因

- **前缀升级机制**：`prefix-state.py` 区分企微客户端进程与残留 Wine 后台服务；客户端运行时保留会话延后升级，退出后先结束残留后台再同步。`package.py` 从 `release.json` 生成 `wine-prefix-files.json`（27 个 PE 路径），新装模板与 `configure-prefix.py` 老前缀升级共用同一份清单。
- DEB 冷启动时在配置锁内清理失效的 WineBth 远端设备记录。清理用适配器地址确认当前 BlueZ 设备，再按 Wine 的 `ParentIdPrefix` 匹配生成的设备实例。BlueZ 清单里的设备和其他适配器的记录保留。
- **当前仍待解决的场景**：
  1. **切屏/变分辨率后主窗尺寸漂移**：100% 阶段外框按原像素重提交几何后，切回 200% 并降分辨率时原版 GNOME Shell/Mutter 会向共享外框发出错误的 `4464×2240` `ConfigureNotify`，隔离复现中外框事件先于窗口线程收到 RandR 通知，Wine 随即把变化写回客户窗口。布局过渡与用户主动缩放仍需可靠区分。
  2. **副屏发起会议仍落主屏**：WeMeet 内部存在 `QPointFromNative → screenAt → primaryScreen` 回退，实机中复用的 `wwmapp` 调用 `GetHomeScreenRect` 得到无效矩形，`wemeet_migration.dll` 随即取主屏工作区。稍后的 `screenAt(1440, 210)` 调用成功。
  3. **会中动态切换缩放**：已开的每显示器 DPI 感知会议窗需要 DPI 通知和真实 drawable 同步。
     GNOME Wayland 登录态采样中，切回 200% 时窗口先读到旧的 96 DPI，合成器保留 `1924×1284` drawable。
  4. **Wayland 屏幕共享黑屏**：正式采集已确认走 32 位 `xcast.dll` 的 `IDXGIOutput1::DuplicateOutput`（缩略图走 `BitBlt`/`PrintWindow`），需后续单独立项接入 ScreenCast Portal / PipeWire 采集后端。
