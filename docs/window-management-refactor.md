# 企业微信共享外框设计

企业微信为正文、标题栏和阴影分别创建 Win32 窗口。X11 和 XWayland 只把主体外框交给窗口管理器（WM）移动。标题栏固定在正文左上角，应用自绘的外扩阴影不再显示。边缘缩放由主体提供。

拖动中途回跳时，对照[位置回执](#旧回执与新请求)和[标题栏坐标](#附属坐标必须取自同一次布局)。弹窗闪黑时检查[首次绘制](#首帧何时可以显示)。

## 为什么保留共享外框

### 边界拖动与透明合成

在 Mutter 上把主体拖出工作区，独立受管的阴影可能仍被约束在工作区内。一次对照中，阴影相对正文的偏移从 `(-24,-24)` 变成了 `(-24,-453)`。把阴影外沿也计入外框会让后出现的装饰窗口改变主体的位置和大小。

Deepin Wine 的企微专用 X11 驱动在映射时跳过阴影，把标题栏挂到正文原点。后续配置标题栏时，它保留尺寸请求，忽略独立的横纵坐标。本项目同样让标题栏跟随正文，并保留已有的 WM 外框。正文和标题栏是外框内共享内容原点的两个 [X11 子窗口][xlib-windows]。这样正文改变透明属性、需要重建原生窗口时，外框仍有稳定的 XID，任务栏、最大化状态和待确认的位置请求都能保留。

### 窗口角色与生命周期

[启动器](../runtime/launch.sh)开启 `WINE_X11_OWNED_FRAME`。`WINE_X11_FRAME_ATTACHED_CLASSES` 限定可附属的类名，驱动再检查样式、所有者、激活能力和置顶关系。

| 角色 | 原生窗口与输入 |
| --- | --- |
| 主体 | `prepare_owned_frame()` 为符合条件的受管窗口建立外框。只有主体的位置、尺寸和系统缩放边框参与外框布局 |
| 阴影 `PerryShadowWnd` | `WINE_X11_FRAME_DECORATION_CLASSES` 指定的装饰窗口在挂接期间保留 Win32 可见性，原生窗口不映射。X11 和 Wine 服务端均跳过命中，解绑时按当前矩形恢复位置、尺寸和输入 |
| 标题栏 `TitleBarWindow` | `WINE_X11_FRAME_CAPTION_CLASSES` 指定标题栏。它在正文上方接收自己的鼠标消息，按原始透明度生成输入形状 |
| 其他附属窗口 | 使用相对主体的坐标。普通弹窗仅有 `GW_OWNER` 关系时仍保持独立位置和焦点 |
| 子窗口 `WS_CHILD` | 依照 Win32 父子关系映射。顶层转为子窗口时清除失效的原生窗口与 WM 属性 |

## 位置请求与状态更新

应用和 WM 都能发起位置变化。驱动用 `desired_state` 保存目标，`pending_state` 保存已发请求，`current_state` 保存宿主确认结果。
`configure_serial` 关联请求和回执，`state_locks` 协调重入期间的提交。主体负责换算外框矩形，绘制只使用已提交的布局。

```mermaid
flowchart LR
    app["应用 HWND 与窗口消息"] -->|"SetWindowPos / WM_SYSCOMMAND"| win32u["win32u 窗口状态与 DPI 换算"]
    win32u -->|"窗口驱动调用"| x11["winex11.drv 原有窗口映射"]
    x11 -->|"X11 请求 / _NET_WM_MOVERESIZE"| wm["宿主窗口管理器"]
    wm -->|"ConfigureNotify / 状态回执"| x11
    x11 -->|"GetWindowStateUpdates"| win32u
    win32u -->|"Win32 状态与消息"| app
```

### 更新入口

`apply_window_pos()` 区分位置变化、纯刷新和首次创建。驱动通过 `get_net_wm_state_update_mask()` 确定可修改的字段，`update_net_wm_states()` 只合并这些字段。全屏显示器信息随全屏状态一起提交。

| 入口 | 允许更新的内容 |
| --- | --- |
| `SetWindowPos` | 比较窗口、客户区和可见矩形。相同矩形作为刷新，显式状态转换及显示 DPI 变化仍建立新布局。 |
| `UpdateLayeredWindow` | 已完成布局的附属标题栏只更新像素。其他分层窗口及首次空矩形仍处理传入的位置和尺寸。 |
| `update_window_state` | 更新表面及当前窗口属性，保留待同步的位置、最大化与全屏状态。 |
| 首次创建与映射 | 建立初始位置和状态，不因初始矩形相同被判为纯刷新。 |
| `ITaskbarList::AddTab/DeleteTab` | 只更新 `SKIP_TASKBAR`、`SKIP_PAGER` 和 KDE `SKIP_SWITCHER`，保留位置状态及其他字段。 |
| 宿主回执 | 更新 Win32 已确认状态，保留较新的宿主目标或应用请求。 |

### 旧回执与新请求

拖动窗口时，桌面可能已经把窗口移到了 P2，应用却还在处理上一个位置 P1 的回调。
如果驱动把 P1 再写入 `desired_state.rect`，解锁后就会要求 WM 把窗口移回 P1，用户看到的就是回跳。

这种回跳也可能出现在独立窗口上。关键在于处理 P1 的回调时，嵌套消息循环已经分发了 P2。单独调用 `XSync` 只能等 X 服务器处理请求，无法让 Win32 进入这层回调。

为区分位置更新的来源，`set_window_pos_for_host()` 给桌面发起的更新加上 `WINE_SWP_HOST_CONFIG`。

- **确认已有位置。** 如果应用只确认 P1，驱动保留较新的 P2。应用在回调中主动指定 P3 时，`win32u` 清除宿主标记，让 P3 生效。
- **应用限制位置或尺寸。** 宿主给出新矩形后，应用可以在 `WM_WINDOWPOSCHANGING` 中修改坐标、限制大小，或设置 `SWP_NOMOVE`、`SWP_NOSIZE`。
  `set_window_pos()` 对照宿主原请求，将修正后的矩形按 `WINDOW_POS_COMMIT` 提交。即使应用维持原尺寸，外框仍要退回该尺寸。否则驱动会保留已被拒绝的目标，在每次解锁时重新投递位置更新。
- **刷新画面或样式。** 更新带有 `WINE_SWP_NO_GEOMETRY` 且没有宿主或显示 DPI 标记时，`is_pure_position_refresh()` 将它视为纯刷新。驱动沿用原生位置和尺寸，只换算虚拟桌面原点的偏移。
- **运行中改变 DPI。** 这条路径也经过 `set_window_pos_for_host()`，但另带 `WINE_SWP_DISPLAY_DPI`。`is_host_config_ack()` 将它排除在普通回执之外，让窗口按新 DPI 重新布局。

交互拖动还有一层约束。在 `_NET_WM_MOVERESIZE` 期间，WM 控制共享外框。若 Wine 在此时要求改回应用的最小宽度，Mutter 会把刚分配的较小宽度再次回给 Wine。这条回执可能在鼠标静止时持续触发相同的修正。

`X11DRV_SysCommand()` 用 `wm_size_move` 标记这段拖动。正文和附属窗口按应用接受的矩形布局，修正值保留在 `desired_state.rect`。未向 WM 提交的值不进入 `pending_state` 或 `current_state`。两边矩形不同时，当前分配已经处理过。新的宿主分配可以继续驱动拖动，松手后由 `window_resume_state_updates()` 提交最终仍需要的修正。

### 首次映射与还原

`window_set_net_wm_state()` 在首次映射确认返回前也记录新目标。否则窗口刚显示就请求最大化时，延迟到达的普通状态可能触发 `SC_RESTORE`。
待请求可以提交时，`window_resume_state_updates()` 恢复原生状态更新。应用暂缓还原时，解锁路径只在没有待处理状态命令时补交几何变化，避免重复投递还原命令。

微盘还原时可能先收到原生尺寸，再收到状态确认。此时 `SWP_FRAMECHANGED` 可能只要求刷新边框。
若按旧的 `WS_MAXIMIZE` 再次请求最大化，微盘会反复还原。边框刷新时矩形不变，按 `WINE_SWP_NO_GEOMETRY` 处理，显式状态转换由 `SWP_STATECHANGED` 表达。
状态、样式、位置或纯绘制提交结束后，`window_resume_client_config()` 接续先前因等待像素而推迟的正文几何更新。

### DPI 取整

192 DPI 下的物理坐标 `-21` 在 96 DPI 窗口中取整为 `-11`，反向换算得到 `-22`。反复比较物理值会触发无休止的位置同步。
`NtUserGetHostWindowPosFlags()` 在 `win32u` 中把宿主矩形转换到目标 HWND 的 DPI，再比较位置和尺寸。
X11 驱动在布局和解锁时使用同一比较结果。`WM_WINE_WINDOW_STATE_CHANGED` 在目标窗口的 DPI 上下文执行，结束后恢复调用线程上下文。

## 布局与绘制

### 附属坐标必须取自同一次布局

拖动时，企业微信先通过 `SetWindowPos` 安排标题栏，随后用 `UpdateLayeredWindow` 上传位图。在 120 DPI 实测中，位图携带的位置和尺寸会差一两个像素。把这组数值再写回窗口，会令按钮相对正文来回移动，即使主体的纵坐标没有变化。

`win32u` 用 `WM_WINE_IS_ATTACHED_CAPTION` 查询标题栏角色。已有尺寸的标题栏在目标 HWND 的 DPI 上下文中刷新绘图表面，保留 `ULW_EX_NORESIZE` 的尺寸检查。否则，96 DPI 的调用线程可能把 120 DPI 下 320×32 的标题栏写回为 256×26。位图较小时，先复制更新区域和位图的交集，成功后再清除未覆盖的边缘。

在 120 DPI 下松开鼠标时，企微有时上传比标题栏宽 1～2 像素的位图。左侧内容距左边不变，三个按钮距位图右边不变。直接裁掉最右侧的列会使按钮向右偏移。`win32u` 只对这两种宽差做调整，按标题栏布局的中点分两段复制，左段对齐左边，右段对齐右边，多出的列从中间空白处略过。局部更新也按同一规则把源图的脏矩形换算到标题栏坐标，窗口矩形和鼠标坐标保持不变。

边框宽度变化或标题栏更换所属窗口时，驱动把原生标题栏移到新的正文原点。X11 子窗跟随外框移动时，标题栏自身可能收不到位置通知。主体和标题栏完成布局回调后，驱动用 `WM_WINE_WINDOW_STATE_CHANGED` 同步 Win32 命中位置。处理消息时再读取当前所属窗口已提交的正文原点，保持标题栏尺寸和层级。其余可交互附属窗按已提交的主体位置换算。装饰窗口在 DPI 变化时也沿用 Win32 目标，避免从未映射的窗口读回旧坐标。

### 提交顺序

普通移动只更新 WM 外框。可缩放的无标题弹出窗口使用当前 DPI 下的系统边框，`frame_border` 按偶数像素向上取整，避免 200% 缩放把单侧奇数边距取成不同宽度。支持原生移动缩放的桌面通过 `_GTK_FRAME_EXTENTS` 读取这组边距。全屏时不保留缩放边框。

X11 的同级窗口互相裁剪。标题栏保留未混色的 ARGB 位图。正文或标题栏更新时，`draw_caption()` 先取相交区域的正文，再用 XRender 按逐像素透明度和 `SourceConstantAlpha` 叠加标题。`win32u` 在同一把表面锁内更新像素和整体透明度。整体透明度变化时，驱动一次合成整个标题栏，脏矩形外沿用上一次上传的原始像素。仅传位置时保留原透明度。只改正文底色时，半透明按钮也会随之刷新。

标题栏与正文的原点相同，但两个窗口各有显示区域。`sync_caption_shape()` 把正文的 `ShapeBounding` 与标题栏原始遮罩取交集。正文切换圆角和矩形或标题栏重新上传遮罩时，都从原始区域计算。这样既不会把 24 位正文的无效边角画成不透明黑色，也能在最大化时重新展开标题栏。

当正文和标题栏都是 32 位窗口时，X11 会裁掉标题栏下的正文写入。正文加入外框时，驱动通过 XComposite 自动重定向为它保留独立的绘图内容。跨进程 GL 子窗口提交完成后，绘制进程在同一条 X 连接上发送 `_WINE_FRAME_PRESENT`，窗口线程仅重新混合与该次更新相交的标题栏区域。若非分层的客户区从 RGB 复制到 ARGB，XRender 直接以不透明像素显示。普通 GDI 复制仍清空保留字节。

输入形状每个像素占一位。局部刷新只覆盖一个字节时，`set_surface_shape_rect()` 用 `l_mask & ~r_mask` 先标记左右边界之间的位，再按透明度清除不可见的位。否则，原先透明的像素变为不透明时，颜色虽已写入，窗口形状仍会遮住它。

### 首帧何时可以显示

WM 支持扩展同步计数器时，`begin_frame_sync()` 将计数置为奇数。正文完成绘制且原生尺寸回执、重入回调和待处理布局都已结束后，驱动在绘图连接上执行 `XSync`，再在窗口连接上把计数恢复为偶数。装饰窗口单独刷新不会提交正文首帧，也不会让主体重新进入等待。

固定大小的透明浮窗第一次显示时，宿主可能把奇数宽高向下取整。驱动在映射前预留末行和末列，再按应用矩形确认可见区域。验证时需要同时比较 Win32 矩形、原生分配和实际像素。

### 隐藏与重显

WM 撤管并重挂时可能只发送 `ReparentNotify`。重新映射前按 `desired_state.rect` 和已提交的缩放边距恢复位置，同时保留隐藏期间的显式移动。最大化窗口另存普通矩形。

首次重挂期间可以有临时原点。确认之前到达的阴影不能触发主体重新选位。应用有新请求时保留该请求，确认后 WM 的合法选位也须生效。

## 输入与绘制成本

### 边缘命中

原实现把整个外框都设为输入区，阴影会挡住下层点击，主体外接矩形内的圆角缺口又无法命中。直接启动原生缩放还会绕过应用的 `WM_SYSCOMMAND(SC_SIZE)`。
单独设置四块角区曾触发 Mutter 指针约束断言。当前用主体矩形和物理 DPI 对应的系统边框构成连续输入区，并合入可交互附属层。

普通命中找不到接收者时，`WM_WINE_NCHITTEST` 查询原生边缘。结果经过正常的非客户区消息及按键状态处理，
应用可以接受或拒绝 `SC_SIZE`。默认路径复用 `X11DRV_SysCommand()` 与 [`_NET_WM_MOVERESIZE`][ewmh-moveresize]，保留捕获、`WM_ENTERSIZEMOVE`、`WM_EXITSIZEMOVE` 和尺寸约束。
普通分层窗口仍遵循[透明像素及扩展样式规则][layered-input]。

Wine 11.23 的服务端曾在 `is_window_visible()` 中越过根窗口，因父节点为空而丢弃原生事件目标，导致外沿事件落到下层窗口。当前的 Wine 12.0-rc2 沿父链查到可见根窗口即返回成功。

## 原生 Wayland 的适用条件

[Wayland 子表面][wayland-subsurface]允许负偏移和超出父表面的内容，有机会把共同定位和透明混合交给宿主合成器。这条路线尚未用于当前安装包。系统选屏使用 Portal，窗口仍通过 XWayland 显示。

评估 Wine 11.23 时，已有的 `wl_subsurface` 实现仍有以下限制。

- `is_window_managed()` 将带 `WS_THICKFRAME` 的阴影判为受管窗口，`WAYLAND_WindowPosChanged()` 只在非受管路径采用 `owner_hint`。
- `wayland_surface_reconfigure_subsurface()` 把子表面放在主体或客户区上方，缺少后置阴影角色。普通对话框仍需顶层角色。
- 子表面采用异步提交，位置、主体尺寸和缓冲需要协调。若永久切到同步模式，独立内容可能一直等待父表面提交。
- 子表面无法独立获取键盘焦点。标题层还需明确鼠标、键盘与激活的归属。

原型可在 `winewayland.drv/window.c` 中选择角色，在 `wayland_surface.c` 中处理层级和提交，复用现有表面、缓冲、DPI 与移动缩放接口。
这一方案只适用于原生 Wayland 会话。运行在 X11 桌面上的企业微信仍需要共享外框来协调拖动与合成。

## 源码与维护

下表中的路径相对于 Wine 的 `dlls/` 目录。对应的补丁和构建方法见 [Wine 补丁说明](../patches/wine/README.md#补丁分工)。

| 现象 | 从哪里看 | 如何区分原因 |
| --- | --- | --- |
| 拖动时回跳 | `win32u/window.c`、`winex11.drv/window.c` | 对照拖动过程中的 `ConfigureNotify` 与 `SetWindowPos`。如果 WM 已报告新位置，再看谁请求了旧位置。只看松手后的坐标会漏掉中途回跳。 |
| 标题按钮相对正文跳动 | `win32u/window.c`、`winex11.drv/window.c` | 核对标题栏角色、最后一次显式布局和位图上传时的矩形。 |
| 首帧或缩放时闪黑 | `winex11.drv/bitblt.c`、`xrender.c`、`window.c` | 依次看正文上传、标题栏混色和同步计数。计数正确时，仍需看那一帧实际显示了什么。 |
| 边缘拖不动或阴影挡住点击 | `winex11.drv/event.c`、`mouse.c`、`window.c` | 先看 `WM_NCHITTEST` 发给了哪个窗口，再看应用如何处理 `SC_SIZE`。标题栏和阴影的输入规则不同。 |
| 还原后又最大化 | `win32u/message.c`、`winex11.drv/window.c` | 对照尺寸和状态回执的先后顺序，看刷新边框时是否重新提交了旧的最大化请求。 |

[窗口与合成测试](../tests/frame-composition/README.md)提供可重复的拖动、缩放和弹窗场景。
主窗与图片预览的窗口关系不同，实际操作见[实机回归的窗口管理部分](../tests/REAL-CLIENT.md#窗口管理)。
具体桌面环境下的现象见[问题处理进度](issue-review.md)。

[layered-input]: https://learn.microsoft.com/en-us/windows/win32/winmsg/window-features#layered-windows
[ewmh-moveresize]: https://specifications.freedesktop.org/wm/latest/ar01s04.html
[xlib-windows]: https://xorg.freedesktop.org/releases/current/doc/libX11/libX11/libX11.html
[wayland-subsurface]: https://wayland.freedesktop.org/docs/html/apa.html#protocol-spec-wl_subsurface
