# 回归测试

本目录提供私有显示会话和空白 Wine prefix 下的隔离回归。当前登记 157 组测试，启用 `--camera` 后为 158 组。当前候选的执行状态见验证摘要。
实机操作清单见 [REAL-CLIENT.md](REAL-CLIENT.md)，设计背景见 [设计说明](../docs/design-notes.md)。
GNOME 46 原生 X11 与 KWin 混合缩放环境见 [桌面复现虚拟机](environments/README.md)。

## 运行环境

需要完整的 Wine WoW64 运行库、对应补丁源码，以及 Python GI/Pillow、GNOME/Mutter、Xwayland、PipeWire、GStreamer、双架构 MinGW、Xvfb、Openbox、xcompmgr、IBus、`bwrap`、`libdbus` / `Xdamage` 开发头文件，以及 `zh_CN.UTF-8` 和 `en_US.UTF-8` locale。

## 统一入口

```sh
python3 tests/run-suite.py \
  --files /absolute/package-files \
  --source /absolute/patched-wine-source \
  --previous-files /absolute/previous-package-files \
  --output /absolute/new-qa
```

构建、临时文件和证据放在项目内的固定目录；统一入口将 `TMPDIR` 设为输出目录下的 `tmp`。
私有会话使用 Unix socket，输出根路径需足够短，例如项目根下的 `.local-debug/q`。

常用参数：

- `--list-cases`：列出所有已注册测试组。
- `--case <name>`：只运行指定测试组（可重复传入）。
- `--camera`：加入摄像头格式枚举组（需要可用设备）。
- `--keep-prefixes`：保留通过测试组的临时 prefix（默认自动清理，失败组默认保留）。
- `--runtime-manifest <path>` 指定受测阶段的指纹清单。默认使用 `packaging/packaged-runtime.json`，未去除调试节的运行库使用 `packaging/release.json`。

测试入口在执行前核对 43 个 Wine 组件和完整运行库。装配清单还包含启动脚本和配置的指纹。
清单缺失或指纹不符时，`result.json` 记录差异并将 `runtime_verified` 设为 `false`，用例不启动。
单独运行 `launcher`、`launcher-clean` 或 `display-dpi` 时，若未显式指定清单，`runtime_verified` 为 `null`。
用例结果记录在 `groups` 中。

只有 `upgrade` 组必须提供 `--previous-files`；若给 `cef-image-cache` 传入 `--previous-files`，会同时对比新旧运行库驻留内存。

## 测试矩阵

