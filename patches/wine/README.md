# Wine 12.0-rc2 补丁说明

企业微信使用基于 Wine 12.0-rc2 的私有运行库。补丁按功能分组，涉及多组的同一个源码文件集中在一处修改。

## 补丁分工

下表按[应用顺序](series.txt)列出生成[累计补丁](wine-12.0-rc2-x11-popups.patch)的 16 组补丁。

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
| [0013](series/0013-process-exit.patch) | 终止目标进程时，调用线程也可能随作业退出。服务端此时跳过回复 | [进程退出用例](../../tests/process-exit.py) |
| [0014](series/0014-focal-runtime.patch) | 兼容 glibc 2.31 的文件对话框、桌面采集和 GStreamer 1.16 视频格式 | [构建与维护](#构建与维护) |
| [0015](series/0015-wayland-private-registry.patch) | Wayland 驱动从包内加载键盘布局库 | [构建与维护](#构建与维护) |
| [0016](series/0016-gstreamer-video-caps.patch) | 在视频格式协商完成后读取尺寸，修改 H.264 属性前取得可写的格式描述 | [构建与维护](#构建与维护) |

## 基线与接口

[源码基线](base-revision)是上游 `wine-12.0-rc2` 标签对应的 [a2dbe4e6354d](https://github.com/wine-mirror/wine/commit/a2dbe4e6354dfa797077a08d9674ddd274530a98)。
Unix 模块、服务端以及 32 位和 64 位 Windows 组件使用同一份源码。私有输入法回调使用 GDI ABI 113，服务端协议为 993。

上游已调整裁剪和物理坐标转换，驱动与 `win32u` 共用新的 `pSetDeviceClipping` 签名。窗口的逻辑 DPI 使用整数，绘制比例单独传递。更新显示器参数时，父子窗口和待挂接的附属窗口都要跟着更新。

RichEdit 沿用上游的转发方式，`msftedit.CreateTextServices` 调用 `riched20.CreateTextServices`。装配时提供原始 `msftedit.dll`，启动时清除旧的 `DuiLibIMEContext` 配置。

## 同步消息与代理释放

跨进程销毁子窗口时，调用方正在等窗口线程处理同步消息。如果窗口线程又在释放 COM 代理时等待对方响应，两边就可能互相等待。[邮件添加附件后立即关窗](../../docs/issue-review.md#消息提醒与邮件)涉及这条路径。

单线程单元（STA）先摘下引用归零的代理，把远端释放交给本线程的 COM 消息窗口。嵌套消息循环可能提前取到这条消息，因此窗口还要等同步调用结束，才真正释放代理。

代理入队和发送消息是两个步骤。消息窗口创建失败、投递失败或计时器设置失败时，代理仍留在队列中。下一个代理入队时会再次尝试投递。单元退出时清理剩余代理。

驱动内部消息可以独立于普通输入分发。这样，即使另一线程还没取走排在前面的输入，当前线程也能处理驱动消息，避免反复唤醒。光标更新沿用桌面已有的串行机制。

## 任务栏与窗口状态

**任务栏提醒。** 窗口管理器（WM）管理的是原生外框，附属窗口借用所属窗口的外框发出提醒。
`FLASHW_TRAY` 同时设置 `XUrgencyHint` 和 `_NET_WM_STATE_DEMANDS_ATTENTION`。仅闪烁标题栏的请求由 Win32 非客户区处理。停止闪烁或重新激活窗口时，驱动清除紧急标志。

**弹窗首次显示。** [启动器](../../runtime/launch.sh)启用了三项设置。`WINE_WECOM_FIRST_PRESENT_ARGB` 让符合条件的非激活工具弹窗在正文画好前保持透明。`WINE_X11_FIXED_TRANSIENT_ARGB` 对带有所有者（owner）的固定大小浮窗启用同样的处理。
`WINE_X11_FIXED_TRANSIENT_UTILITY` 单独控制哪些浮窗向 WM 声明为工具窗口。正文像素上传和帧同步的先后关系见[首帧何时可以显示](../../docs/window-management-refactor.md#首帧何时可以显示)。

**再次显示。** 重复调用 `SW_SHOWNA` 时，Wine 仍按标准流程提交显示和堆叠顺序。独立浮窗使用自己的同步计数器。最大化窗口隐藏后原位重显时，驱动保留全屏标志和几何归属。

## 构建与维护

[构建脚本](build.sh)编译 WoW64 和[私有 Xlib](../xlib/README.md)。[装配器](../../packaging/assemble-wine.py)核对源码树，在独立目录安装整套运行库。
[私有依赖构建脚本](build-private.sh)使用[锁定的源文件](private.sha256)。Wine 的 `winedmo.so` 静态链接 FFmpeg 解复用所需的库，`wpcap.so` 静态链接 libpcap。链接时隐藏静态库符号。GStreamer 插件继续使用发行版提供的库，避免两套 FFmpeg 相互影响。
X11 和 Wayland 驱动都从 Wine 的 `lib` 目录加载 `libxkbregistry.so.0`，该库由私有依赖脚本构建一次，静态链接 libxml2。SDK 只提供系统 libxkbcommon 和构建工具。
[DTD 补丁](xkbregistry-dtd.patch)让 libxml2 按实际文本长度读取规则。默认布局位于 `/usr/share/X11/xkb`，额外布局位于 `/etc/xkb`。
Wine 配置阶段检查 unixODBC 的运行库名 `libodbc.so.2`，应用通过动态加载使用系统的 ODBC 驱动管理器。

准备材料、编译和打包的命令见[使用与构建](../../UBUNTU.md#准备构建材料)。

修改系列后，在项目根目录导出累计补丁。`--source` 指向包含基线提交并已应用私有补丁的 Wine Git 工作区。
`--verify-source` 比较该工作区与补丁重放结果。只导出差异时可以省略这个选项。

```sh
python3 patches/wine/export-series.py \
  --source /absolute/wine-source --work-dir /absolute/build-area/patch-replay \
  --output patches/wine/wine-12.0-rc2-x11-popups.patch --verify-source
```

只调整补丁分组时，导出前后应得到相同的 Wine 源码。[构建清单](../../packaging/release.json)记录源码与运行库指纹，受测安装包的结果见[验证说明](../../docs/wine-validation.md)。
