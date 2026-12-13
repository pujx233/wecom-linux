# 窗口与合成测试

优先使用[隔离回归入口](../README.md#统一入口)。以下命令在 `tests/frame-composition/` 目录执行。常规用例在独立显示会话和空白 Wine 用户目录中运行，保存实际组件指纹。niri 和 KWin 的额外环境要求见[桌面专项](#niri-与-kwin)。

- 正式回归用 `window-stack`、`window-placement` 检查层级和会议定位，用 `scale-return`、`fixed-display-dpi` 检查固定 DPI 下的缩放变化。
- 位置回执重入和绘制结束后恢复几何分别由开发组 `host-reentry-32/64`、`paint-resume-32/64` 检查。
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

| 脚本 | 检查内容 |
| --- | --- |
| `run-first-transaction.py` | 阴影先画、正文延迟时不提前完成 XSync；上传和合成后提交。`--cancel` 检查未画即关闭、重开和再次绘制；`--odd-size --compact` 检查奇数尺寸在 100%/200% 下的宿主取整、Win32 几何和可见像素。 |
| `run-attached-anchor.py` | owner 提交前后更新、原生位置领先 Win32 的附属更新、独立弹窗的绝对定位；核对外框和各层几何。 |
| `run-frame-sync.py` | resize 复用 surface 后，未分发合成消息时保留旧像素和奇数计数，分发后更新像素并完成计数。 |
| `run-frame-sync-reuse.py` | 五阶段布局与缓冲复用的计数、像素和完成顺序。 |
| `run-paint-resume.py` | 最大化状态先于几何确认、正文全窗重绘期间暂缓几何；绘制完成后同步正文，检查外框身份、静止请求与回调计数及普通状态还原。 |
| `run-resize-drawable.py` | 先更新绘制子窗口，再合成新尺寸，避免复制旧尺寸内容。 |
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
| `run-frame-resize-input.py` | 32/64 位与 100%/133%/200% 下的八方向、圆角、主体和标题按钮点击、连续输入形状、指针约束、阴影穿透及应用拒绝缩放；检查命中、按键、系统命令和进入退出消息，记录实际加载组件指纹。 |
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
`--reentrant-fullscreen` 检查宿主 WM_SIZE 内的应用全屏请求；`--pending-native-minimize` 检查待绘制时的原生最小化与恢复。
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

## 历史实验

`run-frame-move-race.py` 针对旧版自动合并窗口实现，与当前显式附属类协议不一致，仅作定位参考；当前附属坐标契约由 `run-attached-anchor.py` 覆盖。设计说明见 [docs/design-notes.md](../../docs/design-notes.md)，实机验收清单见 [REAL-CLIENT.md](../REAL-CLIENT.md)。