| 测试组 | 覆盖内容 |
| --- | --- |
| `launcher`、`launcher-clean`、`ibus-supervision` | 启动顺序、环境变量隔离、忙碌判定、服务/注册表失败、批量配置、CEF 开关及私有 IBus 进程识别与超时回收 |
| `winebth-registry` | 按活动适配器清理失效实例，保留已知设备、其他适配器和非当前控制集，跳过正在使用的前缀 |
| `upgrade` | 首次启动、运行中延后升级、退出清后台后更新、同版本不重复复制、32 个 PE 路径同步、缺失补齐与同版本错误文件修复 |
| `prefix-settings` | 100%/200% 自动 DPI、手工 120 DPI、恢复自动、字体渲染与 locale 往返 |
| `cef-image-cache`、`pe-image-cache` | 真实 CEF 四种开关组合、32/64 位只读节缓存、并发与冲突重定位、COW、卸载回收、tmpfs 后端及 `ENOSPC` 空间不足回退 |
| `popup`、`popup-owned-frame` | 独立与共享外框模式下的尺寸、WM 管理、边缘菜单、alpha、形状、穿透与激活 |
| `systray`、`notifications` | 32/64 位 SNI 空图标/透明/闪烁/重建，以及原生通知正文、图像、替换、取消与服务重启 |
| `message-waits` | 32/64 位跨进程子窗口销毁、COM 代理释放计数、投递失败后重新调度、嵌套消息和共享输入队列等待 |
| `maximized-remap-32/64` | 工作区覆盖显示器时，最大化隐藏重显保留最大化状态及还原尺寸 |
| `flash-attention-32/64` | 普通窗口、共享外框及附属窗口的任务栏提醒；核对 WM 目标、标题栏单独闪烁、紧急标志、停止和重新聚焦，以原生请求作对照 |
| `workspace-state-32/64` | 跨工作区隐藏、真实最小化、恢复与原生/Win32 焦点归属 |
| `maximize-startup`、`maximize-1/2` | 19 个最大化启动/还原场景、双屏 100%/200%、主副屏交换、负原点与外框几何一致性 |
| `workarea-1/2`、`workarea-layout-1/2` | 面板隐藏/恢复、工作区变化及 `WM_SIZE` 重报矩形 |
| `fullscreen-1/2`、`initial-fullscreen`、`reentrant-fullscreen`、`fullscreen-host-reply`、`display-change-fullscreen` | 原版 Mutter 单屏/跨屏全屏、隐藏重显、回调内全屏、宿主回执乱序与热改显示布局 |
| `pending-native-minimize`、`pending-native-restore` | 等待绘制期间由桌面发起最小化或还原 |
| `display-removal*` | 显示器移除、原点重绑定及挂起绘制/移动/resize 时的恢复 |
| `first*`、`cancel*`、`anchor-32/64` | 阴影先画与首帧事务、奇数像素菜单取整、取消重开及位置回调重入时的附属层提交 |
| `host-reentry-32/64` | 有无外框下保留新的 P2、应用请求 P3，以及回调对 `WINDOWPOS` 的主动修改 |
| `state-refresh-32/64` | 状态/几何两种回执顺序、有无外框、layered 两种刷新与任务栏 Add/Delete；刷新不重发最大化、暂缓还原不忙循环，显式几何和状态请求仍生效 |
| `paint-resume-32/64` | 最大化状态先回、几何后回且正文等待全窗重绘；异步绘制完成后同步宿主几何，保留外框身份，正常还原且静止后无额外请求与回调 |
| `frame-remap-32/64` | WM 撤管时按 GTK 边距重挂、重显位置保持；隐藏显式移动、首次 Map 位置、无阴影/无外框与最大化还原对照 |
| `odd-geometry-32/64` | 三种 DPI 感知模式、有无外框下的奇数物理位置与尺寸、静止时消息计数、后续宿主移动与应用请求，以及不同泵线程 DPI |
| `frame-sync`、`frame-reuse`、`frame-compositor`、`frame-resize-input` | 合成计数与缓冲复用、跨连接隐藏/销毁竞争、XDamage 顺序；32/64 位和 100%/133%/200% 下的八方向及圆角缩放、命中与按键消息、应用拒绝缩放、主体点击、连续输入形状和阴影穿透 |
| `surface-commit`、`surface-transition`、`own-dc`、`surface-lock` | 嵌套/外进程子窗提交通知、直接绘制与内存表面切换像素保留、CS_OWNDC 与 USER 锁顺序 |
| `resize`、`extents-*`、`foreign`、`foreign-dc`、`roles`、`roles-32`、`input`、`create`、`cards`、`native-size` | 尺寸与边距同步、跨进程 GDI；双架构角色声明、owner/parent 与原生父节点、晚创建及重挂生命周期；成员卡排层与尺寸边界 |
| `owner-order-32`、`owner-order-64` | 初始化 TOPMOST 后降层、普通及置顶 owner 的排序和独立置顶窗口边界 |
| `ime-*`、`ime-process-*`、`xim-*` | 32/64 位与跨进程组合输入、候选定位优先级、XIC 生命周期、IBus 重启重连、私有 libX11 回调派发 |
| `selection-contracts`、`native-dialogs` | 32/64 位手输路径与 `WS_EX_NOACTIVATE` 契约，以及 84 项 Portal/Shell View 文件对话框用例 |
| `clipboard`、`clipboard-bitmap`、`clipboard-ole` | 文件 URI 粘贴、32/64 位位图及跨架构 OLE `IDataObject` 剪贴板 |
| `cursor-32/64`、`mouse-queue`、`gdiplus`、`popup-focus-32/64`、`preview-shadow` | 外进程光标像素、鼠标消息合并、GDI+ 缩放渲染、非受管弹窗焦点及预览阴影 |
| `initial-thread-dpi`、`dpi-message`、`display-dpi`、`software-licensing` | 会议初始化线程 DPI、`WM_DPICHANGED` 跨进程封送、多屏密度换算及 `slwga.dll` 导出契约 |
| `dynamic-display-dpi`、`dynamic-display-dpi-extents` | 双屏 200% → 100% → 200% 下 32/64 位新窗与已开窗口、手动 DPI、布局和 DPI 两种顺序及紧邻事件、外扩边距、上屏像素和点击坐标 |
| `dynamic-display-dpi-pm` | 双架构普通 PM 窗口和 64 位最大化；系统感知与 PM 窗口在最小化期间改变 DPI，分别由应用和桌面激活恢复；核对实际 context、通知、保存尺寸、三层窗口像素和点击 |
| `frame-dpi-constraints-32/64` | 旧尺寸回执、邻近尺寸及最终尺寸受约束、等待期间的新 DPI 请求；检查实际几何、同步完成和静止后的请求计数 |
| `frame-configure-ack-32/64` | 1×1 实际窗口与 2×2 合成回执不产生重复配置；解除约束后的显式尺寸请求仍更新 Win32、正文和外框 |
| `state-refresh-dpi-32/64` | 私有 GNOME 原生 XWayland 缩放下，副屏窗口暂停处理 DPI 通知时，位置不变的刷新与区域更新保持原生几何和可见状态；恢复处理后尺寸正确 |
| `attached-dpi-anchor-32/64` | owner 回调中的附属位置请求尚未提交时重入处理附属层 DPI 通知，保持新目标；提交后正文、附属层和对称边距一致 |
| `offscreen-dpi-32/64` | WM 将窗口移到虚拟屏外再移回原位，随后 DPI 往返仍保持原生位置、逻辑尺寸、可见状态与正确的原生大小 |
| `pnp-32/64`、`pnp-queue`、`bluetooth-names`、`udisks`、`camera` | 设备关系查询、通知去重、`winebth` 内存回收、UDisks 过滤及 DirectShow 摄像头格式枚举 |

