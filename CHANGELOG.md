# 变更日志

按主要里程碑汇总企业微信 Linux（Wine 11.20）适配版本的变动；详细设计说明见 [docs/design-notes.md](docs/design-notes.md)。

## 5.0.13.8035-8~rc12（2026-11-30）

- 同步父子窗的显示器 DPI，修复切换缩放后快速会议按钮收到错误客户区坐标的问题。
- 运行中 DPI 跟踪改为显式实验开关（`WECOM_TRACK_DESKTOP_DPI=1`）；启动时仍自动读取桌面 DPI，并保留用户手工值。
- 修复旧前缀缺目录时的升级和 Boost 锁恢复，补齐私有 IBus 前端的进程识别及退出超时。

## 5.0.13.8035-8~rc11（内部候选，2026-11-29）

- GNOME Wayland 自动 DPI 模式在发布新密度后同步系统 DPI 感知窗口的 X11 外框、画面和输入坐标。

## 5.0.13.8035-8~rc10（内部候选，2026-11-29）

- 上游客户端更新为 5.0.13.8035。CEF 和 WeMail 适配绑定到该版官方二进制，沿用 RC10 的 Wine 运行库。

## 5.0.13.6005-8~rc10（内部候选，2026-11-29）

- GNOME Wayland 自动 DPI 模式跟随 XWayland 的显示密度变化。切换 100% 和 200% 后，新建的每显示器 DPI 感知窗口使用最新密度。

## 5.0.13.6005-8~rc9（内部候选，2026-11-28）

- **窗口与交互**：修复主窗口四角无法拖拽缩放；修复切换工作区误判最小化（#15）、锁屏解锁后误入全屏覆盖 Dock（#16）及首次最大化还原丢失普通尺寸的问题。
- **WeMail 焦点**：为 `MonitorWidget` 补齐 `Qt::WindowDoesNotAcceptFocus` → `WS_EX_NOACTIVATE` 契约，并在空闲启动时自动扫描版本目录以 `renameat2(RENAME_EXCHANGE)` 原子更新。
- **托盘与通知**：修复托盘清空图标变黑块（#13）；通过 D-Bus 接入 `org.freedesktop.Notifications.Notify` 原生通知接口（#14）；托盘菜单文案随 `LC_MESSAGES` 切换中英文。
- **文件与选择**：修复兼容文件对话框手输绝对路径/相对文件名无法插入，补齐 `WS_EX_NOACTIVATE` 契约。
- **运行与打包**：统一新装模板与老 prefix 原地升级的 26 个 Wine PE 清单（`wine-prefix-files.json`），原生外框模式移除 `titlebar-managed.exe` 的全局鼠标钩子，累计 Wine 补丁规范化为 87 段零 fuzz/零偏移；保持 wineserver 协议 964。

## 5.0.13.6005-8~rc3（2026-11-25）

- 修复显式候选位置（`CFS_CANDIDATEPOS`）被后续 composition/caret 通知覆盖导致的候选框上下跳动。
- 修复 `ImmSetCompositionWindow` 先于 `SetCaretPos` 更新时的候选高度抖动。
- 启动与 prefix 配置统一自动选择可用 UTF-8 locale（`zh_CN.UTF-8` / `C.UTF-8`），locale 切换时自动重导字体回退表。

## 5.0.13.6005-7（2026-11-22）

- **输入法与串词**：通过 `msftedit` 聚合适配器与包内私有 `libX11` 同步派发待处理 XIM 回调，修复聊天与搜索同窗切换串词及快速输入提交旧词；邮件 CEF 107 切换至 Wine 原生 IMM32 跨进程组合输入，独立管理 per-XIC 预编辑状态并修复 IBus 重启跨线程重连。
- **剪贴板与托盘恢复**：修复 OLE `CF_BITMAP` 多介质渲染及 32/64 位 `Ole Private Data` 跨架构解码；修复托盘恢复时的原生焦点同步。
- **文件对话框**：支持保存对话框在同时设置目录标志时保留文件名并导航；根据 COM 回调是否请求 `IShellBrowser` 自动选择 Portal 或 Wine 视图。
- **多屏与稳定性**：修复 `qcap` 32 位摄像头枚举崩溃（#9）、文档页切绘制模式导致侧栏白屏（#10）、GNOME 46 X11 截图错屏（#11）、`WM_DPICHANGED` 跨进程矩形传递、`server/user.h` 负坐标 DPI 换算溢出及 KWin 缩放首帧黑边（#5）。

## 5.0.13.6005-6（2026-11-16）

- 会议组件：补充双架构内建 `slwga.dll` 修复会议启动加载失败（#8）；通过 `wineInitialThreadDpiAwareness` 修复 WeMeet 初始化线程 DPI 误配与高 DPI 二次缩放；修复非受管弹窗被 WM 前台同步误关。
- 内存与设备：为 `libcef.dll` 及其他只读 PE 节启用服务端共享只读缓存（`posix_fallocate` 预留空间防 `SIGBUS`）；修复 `winebth.so` 名称缓存内存泄漏与重复 PnP/UDisks 通知。
- 图片预览与邮件：修复独立预览阴影穿透（#7）及外进程 `Chrome_WidgetWin_0` 输入识别（#6）。

## 5.0.13.6005-5（2026-11-08）

- 升级切换：通过 `prefix-state.py` 区分企微客户端与残留 Wine 后台服务，支持运行中唤回现有实例、退出后自动清后台并完成更新。
- 窗口与菜单：修复 96 DPI 奇数像素菜单的尺寸提示震荡、成员卡/预览后台排层争用、以及最大化/全屏状态事务边界。

## 5.0.13.6005-4（2026-11-06）

- 首版独立 DEB：内置私有 Wine 11.20，集成共享原生外框合成（XComposite/XRender/XDamage/Shape）、XDG FileChooser Portal、文件剪贴板 URI、字体配置与 DPI 自动检测。
