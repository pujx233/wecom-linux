# 窗口与合成测试

从[隔离回归入口](../README.md#统一入口)选择测试组。独立运行单个脚本时，在 `tests/frame-composition/` 目录执行下文命令。
共享外框的设计依据见[设计说明](../../docs/window-management-refactor.md)。登录后的窗口操作见[实机清单](../REAL-CLIENT.md#窗口管理)。

| 现象 | 优先检查 |
| --- | --- |
| 标题栏错位、圆角发黑、放大窗口时闪黑 | [合成与坐标](#合成与坐标)、[跨线程标题栏定位](#跨线程标题栏定位) |
| 边角拖不动、弹窗抢焦点、重显位置改变 | [输入与生命周期](#输入与生命周期) |
| 会议窗口选错屏、切窗后互相遮挡 | `window-placement`、`window-stack` |
| 最大化后无法还原、缩放后窗口变大 | [最大化与显示变化](#最大化与显示变化)、`scale-return`、`fixed-display-dpi` |
| 位置回调重入、等待绘制时调整尺寸 | 开发组 `host-reentry-32/64`、`paint-resume-32/64` |
| 只在特定桌面出现黑斑或首帧异常 | [niri 与 KWin](#niri-与-kwin) |

## 运行

常规用例在独立显示会话和空白 Wine 用户目录中运行，记录实际加载的组件。
按需准备 GNOME/Mutter、XWayland、PipeWire、GStreamer 的 PipeWire 和 PNG 插件、Python GI、Pillow 与两种架构的 MinGW。
默认缩放组固定启动 DPI，运行中 DPI 跟踪另见[实验专项](../README.md#实验专项中的动态-dpi)。

以下脚本会创建自己的目录。用实际 Wine 路径替换 `/absolute/wine`，为每次执行指定新目录。

```sh
python3 run-attached-anchor.py --runtime /absolute/wine --output /absolute/anchor
python3 run-frame-sync.py --runtime /absolute/wine --output /absolute/sync
python3 run-shape-clip.py --runtime /absolute/wine --output /absolute/shape
WECOM_QA_SCALE=2 python3 run-first-transaction.py /absolute/first /absolute/wine first
WECOM_QA_SCALE=2 python3 run-first-transaction.py /absolute/cancel /absolute/wine cancel --cancel
```

使用 `WECOM_QA_ROOT` 的脚本要求测试目录有 `.wecom-frame-qa` 标记和 `wine` 链接。`run-suite.py` 会为每组准备独立目录。
单独运行时按下例创建，不要复用有测试进程在运行的目录。

```sh
export WECOM_QA_ROOT=/absolute/new-qa
mkdir "$WECOM_QA_ROOT" &&
  touch "$WECOM_QA_ROOT/.wecom-frame-qa" &&
  ln -s /absolute/wine "$WECOM_QA_ROOT/wine" &&
  python3 run-maximize.py --scale 1 --workarea-cycle --fullscreen
```

## 合成与坐标

### 正文边界

`shape` 在创建任何附属窗口前，保持正文的位置和大小不变，移除再恢复 `WS_THICKFRAME`。
每一步都用 `SWP_FRAMECHANGED` 提交，核对 Win32 矩形、X11 正文偏移、外框尺寸和四边的 `_GTK_FRAME_EXTENTS`。
边框变化时应更新外框输入区域，再次提交相同样式时不应重复更新。无缩放边框时，单独将正文裁剪到 160×240 再恢复到 320×240，逐步核对外框输入区和正文边界，窗口位置和大小保持不变。

### 标题栏混色与输入

`frame-compositor` 通过 `run-shape-clip.py --caption` 检查标题栏的不透明、半透明、近乎透明和完全透明区域。

- 对 320×32 的标题栏交替上传宽 321 和 322 像素的位图。检查左侧色块和右侧三个按钮的边界均不移动。单独更新源图最右侧一个像素时，只有标题栏最右侧的对应像素应改变。
- 正文在圆角与矩形间切换。标题栏从圆角主窗换到矩形主窗后，分别检查挂接、解绑和再次挂接的角落像素与命中。
- 移除缩放边框后只改变正文区域，再单独重绘正文并恢复区域。逐步核对正文、标题栏和外框的显示与输入边界，保持窗口位置和尺寸不变。
- 对 320×32 的标题栏上传 319×31 的位图。常规上传成功，布局保持不变，右边和下边露出正文。指定 `ULW_EX_NORESIZE` 时须拒绝尺寸不符的上传。
- 首帧指定 `SourceConstantAlpha=128`。局部更新时改动脏矩形外的源像素，检查旧像素按新透明度混色。再覆盖无效源矩形、同窗口 DC 的透明度归零与恢复、仅移动和正文单独重绘。
- 标题栏分别缩到零尺寸和仅高度为零再恢复，检查空边界、原始像素、应用裁剪及点击范围。恢复前不重新上传标题栏位图。
- 用 `XDamage` 检查单点更新没有重画远处的像素。标题颜色或透明度变化时，同一采样点应只写入一次。
- 监听外框的 `ShapeNotify`。最右侧像素从透明变为不透明时应收到通知。仅改变不透明像素的颜色时，外框输入区域无需更新，不应收到通知。
- 用 `libXdamage.so.1` 对比大小和形状相同的两次上传。同时改变颜色和整体透明度时，绘制次数应与只改颜色相同，最终像素应符合混色预期。
- 移除和恢复缩放边框、进入和退出全屏、更换所属窗口，逐次核对 X11 原点、Win32 矩形与 `WindowFromPoint`。在隔离 Mutter 中点击新窗口的标题栏，检查消息接收者和局部坐标。主体仅调整尺寸时，在位置回调内移动标题栏，回调结束后两者应重新对齐。
- 反复隐藏再显示装饰窗口，Win32 的显示状态仍生效，X11 保持未映射，主体不收到额外的几何变化。

`frame-compositor-dpi` 用 32 位程序在 120 DPI 下创建标题栏，临时切到 96 DPI 上传 319×31 位图。恢复调用线程上下文后，标题栏应保持 320×32，位置与命中不变，最后一个有效像素和露出正文的边缘均须符合预期。

### 绘制与同步

| 脚本 | 检查内容 |
| --- | --- |
| `run-first-transaction.py` | 装饰窗口先画、正文延迟时不提前完成 XSync，正文上传后提交。`--cancel` 检查未画即关闭、重开和再次绘制。`--odd-size --compact` 检查奇数尺寸在 100%/200% 下的宿主取整、Win32 几何和可见像素 |
| `run-attached-anchor.py` | 所有者提交前后更新附属层，覆盖原生位置领先 Win32 和独立弹窗绝对定位。核对外框与各层坐标 |
| `run-frame-sync.py` | 调整正文尺寸时检查缓冲复用、回执前后的像素和同步计数。单独调整隐藏装饰窗的尺寸后，正文像素和同步计数应保持不变 |
| `run-paint-resume.py` | 最大化状态先于几何确认，正文尚未重画时允许尺寸更新，检查完成计数、外框身份、静止请求和普通状态还原 |
| `run-resize-drawable.py` | 重复请求超出最小和最大尺寸的矩形，再拒绝缩放和移动。每个请求只拒绝一次，外框、正文、客户区一致，后续合法缩放与最大化能按新尺寸绘制 |
| `run-resize-extents.py` | 正文与边距变化、真实几何确认、原生几何不变的提交，以及基础/扩展同步计数 |
| `run-foreign-gl.py` | 跨进程 GL 和 GDI 更新、晚挂接与只读 DC。暂停绘制进程，检查系统窗口色、显式背景刷、右缘深色标记、真实黑色和重叠条带。两次扩窗后分别一次和分步放开圆角区域，核对原标记和中途写入的标记 |
| `run-foreign-frame.py` | 其他进程执行八次 GDI 更新，包含宿主调整尺寸时的回调重入。同时检查源位图和合成像素 |
| `run-shape-clip.py` | 在后备位图的形状外写入颜色。源位图保留颜色，合成目标必须透明，反复复用缓冲不得出现残影 |

`AnchorOrderShadow;AnchorOrderTitle` 声明了两个附属类。只有 `AnchorOrderShadow` 属于装饰，独立弹窗不在声明中。前两者相对所有者定位，独立弹窗按屏幕绝对坐标定位。

`run-resize-extents.py` 默认暂停私有窗口管理器（WM） 后提交真实移动，等待 WM 确认新位置。
`WECOM_QA_STATIONARY=1` 检查几何未变，`WECOM_QA_NO_EXTENDED_SYNC=1` 检查只有基础同步，
`WECOM_QA_DELAY_WM=0` 检查正常直接提交。基础模式公布一个计数器，扩展模式公布两个。

## 输入与生命周期

### 边缘拖动与点击

`run-frame-resize-input.py` 根据外框的 `_NET_WM_PID` 核对实际加载的 `win32u.so` 和 `winex11.so`。
标题栏与正文应共用外框，拖动前后原点和宽度一致。在 32 位和 64 位程序中分别检查 100%、133%、200% 缩放。

1. 从四边、四角和圆角区域拖动，检查输入形状是否连续、指针约束和阴影穿透是否正确。单击正文及标题栏按钮，核对消息归属。
2. 等应用确认已处理缩放命令后再移动指针。达到最小宽度或高度后继续向内拖动，对边应能跟随指针。另测应用拒绝缩放的情况。
3. 按住不动时，尺寸修正次数应保持稳定。松手后核对窗口矩形、按键和进入、退出缩放的消息。

### 弹窗和层级

| 脚本 | 预期结果 |
| --- | --- |
| `run-popup-input.py` | 普通窗口与非分层透明窗口接收完整点击，分层透明窗口穿透。菜单不抢所有者的焦点，命令可点击，预览位于所有者上方 |
| `run-popup-focus.py` | 32 位与 64 位的非受管弹窗主动持有焦点时，20 次采样均在前台且可见。核对原生 `override-redirect` 和实际驱动 inode |
| `run-card-stack.py` | 普通、重显、最大化、还原、同一所有者的预览与外部应用插入时，窗口顺序、画面和点击目标一致。稳定后不再反复纠正层级 |
| `run-create-reparent.py` | 在 `WM_NCCREATE` 或 `WM_CREATE` 回调内更换样式或父窗口，保留 XID。通过消息队列确认就绪，用 `GetAncestor(GA_PARENT)` 区分父窗口和所有者，检查尺寸和外框 |
| `run-native-size.py` | 从源码提取尺寸转换函数，用 UBSan 检查零、负值、65535 与 65536 边界，以及 32 位有符号整数两端的运算 |

`run-popup-focus.py --bits 32` 或 `--bits 64` 使用标记过的 `WECOM_QA_ROOT` 和空白 prefix，Wine DPI 为 192。
`--expect-focus-loss` 只用于旧驱动对照，必须观察到失焦和隐藏。创建窗口成功时，`CreateWindowEx` 无需清除之前的 `LastError`。
`run-native-size.py --source /absolute/patched-source --out /absolute/new-qa` 不启动 Wine。

### 窗口角色与重显

`run-frame-roles.py` 用两种架构核对内容与装饰角色。对照完整类名、近似类名、未声明的弹窗和 `WS_CHILD`，覆盖晚创建、隐藏重显、单独绘制、更换所有者、解绑、销毁与重建。
顶层窗口变为子窗口时应清除原生顶层属性，恢复顶层后重新建立。更换 X11 visual 时应保留独立外框。
核对 Win32 所有者、父窗口和 X11 父节点之间的对应关系。逻辑尺寸为 0 × 0 时，原生尺寸仍应合法。

`run-frame-remap.py` 在独立 Xvfb 中模拟 WM 撤管。窗口进入 `Withdrawn` 后，WM 将它重新挂到根窗口，按 `_GTK_FRAME_EXTENTS` 调整坐标。
此时只发送重挂事件，下次映射才报告位置。比较 Win32、正文和外框的坐标，确认重显后回到请求的位置。无边距时采用零位移对照。

默认两种架构合计 26 例，覆盖重复显示、隐藏期间显式移动、无阴影、无外框、最大化还原，以及首次映射时积压的 `ConfigureNotify`、坐标回读与 WM 主动选位。
加 `--full-workarea` 可检查工作区占满显示器时的最大化还原。

```sh
python3 run-frame-remap.py --runtime /absolute/wine --output /absolute/remap32 --bits 32
python3 run-frame-remap.py --runtime /absolute/wine --output /absolute/remap64 --bits 64
```

## 最大化与显示变化

### 状态和位置回执

`run-state-refresh.py` 在私有 Xvfb 和受控的 EWMH 窗口管理器中改变回执顺序。每种架构默认运行 22 例。

| 场景 | 每种架构 | 操作与预期 |
| --- | ---: | --- |
| 暂缓还原 | 16 | 用初始原生矩形指定还原位置。分别让状态回执或位置回执先到，分别测试有无共享外框。应用暂缓 `SC_RESTORE`，仍保留最大化样式时，执行两种分层窗口刷新或增删任务栏条目。刷新不得重发最大化，静止后回调次数不再增长。还原后仍能主动移动、缩放和最大化 |
| 首次映射 | 2 | 暂缓首次 `NormalState` 确认，应用只请求一次最大化。确认后仅发送一次原生最大化，Win32 和宿主状态、矩形一致，不额外还原。主动还原后回到普通矩形 |
| 共享外框延迟接受最大化 | 4 | 应用暂缓最大化命令，再通过公开接口接受最大化样式。分别只提交样式、刷新边框、调用 `UpdateLayeredWindow` 绘制或调用 `SetLayeredWindowAttributes` 更新属性。无需宿主再次配置，正文即应采用已确认的尺寸。外框身份、还原矩形和静止后的回调计数正确 |

```sh
python3 run-state-refresh.py --runtime /absolute/wine --output /absolute/refresh32 --bits 32
python3 run-state-refresh.py --runtime /absolute/wine --output /absolute/refresh64 --bits 64
```

- 用 `--operation`、`--order` 和 `--frames` 选择刷新操作、回执顺序和外框模式。对照新旧运行库时使用相同断言。日志最多保存 1 MiB，另记接收总字节数。
- `--initial-map-only` 单独检查首次映射。启用共享外框时，另延迟窗口 B 的映射确认，让 A 请求排到 B 下方。等待期间只分发消息，不重发请求，确认后核对 Win32 和 X11 的顺序。
- `--deferred-max-only` 单独检查延迟接受最大化的四个入口。实际拖动和呈现另在 GNOME 46 X11、GNOME XWayland 或 KWin 中验证。

### 奇数坐标与 DPI

`run-odd-geometry.py` 先让 WM 把窗口移到负奇数坐标并设置奇数宽高，再移到正奇数坐标。
32 位和 64 位程序各覆盖三种 DPI 感知模式（不感知、系统感知、逐显示器感知），分别测试有无共享外框，共 12 例。
测试读取实际窗口及显示器 DPI，按整数映射核对 Win32 矩形，同时严格核对宿主原始目标。
静止期间窗口位置回调、移动、尺寸消息及原生配置请求计数应保持稳定。后续应用主动定位仍须生效。
对不感知 DPI 且启用共享外框的窗口，另由逐显示器感知的线程分发消息，窗口坐标不应随线程的 DPI 上下文改变。

```sh
python3 run-odd-geometry.py --runtime /absolute/wine --output /absolute/new-qa --bits 32
python3 run-odd-geometry.py --runtime /absolute/wine --output /absolute/another-qa --bits 64
```

### 最大化与全屏

`run-maximize.py` 使用 3200×2000 和 3840×2160 双屏，覆盖主副屏交换、负原点、位置偏移、
弹窗、普通重叠窗口、阴影和关闭共享外框的情况。窗口返回相对显示器的最大化约束，面板通过 `_NET_WM_STRUT_PARTIAL` 声明占用区域。
同时核对 Win32 提议尺寸、最终矩形、X11 正文和外框、目标屏幕与原生最小化状态。
还原后必须回到原矩形。窗口可见时，配置事件不得把外框瞬间撑大或缩到比正文小。
以下三种配置各使用一个新的[测试目录](#运行)。

```sh
python3 run-maximize.py --scale 1
python3 run-maximize.py --scale 2 --workarea-cycle
python3 run-maximize.py --scale 1 --workarea-cycle --fullscreen
```

`--workarea-cycle` 在七种组合下各做三轮面板隐藏和恢复，并发送无尺寸变化的更新。
期望矩形读取宿主 `_GTK_WORKAREAS_D0`。`--fullscreen` 增加普通主动全屏和保留 `WS_MAXIMIZE` 的全屏，检查退出后的恢复。
`negative-default-limits` 与自定义约束使用相同判定。尺寸跳变时该组失败，退出码为 1。
`--reentrant-fullscreen` 检查 `WM_SIZE` 回调内的应用全屏请求。`--pending-native-minimize` 和 `--pending-native-restore` 用 `GetUpdateRect` 确认正文有待绘制区域，再检查原生最小化与恢复。
`run-display-removal.py` 覆盖显示器移除后的重绑定、裁切及恢复。

## niri 与 KWin

在已有的独立 niri 会话中检查形状裁剪。

```sh
python3 run-shape-clip.py --runtime /absolute/wine --output /absolute/private-qa/result \
  --existing-niri --fixture /absolute/shape-clip.exe
```

`NIRI_SOCKET` 应位于 `XDG_RUNTIME_DIR` 内。后者的父目录需包含 `.wecom-frame-qa` 标记，输出目录也应位于该父目录下。脚本另建空白 prefix。
旧版在 GNOME 下也可能通过，应在 niri 直接验证裁剪，再用 GNOME 对照。

在已启用截图 API 的独立 KWin 会话中运行。输出目录的父目录需带 `.wecom-frame-qa` 标记。

```sh
python3 run-kwin-first-transaction.py --runtime /absolute/wine --output /absolute/private-qa/result
```

正文未就绪时要求计数为 0、
`_XWAYLAND_ALLOW_COMMITS=0` 且合成画面仍显示所有者窗口的背景。正文完成后才显示目标颜色并允许提交。
首次打开和两次重开都检查，且核对已加载驱动 inode。默认逻辑高度 1108，可用 `--logical-height` 指定。
环境、输出和实际缩放另存报告。真实菜单焦点与点击可用 `popup-input.exe menu` 配合原生 Wayland 输入验证。

## 跨线程标题栏定位

`run-attached-anchor.py` 检查同线程位置提交与回调重入。`run-frame-move-race.py` 把正文和标题栏放在不同线程，暂停正文线程处理宿主通知，分别检查移动、缩放和延迟创建。通过 `run-suite.py --level development` 选择下列四组。

| 组名 | 检查内容 |
| --- | --- |
| `caption-pending-move` | 正文移动请求尚未获 WM 确认时，先更新标题栏。外框移动后、正文处理通知前后，检查原生子窗口的位置 |
| `caption-pending-resize` | 正文调整宽度期间移动外框。标题栏先记录目标宽度，正文提交时才改变原生子窗口宽度 |
| `caption-create-after-move` | WM 移动外框后、正文处理通知前创建标题栏，核对父窗口、原点和缩放边距 |
| `caption-drag-style` | 在拖动开始回调中移除 `WS_THICKFRAME`。释放鼠标后确认正文矩形未变、四边边距归零、标题栏仍与正文对齐 |