`dynamic-display-dpi-pm` 使用 `--pm-only --state maximized --state minimized --restore-mode both`：
普通窗口只改变资源 DPI，最大化按布局→资源、最小化按资源→布局改变宿主缩放。
最小化覆盖两种 DPI 感知模式、32/64 位及两种恢复入口；共 11 个子例独立记录，组结果取全部通过。

`state-refresh` 用初始原生矩形明确设置宿主还原位置，核对恢复前置后再执行应用刷新。
IME 几何操作保留首次应用快照；原生尺寸与该快照不一致时，在五秒内读取新的应用快照，
再核对原生尺寸与候选坐标。各次观测独立记录，持续不一致仍判失败。

## 专项手动探针

### 附属窗口定位对照

`owned-placement` 和 `owned-placement-transparent` 在独立 GNOME/XWayland 会话中，
先验证主体点击，再通过标题栏把主体拖出工作区，检查阴影是否保持相对位置。
runner 记录实际加载的 Wine 模块、Win32 与 X11 矩形、鼠标位置及最终呈现。
不加 `--shared-frame` 可测试独立窗口映射；两条路径使用相同的几何预期。

```sh
/usr/bin/python3 tests/frame-composition/run-owned-placement.py \
  --runtime /absolute/wine --output /absolute/private-qa/placement --shared-frame
```

### 双屏快速会议探针
用于验证实机/隔离桌面的会议首次选屏、DPI 与全帧 GDI 直拷贝尺寸：

```sh
out=$(mktemp -d)
x86_64-w64-mingw32-gcc -O2 -Wall -Wextra -Werror -municode meeting-display.c \
  -o "$out/meeting-display.exe" -lshcore -luser32
WINEPREFIX="$prefix" WINESERVER="$files/wine/bin/wineserver" "$files/wine/bin/wine" \
  "$out/meeting-display.exe" --wait '快速会议' 962 642 | tee "$out/window.jsonl"
```

- 检查现有会议：`meeting-display.exe --snapshot`
- 动态缩放跟踪：`meeting-display.exe --change-dpi 快速会议 962 642 192` 与 `--repaint 快速会议 <HWND>`
- 核对绘制缓冲：`python3 check-meeting-backing.py "$out/window.jsonl" "$out/meeting-qt.log"`（或 `--gdi` 配合 Wine relay 日志）
- 原版 Mutter XWayland 缩放对照：`python3 frame-composition/run-xwayland-scale.py`（加 `--small` 测 1600×1000 / 2560×1440）

### 其他合成器（niri / KWin）
- **niri 形状裁剪**：`python3 frame-composition/run-shape-clip.py --runtime /absolute/wine --output /absolute/private-qa/result --existing-niri --fixture /absolute/shape-clip.exe`
- **KWin 首帧提交**：`python3 frame-composition/run-kwin-first-transaction.py --runtime /absolute/wine --output /absolute/private-qa/result`
