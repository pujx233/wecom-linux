# 回归测试

本目录提供私有显示会话和空白 Wine prefix 下的隔离回归。默认运行 117 组测试，启用 `--camera` 后运行 118 组。
实机操作清单见 [REAL-CLIENT.md](REAL-CLIENT.md)，设计背景见 [设计说明](../docs/design-notes.md)。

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

常用参数：
- `--list-cases`：列出所有已注册测试组。
- `--case <name>`：只运行指定测试组（可重复传入）。
- `--camera`：加入摄像头格式枚举组（需要可用设备）。
- `--keep-prefixes`：保留通过测试组的临时 prefix（默认自动清理，失败组默认保留）。
- `--runtime-manifest <path>`：覆盖默认的 `packaging/release.json` 指纹清单。

只有 `upgrade` 组必须提供 `--previous-files`；若给 `cef-image-cache` 传入 `--previous-files`，会同时对比新旧运行库驻留内存。

## 测试矩阵

| 测试组 | 覆盖内容 |
| --- | --- |
| `launcher`、`launcher-clean`、`ibus-supervision` | 启动顺序、环境变量隔离、忙碌判定、服务/注册表失败、CEF 开关、新旧 IME 互斥及私有 IBus 进程识别与超时回收 |
| `winebth-registry` | 按活动适配器清理失效实例，保留已知设备、其他适配器和非当前控制集，跳过正在使用的前缀 |
| `upgrade` | 首次启动、运行中延后升级、退出清后台后更新、同版本不重复复制、27 个 PE 同步与缺失补齐 |
| `prefix-settings` | 100%/200% 自动 DPI、手工 120 DPI、恢复自动、字体渲染与 locale 往返 |
| `cef-image-cache`、`pe-image-cache` | 32/64 位只读节缓存、并发与冲突重定位、COW、卸载回收、tmpfs 后端及 `ENOSPC` 空间不足回退 |
| `popup`、`popup-owned-frame` | 独立与共享外框模式下的尺寸、WM 管理、边缘菜单、alpha、形状、穿透与激活 |
| `systray`、`notifications` | 32/64 位 SNI 空图标/透明/闪烁/重建，以及原生通知正文、图像、替换、取消与服务重启 |
| `workspace-state-32/64` | 跨工作区隐藏、真实最小化、恢复与原生/Win32 焦点归属 |
| `maximize-startup`、`maximize-1/2` | 19 个最大化启动/还原场景、双屏 100%/200%、主副屏交换、负原点与外框几何一致性 |
| `workarea-1/2`、`workarea-layout-1/2` | 面板隐藏/恢复、工作区变化及 `WM_SIZE` 重报矩形 |
| `fullscreen-1/2`、`initial-fullscreen`、`reentrant-fullscreen`、`fullscreen-host-reply`、`display-change-fullscreen` | 原版 Mutter 单屏/跨屏全屏、隐藏重显、回调内全屏、宿主回执乱序与热改显示布局 |
| `pending-native-minimize`、`pending-native-restore` | 等待绘制期间由桌面发起最小化或还原 |
| `display-removal*` | 显示器移除、原点重绑定及挂起绘制/移动/resize 时的恢复 |
| `first*`、`cancel*`、`anchor` | 阴影先画与首帧事务、奇数像素菜单取整、取消重开、owner 附属层坐标锚定 |
| `frame-sync`、`frame-reuse`、`frame-compositor`、`frame-resize-input` | 合成计数与缓冲复用、跨连接隐藏/销毁竞争、XDamage 顺序及四角缩放命中路由 |
| `surface-commit`、`surface-transition`、`own-dc`、`surface-lock` | 嵌套/外进程子窗提交通知、直接绘制与内存表面切换像素保留、CS_OWNDC 与 USER 锁顺序 |
| `resize`、`extents-*`、`foreign`、`foreign-dc`、`roles`、`input`、`create`、`cards`、`native-size` | 尺寸与边距同步、跨进程 GDI、装饰/内容角色、成员卡排层与尺寸边界 |
| `ime-*`、`ime-process-*`、`xim-*`、`richedit-ime` | 32/64 位与跨进程组合输入、候选定位优先级、XIC 生命周期、IBus 重启重连、私有 libX11 回调派发及 RichEdit 聚合 |
| `selection-contracts`、`native-dialogs` | 32/64 位手输路径与 `WS_EX_NOACTIVATE` 契约，以及 84 项 Portal/Shell View 文件对话框用例 |
| `clipboard`、`clipboard-bitmap`、`clipboard-ole` | 文件 URI 粘贴、32/64 位位图及跨架构 OLE `IDataObject` 剪贴板 |
| `cursor-32/64`、`mouse-queue`、`gdiplus`、`foreground-policy`、`popup-focus-32/64`、`preview-shadow` | 外进程光标像素、鼠标消息合并、GDI+ 缩放渲染、标题栏助手策略、非受管弹窗焦点及预览阴影 |
| `initial-thread-dpi`、`dpi-message`、`display-dpi`、`software-licensing` | 会议初始化线程 DPI、`WM_DPICHANGED` 跨进程封送、多屏密度换算及 `slwga.dll` 导出契约 |
| `dynamic-display-dpi` | 双屏 200% → 100% → 200% 下 32/64 位新窗与已开窗口、手动 DPI、布局和 DPI 两种事件顺序、上屏像素和点击坐标 |
| `pnp-32/64`、`pnp-queue`、`bluetooth-names`、`udisks`、`camera` | 设备关系查询、通知去重、`winebth` 内存回收、UDisks 过滤及 DirectShow 摄像头格式枚举 |

## 专项手动探针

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
