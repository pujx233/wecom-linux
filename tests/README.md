# 隔离回归测试

隔离回归使用私有显示会话和空白 Wine prefix。默认只运行正式回归，实际执行情况见 `result.json`。
登录后的实机回归按[实机清单](REAL-CLIENT.md)选取快速、专项或完整范围，结果与隔离测试分开统计。
可按模块、编号或 Issue 查找场景。设计背景见 [设计说明](../docs/design-notes.md)。
仅在需要复核特定桌面时使用[桌面复现虚拟机](environments/README.md)。安装包的受测范围见[验证说明](../docs/wine-validation.md)。

## 选择范围

| 范围 | 参数 | 判断依据 |
| --- | --- | --- |
| 正式回归 | 默认或 `--level release` | 正式包的启动、升级、日常功能和已知回归，包括默认配置下的多屏、缩放和输入 |
| 开发专项 | `--level development` | 定位回调重入、未完成的绘制、回执乱序、跨架构组合和内部实现契约 |
| 实验专项 | `--level experimental` | 显式开启运行中 DPI 跟踪，单独检查开关、窗口几何和绘制 |

快速自测用 `--quick`，只取正式组中的核心路径。完整验收按正式回归选组。
仅在明确需要三个级别一起运行时使用 `--level all`。摄像头和 Rime 仍需各自的启用参数。
开发或实验失败单列。若怀疑影响正式包，先在默认设置下复现，再判断发布风险。

以下命令只读取[测试组注册表](run-suite.py)，无需准备包、源码和输出目录。

```sh
python3 tests/run-suite.py --list-cases
python3 tests/run-suite.py --quick --list-cases
python3 tests/run-suite.py --level development --list-cases
python3 tests/run-suite.py --level experimental --list-cases
python3 tests/run-suite.py --catalog
```

`--list-cases` 按实际执行参数列组。`--catalog` 输出全部组的 JSON 清单，包含级别、快速标记和附加条件。
新增组在 `add()` 注册时指定级别，混合正式与实验行为的脚本分别注册，使用独立的 prefix 和结果目录。

## 运行环境

使用完整的 Wine WoW64 运行库和应用了相同补丁的 Wine 源码。桌面与编译依赖按所选组准备。

- 显示与图像处理需要 GNOME/Mutter、XWayland、PipeWire、GStreamer、Python GI 和 Pillow。部分用例还用到 Xvfb、Openbox 和 xcompmgr。任务栏恢复和工作区用例需要 `wmctrl`。
- 编译与隔离需要 32 位及 64 位 MinGW、`bwrap`、`libdbus`、XRender 和 Shape 开发文件。
- 输入法用例需要 IBus 及 `zh_CN.UTF-8`、`en_US.UTF-8` 语言环境。测试候选框实际位置时还需 `ibus-rime`、`wmctrl` 和 IBus X11 前端。

## 统一入口

在仓库根目录执行。下面的示例选择默认正式组，包含从旧版升级的场景。
`--files` 和 `--previous-files` 分别指向新、旧 DEB 解包后的 `opt/apps/com.qq.wecom.spark/files`。
`--source` 指向应用补丁后的 Wine 源码目录。测试目录需为尚不存在的短路径，避免私有会话的 Unix 套接字路径过长。

```sh
python3 tests/run-suite.py \
  --files /absolute/package-files \
  --source /absolute/patched-wine-source \
  --previous-files /absolute/previous-package-files \
  --output .local-debug/q
```

