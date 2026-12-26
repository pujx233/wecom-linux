# 企业微信 Linux 适配设计

企业微信通过包内的 Wine 运行。窗口由 `winex11.drv` 管理，在 Wayland 会话中通过 XWayland 显示。
桌面文件选择和选屏授权使用系统 Portal。版本、补丁及接口见 [Wine 补丁说明](../patches/wine/README.md)，实际覆盖范围见[验证说明](wine-validation.md)。

## 窗口与绘制

[共享外框设计](window-management-refactor.md)说明了窗口分组和位置回执。主体与标题栏共用原生外框，企微自绘阴影挂接后保留 Win32 状态，跳过原生映射和输入。

### 合成与跨进程绘制

- 构建使用 XComposite、XRender 和 Shape。正文直接上传到自己的绘图窗口。标题栏以正文原点为准，按原始 ARGB 位图和正文的相交区域混色。正文单独刷新也会更新半透明区域。
- 直接绘制在本进程释放设备上下文时完成提交。外部进程持有的窗口没有本地绘图状态，驱动跳过这类空通知。
- 文档容器在直接绘制和内存表面之间切换时，先保存有效像素，切换后通过 `move_window_bits_surface` 恢复，避免侧栏白屏。

微盘最大化时，宿主可能先确认状态、后返回尺寸。外框保留目标矩形，避免向应用反馈旧的普通窗口尺寸。
跨进程网页子窗可能在换帧时才知道目标大小。`X11DRV_client_surface_present()` 按源窗口实际分配的宽高复制已完成的画面，再为下一帧调整离屏窗口和设备上下文。提前改变源窗口尺寸会丢失刚画好的一帧。直接使用 GDI 的窗口仍能在释放设备上下文时提交。

### 命中、层级与焦点

`set_frame_owner` 同时更新 X11 装饰角色和 Wine 服务端的输入透明标志。`ShapeInput` 控制原生事件，`WindowFromPoint` 和没有原生目标的鼠标消息还需按 Win32 层级命中。
两条路径都跳过已挂接的装饰，解绑后恢复。驱动复用 `set_window_info` 的内部字段，保留应用的扩展样式和请求布局。

可调整大小的窗口使用连续的系统边框。圆角缺口和边缘命中进入 `WM_SETCURSOR`、`WM_NCLBUTTONDOWN`、`WM_SYSCOMMAND(SC_SIZE)`。
最大化、最小化、全屏或禁用时不补充缩放命中，已有鼠标捕获优先。

Xfwm4 切换任务时，原生层级变化可能早于前台通知。若按旧 Win32 顺序重新排列，已获焦点的微盘会被主窗遮挡。
独立任务窗口跟随桌面层级。应用主动调用 `SetWindowPos(HWND_TOP)` 时，驱动向原生外框提交相对顺序，`SWP_NOACTIVATE` 保留原来的焦点。预览、资料卡和工具窗仍按组内关系排序。
`HWND_NOTOPMOST` 先确定置顶层边界，再约束弹窗与 owner 的顺序，避免插入到自身之后却没有清除 `WS_EX_TOPMOST`。

从任务栏恢复时，KWin 可能先清除 `_NET_WM_STATE_HIDDEN`，再报告 `NormalState`。此时 Win32 仍保留 `WS_MINIMIZE`。若驱动再次提交最小化请求，新的请求序号会让恢复回执过期。
窗口已处于 `IconicState` 时，驱动只在 `WS_MINIMIZE` 从未设置变为已设置后提交一次最小化请求。这样应用仍可最小化其他工作区的窗口。
桌面报告 `NormalState` 后，焦点变化引起的纯刷新保留当前映射状态，避免用旧的 `WS_MINIMIZE` 再次请求 `IconicState`。

`_NET_ACTIVE_WINDOW` 只跟踪受管窗口。同线程非受管弹窗持有 `XGetInputFocus` 时，`X11DRV_GetWindowStateUpdates` 保留其前台身份，避免会议菜单刚打开就关闭。

### 最大化、全屏和工作区

面板隐藏后，工作区可能与整个显示器大小相同。窗口请求最大化时，先通过 `_MOTIF_WM_HINTS` 公布允许的操作，再提交 `_NET_WM_STATE`。
这样即使窗口没有 `WS_MAXIMIZEBOX`，宿主也能接受应用主动发起的最大化。

