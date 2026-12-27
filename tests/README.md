# 隔离回归测试

[run-suite.py](run-suite.py) 在独立目录中验证启动器和 Wine。需要桌面时，脚本使用隔离会话和空白 Wine 用户目录（prefix），无需登录企业微信。
登录后的聊天、邮件和会议按[实机清单](REAL-CLIENT.md)另测。复现特定版本的 GNOME 或 KDE 问题时，可使用[桌面虚拟机](environments/README.md)。

## 选择范围

| 目的 | 参数 | 检查范围 |
| --- | --- | --- |
| 快速自测 | `--quick` | 正式组中的核心路径 |
| 验证默认配置 | 不指定级别或 `--level release` | 启动、升级、输入、窗口、多屏等日常操作和已知回归 |
| 排查实现细节 | `--level development` | 回调重入、绘制暂停、回执乱序、跨架构调用等 |
| 验证动态 DPI | `--level experimental` | 显式开启运行中 DPI 跟踪，检查开关、窗口位置、尺寸和绘制 |
| 同时运行三个级别 | `--level all` | 正式、开发和实验组分级统计 |

用 `--list-cases` 查看当前参数选中的组，用 `--catalog` 查看全部组的级别、快速标记和附加条件。列组不需要安装包、源码或输出目录。
以下命令均在仓库根目录执行。

```sh
python3 tests/run-suite.py --list-cases
python3 tests/run-suite.py --quick --list-cases
python3 tests/run-suite.py --level development --list-cases
python3 tests/run-suite.py --level experimental --list-cases
python3 tests/run-suite.py --catalog
```

复测单项时，在所选级别内指定 `--case 组名`。例如用 `--case scale-return` 检查默认缩放，用
`--level experimental --case frame-dpi-constraints-32` 复核动态 DPI。多组可重复传 `--case`，组名不可重复。
省略 `--case` 会运行该范围内所有已启用的组。

## 运行环境

- **桌面与图像**　GNOME/Mutter、XWayland、PipeWire、GStreamer、Python GI 和 Pillow。部分组还需 Xvfb、Openbox 和 xcompmgr。任务栏和工作区测试需要 `wmctrl`。
- **编译与隔离**　32 位和 64 位 MinGW、`bwrap`、libdbus、XRender 和 Shape 开发文件。
- **输入法**　IBus、`zh_CN.UTF-8` 和 `en_US.UTF-8` 语言环境。检查实际候选框还需 `ibus-rime`、`wmctrl` 和 IBus X11 前端。

以下组需显式启用。列组与执行时使用相同的参数。

| 参数 | 组名 | 额外条件 |
| --- | --- | --- |
| `--gnome-tray` | `systray-gnome`、`systray-gnome-192` | 已安装 GNOME AppIndicators 且支持传统托盘。测试只调整隔离会话中的扩展和图标位置 |
| `--camera` | `camera` | 可用的摄像头及访问授权 |
| `--rime` | `ime-rime` | 在隔离 GNOME Shell 中运行 Rime |

## 统一入口

按下面的目录结构准备新旧安装包和相应的 Wine 源码。`new` 和 `old` 分别是两个 DEB 的解包根目录。
`source` 指向已应用补丁的 Wine 源码树。用较短且尚不存在的输出目录，避免 Unix 套接字路径过长。

```sh
new=/absolute/new-package
old=/absolute/previous-package
source=/absolute/patched-wine-source
python3 tests/run-suite.py \
  --files "$new/opt/apps/com.qq.wecom.spark/files" \
  --source "$source" \
  --runtime-manifest "$new/usr/share/doc/com.qq.wecom.spark/packaged-runtime.json" \
  --previous-files "$old/opt/apps/com.qq.wecom.spark/files" \
  --output .local-debug/q
```