- 用 `--case <name>` 指定当前级别内的组，多组可重复传入该参数。正式缩放用 `--case scale-return`，动态 DPI 专项用 `--level experimental --case frame-dpi-constraints-32`。
- 只有 `upgrade` 组必须提供 `--previous-files`。它用 `xprop` 监听窗口列表，按 PID 核对已映射的企业微信窗口和加载的模块。如果提供该目录，`cef-image-cache` 也会比较新旧运行库的驻留内存。
- `--gnome-tray` 需要已安装的 GNOME AppIndicators 和传统托盘支持。测试在隔离会话中启用扩展并调整图标位置。
- `--camera` 增加摄像头格式枚举，需要可用设备和授权。`--rime` 增加隔离 GNOME Shell 中的 Rime 候选框检查。
- `--runtime-manifest` 默认使用 `packaging/packaged-runtime.json`。验证其他安装包时指定该包的装配清单。未剥离调试节的构建使用匹配的 `packaging/release.json`。
- 开发组 `xim-callbacks` 可用 `--xlib-source` 指定[私有 Xlib 源码目录或归档](../UBUNTU.md#准备构建材料)。
- 入口将 `TMPDIR` 设为输出目录下的 `tmp`。默认清理已通过组的临时 Wine 用户目录，失败组保留。用 `--keep-prefixes` 保留全部临时目录。

### 如何读结果

`result.json` 同时记录选组范围和运行结果。分批验收时，按同一安装包和相同启用条件下的正式组清单核对缺项，保留首次失败及补测结果。

| 字段 | 含义 |
| --- | --- |
| `runtime_verified` | 按清单核对 Wine 各组件和完整运行库。装配清单还包含启动脚本和配置。校验失败为 `false`，用例不启动。只选 `launcher`、`launcher-clean`、`display-dpi` 中的组且未指定清单时为 `null` |
| `scope`、`selected` | 当前级别及所选组名 |
| `groups`、`levels` | 各组级别、执行结果，以及每级选中、通过和失败的数量 |
| `complete`、`passed` | 本次所选组是否执行完、是否全部通过。任何所选组失败都会返回非零退出码 |
| `release_passed` | 核验运行库并跑完本次启用的全部正式组后给出正式回归结论。只跑部分正式组时为 `null` |

## 测试矩阵

下表汇总不同级别的检查目标。实际选组以 `--list-cases` 为准，全部组的级别与前置条件见 `--catalog`。

### 启动、升级与设备

| 测试组 | 覆盖内容 |
| --- | --- |
| `launcher`、`launcher-clean`、`ibus-supervision` | 应用、邮件备份和字体摘要与安装权限的一致性，仅升级 Wine 时复用文件、降级后再升级时恢复应用和注册表、启动顺序、企微或邮件运行时启动脚本不改写用户目录，标记损坏时停止唤回、空闲后重建，客户端在检查期间退出时重新确认空闲，Explorer 交接失败时释放锁、环境变量隔离、忙碌判定、服务/注册表失败、批量配置、CEF 开关及私有 IBus 进程识别与超时回收。GNOME Wayland 使用面板 DPI 和包内托盘图标目录，X11、KDE 清除旧值 |
| `upgrade` | 首次启动、旧客户端运行时提示退出、退出清后台后更新、同版本不重复复制、按清单同步 PE 文件、缺失补齐与同版本错误文件修复 |
| `prefix-settings` | 正式包在启动时读取 100%/200% 桌面 DPI、验证 120 DPI 环境变量仅本次生效、注册表手动值保留及恢复自动、字体渲染与 locale 往返。运行中跟踪保持关闭 |
| `cef-image-cache`、`pe-image-cache` | 真实 CEF 四种开关组合、32/64 位只读节缓存、并发与冲突重定位、COW、卸载回收、tmpfs 后端及 `ENOSPC` 空间不足回退 |
| `winebth-registry` | 按活动适配器清理失效实例，蓝牙清单不完整时保留设备，清除降级后重建的设备兄弟列表。保留其他属性、已知设备和非当前控制集，跳过运行中或写入前已变更的前缀 |
| `pnp-32/64`、`pnp-queue`、`bluetooth-names`、`udisks`、`camera` | 设备关系查询、通知去重、`winebth` 内存回收、UDisks 过滤及 DirectShow 摄像头格式枚举 |
| `process-exit` | 32 位和 64 位进程关闭作业句柄时，独立观察进程能获得退出码 |

### 窗口、缩放与任务栏

| 测试组 | 覆盖内容 |
| --- | --- |
| `window-stack`、`window-placement` | 只改变层级时的焦点、会议窗口首次定位及重显、其他进程同名 Qt 窗口的对照 |
| `scale-return` | 固定 192 DPI 时从 100% 直接切回 200%，观察普通窗口大小与尺寸通知 |
| `fixed-display-dpi` | 32/64 位进程在双屏 200% → 100% → 200% 期间保持启动 DPI，原窗无 DPI 变更通知，新窗的客户区与 drawable 一致 |
| `popup`、`popup-owned-frame` | 独立与共享外框模式下的尺寸、WM 管理、边缘菜单、alpha、形状、穿透与激活 |
| `systray`、`systray-x11` | 模拟 XEmbed 面板检查右键位置回执、无回执时的点击顺序、其他图标响应和删除重建。原生 X11 在 A 点展开，移至 B 点点击仍回调 A 点。检查 Plasma、其他面板及面板重启，32/64 位 SNI 空图标、透明帧、闪烁与重建。核对右键坐标、取消重开、点击与关闭顺序、最小化时的菜单焦点。XWayland 下关联中文输入上下文，分别从 SNI 和无 SNI 的 Wine 独立托盘打开菜单，核对空闲时 Esc 的接收窗口和菜单关闭结果 |
| `systray-gnome`、`systray-gnome-192` | 在 100% 和 200% 下从面板画面定位 32/64 位图标。先把图标从右侧移到左侧，再添加和移除相邻图标。检查两个 Wine 图标能否独立显示和删除，切换传统托盘后核对面板图标与 SNI 注册。每次右击均检查回调坐标、实际菜单位置和 Esc。悬停时逐像素检查单像素条纹、半透明边缘、指定图标替换、全透明帧、纯黑帧和恢复后的图标 |
| `notifications` | 32/64 位原生通知正文、图像、替换、取消与服务重启 |
| `maximized-remap-32/64` | 工作区覆盖显示器时，最大化隐藏重显保留最大化状态及还原尺寸 |
| `flash-attention-32/64` | 普通窗口、共享外框及附属窗口的任务栏提醒。核对 WM 目标、标题栏单独闪烁、紧急标志、停止和重新聚焦，以原生请求作对照 |
| `workspace-state-32/64` | 跨工作区隐藏、真实最小化、恢复与原生/Win32 焦点归属 |
| `maximize-startup`、`maximize-1/2` | 19 个最大化启动/还原场景、双屏 100%/200%、主副屏交换、负原点与外框几何一致性 |
| `workarea-1/2`、`workarea-layout-1/2` | 面板隐藏/恢复、工作区变化及 `WM_SIZE` 重报矩形 |
| `fullscreen-1/2`、`initial-fullscreen`、`reentrant-fullscreen`、`fullscreen-host-reply`、`display-change-fullscreen` | 原版 Mutter 单屏/跨屏全屏、隐藏重显、回调内全屏、宿主回执乱序与热改显示布局 |
| `pending-native-minimize`、`pending-native-restore` | 等待绘制期间由桌面发起最小化或还原 |
| `display-removal*` | 显示器移除、原点重绑定及挂起绘制/移动/resize 时的恢复 |
| `owner-order-32`、`owner-order-64` | 初始化 TOPMOST 后降层、普通及置顶 owner 的排序和独立置顶窗口边界 |

### 绘制与位置同步

| 测试组 | 覆盖内容 |
| --- | --- |
| `first*`、`cancel*`、`anchor-32/64` | 装饰窗口提前绘制与正文首帧事务、奇数像素菜单取整、取消重开及位置回调重入时的附属层提交 |
| `caption-pending-move`、`caption-pending-resize`、`caption-create-after-move`、`caption-drag-style` | [跨线程标题栏定位](frame-composition/README.md#跨线程标题栏定位)，核对正文消费 WM 通知前后的父子关系、位置和宽度 |
| `host-reentry-32/64` | 有无外框下保留新的 P2、应用请求 P3，以及回调对 `WINDOWPOS` 的主动修改 |
| `state-refresh-32/64` | 状态/几何两种回执顺序、有无外框、layered 两种刷新与任务栏 Add/Delete。刷新不重发最大化、暂缓还原不忙循环，显式几何和状态请求仍生效 |
| `paint-resume-32/64` | 最大化状态先回、几何后回且正文等待全窗重绘。异步绘制完成后同步宿主几何，保留外框身份，正常还原且静止后无额外请求与回调 |
| `restore-focus-32/64`、`restore-foreground-32/64` | 应用主动恢复窗口，分别在恢复后和恢复前请求前台。窗口管理器先发 `WM_TAKE_FOCUS` 再确认恢复，原生焦点与 Win32 前台一致 |
| `restore-icccm-32/64` | 窗口管理器不声明 `_NET_WM_STATE_HIDDEN` 时，最小化后按 `WM_STATE` 恢复并核对原生焦点 |
| `restore-taskbar-32/64` | 最小化并取消映射后，从任务栏请求激活。窗口管理器先清除 `_NET_WM_STATE_HIDDEN`，再映射窗口并报告 `NormalState`。驱动不重复请求最小化，Win32 前台与 X11 键盘焦点均回到原窗 |
| `frame-remap-32/64` | WM 撤管时按 GTK 边距重挂、重显位置保持。隐藏显式移动、首次 Map 位置、无阴影/无外框与最大化还原对照 |
| `odd-geometry-32/64` | 三种 DPI 感知模式、有无外框下的奇数物理位置与尺寸、静止时消息计数、后续宿主移动与应用请求，以及不同泵线程 DPI |
| `frame-sync`、`frame-reuse`、`frame-compositor`、`frame-compositor-dpi`、`frame-resize-input` | 同步计数与缓冲复用、标题栏混色、圆角和矩形切换、跨 DPI 位图上传、更换所属窗口和解绑后的像素与命中、正文单独重绘、隐藏阴影对布局的影响。32/64 位和 100%/133%/200% 下的八方向及圆角缩放、命中与按键消息、应用拒绝缩放、主体点击、连续输入形状和阴影穿透 |
| `surface-transition`、`own-dc`、`surface-lock` | 直接绘制与内存表面切换像素保留、CS_OWNDC 与 USER 锁顺序 |
| `resize`、`extents-*`、`foreign`、`foreign-gl`、`foreign-dc`、`roles`、`roles-32`、`input`、`create`、`cards`、`native-size` | 尺寸与边距同步、跨进程 GDI 与 GL 窗口改尺寸后的首帧颜色。分别在首帧前后激活 ARGB 弹窗。窗口映射后等窗口线程回应 `_NET_WM_PING`，再采样正文与半透明标题栏，核对挂接、后续呈现和恢复时的像素。双架构角色声明、owner/parent 与原生父节点、晚创建及重挂生命周期。成员卡排层与尺寸边界 |
| `frame-configure-ack-32/64` | 1×1 实际窗口与 2×2 合成回执不产生重复配置。解除约束后的显式尺寸请求仍更新 Win32、正文和外框 |

`state-refresh` 用初始原生矩形明确设置宿主还原位置，核对还原前的状态后再执行应用刷新。

### 输入法、文件与剪贴板

| 测试组 | 覆盖内容 |
| --- | --- |
| `ime-caret`、`ime-rime` | 在同一编辑区换字体和重建插入符、切换输入区、未配置的窗口类，以及可选的 Rime 跨屏候选位置 |
| `ime-*`、`ime-process-*`、`xim-*` | 对照 Wine 头文件编译检查私有消息和调用编号，再验证 32/64 位与跨进程组合输入、候选定位优先级、XIC 生命周期、IBus 重启重连、私有 libX11 回调派发 |
| `message-waits` | 32/64 位跨进程子窗口销毁、COM 代理释放计数、投递失败后重新调度和嵌套消息。共享输入队列中，父线程处理光标更新后，子窗口应收到 F9 的 `WM_KEYDOWN` |
| `selection-contracts`、`native-dialogs` | 32/64 位文档及桌面目录映射、从导航树选择下载和图片后的实际文件路径、手输路径与 `WS_EX_NOACTIVATE` 契约，以及 Portal 与 Wine 文件视图的切换。切换类型、切换目录和确认覆盖时在回调中关闭对话框，检查返回值、后续通知、残留结果和父窗状态。用中文带空格的 DOCX、XLSX、PPTX 和 PDF 检查单次打开的文件 URI |
| `clipboard`、`clipboard-bitmap`、`clipboard-ole` | 文件 URI 列表、文件管理器的复制格式、32/64 位 Xdnd 拖入时的文本回退与文件优先级、位图及跨架构 OLE `IDataObject` 剪贴板 |
| `cursor-32/64`、`mouse-queue`、`gdiplus`、`popup-focus-32/64`、`preview-shadow` | 外进程光标像素、鼠标消息合并、GDI+ 缩放渲染、非受管弹窗焦点及预览阴影 |

输入法位置检查保留首次应用快照。原生尺寸与该快照不一致时，在五秒内读取新的应用快照，
再核对原生尺寸与候选坐标。各次观测独立记录，持续不一致仍判失败。

### 截图与会议

| 测试组 | 覆盖内容 |
| --- | --- |
| `capture-deadline` | 私有助手分段返回不完整的像素，验证 Wine 实际 45 秒总时限、连续读取抑制和空闲后恢复。此组不打开宿主选屏框 |
| `desktop-capture`、`capture-exit` | 选屏坐标与裁剪、会话总线失效、连续断开连接后回收助手进程。取消授权后连续取帧不重复申请，空闲后重新授权可读回测试色块 |
| `initial-thread-dpi`、`dpi-message`、`display-dpi`、`software-licensing` | 会议初始化线程 DPI、`WM_DPICHANGED` 跨进程封送、多屏密度换算、GNOME 物理布局下缺少 X11 DPI 时的主屏缩放及 `slwga.dll` 导出契约 |

### 实验专项中的动态 DPI

以下用例需要显式选择实验级别。默认正式回归中的 `fixed-display-dpi` 和 `scale-return` 会保持启动 DPI。

| 测试组 | 覆盖内容 |
| --- | --- |
| `prefix-tracking` | 实验开关在自动模式下生效，手工 DPI 时关闭，恢复自动后再撤销开关 |
| `dynamic-display-dpi`、`dynamic-display-dpi-extents` | 开启跟踪后检查双屏 200% → 100% → 200% 下 32/64 位新窗与已开窗口、布局和 DPI 两种顺序及紧邻事件、外扩边距、上屏像素。X11 和 Win32 指针都到达目标后核对点击坐标 |
| `dynamic-display-dpi-pm` | 双架构普通 PM 窗口和 64 位最大化。系统感知与 PM 窗口在最小化期间改变 DPI，分别由应用和桌面激活恢复。核对实际 context、通知、保存尺寸、三层窗口像素和点击 |
| `frame-dpi-constraints-32/64` | 旧尺寸回执、尺寸约束和连续 DPI 请求下的实际几何、同步完成和静止后的请求计数。固定宽度标题栏在缩放回切后应消除临时边距，绘制前移动窗口应保留新位置和目标尺寸 |
| `state-refresh-dpi-32/64` | 私有 GNOME 原生 XWayland 缩放下，副屏窗口暂停处理 DPI 通知时，位置不变的刷新与区域更新保持原生几何和可见状态。恢复处理后尺寸正确 |
| `attached-dpi-anchor-32/64` | owner 回调中的附属位置请求尚未提交时重入处理附属层 DPI 通知，保持新目标。提交后正文、附属层和对称边距一致 |
| `offscreen-dpi-32/64` | WM 将窗口移到虚拟屏外再移回原位，随后 DPI 往返仍保持原生位置、逻辑尺寸、可见状态与正确的原生大小 |

`dynamic-display-dpi-pm` 使用 `--pm-only --state maximized --state minimized --restore-mode both`。
普通窗口只改变资源 DPI，最大化按布局→资源、最小化按资源→布局改变宿主缩放。
最小化覆盖两种 DPI 感知模式、32/64 位及两种恢复入口。共 11 个子例独立记录，组结果取全部通过。

## 专项手动探针

### 附属窗口定位对照

`owned-placement` 和 `owned-placement-transparent` 在独立 GNOME/XWayland 会话中，
先验证主体点击，再通过标题栏把主体拖出工作区，核对测试窗口相对主体的坐标。已挂接的装饰窗不参与原生绘制，实际显示另由 `frame-compositor` 和 `preview-shadow` 验证。
脚本记录实际加载的 Wine 模块、Win32 与 X11 矩形、鼠标位置及最终呈现。
省略 `--shared-frame` 可对照独立窗口映射，两条路径使用相同的几何预期。

```sh
/usr/bin/python3 tests/frame-composition/run-owned-placement.py \
  --runtime /absolute/wine --output /absolute/private-qa/placement --shared-frame
```

### 双屏快速会议探针

在 `tests/` 目录下执行。`prefix` 指向受测客户端的 Wine 用户目录，`files` 指向同一版本的应用目录。探针记录会议首次选屏、DPI 和 GDI 整帧复制尺寸。

```sh
out=$(mktemp -d)
x86_64-w64-mingw32-gcc -O2 -Wall -Wextra -Werror -municode meeting-display.c \
  -o "$out/meeting-display.exe" -lshcore -luser32
WINEPREFIX="$prefix" WINESERVER="$files/wine/bin/wineserver" "$files/wine/bin/wine" \
  "$out/meeting-display.exe" --wait '快速会议' 962 642 | tee "$out/window.jsonl"
```

- 检查现有会议：`meeting-display.exe --snapshot`
- 仅实验专项使用 `meeting-display.exe --change-dpi 快速会议 962 642 192` 与 `--repaint 快速会议 <HWND>`
- 核对绘制缓冲：`python3 check-meeting-backing.py "$out/window.jsonl" "$out/meeting-qt.log"`（或 `--gdi` 配合 Wine relay 日志）
- 原版 Mutter XWayland 缩放对照：`python3 frame-composition/run-xwayland-scale.py`（加 `--small` 测 1600×1000 / 2560×1440）

### 其他合成器（niri / KWin）

以下命令也从 `tests/` 目录执行，仅用于具备相应桌面的专项复核。

- **niri 形状裁剪**：`python3 frame-composition/run-shape-clip.py --runtime /absolute/wine --output /absolute/private-qa/result --existing-niri --fixture /absolute/shape-clip.exe`
- **KWin 首帧提交**：`python3 frame-composition/run-kwin-first-transaction.py --runtime /absolute/wine --output /absolute/private-qa/result`
