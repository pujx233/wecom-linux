# 企业微信共享外框设计

企业微信用独立的 Win32 窗口绘制正文、阴影和标题栏。Linux 窗口管理器（WM）若分别限制这些窗口的位置，拖动到屏幕边缘时，阴影会脱离正文。
当前 X11 和 XWayland 驱动为同一组窗口提供一个原生外框，让桌面共同管理位置和遮挡。应用仍能独立绘制各层，并分别处理输入。

拖动时窗口回跳，先看[旧回执与新请求](#旧回执与新请求)。阴影错位时，先看[附属坐标的换算](#附属坐标必须取自同一次布局)。弹窗闪黑时，先看[首帧何时可以显示](#首帧何时可以显示)。

## 为什么保留共享外框

### 边界拖动与透明合成

在 Wine 11.23 的方案对照中，通过标题栏把主体拖出工作区后，Mutter 把独立的受管阴影留在工作区内。
阴影相对正文的偏移从 `(-24,-24)` 变成 `(-24,-453)`。同一窗口样式和输入轨迹下，共享外框保持 `(-24,-24)`。
切换鼠标穿透设置不影响结果。这个对照解释了共同定位的必要性，旧位置回执覆盖新请求还需单独处理。

[X11 子窗口][xlib-windows]的输出受父窗口边界裁剪。把外扩阴影直接挂在正文下面会裁掉边缘，因此外框需要覆盖所有附属层。
在隔离 XWayland 会话中，用半透明蓝色覆盖不透明红底时，`CompositeRedirectAutomatic` 得到 `0x80000080`，底色被覆盖。
显式使用 XRender 的 `PictOpOver` 得到预期的 `0xff7f0080`，保留两层的透明混合。

| 方案 | 观察和限制 |
| --- | --- |
| 共享原生外框 | 当前采用。外框保持稳定的原生身份，附属层加入时才启用手工合成 |
| 独立顶层窗口 | [移动缩放请求][ewmh-moveresize]只针对一个窗口。`_GTK_FRAME_EXTENTS` 能改善贴边位置，仍无法保证共同移动。取消阴影的 WM 管理后，还出现过最小化和跨应用遮挡错误 |
| 桌面提供阴影 | 取决于 WM 能否为无边框窗口提供阴影。需先确认应用层的输入和绘制职责，尤其是标题按钮与缩放边缘 |
| 原生 Wayland 子表面 | 可利用宿主合成器统一定位与混合，尚未完成[原型验证](#原生-wayland-的适用条件) |

[EWMH 层级建议][ewmh-stacking]允许 WM 采用不同的堆叠策略。两个独立窗口即使能在拖动时对齐，切换应用或工作区后也可能被其他窗口隔开。

### 窗口角色与生命周期

[启动器](../runtime/launch.sh)启用 `WINE_X11_OWNED_FRAME`，通过 `WINE_X11_FRAME_ATTACHED_CLASSES` 声明附属类，通过 `WINE_X11_FRAME_DECORATION_CLASSES` 指定后方装饰层。类名完整匹配后，驱动还检查样式、所有者（owner）、激活能力和置顶关系。

| 角色 | 原生窗口与输入 |
| --- | --- |
| 主体 | `prepare_owned_frame()` 为符合条件的受管窗口建立 ARGB 容器。即使附属层稍后才创建，外框也能保持同一 XID |
| 阴影 `PerryShadowWnd` | 在主体后方绘制。挂接时跳过原生命中和 Win32 命中，解绑后恢复 |
| 标题栏 `TitleBarWindow` | 和主体共同定位，按自身形状接收输入 |
| 普通弹窗 | 保留独立位置、焦点与生命周期。单凭 `GW_OWNER` 无法判断它是否属于装饰层 |
| 子窗口 `WS_CHILD` | 依照 Win32 父子关系映射。顶层转为子窗口时，清除已销毁的 `whole_window` 及其 WM 属性 |

附属类名单决定哪些窗口可以加入外框。受管主窗、图片预览、邮件和会议窗口即使没有附属层，也可能经过外框的几何与输入处理。
`enable_frame_composite()` 在附属层加入后才启用重定向和合成。正文因透明属性改变而重建时，仍存活的独立外框保留身份及已确认、待确认和目标几何，跨进程读取也遵循这个生命周期。

## 位置请求与状态更新

应用和 WM 都能发起位置变化。驱动用 `desired_state` 保存目标，`pending_state` 保存已发请求，`current_state` 保存宿主确认结果。
`configure_serial` 关联请求和回执，`state_locks` 协调重入期间的提交。主体负责换算外框矩形，合成过程只读已提交的布局。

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
| `UpdateLayeredWindow` | 仅绘制作为刷新。显式传入位置或尺寸时，沿用共同入口的矩形比较。 |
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
- **刷新画面或样式。** 更新带有 `WINE_SWP_NO_GEOMETRY` 且没有宿主或显示 DPI 标记时，`is_pure_position_refresh()` 将它视为纯刷新。驱动沿用原生位置和尺寸，只换算虚拟桌面原点的偏移。
- **运行中改变 DPI。** 这条路径也经过 `set_window_pos_for_host()`，但另带 `WINE_SWP_DISPLAY_DPI`。`is_host_config_ack()` 将它排除在普通回执之外，让窗口按新 DPI 重新布局。

### 首次映射与还原

`window_set_net_wm_state()` 在首次映射确认返回前也记录新目标。否则窗口刚显示就请求最大化时，延迟到达的普通状态可能触发 `SC_RESTORE`。
待请求可以提交时，`window_resume_state_updates()` 恢复原生状态更新。应用暂缓还原时，解锁路径只在没有待处理状态命令时补交几何变化，避免重复投递还原命令。

微盘还原时可能先收到原生尺寸，再收到状态确认。此时 `SWP_FRAMECHANGED` 可能只要求刷新边框。
若按旧的 `WS_MAXIMIZE` 再次请求最大化，微盘会反复还原。矩形不变的更新按 `WINE_SWP_NO_GEOMETRY` 处理，显式状态转换由 `SWP_STATECHANGED` 表达。
状态、样式、位置或纯绘制提交结束后，`window_resume_client_config()` 接续先前因等待像素而推迟的正文几何更新。

### DPI 取整

192 DPI 下的物理坐标 `-21` 在 96 DPI 窗口中取整为 `-11`，反向换算得到 `-22`。反复比较物理值会触发无休止的位置同步。
`NtUserGetHostWindowPosFlags()` 在 `win32u` 中把宿主矩形转换到目标 HWND 的 DPI，再比较位置和尺寸。
X11 驱动在布局和解锁时使用同一比较结果。`WM_WINE_WINDOW_STATE_CHANGED` 在目标窗口的 DPI 上下文执行，结束后恢复调用线程上下文。

## 布局与合成

### 附属坐标必须取自同一次布局

在 `WM_WINDOWPOSCHANGING` 中，应用可以先移动阴影，再处理嵌套消息，最后提交主窗位置。
原实现中，`get_frame_position()` 读到主窗旧位置，`get_attached_window_config()` 读到阴影的新请求。布局提前把新绝对位置换算成相对偏移并标记为已处理。
主窗提交时，阴影的 `desired_state.rect == pending_state.rect`，导致驱动跳过重新换算。

例如，主窗从 `(200,200)` 移到 `(500,300)`，阴影本应移到 `(484,284)`。相对于主窗旧位置计算出的偏移是 `(284,84)`。把它再加到主窗新位置上，阴影就到了 `(784,384)`，外框也从 `532×432` 扩大到 `816×516`。

现在，驱动把回调和嵌套消息放在同一次位置事务里。无论内层调用成功还是失败，都等最外层调用结束后再统一换算组内位置。

### 提交顺序

`configure_owned_frame()` 在一次调用中完成四个步骤，返回时释放临时快照。

1. `build_owned_frame_layout()` 读取主体与附属窗口的同一次布局数据，计算边距、子窗位置和堆叠顺序，保留请求原值。
2. `apply_owned_frame_layout()` 提交组内原生窗口位置，随后把快照中的附属请求记为已提交。
3. `prepare_owned_frame_buffer()` 在需要调整大小时合成目标尺寸的缓冲，保证宿主暴露新尺寸前已有对应像素。
4. `submit_owned_frame_config()` 发布边距、尺寸提示和宿主几何请求，按请求序号消费后续回执。

```mermaid
flowchart LR
    request["附属几何变化"] --> layout["布局通知"]
    layout --> measure["测量快照"] --> apply["组内提交"]
    apply --> buffer["准备绘制缓冲"] --> config["宿主几何提交"]
    damage["表面上传 / Damage / Expose"] --> dirty["绘制通知"]
    config --> dirty
    dirty --> paint["合成已提交布局"]
```

布局和绘制分开排队。附属窗口移动时，`request_owned_frame_layout()` 请求重新布局并重画。只有像素变化时，`invalidate_owned_frame()` 直接请求重画。
两者同时发生时，`queue_owned_frame_updates()` 先安排布局，让合成器按已提交的位置复制像素。

`pending` 表示还有工作要做，`queued` 表示已经发出处理这项工作的消息。
例如，窗口线程收到 `WM_X11DRV_CONFIGURE_OWNED_FRAME` 时，位置回调可能还没结束。此时驱动清除排队标记，保留布局请求，等最外层回调结束后再处理。

### 首帧何时可以显示

弹窗的阴影可能先画好。如果这时就让桌面显示整个外框，用户会在正文位置看到一块空白或黑色区域。
如果 WM 支持扩展同步计数器，`begin_frame_sync()` 会把它置为奇数，表示这一帧仍在绘制。

源窗口结束绘制时，`try_complete_frame_sync()` 设置 `frame_sync_ready`。对于正常显示的窗口，驱动还要等首帧像素上传和外框合成都完成。
例如，正文已经画好，但 `frame_update_pending` 仍为真，说明外框还要重画。`paint_owned_frame()` 完成合成后会再次尝试提交。

GDI 绘图与窗口管理使用两条 X11 连接。驱动先在绘图连接上执行 `XSync`，等像素到达 X 服务器，再通过窗口连接回应 WM 的同步请求。此时扩展计数器回到偶数，表示这一帧可以显示。

### 隐藏与重显

窗口管理器撤管时可能改变原生外框的位置，却只发送 `ReparentNotify`。
KWin 对照中，阴影边距为 10 像素，隐藏窗口时外框从 `(390,290)` 移到 `(400,300)`，Win32 仍记录 `(400,300)`。再次映射后的 `ConfigureNotify` 把正文推到了 `(410,310)`。

映射前，驱动从 `desired_state.rect` 扣除已提交的边距恢复位置，保留准备好的尺寸和隐藏期间应用提出的新位置。最大化窗口使用保存的普通矩形及后续状态请求。
WM 首次重挂窗口时可能用临时原点。只有映射确认完成且处于正常状态时，布局才读取原生位置。
早于当前映射请求的回执只确认旧请求，映射后的合法 WM 选位仍然生效。

## 输入与绘制成本

### 边缘命中

原实现把整个外框都设为输入区，阴影会挡住下层点击，主体外接矩形内的圆角缺口又无法命中。直接启动原生缩放还会绕过应用的 `WM_SYSCOMMAND(SC_SIZE)`。
单独设置四块角区曾触发 Mutter 指针约束断言。当前用主体矩形和物理 DPI 对应的系统边框构成连续输入区，并合入可交互附属层。

普通命中找不到接收者时，`WM_WINE_NCHITTEST` 查询原生边缘。结果经过正常的非客户区消息及按键状态处理，
应用可以接受或拒绝 `SC_SIZE`。默认路径复用 `X11DRV_SysCommand()` 与 `_NET_WM_MOVERESIZE`，保留捕获、`WM_ENTERSIZEMOVE`、`WM_EXITSIZEMOVE` 和尺寸约束。
普通分层窗口仍遵循[透明像素及扩展样式规则][layered-input]。

Wine 11.23 的服务端曾在 `is_window_visible()` 中越过根窗口，因父节点为空而丢弃原生事件目标，导致外沿事件落到下层窗口。当前的 Wine 12.0-rc2 沿父链查到可见根窗口即返回成功。

### 合成开销

XComposite 把各层的绘制重定向到独立缓冲，XDamage 通知哪一层发生了变化，XRender 按层级合成透明像素。
同一帧内的多次通知可以合并，但每次合成仍要清空并重画整个外框。拖动时的开销取决于实际合成次数、复制面积和跨连接同步次数。

只重画变化区域时，移动前的位置也需要重画，否则透明层移走后会留下旧像素。窗口缩放和销毁也有同样的问题。
跨连接同步还关系到像素何时可见，以及窗口销毁后能否继续使用原来的绘图资源。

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
| 阴影随正文移动了两次 | `winex11.drv/window.c` 的 `build_owned_frame_layout()` | 检查正文与阴影是否用了同一次布局的坐标。隐藏后重显才偏移时，检查重新映射前扣除了几次边距。 |
| 首帧或缩放时闪黑 | `winex11.drv/bitblt.c`、`frame.c`、`xrender.c`、`window.c` | 依次看正文上传、变化通知、透明合成和同步计数。计数正确时，仍需看那一帧实际显示了什么。 |
| 边缘拖不动或阴影挡住点击 | `winex11.drv/event.c`、`mouse.c`、`window.c` | 先看 `WM_NCHITTEST` 发给了哪个窗口，再看应用如何处理 `SC_SIZE`。标题栏和阴影的输入规则不同。 |
| 还原后又最大化 | `win32u/message.c`、`winex11.drv/window.c` | 对照尺寸和状态回执的先后顺序，看刷新边框时是否重新提交了旧的最大化请求。 |

[窗口与合成测试](../tests/frame-composition/README.md)提供可重复的拖动、缩放和弹窗场景。
主窗与图片预览的窗口关系不同，实际操作见[实机回归的窗口管理部分](../tests/REAL-CLIENT.md#窗口管理)。
具体桌面环境下的现象见[问题处理进度](issue-review.md)。

[layered-input]: https://learn.microsoft.com/en-us/windows/win32/winmsg/window-features#layered-windows
[ewmh-moveresize]: https://specifications.freedesktop.org/wm/latest/ar01s04.html
[ewmh-stacking]: https://specifications.freedesktop.org/wm/latest/ar01s09.html
[xlib-windows]: https://xorg.freedesktop.org/releases/current/doc/libX11/libX11/libX11.html
[wayland-subsurface]: https://wayland.freedesktop.org/docs/html/apa.html#protocol-spec-wl_subsurface