首次显示就带 `WS_MAXIMIZE` 的窗口先按普通尺寸映射，待映射确认后再最大化，让 WM 保存正确的还原尺寸。
宿主确认最大化后，Wine 仍更新子窗口和堆叠顺序，避免重复提交位置和尺寸使 Mutter 把无边框窗口判为全屏。
应用仍可在保留最大化样式时主动请求全屏。还原时提交完整的位置和宽高，直到宿主确认前保留目标，避免过渡期的 `ConfigureNotify` 覆盖正常尺寸。

- GNOME 切换工作区时可能设置 `WM_STATE=IconicState`，却没有设置 `_NET_WM_STATE_HIDDEN`。驱动区分隐藏和最小化，`sync_window_position` 按当前 `WS_MINIMIZE` 判断是否同步位置。
- “显示桌面”期间保留普通或最大化状态，避免额外的最小化消息激活其他窗口。
- 原版 Mutter 50.1 在 200% 缩放下比较逻辑矩形和 Xinerama 像素时可能选错屏幕。窗口已位于目标单屏且未指定屏号时使用默认全屏消息。显式跨屏和横跨双屏的全屏仍受限制。
- 96 DPI 的奇数尺寸菜单在 200% 缩放下可能被取整成偶数。先处理宿主接受的尺寸，再合并附属边距，避免外框尺寸提示在奇偶之间反复变化。

## 显示缩放

### 启动 DPI 与工作区变化

默认情况下，企业微信启动时读取桌面 DPI 或使用手动设置的值，运行期间保持不变。
`configure-prefix.py` 同时检查 WeMail、Flutter 和会议的固定 DPI 设置，只有配置变化时才批量导入。

**为什么 DPI 没变，窗口却可能突然变大？** 在 GNOME Wayland 下切换桌面缩放时，Mutter 可能先放大 XWayland 窗口，随后才通过 RandR 和工作区属性公布新的桌面布局。
如果 Wine 立即把临时尺寸传给应用，应用就可能把铺满屏幕的大小记成普通窗口的大小。

`update_frame_work_area()` 保存窗口所在的显示器和工作区。新分配的宽、高都变大，至少一边达到工作区边界，而原窗口仍放得下时，驱动根据工作区判断如何处理这次变化。

- 工作区已经改变时，驱动恢复原来的普通窗口尺寸。
- 工作区尚未更新且 WM 支持 `_NET_WM_FRAME_DRAWN` 时，驱动等这一帧显示后再读一次工作区。等待期间仍处理位置回执，暂缓向 Win32 传递新尺寸。如果工作区没有变化，就接受 WM 分配的尺寸。

桌面线程收到 `_GTK_WORKAREAS_D0` 更新后刷新显示设备缓存。单屏下工作区缩小时，若原尺寸仍放得下，驱动会把越界的普通窗口移到工作区中央，保留焦点和层级。
面板尚未重新占位时，驱动沿用原先的面板边距。多屏切换主屏时只换算虚拟桌面原点。最大化和全屏窗口由 WM 布局。

### 运行中跟踪 DPI（实验）