- 默认正式回归包含 `upgrade`，该组要求 `--previous-files`。没有旧包时可先跑 `--quick` 或其他指定组，另行补测升级。提供旧包后，`cef-image-cache` 和 `clipboard-bitmap` 也会使用旧运行库作对照。
- `--runtime-manifest` 默认为仓库的 `packaging/packaged-runtime.json`。核验 DEB 时优先用包内清单，未剥离调试节的构建使用对应的 `packaging/release.json`。
- 开发组 `xim-callbacks` 可用 `--xlib-source` 指定[私有 Xlib 源码目录或归档](../UBUNTU.md#准备构建材料)。
- `TMPDIR` 指向输出目录下的 `tmp`。默认清理已通过组的临时 prefix，保留失败组的 prefix。`--keep-prefixes` 保留全部 prefix。

### 如何读结果

每完成一组，脚本就更新输出目录下的 `result.json`。先看 `selected` 和 `groups`，再判断是运行中断、环境不符还是用例失败。
`passed` 和退出码只反映本次选择的范围。发布前的验证结果见[验证说明](../docs/wine-validation.md)。

| 字段 | 含义 |
| --- | --- |
| `scope`、`selected`、`runtime_features` | 所选级别、组名和共享缓存开关 |
| `runtime_verified` | 核对 Wine 组件和完整运行库。装配清单还校验启动脚本和配置。校验失败时不启动用例。未指定清单且仅选择 `launcher`、`launcher-clean`、`display-dpi` 中的组时为 `null` |
| `patched_tree` | 使用 Wine 源码的组会核对打过补丁的源码树。与清单不符时停止执行 |
| `groups`、`levels` | 各组结果和日志路径，以及各级选中、通过和失败的数量 |
| `complete`、`passed` | 所选组是否执行完、是否全部通过。任一组失败即返回非零退出码 |
| `release_passed` | 核验运行库且跑完本轮启用的全部正式组后才有结论。只跑部分正式组时为 `null` |

分批验收时，按同一安装包、相同启用条件的正式组清单核对缺项。保留首次失败和补测结果。开发或实验组失败时，按默认配置复核受影响的功能。
新增测试时，在 `add()` 中指定级别。涉及正式和实验两种行为的脚本分组注册，各用独立的 prefix 和结果目录。

## 测试矩阵

下表用于按问题查找测试组。`-32/64` 表示分别有 `-32` 和 `-64` 两组，`-1/2` 表示两种缩放配置，`*` 表示同名前缀。传给 `--case` 时请使用 `--list-cases` 列出的完整组名。

### 启动、升级与设备

| 测试组 | 覆盖内容 |
| --- | --- |
| `launcher` | 核对模板、应用、邮件备份、字体摘要和权限。检查仅升级 Wine 时复用文件，降级再升级时恢复应用和注册表，升级中断后继续同步 |
| `launcher`、`launcher-clean` | 检查启动顺序、忙碌判定、环境隔离、服务与注册表报错、批量配置和 CEF 开关。GNOME Wayland 使用面板 DPI 和包内图标，X11 与 KDE 清除旧值。`launcher-clean` 只复测干净环境下的启动路径 |
| `launcher` | 企业微信或邮件运行时不改写用户目录。标记损坏时停止唤回，空闲后重建。客户端在检查期间退出时重新确认目录空闲，Explorer 交接失败时释放锁 |
| `ibus-supervision` | 私有 IBus 进程识别与超时回收 |
| `upgrade` | 首次启动、旧客户端退出提示、退出后清理和更新、同版重启。按清单同步 PE 文件，补齐缺失文件并修复错误内容 |
| `prefix-settings` | 启动时读取 100% 和 200% 缩放，120 DPI 环境变量仅本次生效，保留手设 DPI 并恢复自动检测。检查切换语言环境后的字体渲染 |
| `cef-image-cache`、`pe-image-cache` | CEF 四种开关组合、双架构只读节缓存、并发、冲突重定位、写时复制、卸载回收、tmpfs 及空间不足（`ENOSPC`）时的回退 |
| `winebth-registry` | 清理失效实例和降级后重建的设备兄弟列表。清单不完整时保留设备，保留其他属性、已知设备及非当前控制集。跳过运行中或写入前已变更的 prefix |
| `pnp-32/64`、`pnp-queue`、`bluetooth-names` | 设备关系查询、通知去重及 `winebth` 内存回收 |
| `udisks`、`camera` | [UDisks 消息过滤](udisks-dbus/README.md)及 DirectShow 摄像头格式枚举 |
| `process-exit` | 32 位和 64 位进程关闭作业句柄时，独立观察进程能获得退出码 |

### 窗口、缩放与任务栏

| 测试组 | 覆盖内容 |
| --- | --- |
| `window-stack` | 置前、插入、置底、移动、缩放和刷新后，核对 Win32 与 X11 的位置、层级和焦点。三个桌面窗口切换后检查重复插入、回调取消和重叠处命中 |
| `window-placement` | 会议窗口首次选屏及重显位置，以其他进程的同名 Qt 窗口作对照 |
| `owned-placement`、`owned-placement-transparent` | [拖出工作区时的附属窗口位置](#附属窗口定位对照)，检查正文点击和标题栏拖动 |
| `scale-return` | 固定 192 DPI 时从 100% 切回 200%，观察普通窗口尺寸及通知 |
| `fixed-display-dpi` | 32 位和 64 位双屏从 200% 切到 100% 再切回，保持启动 DPI。旧窗口没有 DPI 变化通知，新窗口客户区与绘图区域一致 |
| `popup`、`popup-owned-frame` | 独立窗口与共享外框的尺寸、窗口管理器（WM）行为、边缘菜单、透明度、形状、穿透和激活 |
| `systray`、`systray-x11` | 模拟 XEmbed 面板，检查右键位置回执、无回执时的点击顺序、其他图标响应及删除重建。原生 X11 在 A 点展开，移到 B 点点击，回调仍报告 A 点 |
| `systray`、`systray-x11` | 检查 Plasma 和其他面板重启前后的 SNI 图标、透明空帧和闪烁。核对取消后重开、点击关闭顺序、主窗最小化和先弹菜单再切前台时的键盘焦点 |
| `systray` | XWayland 下关联中文输入上下文，分别从 SNI 和 Wine 独立托盘打开菜单，确认没有待选拼音时 Esc 交给菜单并关闭它 |
| `systray-gnome`、`systray-gnome-192` | 100% 和 200% 下检查不同架构图标的增删、换边、相邻图标变化和传统托盘切换。核对 SNI 注册、回调坐标、菜单位置和 Esc。悬停时检查条纹、半透明边缘、替换图标、透明帧、纯黑帧和恢复画面 |
| `notifications` | 双架构原生通知的正文、图像、替换、取消与服务重启。真实来信另见[消息通知](REAL-CLIENT.md#消息通知) |
| `flash-attention-32/64` | 对照原生请求检查普通窗口、共享外框和附属窗口的提醒目标、标题栏闪烁、紧急标志、停止和重新聚焦 |
| `workspace-state-32/64` | 跨工作区隐藏、真实最小化、恢复及原生和 Win32 焦点 |
| `maximize-startup`、`maximize-1/2` | 启动时最大化及还原、双屏 100% 和 200%、主副屏交换、负原点及外框几何一致性 |
| `workarea-1/2`、`workarea-layout-1/2`、`host-state-1/2` | 面板隐藏与恢复、工作区和宿主状态变化、`WM_SIZE` 回报相同矩形 |
| `fullscreen-1/2`、`initial-fullscreen`、`reentrant-fullscreen`、`fullscreen-host-reply`、`display-change-fullscreen` | Mutter 单屏和跨屏全屏、隐藏重显、回调内全屏、宿主回执乱序、显示布局变化 |
| `pending-native-minimize`、`pending-native-restore` | 等待绘制时由桌面发起最小化或还原 |
| `display-removal*` | 显示器移除、重新确定原点，以及等待绘制、移动或缩放时的恢复 |
| `owner-order-32/64` | 初始化为置顶后降层、普通窗口和置顶所有者的排序、独立置顶窗口边界 |

### 绘制与位置同步

| 测试组 | 覆盖内容 |
| --- | --- |
| `first*`、`cancel*`、`anchor-32/64` | 装饰窗口提前绘制与正文首帧事务、奇数像素菜单取整、取消重开及位置回调重入时的附属层提交 |
| `caption-pending-move`、`caption-pending-resize`、`caption-create-after-move`、`caption-drag-style` | [跨线程标题栏定位](frame-composition/README.md#跨线程标题栏定位)，核对正文处理 WM 通知前后的父子关系、位置和宽度。标题改宽并置前时，同级窗触发布局也不能提前提交标题宽度和层级 |
| `host-reentry-32/64` | 分别用共享外框和普通窗口，检查宿主和应用在回调中提交的新位置及对 `WINDOWPOS` 的修改 |
| `state-refresh-32/64` | 按两种顺序投递状态和位置回执。分层窗口刷新和任务栏增删不重复请求最大化，暂缓还原时不忙循环。详见[最大化与显示变化](frame-composition/README.md#最大化与显示变化) |
| `paint-resume-32/64` | 首次映射确认前最大化，正文重绘前保持透明。已显示后再最大化，重绘前保留旧画面。最大化状态先回、几何后回。异步绘制完成后同步宿主几何，保留外框身份，正常还原且静止后无额外请求与回调 |
| `restore-focus-32/64`、`restore-foreground-32/64` | 应用主动恢复窗口，分别在恢复后和恢复前请求前台。窗口管理器先发 `WM_TAKE_FOCUS` 再确认恢复，原生焦点与 Win32 前台一致 |
| `restore-icccm-32/64` | 窗口管理器不声明 `_NET_WM_STATE_HIDDEN` 时，最小化后按 `WM_STATE` 恢复并核对原生焦点 |
| `restore-taskbar-32/64` | 最小化并取消映射后，从任务栏请求激活。窗口管理器先清除 `_NET_WM_STATE_HIDDEN`，再映射窗口并报告 `NormalState`。驱动不重复请求最小化，Win32 前台与 X11 键盘焦点均回到原窗 |
| `frame-remap-32/64`、`maximized-remap-32/64` | WM 撤管时按 GTK 边距重挂、重显位置保持。检查隐藏时显式移动、首次映射、无阴影、无外框和工作区占满显示器时的最大化与还原 |
| `odd-geometry-32/64` | 三种 DPI 感知模式、有无外框下的奇数物理位置与尺寸、静止时消息计数、后续宿主移动与应用请求，以及分发消息的线程切换 DPI 上下文后窗口坐标是否稳定 |
| `frame-sync`、`frame-compositor`、`frame-compositor-dpi` | 同步计数、缓冲复用、标题栏与正文混色、跨 DPI 位图上传、隐藏与重新挂接时的裁剪和命中。详见[合成与坐标](frame-composition/README.md#合成与坐标) |
| `frame-resize-input-*` | 两种架构在 100%、133%、200% 下的八方向和圆角缩放、标题栏与主体点击、连续输入形状、阴影穿透及应用拒绝缩放 |
| `surface-transition`、`own-dc`、`surface-lock` | 切换直接绘制与内存表面时保留像素，检查[设备上下文与 USER 锁顺序](draw-completion/README.md) |
| `resize`、`extents-*`、`shape` | 正文尺寸与边距同步、合成区域裁剪、隐藏再显示时的边界和像素 |
| `foreign`、`foreign-gl`、`foreign-dc` | 跨进程 GL 与 GDI 绘制。分别在首帧前后激活 ARGB 弹窗，窗口线程回应 `_NET_WM_PING` 后核对正文与半透明标题栏。覆盖持有 DC 时挂接外框、释放只读 DC 和扩窗期间的像素保留 |
| `roles`、`roles-32`、`roles-input-32/64`、`create` | 双架构角色声明、Win32 owner 和 parent 与 X11 父节点的关系、晚创建和重新挂接 |
| `input`、`cards`、`native-size` | 弹窗输入、成员卡层级和尺寸边界，详见[输入与生命周期](frame-composition/README.md#输入与生命周期) |
| `frame-configure-ack-32/64` | 1×1 实际窗口与 2×2 合成回执不产生重复配置。解除约束后的显式尺寸请求仍更新 Win32、正文和外框 |

### 输入法、文件与剪贴板

| 测试组 | 覆盖内容 |
| --- | --- |
| `ime-caret`、`ime-rime` | 在同一编辑区换字体和重建插入符、切换输入区、未配置的窗口类，以及可选的 Rime 跨屏候选位置 |
| `ime-*`、`ime-process-*`、`xim-*` | 对照 Wine 头文件编译检查私有消息和调用编号，再验证 32/64 位与跨进程组合输入、候选定位优先级、XIC 生命周期、IBus 重启重连、私有 libX11 回调派发 |
| `message-waits` | 32/64 位跨进程子窗口销毁、同进程和跨进程同步消息回调内退出 STA、COM 代理释放计数和线程归属、投递失败后重新调度和嵌套消息。共享输入队列中，父线程处理光标更新后，子窗口应收到 F9 的 `WM_KEYDOWN` |
| `selection-contracts` | 32 位及 64 位程序的文档、桌面目录映射，导航树中下载和图片的实际路径，手输路径及 `WS_EX_NOACTIVATE` 的激活行为。原账号目录保持不变 |
| `native-dialogs` | 检查 Portal 和 Wine 文件视图切换。打开文件名含中文及空格的 DOCX、XLSX、PPTX 和 PDF 时，应只提交一次正确的文件 URI |
| `native-dialogs` | 切换类型、目录或确认覆盖时从回调关闭，检查返回值、后续通知、残留选择和父窗状态。初始目录重定向后，两名订阅者都收到新目录的类型通知。第一名订阅者否决、关闭或重定向后，第二名不再收到旧选择 |
| `clipboard`、`clipboard-bitmap`、`clipboard-ole` | 文件 URI 列表、文件管理器的复制格式、32/64 位 Xdnd 拖入时的文本回退与文件优先级、位图及跨架构 OLE `IDataObject` 剪贴板 |
| `cursor-32/64`、`mouse-queue`、`gdiplus`、`popup-focus-32/64`、`preview-shadow` | 其他进程的光标像素、鼠标消息合并、GDI+ 缩放渲染、非受管弹窗焦点及[预览阴影穿透](preview-shadow/README.md) |

[输入法位置回归](ime-position/README.md)说明了坐标换算、输入上下文和逐次通知的判定方法。

### 截图与会议

| 测试组 | 覆盖内容 |
| --- | --- |
| `window-placement` | 截图失败后的选区回收、连续重试、工具栏定位和焦点切回后的命中。只在进程、窗口和共享范围匹配时处理会议共享的取消或撤权 |
| `capture-deadline` | 私有助手分段返回不完整的像素，验证 Wine 实际 45 秒总时限、连续读取抑制和空闲后恢复。此组不打开宿主选屏框 |
| `desktop-capture`、`capture-exit` | 选屏坐标与裁剪、会话总线失效、连续断开连接后回收助手进程。取消授权后连续取帧不重复申请，空闲后重新授权可读回测试色块。按授权屏幕切换视频流，拒绝重复或无法匹配的来源，检查选屏响应前的会话关闭 |
| `initial-thread-dpi`、`dpi-message`、`display-dpi`、`software-licensing` | 会议初始化线程 DPI、`WM_DPICHANGED` 跨进程封送、多屏密度换算、GNOME 物理布局下缺少 X11 DPI 时的主屏缩放及[会议组件依赖的授权接口](software-licensing/README.md) |

### 实验专项中的动态 DPI

以下用例需要显式选择实验级别。默认正式回归中的 `fixed-display-dpi` 和 `scale-return` 会保持启动 DPI。

| 测试组 | 覆盖内容 |
| --- | --- |
| `prefix-tracking` | 实验开关在自动模式下生效，手工 DPI 时关闭，恢复自动后再撤销开关 |
| `dynamic-display-dpi`、`dynamic-display-dpi-extents` | 开启跟踪后检查双屏 200% → 100% → 200% 下不同架构窗口的布局和 DPI 事件顺序、上屏像素、正文缩放边距和附属窗口的外扩范围。X11 和 Win32 指针都到达目标后核对点击坐标 |
| `dynamic-display-dpi-pm` | 分别测试 32 位和 64 位逐显示器 DPI 感知（PM）的普通窗口，以及 64 位最大化窗口。系统感知与 PM 窗口在最小化期间改变 DPI，分别由应用和桌面激活恢复。核对实际 DPI 上下文、通知、保存尺寸、三层窗口像素和点击 |
| `frame-dpi-constraints-32/64` | 初始无 Xft 设置时，工作区先刷新仍应收到首个 DPI 变化。旧尺寸移动只重发一次目标尺寸。模拟回报目标尺寸但实际分配未变，检查相邻尺寸不传给应用。另查限幅、连续移动与缩放、延后完成和连续 DPI 请求下的几何、通知和同步。固定宽度标题栏在缩放回切后应消除临时边距，绘制前移动窗口应保留新位置和目标尺寸 |
| `state-refresh-dpi-32/64` | 私有 GNOME 原生 XWayland 缩放下，副屏窗口暂停处理 DPI 通知时，位置不变的刷新与区域更新保持原生几何和可见状态。恢复处理后尺寸正确 |
| `attached-dpi-anchor-32/64` | owner 回调中的附属位置请求尚未提交时重入处理附属层 DPI 通知，保持新目标。提交后正文、附属层和对称边距一致 |
| `offscreen-dpi-32/64` | WM 将窗口移到虚拟屏外再移回原位，随后 DPI 往返仍保持原生位置、逻辑尺寸、可见状态与正确的原生大小 |

`dynamic-display-dpi-pm` 使用 `--pm-only --state maximized --state minimized --restore-mode both`。
普通窗口只改变资源 DPI，最大化按布局→资源、最小化按资源→布局改变宿主缩放。
最小化覆盖两种 DPI 感知模式、32/64 位及两种恢复入口。共 11 个子例独立记录，组结果取全部通过。

## 专项手动探针

### 附属窗口定位对照

`owned-placement` 和 `owned-placement-transparent` 在独立 GNOME/XWayland 会话中，
先验证主体点击，再通过标题栏把主体拖出工作区，核对测试窗口相对主体的坐标。已挂接的阴影不单独映射到桌面，标题栏混色和输入穿透分别由 `frame-compositor` 和 `preview-shadow` 验证。
脚本记录实际加载的 Wine 模块、Win32 与 X11 矩形、鼠标位置及最终呈现。
省略 `--shared-frame` 可对照独立窗口映射，两条路径使用相同的几何预期。

```sh
/usr/bin/python3 tests/frame-composition/run-owned-placement.py \
  --runtime /absolute/wine --output /absolute/private-qa/placement --shared-frame
```

### 双屏快速会议探针

以下命令在 `tests/` 目录执行。`prefix` 指向登录后的测试账号所用的 Wine 用户目录，`files` 指向同一版本的应用目录。
让主窗口保持可见。先启动探针，再发起快速会议。示例中，会议窗口标题为“快速会议”，预期逻辑尺寸为 962 × 642。

```sh
mkdir -p ../.local-debug
out=$(mktemp -d "$PWD/../.local-debug/meeting.XXXXXXXX") || exit 1
x86_64-w64-mingw32-gcc -O2 -Wall -Wextra -Werror -municode meeting-display.c \
  -o "$out/meeting-display.exe" -lshcore -luser32
WINEPREFIX="$prefix" WINESERVER="$files/wine/bin/wineserver" "$files/wine/bin/wine" \
  "$out/meeting-display.exe" --wait '快速会议' 962 642 > "$out/window.jsonl"
```

- 确认会议首次出现和稳定后都在发起屏幕上，窗口句柄、逻辑尺寸和 DPI 符合预期。检查已打开的会议时，把 `--wait` 换成 `--snapshot`，保留标题、宽度和高度。
- 用同一会议进程的 Qt 绘制日志执行 `python3 check-meeting-backing.py "$out/window.jsonl" "$out/meeting-qt.log"`，比较客户区物理尺寸和绘制缓冲。使用 Wine relay 日志时指定 `--gdi`，核对整帧复制尺寸。
- 动态 DPI 实验使用 `--change-dpi 快速会议 962 642 192` 观察切换，再用 `--repaint 快速会议 <HWND>` 触发同一窗口重绘。合并两次输出后，校验脚本需同时传 `--gdi` 和 `--paint-offset`，偏移量取切换完成后、重绘前的日志字节数。
- 对照 Mutter 原生 XWayland 行为时，按[独立运行说明](frame-composition/README.md#运行)准备 `WECOM_QA_ROOT`，取消 `WECOM_QA_SCALE=2`，运行 `python3 frame-composition/run-xwayland-scale.py`。`--small` 将两屏分辨率改为 1600 × 1000 和 2560 × 1440。

### 其他合成器（niri / KWin）

[桌面专项](frame-composition/README.md#niri-与-kwin)给出了 niri 形状裁剪和 KWin 首帧提交的环境要求、命令与预期结果。
