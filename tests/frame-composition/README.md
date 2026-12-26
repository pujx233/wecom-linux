# 窗口与合成测试

优先使用[隔离回归入口](../README.md#统一入口)。以下命令在 `tests/frame-composition/` 目录执行。常规用例在独立显示会话和空白 Wine 用户目录中运行，保存实际组件指纹。niri 和 KWin 的额外环境要求见[桌面专项](#niri-与-kwin)。

- 正式回归用 `window-stack`、`window-placement` 检查层级和会议定位，用 `scale-return`、`fixed-display-dpi` 检查固定 DPI 下的缩放变化。
- 位置回执重入和绘制期间的尺寸更新分别由开发组 `host-reentry-32/64`、`paint-resume-32/64` 检查。
- 开启运行中 DPI 跟踪的组属于实验专项。各组级别和完整名称见[选组说明](../README.md#选择范围)。

## 运行

首帧、附属坐标、同步和形状裁剪脚本会自行准备目录。下列命令为独立示例，每次运行请指定新的输出目录。

```sh
python3 run-attached-anchor.py --runtime /absolute/wine --output /absolute/new-qa
python3 run-frame-sync.py --runtime /absolute/wine --output /absolute/new-qa
python3 run-frame-sync-reuse.py --runtime /absolute/wine --output /absolute/new-qa
python3 run-shape-clip.py --runtime /absolute/wine --output /absolute/new-qa
WECOM_QA_SCALE=2 python3 run-first-transaction.py /absolute/new-qa /absolute/wine first
WECOM_QA_SCALE=2 python3 run-first-transaction.py /absolute/new-qa /absolute/wine cancel --cancel
```

其他脚本通过 `WECOM_QA_ROOT` 选择已标记的测试目录，每组使用单独目录：

```sh
export WECOM_QA_ROOT=/absolute/new-qa
mkdir "$WECOM_QA_ROOT"
touch "$WECOM_QA_ROOT/.wecom-frame-qa"
ln -s /absolute/wine "$WECOM_QA_ROOT/wine"
python3 run-maximize.py --scale 1 --workarea-cycle --fullscreen
```

目录中不能有运行中的测试进程。需要 GNOME/Mutter、Xwayland、PipeWire、GStreamer 的
PipeWire/PNG 插件、Python GI/Pillow 和双架构 MinGW。`run-suite.py` 负责逐组创建这些目录。

## 合成与坐标

`shape` 在创建任何附属窗口前，保持正文的位置和大小不变，移除再恢复 `WS_THICKFRAME`。
每一步都用 `SWP_FRAMECHANGED` 提交，核对 Win32 矩形、X11 正文偏移、外框尺寸和四边的 `_GTK_FRAME_EXTENTS`。
边框变化时应更新外框输入区域，再次提交相同样式时不应重复更新。无缩放边框时，单独将正文裁剪到 160×240 再恢复到 320×240，逐步核对外框输入区和正文边界，窗口位置和大小保持不变。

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

| 脚本 | 检查内容 |
| --- | --- |
| `run-first-transaction.py` | 装饰窗口先画、正文延迟时不提前完成 XSync，正文上传后提交。`--cancel` 检查未画即关闭、重开和再次绘制；`--odd-size --compact` 检查奇数尺寸在 100%/200% 下的宿主取整、Win32 几何和可见像素。 |
| `run-attached-anchor.py` | owner 提交前后更新、原生位置领先 Win32 的附属更新、独立弹窗的绝对定位；核对外框和各层几何。 |
| `run-frame-sync.py` | 调整尺寸时比对原生回执前后的像素和同步计数。 |
| `run-frame-sync-reuse.py` | 检查缓冲复用和同步完成顺序，单独更改装饰窗的几何不应触发主体绘制。 |
| `run-paint-resume.py` | 最大化状态先于几何确认，正文尚未重画时允许尺寸更新，检查完成计数、外框身份、静止请求和普通状态还原。 |
| `run-resize-drawable.py` | 重复请求超出最小和最大尺寸的矩形，再拒绝缩放和移动。每个请求只拒绝一次，外框、正文、客户区一致，后续合法缩放与最大化能按新尺寸绘制。 |
| `run-resize-extents.py` | 正文与边距变化、真实几何确认、原生几何不变的提交，以及基础/扩展同步计数。 |
| `run-foreign-frame.py` | 外进程八次 GDI 更新，包含宿主 resize 回调中的重入；同时检查源 pixmap 与合成像素。 |
| `run-shape-clip.py` | 故意污染 backing pixmap 的形状外区域；源污染保留，合成目标必须透明，缓冲复用不得积累残留。 |

`AnchorOrderShadow;AnchorOrderTitle` 显式声明为附属类，只有 shadow 声明为装饰；独立弹窗不声明。
这样分别检查 owner 相对布局和屏幕绝对定位，不把所有 owned 窗口当成装饰。

`run-resize-extents.py` 默认冻结私有 WM 后提交真实移动，等待正确确认。
`WECOM_QA_STATIONARY=1` 检查几何未变，`WECOM_QA_NO_EXTENDED_SYNC=1` 检查只有基础同步，
`WECOM_QA_DELAY_WM=0` 检查正常直接提交。基础模式公布一个计数器，扩展模式公布两个。

## 输入与生命周期

| 脚本 | 检查内容 |
| --- | --- |
| `run-frame-resize-input.py` | 按外框的 `_NET_WM_PID` 核对实际加载的 `win32u.so` 和 `winex11.so`。启用标题栏角色，确认标题栏与正文共用外框，拖动前后原点和宽度一致。32/64 位与 100%/133%/200% 下检查八方向、圆角、主体和标题按钮点击、连续输入形状、指针约束、阴影穿透及应用拒绝缩放。达到最小宽度或高度后继续内拖，另一边应能跟随指针。收到应用处理缩放命令的确认后再移动指针。按住不动时修正计数保持稳定，松手后核对矩形、按键和进入退出消息。 |
| `run-popup-input.py` | 普通与非分层透明窗口接收完整点击，分层透明窗穿透；不激活菜单保留 owner 焦点，点击命令可执行；预览在 owner 上方。 |
| `run-popup-focus.py` | 32/64 位非受管 owned 弹窗主动持有焦点时，20 次采样保持前台且可见；核对原生 override-redirect 和实际驱动 inode。 |
| `run-frame-roles.py` | 双架构内容与装饰角色、完整类名与近似类名、未声明弹窗、WS_CHILD、晚创建、隐藏重显、纯绘制、换 owner/解绑、销毁重建；顶层转 child 清除 native 属性并在恢复顶层时重建；visual 重建保留独立 frame；Win32 owner/parent 与 X11 父节点一致；0×0 窗口原生尺寸合法。 |
| `run-frame-remap.py` | 私有 Xvfb 与 EWMH WM 按声明的 GTK 边距模拟撤管重挂；覆盖重复显示、隐藏时显式移动、无阴影/无外框、最大化还原，以及首次 Map 的旧 Configure 积压、坐标回读、合法 WM 选位，共双架构 26 例。 |
| `run-create-reparent.py` | WM_NCCREATE / WM_CREATE 中改样式或 parent；窗口保持 XID，最终尺寸、父节点和框架正确。 |
| `run-card-stack.py` | 普通、重显、最大化、还原、同 owner 预览和外部应用插入；检查原生顺序、像素、点击归属及稳定后不持续纠正。 |
| `run-native-size.py` | 从源码抽取尺寸转换函数，UBSan 检查零值、负值、65535/65536 和 INT32 跨端边界。 |

`run-create-reparent.py` 用 `GetAncestor(GA_PARENT)` 区分 parent 与 owner；就绪后通过消息队列确认状态。

重显回归的 WM 在 Withdrawn 后把窗口重挂根窗口，按 `_GTK_FRAME_EXTENTS` 改变坐标，
该阶段只发送重挂事件；下一次 Map 再回报几何。测试检查 Win32、正文与外框各自的坐标，
无边距窗口采用零位移对照，隐藏期间的新位置请求和首次 Map 位置也必须生效。

```sh
python3 run-frame-remap.py --runtime /absolute/wine --output /absolute/new-qa --bits 32
python3 run-frame-remap.py --runtime /absolute/wine --output /absolute/another-qa --bits 64
```

`run-popup-focus.py --bits 32` 或 `--bits 64` 使用已标记的 `WECOM_QA_ROOT`、200% 私有桌面和空白 prefix。
`--expect-focus-loss` 专用于验证旧驱动负例，要求真实失焦并隐藏；该结果不计作新版功能通过。
成功的 CreateWindowEx 不要求清除先前 LastError。`run-native-size.py` 使用
`--source /absolute/patched-source --out /absolute/new-qa`，不启动 Wine。

## 最大化与显示变化

`run-state-refresh.py` 在私有 Xvfb 和受控 EWMH 窗口管理器中分别投递状态与几何回执。
Win32 窗口暂缓 `SC_RESTORE`，在仍保留旧最大化样式时执行 layered 刷新或任务栏 Add/Delete。
测试等待宿主实际确认请求，检查刷新不重新请求最大化、没有新事件时恢复回调计数不增长；
随后完成还原，并确认应用主动移动、缩放和最大化仍然生效。
两种回执顺序、四种入口、有无外框和双架构共 32 个刷新用例，结果保存运行库指纹。
另有双架构 4 个首次映射用例：WM 暂缓首次 Normal 确认，应用只发出一次最大化请求；
确认返回后必须只发出一次原生最大化，保持 Win32 与宿主的状态、矩形一致，不出现非请求的恢复命令，
随后主动还原须回到原来的普通矩形。
每个架构还包含四个共享外框的状态恢复用例：应用暂缓最大化命令，随后通过公开 API 接受最大化样式。
四个入口分别是仅提交样式、普通边框刷新、纯 `UpdateLayeredWindow` 绘制和
`SetLayeredWindowAttributes` 属性更新。没有新的宿主配置或重复最大化请求时，
正文也必须同步到已经确认的宿主尺寸，且外框身份、还原矩形和静止回调计数正常。
完整运行每个架构各 22 例。

```sh
python3 run-state-refresh.py --runtime /absolute/wine --output /absolute/new-qa --bits 32
python3 run-state-refresh.py --runtime /absolute/wine --output /absolute/another-qa --bits 64
```

`--operation`、`--order` 和 `--frames` 可单独选择失败组合。旧包对照使用相同断言，
日志最多保存 1 MiB，记录总接收字节数，避免忙循环占满磁盘。
`--initial-map-only` 单独运行首次映射用例。等待完成只分发同一实例的消息，不重发最大化请求。
`--deferred-max-only` 单独运行共享外框的位置事务恢复用例。
该测试固定协议时序；真实拖动和呈现还在 GNOME 46 X11、GNOME XWayland 与 KWin 中验证。

`run-odd-geometry.py` 由私有 WM 设置负奇数位置和奇数尺寸，再发送新的正奇数几何。
32/64 位分别覆盖 DPI 不感知、系统感知、逐显示器感知和有无外框，共 12 例。
测试读取实际窗口及显示器 DPI，按整数映射核对 Win32 矩形，同时严格核对宿主原始目标。
静止期间窗口位置回调、移动、尺寸消息及原生配置请求计数应保持稳定；后续应用主动定位仍须生效。
不感知 DPI 的共享外框窗口还在逐显示器感知的线程中泵消息，检查窗口坐标不随泵线程上下文改变。

```sh
python3 run-odd-geometry.py --runtime /absolute/wine --output /absolute/new-qa --bits 32
python3 run-odd-geometry.py --runtime /absolute/wine --output /absolute/another-qa --bits 64
```

`run-maximize.py` 使用 3200×2000 和 3840×2160 双屏，覆盖主副屏交换、负原点、位置偏移、
popup/overlapped、阴影和关闭共享框架。窗口返回相对监视器的最大化约束，工作区由标准 dock strut 公布。
同时核对 Win32 提议、最终矩形、X11 主体/框架、目标屏幕和原生最小化状态。
还原必须回到原矩形，可见 configure 事件不得把外框瞬间撑大或缩到正文以下。

```sh
python3 run-maximize.py --scale 1
python3 run-maximize.py --scale 2 --workarea-cycle
python3 run-maximize.py --scale 1 --workarea-cycle --fullscreen
```

`--workarea-cycle` 在七种组合下各做三轮面板隐藏/恢复，并发送无尺寸变化的更新。
期望矩形读取宿主 `_GTK_WORKAREAS_D0`。`--fullscreen` 增加普通主动全屏和保留 WS_MAXIMIZE 的全屏，
检查退出后恢复。原有失败保留在严格结果中，失败退出码为 1。
`negative-default-limits` 与自定义约束使用同样的严格判定，任何尺寸跳变也会使该组失败。
`--reentrant-fullscreen` 检查宿主 WM_SIZE 内的应用全屏请求；`--pending-native-minimize` 和 `--pending-native-restore` 用 `GetUpdateRect` 确认正文有待绘制区域，再检查原生最小化与恢复。
`run-display-removal.py` 覆盖显示器移除后的重绑定、裁切及恢复。

## niri 与 KWin

niri 的形状裁剪用现有私有会话运行：

```sh
python3 run-shape-clip.py --runtime /absolute/wine --output /absolute/private-qa/result \
  --existing-niri --fixture /absolute/shape-clip.exe
```

父目录应带测试标记，脚本仍创建空白 prefix。GNOME 控制组也需运行：其旧版可能通过，
不能据此代替 niri 的裁剪验证。

KWin 使用 `run-kwin-first-transaction.py --runtime /absolute/wine --output /absolute/private-qa/result`。
父目录带 `.wecom-frame-qa`，会话启用截图 API。正文未就绪时要求计数为 0、
`_XWAYLAND_ALLOW_COMMITS=0` 且合成保持 owner 背景；正文完成后才显示目标颜色并允许提交。
首次打开和两次重开都检查，且核对已加载驱动 inode。默认逻辑高度 1108，可用 `--logical-height` 指定。
环境、输出和实际缩放另存报告；真实菜单焦点与点击可用 `popup-input.exe menu` 配合原生 Wayland 输入验证。

## 跨线程标题栏定位

`run-attached-anchor.py` 检查同线程位置提交与回调重入。`run-frame-move-race.py` 把正文和标题栏放在不同线程，暂停正文线程处理宿主通知，分别检查移动、缩放和延迟创建。四组均通过 `run-suite.py --level development` 选择。

| 组名 | 检查内容 |
| --- | --- |
| `caption-pending-move` | 正文移动请求尚未获 WM 确认时，先更新标题栏。外框移动后、正文消费通知前和消费后，检查原生子窗口的位置 |
| `caption-pending-resize` | 正文调整宽度期间移动外框。标题栏先记录目标宽度，正文提交时才改变原生子窗口宽度 |
| `caption-create-after-move` | WM 移动外框后、正文处理通知前创建标题栏，核对父窗口、原点和缩放边距 |
| `caption-drag-style` | 在拖动开始回调中移除 `WS_THICKFRAME`。释放鼠标后确认正文矩形未变、四边边距归零、标题栏仍与正文对齐 |

设计说明见 [共享外框](../../docs/window-management-refactor.md)，实机验收清单见 [REAL-CLIENT.md](../REAL-CLIENT.md)。