[运行中跟踪](../UBUNTU.md#显示缩放)仅在 GNOME Wayland 的自动 DPI 模式下生效，需要显式开启。
此时窗口既可能移动到另一块屏幕，也可能在同一块屏幕上改变缩放比例。

**重新计算位置。** XRandR 的布局通知和 `RESOURCE_MANAGER` 中的 `Xft.dpi` 可能先后到达。Wine 先更新显示器表，再通知窗口线程以当前原生位置为基准换算坐标。
系统 DPI 感知窗口保留 Win32 逻辑尺寸。对于按显示器感知 DPI 的窗口，Wine 先更新窗口及其子窗口的 DPI，再发送 `WM_DPICHANGED`，由应用按建议矩形调整布局。
窗口单独记录创建时或上次通知的 DPI，因为显示器表更新时，应用可能还没收到消息。逻辑 DPI 使用整数，绘制坐标按独立的比例换算。

**区分回执尺寸和绘图尺寸。** 在 Mutter 50.1 下，把桌面缩放从 200% 调到 100% 时，原生 X11 小窗口曾收到 `220×170` 的合成回执，实际绘图区域仍为 `440×340`。
不用 Wine 也能复现。单次 `XConfigureWindow` 或 `_NET_MOVERESIZE_WINDOW` 请求未能改变这次分配。

外框记录 WM 确认的尺寸，正文的可用大小则取实际绘图区域减去两侧的 `frame_border`。
两种尺寸不同本身不会触发重新布局。例如，1×1 的辅助窗口收到 2×2 的回执时，只要正文与外框的实际尺寸相符，就无需再发一次请求。
标题栏和阴影的宽度不参与正文尺寸计算。

**完成尺寸调整。** 如果 WM 已经确认移动，绘图区域却仍是旧大小，驱动在同一次帧同步中先请求相邻宽度，再请求目标宽度。
中间尺寸只在外框内使用。驱动根据实际分配或 WM 对最终尺寸的约束结束本次调整，迟到的旧回执不会覆盖目标。
应用只要求改变大小时，驱动接受 WM 给出的新位置，继续保留待提交的宽高。

最大化和最小化窗口都会换算保存的还原尺寸。最小化窗口按正常位置选屏，把尺寸调整推迟到恢复时。此时驱动用 `SWP_NOSIZE` 通知 `win32u` 接受宿主位置并保留逻辑还原尺寸。最大化窗口沿用当前显示器的尺寸约束。

**显示新画面。** 缩放时，像素可能已写入新缓冲，首帧同步却还在等待上传。绘制结束后，驱动补交这份缓冲。
如果只有子窗口重画，`EndPaint` 会先通知实际接收像素的父窗口，再结束子窗口的绘制。

## 中文输入

### 输入上下文与候选位置

XIM 用字符数表示替换范围和光标位置。驱动在更新组合串、向 Win32 报告光标范围时分别换算成 UTF-16 单元。删除 `𠮷a` 的第一个字符需一并删除两个代理单元。

- 邮件正文的 `Chrome_WidgetWin_0` 与外层 Qt 窗口分属不同进程，X11 输入上下文（XIC）位于外层线程。Wine 将 UTF-16 组合文本转发给同一 `GA_ROOT` 下持有焦点的子窗，候选位置交给 XIC 所在线程。启动器传入 `--disable-features=TSFImeSupport`，使 CEF 107 使用 IMM32。
- 每个 XIC 独立保存 `comp_str`、游标、重置标志和引用计数。失焦或切窗时重置旧上下文。各线程监听自己连接上的 `XIM_SERVERS` 变化来重连。进程级 `XRegisterIMInstantiateCallback` 曾跨线程回调并导致 `_XAllocID` 崩溃。
- 在符合启动条件的 GNOME Wayland 会话中，[私有 XIM 前端](../runtime/compat/ibus-xim.py)负责在 IBus 重启后恢复连接。[私有 Xlib](../patches/xlib/README.md)在同步请求返回前派发滞留的预编辑回调，避免切换焦点时提交旧词。
- 应用显式设置的 `CANDIDATEFORM` 优先于后续组合窗口和插入符通知。`win32u` 通过 USER32 回调读取当前 HIMC 的设置。没有显式位置时，使用当前焦点线程的实际插入符高度。`CFS_RECT` 按 `rcArea` 定位。

### 切换编辑区与跨屏移动

聊天和搜索共用同一个窗口句柄（HWND）和输入上下文（HIMC）。换字体也会让编辑器重建插入符。如果一销毁插入符就取消组合串，用户在原地输入的拼音也会消失。

对启动器指定的 `WeWorkWindow`，只有在鼠标左键按下、当前编辑区仍有组合串时，输入法才在销毁插入符时记住原位置。
应用下一次通过 `CFS_POINT` 指定位置时，`consume_editor_change()` 取出并清除这条记录。只有焦点和插入符仍属于同一窗口、新位置与当前插入符一致且确实离开了原位置，才会取消组合串。
原地重建插入符、普通编辑框换字体或移动窗口都会保留正在输入的拼音。

窗口跨屏时，即使插入点相对窗口的坐标没变，它在屏幕上的位置也变了。`xim_update_position()` 会立即把相对坐标重新发给 XIM。
GNOME Shell 有时仍按上一帧的位置排列候选框。因此，在使用私有 IBus 前端且仍有组合串时，收到原生窗口移动通知后，驱动会按当前显示器的刷新周期再发一次位置。
连续移动共用一个计时器。到期时驱动重新读取焦点、输入上下文和组合串，避免把旧位置发给另一个编辑区。

## 文件、剪贴板与通知

### 附件打开方式

私有 Wine 的 `wine.inf` 在初始化和升级时为 DOCX、XLSX、PPTX 注册 `Wine.OfficeDocument`。扩展名和打开命令均采用 `FLG_ADDREG_NOCLOBBER`，保留已有的默认值。`ShellExecuteExW` 按文件关联启动 `winebrowser.exe`，由它把文件 URI 交给桌面默认应用。PDF 继续使用 `pdffile`。若扩展名没有关联，Wine 会先返回 `SE_ERR_NOASSOC`，桌面端收不到请求。

### 文件选择器

普通 `IFileDialog` 通过 `org.freedesktop.portal.FileChooser` 打开系统文件选择器。旧式对话框、带自定义控件的对话框，以及需要 `IShellBrowser` 的 COM 回调使用 Wine 自带的文件视图。

`comdlg32` 先发送初始目录通知，再由工作线程等待桌面返回选择结果。等待期间，窗口线程仍处理应用消息。
应用拒绝所选文件时，用户可以重新选择。用户主动取消时，对话框直接结束。如果收到 `WM_QUIT`，窗口线程先取消请求，等工作线程退出并清理对话框后，再投递退出消息。

即使调用者放弃结果，`take_native_dialog_result()` 也会通知 Unix 端释放路径缓冲。保存对话框即使带有 `FOS_PICKFOLDERS`，仍会保留文件名。

Wine 文件视图中的“文档”和“桌面”按当前用户的 XDG 配置枚举并返回保存路径，导航栏还可直接打开下载和图片目录。
配置的目录不存在时，文档和桌面仍使用 Wine 原来的位置。应用的用户目录和注册表保持不变，已有的
`Documents/WXWork` 继续存放账号数据。

### 剪贴板

Wine 将附件的 `CF_HDROP` 同时导出为 `text/uri-list` 和 `x-special/gnome-copied-files`。
两种格式共用文件路径转换和转义逻辑。后者首行为 `copy`，随后每行一个文件 URI，供 Thunar 等文件管理器粘贴。
从桌面拖入时，Wine 只在存在可导入的文件格式时优先接收文件。若拖放源只提供 `x-special/gnome-copied-files` 和 `UTF8_STRING`，前者仅支持导出，Wine 仍接收文本。

应用为 `CF_BITMAP` 声明多种介质时，Wine 按 `TYMED_GDI` 渲染。读取 `Ole Private Data` 时，Wine 分别判断 `FORMATETC` 的布局和发布端对象窗口的句柄宽度，使 32 位与 64 位应用可以交换数据。

### 托盘与桌面通知

`winex11.drv` 在独立的 D-Bus 线程中处理托盘图标和系统通知，借助 `worker_display` 上的 `InputOnly` 窗口把用户操作送回 Explorer 线程。
空图标使用透明像素，菜单文字按 `LC_MESSAGES` 选择语言。

桌面直接调用 `ContextMenu(x, y)` 时，Wine 使用传入的坐标，屏幕原点也是有效位置。
Plasma 会先读图标的 `Menu` 属性。返回 `/Menu` 时，面板自行展开菜单，后续点击只带菜单项编号。
对 `org.kde.plasmashell` 当前的 D-Bus 连接，Wine 返回 `/NO_DBUSMENU`，让 Plasma 直接调用 `ContextMenu`。
面板已经换算了传给 XWayland 的坐标，Wine 不再按 DPI 缩放。
每个图标注册前在同一连接上异步查询服务所有者，之后根据 `NameOwnerChanged` 更新。判断依据是属性请求的发送方。
其他 SNI 客户端仍得到 `/Menu`，可以显示图标和“更多操作…”。

[Transmission](https://github.com/transmission/transmission/blob/main/gtk/SystemTrayIcon.cc#L171-L177) 将完整的 GTK 菜单交给 AppIndicator。
[Qt 的 X11 托盘](https://github.com/qt/qtbase/blob/dev/src/widgets/util/qsystemtrayicon_x11.cpp#L83-L98)则使用鼠标事件的全局坐标弹出自己的菜单。
GNOME AppIndicators 直接在面板上展开导入的菜单。选择其中一项后，`DBusMenu.Event` 只带编号和空数据。
企微使用自绘的 `DuiMenuWnd`，无法从标准 Win32 菜单中提取“休息一下”等操作。
GNOME Wayland 下，面板拥有 XEmbed 托盘选择权且启动器取得缩放比例时，Wine 只向面板嵌入一个图标。
系统通知继续通过 D-Bus 发送。每个图标的窗口类带有自己的 XID，避免 AppIndicators 把同一进程的两个图标合并。
传统托盘管理器退出后，驱动通过 SNI 发布原图标。新的管理器取得托盘选择权时，驱动撤销 SNI 注册并重新嵌入图标。切换期间保留原图、提示、隐藏状态和通知。
[GNOME Shell 复制到面板的是每个图标独占的 XEmbed 宿主窗口](https://github.com/GNOME/gnome-shell/blob/50.1/src/shell-tray-icon.c#L68-L96)。
在 200% 缩放下，直接按面板分配的 16×16 绘制会丢掉原图细节。Wine 保留子窗口的逻辑尺寸接收点击，按屏幕像素将原图绘制到宿主窗口的 32×32 背景图中，子窗口继承背景。面板重新布局后，驱动按新的分配尺寸重绘。
打包时从企微自己的 `wecom_symbol_colored_16_dark.svg` 绘制各尺寸的常态图标。启动器通过 `WINE_X11_TRAY_ICONS` 提供这些图片的目录。Wine 用原始宽高、ARGB 像素的 FNV-1a 值和目标尺寸查找替换图。当前只匹配 5.0.13.8035 的在线常态帧 `64x64-cfc71b83`。其他帧和缺少对应尺寸的图标沿用应用提供的像素。桌面通知和 SNI 仍使用原图。

宿主窗口使用默认视觉格式。X Shape 把有透明度的边缘保留在图标内，按像素覆盖范围生成单色蒙版，使图标外部透出面板底色。边缘只区分显示和隐藏，半透明像素无法与面板精确混色。全透明帧通过窗口不透明度隐藏，保留面板位置和点击区域。

[GNOME Shell](https://github.com/GNOME/gnome-shell/blob/50.1/src/shell-tray-icon.c#L179-L197) 按舞台逻辑坐标放置图标。
[转发鼠标事件](https://github.com/GNOME/gnome-shell/blob/50.1/src/tray/na-tray-child.c#L267-L302)时使用的是请求尺寸，图标未指定最小尺寸时，点击坐标可能位于左上角。
驱动用事件的根坐标减去图标内坐标得到图标原点，加上面板实际分配尺寸的一半。
启动器比较 Mutter 的逻辑布局和 XRandR 的像素尺寸，将换算比例通过 `WINE_X11_GNOME_TRAY_DPI` 传给驱动。
在物理布局下，托盘坐标已经是像素。启动器给托盘传入 96，客户端仍优先使用 XSettings 或 Xft 的 DPI，缺失时按主屏缩放计算。运行期间改变桌面缩放后，需重启企微重新获取比例。

相邻图标增减时，GNOME 有时只移动外层容器，转发的点击和 XEmbed 宿主窗口仍保留之前的坐标。
右击时，驱动向嵌入图标的宿主窗口发送一次带现有几何信息的 `ConfigureNotify`，让 Shell [重新计算图标位置](https://github.com/GNOME/gnome-shell/blob/50.1/src/shell-tray-icon.c#L264-L266)。
宿主返回新坐标后立即派发回调。图标位置不变时没有回执，驱动最多等待 180 毫秒，随后使用点击事件中的坐标。
左键唤回不等待布局更新。整个过程不依赖 AT-SPI。

XFCE 面板打开菜单时会发送 `AboutToShowGroup`。此时指针还在托盘图标上，Wine 为各图标分别记下位置。
用户点击“更多操作…”时，面板只传菜单项编号，Wine 便用先前的位置弹出企微菜单。
XWayland 下原生面板不会更新 X 指针。桌面没有提供位置时，菜单仍在主窗口可见区域中心或工作区上方打开。

主窗口最小化时，Explorer 跳过对主窗口的预先激活。企微仍会在右键回调里调用 `SetForegroundWindow`。
Wine 将这次面板点击视为图标所属窗口的输入，保留它的 Win32 前台状态，避免向窗口管理器请求恢复主窗口。
独立托盘和 XEmbed 图标也通过同一路径派发右键回调。独立托盘声明不接受激活，避免宿主把焦点转到托盘窗口。
当主窗口最小化或隐藏时，菜单保留 Win32 所有者，映射时移除 X11 的 `WM_TRANSIENT_FOR`，避免窗口管理器连同主窗口一起恢复或隐藏菜单。
`WM_STATE` 可能早于 `MapNotify` 到达。菜单自身的状态回执不能把前台切回点击前的窗口。菜单映射后代替主窗接收 X11 键盘事件。
聊天编辑框会关联中文输入上下文。没有组合串时，内置输入法让 Esc 作为普通按键交给应用的菜单过滤器。
正在组词时，Esc 仍由输入法处理。

Explorer 把位置转换为 Wine 虚拟屏幕坐标，供托盘回调和回调内的 `GetCursorPos` 使用。
有些菜单只轮询指针位置。Wine 比较相邻两次读取的实际指针坐标，发现移动后就停止使用托盘坐标。

桌面既能单独读取一个属性（`Get`），也能一次读取全部属性（`GetAll`）。两种请求共用同一份属性定义，但属性类型取决于接口。
例如，`IconThemePath` 在托盘图标接口中是字符串，在菜单接口中是字符串数组。

桌面通知依赖应用发送 `NIF_INFO`。普通来信时尚未观察到这个调用，因此托盘图标闪烁不代表桌面会弹出通知。详见[消息提醒与邮件](issue-review.md#消息提醒与邮件)。

## 会议与邮件

双架构内建的 `slwga.dll` 导出 `SLIsGenuineLocal` 并返回 `E_NOTIMPL`，满足 `wemeet_platform.dll` 的静态导入。
`qcap/v4l.c` 初始化 32 位 `AM_MEDIA_TYPE.pUnk`，避免打开视频设置时崩溃。
User32 从 IFEO 读取 `wineInitialThreadDpiAwareness`，在 `wwmapp.exe` 创建首窗前设置线程 DPI，避免 200% 下二次缩放。
负坐标换算使用有符号 64 位中间值，`win32u` 负责跨进程传递 `WM_DPICHANGED` 矩形。

复用会议进程时，`GetHomeScreenRect` 可能返回无效矩形，Qt 随即在主屏工作区居中。
启动器为 `wwmapp.exe` 声明会议主窗类。首次显示且前台为企业微信主窗时，驱动将能完整放下的默认居中窗口移至发起屏。
窗口一旦显示，隐藏后再显示也沿用应用位置。其他进程的同名 Qt 窗口和显式偏离中心的矩形保留原位置。最大化或还原时，驱动收起仍持有鼠标捕获的会议弹出菜单。

WeMail 的 1×1 辅助窗口 `MonitorWidget` 可能抢占焦点。[邮件补丁](../runtime/patch-wemail.py)核对 `WeMail.exe` 和 `platforms/qwindows.dll` 的指纹，让 `Qt::WindowDoesNotAcceptFocus` 映射到 `WS_EX_NOACTIVATE`。
启动器在客户端未运行时扫描版本缓存目录，以 `renameat2(RENAME_EXCHANGE)` 原子替换文件对。由于 `WeMail.exe` 导入 `WinVerifyTrust`，补丁保留 PE 签名目录。

## Wayland 取帧路径

在 Wayland 桌面上，截图工具能读到整屏画面，并不意味着会议接收端也能看到画面。截图、选择器预览和会议共享各有自己的取帧入口。当前进展见[问题 #23](issue-review.md#wayland-截图与会议共享)。

### 整屏截图

`X11DRV_GetImage` 根据读取对象和范围选择路径。从根窗口读取完整显示器时，`desktop_capture.c` 通过系统选屏对话框请求授权。普通窗口、离屏位图与取色沿用 X11。等待授权期间，驱动释放 X11 错误处理锁。

私有套接字连接 Wine 与 `screencast.py`。请求包含 XRandR 像素坐标和宽高，成功时返回状态字节与 BGRx 数据。
辅助进程在发起请求前订阅 Portal 响应，使用用户选择的一台显示器。在 XRandR 中找不到唯一位置时放弃取帧。
请求与授权区域没有交集时返回取帧失败。有交集时只填充交集，跨屏位图中的未授权区域保持黑色。停止读取 2 秒后释放流和会话，连续请求期间取消或撤销授权会阻止重复弹窗。
缺少 GI 或 GStreamer 绑定时，助手使用原套接字持续返回失败，避免每帧重启。取消授权、流故障和会话总线失败分别记录原因，同一次连续读取不会反复弹出选择器。
套接字断开和进程退出的先后顺序不固定。启动方在独立线程中等待对应 PID，最后一次读取失败后也能回收子进程。
GNOME 确认选屏后仍能读到对话框退场动画，首次取帧等待动画结束后再读最新画面。

### 会议预览与实际共享

选择器可以用 `PrintWindow` 获取单个窗口的位图。Wine 尚未实现 DWM 缩略图注册，所以启动器只对 `wwmapp.exe` 关闭合成能力声明，让选择器使用已有的窗口位图。

发送画面时，32 位 `xcast.dll` 曾调用 `IDXGIOutput1::DuplicateOutput`。[当前上游实现](https://github.com/wine-mirror/wine/blob/a2dbe4e6354dfa797077a08d9674ddd274530a98/dlls/dxgi/output.c#L542-L548)返回 `E_NOTIMPL`，后续从哪里取帧还不清楚。因此，即使本机能看到缩略图和共享边框，实际共享效果仍要看接收端的画面是否持续更新。

## 运行库、缓存与升级

### 共享只读缓存

多个进程加载同一个 PE 文件时，可以复用已经完成重定位的只读节。可重定位的 EXE 和 DLL 先取得映射基址，`relocate_cached_sections()` 再按这个地址修正缓存中的引用。各进程以写时复制方式映射这些页面。

`server/mapping.c` 分两步选择缓存方式。

1. **判断是否启用。** `libcef.dll` 使用 `WECOM_SHARED_CEF_IMAGE`，其他 PE 文件使用 `WECOM_SHARED_PE_IMAGE`。关闭 CEF 缓存时，通用 PE 开关不会把它重新打开。
2. **选择存储位置。** 两类映像都先尝试磁盘上的匿名文件（`O_TMPFILE`）。只有 CEF 在无法准备磁盘文件时才尝试带封印的 `memfd`。加载器按实际存储方式检查文件，磁盘上的 CEF 映像也使用普通 PE 缓存头。

创建可写映射前，`posix_fallocate` 为缓存头和只读节预留磁盘空间，包括零填充部分。这样可以在写入前发现空间不足，避免进程访问映射时收到 `SIGBUS`。

### 启动和中断恢复

[装配器](../packaging/assemble-wine.py)从同一份 Wine 源码安装完整运行库。基包提供未登录模板和图标，模板中的 Wine 文件按新运行库同步。
[打包脚本](../packaging/package.py)先按安装权限规范文件模式，再计算 Wine、`WXWork`、`WeMailBak/Base` 和字体目录的摘要。这样，构建时的组写权限差异不会让启动器重复复制相同的文件。

1. [启动器](../runtime/start.sh)获取 `setup.lock`，通过 `prefix_processes.py` 区分客户端与残留后台进程。已经启动的企微通过版本和运行库检查后直接唤回。只在确认用户目录中仅剩后台服务时请求退出，进程信息不可读时停止升级。
2. 首次启动或恢复缺失的 `system.reg` 时，先从模板补齐文件并清除 Wine 的更新时间戳。首次执行 Wine 命令前，`prepare-startup.py` 按适配器地址核对 BlueZ 清单，通过 `ParentIdPrefix` 清理失效的 WineBth 设备实例，保留有效设备和其他适配器的记录。
3. 恢复注册表后，显式执行 `wineboot --init`。初始化时禁用 Mono、Gecko 和菜单集成，避免弹出可选组件安装器。
4. [配置脚本](../runtime/configure-prefix.py)按清单核对私有 PE，修复同版内容不一致的文件。安装包为应用与邮件备份目录、字体文件分别记录内容摘要。应用摘要同时记录写入它的包修订号。只有该修订号与用户目录的版本标记一致，且摘要匹配目标包时，升级才沿用应用和邮件备份文件。仅更新 Wine 时也会清理用户目录中旧版的适配脚本和配置，再更新摘要所属的修订号。旧启动器改写版本标记后，下一次升级会重新同步应用文件和注册表。修改组件、字体或应用前使对应的完成标记失效。全部更新成功后原子替换标记，中断后在下次空闲启动继续，并保留手动 DPI。
5. [进程状态脚本](../runtime/prefix-state.py)在首次启动交接期间持有锁，识别到企业微信进程后释放。启动的 Wine 进程和辅助程序不继承锁，避免再次启动一直等待。
