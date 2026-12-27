# Wine 12.0-rc2 补丁说明

企业微信使用独立的 Wine 运行库。编译时按 [series.txt](series.txt) 的顺序应用各组补丁，分发时同时提供[累计补丁](wine-12.0-rc2-x11-popups.patch)。构建命令见[从源码构建](../../UBUNTU.md#从源码构建)，调整补丁后请[重新导出累计补丁](#导出累计补丁)。

## 补丁分工

补丁按功能分组。同一个源码文件涉及多组功能时，将该文件的修改集中在一组，便于重放和核对。

| 补丁 | 主要改动 | 相关说明 |
| --- | --- | --- |
| [0001](series/0001-build-and-driver-interfaces.patch) | 构建选项、驱动接口和内部头文件 | [基线与接口](#基线与接口) |
| [0002](series/0002-input-methods.patch) | IMM32、XIM、插入符和候选框 | [中文输入](../../docs/design-notes.md#中文输入) |
| [0003](series/0003-desktop-integration.patch) | 文件选择器、文件打开方式和剪贴板 | [文件与剪贴板](../../docs/design-notes.md#文件剪贴板与通知) |
| [0004](series/0004-status-notifier.patch) | 托盘图标、菜单和桌面通知 | [托盘与桌面通知](../../docs/design-notes.md#托盘与桌面通知) |
| [0005](series/0005-image-cache.patch) | PE 与 CEF 只读映像缓存 | [共享只读缓存](../../docs/design-notes.md#共享只读缓存) |
| [0006](series/0006-devices-and-meeting.patch) | 设备发现与移除、摄像头初始化和会议窗口预览 | [会议与邮件](../../docs/design-notes.md#会议与邮件)、[会议预览](../../docs/design-notes.md#会议预览与实际共享) |
| [0007](series/0007-sta-proxy-release.patch) | 单线程单元中的 COM 代理释放 | [同步消息与代理释放](#同步消息与代理释放) |
| [0008](series/0008-input-and-dispatch.patch) | 线程输入队列、消息分发和光标更新 | [同步消息与代理释放](#同步消息与代理释放) |
| [0009](series/0009-dpi-and-position.patch) | 显示器、DPI 和 Win32 窗口位置 | [显示缩放](../../docs/design-notes.md#显示缩放) |
| [0010](series/0010-surface-and-drawing.patch) | 绘图表面、标题栏混色和桌面取帧 | [窗口与绘制](../../docs/design-notes.md#窗口与绘制)、[Wayland 取帧](../../docs/design-notes.md#wayland-取帧路径) |
| [0011](series/0011-x11-host-events.patch) | X11 事件和鼠标输入 | [边缘命中](../../docs/window-management-refactor.md#边缘命中) |
| [0012](series/0012-x11-window-management.patch) | X11 窗口状态、共享外框和首帧显示 | [任务栏与窗口状态](#任务栏与窗口状态)、[位置请求与状态更新](../../docs/window-management-refactor.md#位置请求与状态更新) |
| [0013](series/0013-process-exit.patch) | 终止目标进程时，若调用线程随作业退出，服务端跳过回复 | [进程退出用例](../../tests/process-exit.py) |
| [0014](series/0014-gstreamer-video-caps.patch) | GStreamer 1.16 的视频平面步长、格式协商和 H.264 属性更新 | [私有库与系统依赖](#私有库与系统依赖) |
| [0015](series/0015-wayland-private-registry.patch) | Wayland 驱动从包内加载键盘布局库 | [私有库与系统依赖](#私有库与系统依赖) |

## 基线与接口

[源码基线](base-revision)是上游 `wine-12.0-rc2` 标签对应的 [a2dbe4e6354d](https://github.com/wine-mirror/wine/commit/a2dbe4e6354dfa797077a08d9674ddd274530a98)。
Unix 模块、服务端以及 32 位和 64 位 Windows 组件使用同一份源码。私有输入法回调使用 GDI ABI 113，服务端协议为 993。

驱动与 `win32u` 使用相同的 `pSetDeviceClipping` 签名。窗口的逻辑 DPI 使用整数，绘制比例单独传递。显示器参数变化时，父子窗口和待挂接的附属窗口都要更新裁剪与坐标转换。

RichEdit 沿用上游的转发方式，`msftedit.CreateTextServices` 调用 `riched20.CreateTextServices`。装配时提供原始 `msftedit.dll`，启动时清除旧的 `DuiLibIMEContext` 配置。

## 同步消息与代理释放

[邮件添加附件后立即关窗](../../docs/issue-review.md#消息提醒与邮件)时，父线程可能正在等待另一进程销毁子窗口。如果子窗口线程此时释放 COM 代理，又需要父线程响应，两个线程就会互相等待。

[0007](series/0007-sta-proxy-release.patch)按单线程单元（STA）的状态处理最后一次释放。

- **正在处理尚未答复的同步消息**　若代理属于当前 STA 且该 STA 尚未退出，引用归零的代理先进入 `deferred_proxies` 队列。COM 消息窗口收到 `DM_RELEASEPROXIES` 后再释放代理。若嵌套消息循环提前取到消息，则用计时器推迟到同步调用结束。
- **消息窗口创建、消息投递或计时器设置失败**　代理仍留在队列里。下一个代理入队时重新尝试投递，STA 退出时清理剩余代理。
- **在同步回调中退出 STA**　发送线程等待窗口销毁期间，无法处理用 `PostMessageW` 投递的普通请求。同进程和跨进程调用都通过 `queue_sta_call()` 分发，只有 `IRundown::RemRelease` 改用 `SendNotifyMessageW`。若发送方指定 `SMTO_BLOCK` 禁止处理传入消息，仍需等它结束阻塞。

[0008](series/0008-input-and-dispatch.patch)允许驱动内部消息独立于普通输入分发。即使另一线程还没取走队首输入，当前线程也能处理驱动消息，避免反复唤醒。光标更新沿用桌面已有的串行机制。

## 任务栏与窗口状态

### 任务栏提醒

窗口管理器（WM）只管理原生外框，附属窗口通过所属窗口的外框发出提醒。`FLASHW_TRAY` 同时设置 `XUrgencyHint` 和 `_NET_WM_STATE_DEMANDS_ATTENTION`。仅闪烁标题栏的请求由 Win32 非客户区处理。

停止闪烁或重新激活窗口时，驱动清除紧急标志。收到活动窗口通知后，驱动重新读取根窗口属性。若当前活动窗口就是请求的目标，即使通知早于本次请求，也能确认激活。旧通知指向其他窗口时，保留当前请求。面板如何显示提醒还取决于桌面环境，详见[托盘与桌面通知](../../docs/design-notes.md#托盘与桌面通知)。

### 弹窗显示

[启动器](../../runtime/launch.sh)分别控制弹窗首次绘制和窗口类型。

| 设置 | 作用 |
| --- | --- |
| `WINE_WECOM_FIRST_PRESENT_ARGB` | 让符合条件的非激活工具弹窗在正文画好前保持透明 |
| `WINE_X11_FIXED_TRANSIENT_ARGB` | 对有所有者且尺寸固定的浮窗也使用首帧透明处理 |
| `WINE_X11_FIXED_TRANSIENT_UTILITY` | 指定哪些浮窗向 WM 声明为工具窗口 |

正文像素上传和帧同步的顺序见[首帧何时可以显示](../../docs/window-management-refactor.md#首帧何时可以显示)。重复调用 `SW_SHOWNA` 时，Wine 仍按标准流程提交显示和堆叠顺序。独立浮窗使用自己的同步计数器。最大化窗口隐藏后原位重显时，驱动保留全屏标志和几何归属。

## 构建与维护

[构建脚本](build.sh)编译 WoW64 和[私有 Xlib](../xlib/README.md)。编译 PE 组件时使用 Wine 源码归档中 `VERSION` 的修改时间作为 `SOURCE_DATE_EPOCH`，避免链接时间变化影响文件指纹。[装配器](../../packaging/assemble-wine.py)核对补丁后的源码树，通过 `make install` 在独立目录安装整套运行库。

### 私有库与系统依赖

[私有依赖构建脚本](build-private.sh)使用[指定的源码归档](private.sha256)。[配置脚本](configure-private.sh)指定链接选项并检查相关库。

- **音视频**　`winedmo.so` 静态链接 FFmpeg 解复用所需的库，链接时隐藏静态库符号。GStreamer 插件仍使用发行版提供的库，避免两套 FFmpeg 相互影响。兼容 GStreamer 1.16 时，视频步长按第一个平面上的首个分量计算。格式参数确定后再读取音视频信息，修改 H.264 属性前先取得可写的 `GstCaps`。
- **网络抓包**　`wpcap.so` 静态链接 libpcap，同样隐藏静态库符号。
- **键盘布局**　X11 和 Wayland 驱动都从 Wine 的 `lib` 目录加载同一份 `libxkbregistry.so.0`。该库静态链接 libxml2，[DTD 补丁](xkbregistry-dtd.patch)让解析器按实际文本长度读取规则。默认布局位于 `/usr/share/X11/xkb`，额外布局位于 `/etc/xkb`。SDK 提供系统 libxkbcommon 和构建工具。
- **ODBC**　配置阶段检查 unixODBC 的运行库名 `libodbc.so.2`，运行时动态加载系统的 ODBC 驱动管理器。

### 导出累计补丁

更改 `series/` 中的补丁或调整 `series.txt` 后，在项目根目录执行以下命令。`--source` 指向包含基线提交并已应用私有补丁的 Wine Git 工作区。`--verify-source` 比较该工作区与补丁重放结果。只导出差异时可以省略此选项。

```sh
python3 patches/wine/export-series.py \
  --source /absolute/wine-source --work-dir /absolute/build-area/patch-replay \
  --output patches/wine/wine-12.0-rc2-x11-popups.patch --verify-source
```

只有上游源码归档时，用 `--archive /absolute/wine-source.tar.gz` 替换 `--source /absolute/wine-source`，同时省略 `--verify-source`。脚本在临时目录中解包并按 `series.txt` 重放补丁。若只需核对已有的累计补丁，将 `--output` 换成 `--check`。

[打包脚本](../../packaging/package.py)核对归档和累计补丁的 SHA-256 后，从同一份上游源码分别应用顺序补丁和累计补丁。两次生成的 Git 源码树都必须匹配构建清单。复用运行库时也执行这项检查。

只调整补丁分组时，导出前后应得到相同的 Wine 源码。[构建清单](../../packaging/release.json)记录源码与运行库指纹，受测安装包的结果见[验证说明](../../docs/wine-validation.md)。
