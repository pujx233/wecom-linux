# Wine 11.20 补丁说明

本目录维护企业微信私有 Wine 11.20 运行库的构建脚本与累计补丁（当前对应 `5.0.13.8035-8~rc12`，GDI ABI 112，wineserver 协议 964）。

- 正式构建仅应用累计补丁 `wine-11.20-x11-popups.patch`（88 个文件段，零 fuzz、零偏移）。
- `server-signed-dpi.patch` 与 `win32u-dpi-message.patch` 为已并入累计补丁的独立补丁文件，供上游提交审阅。
- 详细机制与设计权衡见 [设计说明](../../docs/design-notes.md)，组件指纹见 [release.json](../../packaging/release.json)，验证摘要见 [validation.json](../../packaging/validation.json)。

## 子系统改动概览

### 1. 窗口合成与状态管理（`winex11.drv` / `win32u` / `server`）
- **共享原生外框**：将主窗与附属层（`PerryShadowWnd`、`TitleBarWindow`）合并到单个 ARGB 原生外框，统一通过 XComposite/XRender/XDamage/Shape 合成，并将几何确认、像素上传与 XSync 完成计数纳入同一绘制事务。
- **四角缩放路由**：对配置的外框开放四角命中区域，命中码复用硬件鼠标消息标志位，保持服务端协议 964。
- **绘制切换与子窗提交**：嵌套子窗通过 `GA_ROOT` 通知顶层外框重合成；直接绘制与内存表面切换时保留有效像素；resize/Expose 时直接提交完整合成缓冲。
- **状态同步**：区分工作区 `IconicState` 与真实 `_NET_WM_STATE_HIDDEN`；修复首次最大化还原尺寸、锁屏恢复工作区、非受管弹窗焦点保留、全屏显示器约束及 96 DPI 奇数尺寸菜单震荡。

### 2. 输入法与 XIM（`winex11.drv` / `win32u` / `imm32` / `msftedit` / 私有 `libX11`）
- **跨进程组合输入**：将外层原生 XIC 的 UTF-16 组合输入转发至同 `GA_ROOT` 外进程子窗（支持 CEF 107 IMM32 模式），候选锚点回到 XIC 线程更新；`win32u` 优先读取当前 HIMC 的显式 `CANDIDATEFORM`。
- **生命周期与重连**：每 XIC 独立维护缓冲与引用计数；改为监听各自显示连接的 `XIM_SERVERS` 属性重连，避免跨线程调用 Xlib；排空 Xlib 内部已缓存事件防止消息泵停顿。
- **同窗 RichEdit 串词**：`msftedit` 在开启 `DuiLibIMEContext=1` 时通过 COM 聚合启用 DuiLib 导出的 `SetFixRichEditImeContext`；配套私有 `libX11`（`patches/xlib/`）在同步 XIM 请求返回前及时派发排队回调。

### 3. 文件对话框、剪贴板与托盘通知（`comdlg32` / `shell32` / `ole32` / `winex11.drv`）
- **文件接口**：接入 `org.freedesktop.portal.FileChooser` 与默认文件管理器定位；当调用方请求 `IShellBrowser` 或使用旧式接口时自动回退 Wine 窗口；修复保存目录导航与手输路径选择契约。
- **剪贴板**：支持文件 URI 粘贴，修复 OLE `CF_BITMAP` 多介质选择与 32/64 位 `Ole Private Data` 跨架构解码。
- **托盘与通知**：原生实现 D-Bus `StatusNotifierItem` 与 `org.freedesktop.Notifications`，修复空图标黑块，菜单文案按 `LC_MESSAGES` 切换中英文。

### 4. 会议、设备与共享内存缓存（`slwga` / `user32` / `qcap` / `winebth` / `mountmgr` / `server`）
- 32 位 `ntdll/loader.c` 在用户启用实验开关时跳过指定版本的 WeMail 预加载入口。入口校验和页保护准备按整组进行。
- 新增双架构内建 `slwga.dll`（导出 `SLIsGenuineLocal`）；修复 `qcap` 32 位摄像头枚举崩溃、`winebth` 名称缓存泄漏、重复 PnP/UDisks 通知及负坐标 DPI 缩放溢出。
- `user32` 支持 IFEO `wineInitialThreadDpiAwareness` 提早设置会议初始化线程 DPI；`win32u` 补齐 `WM_DPICHANGED` 跨进程矩形封送。
- `server/mapping.c` 为 `libcef.dll` 及未页对齐只读 PE 节提供服务端共享缓存。磁盘缓存使用 `O_TMPFILE` 和 `posix_fallocate`，向客户端提供只读描述符。磁盘后端不可用时，CEF 使用带封印的 memfd。

## 构建

```sh
docker build -t wecom-wine-sdk patches/wine
docker run --rm --network none --user "$(id -u):$(id -g)" \
  -v "$PWD:/adapter:ro" -v /absolute/build-area:/work \
  wecom-wine-sdk sh /adapter/patches/wine/build.sh \
  /work/wine-11.20.tar.gz /work/new-output
```

打包步骤见 [UBUNTU.md](../../UBUNTU.md)，回归测试入口见 [tests/README.md](../../tests/README.md)。
