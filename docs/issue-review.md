# Issue 处理进度

[构建清单](../packaging/release.json)记录候选版本和运行库来源。Wine 对外版本为 11.20，源码为 `a2dbe4e6354d`。
服务端协议为 993，私有 GDI ABI 为 113。12 组私有补丁随归档重放，见 [验证记录](wine11.20-validation.md)。
更新分类、状态字段权限和外框布局、合成职责已拆分；共同根因、角色范围及验证边界见
[共享外框设计与修复状态](window-management-refactor.md)。

## Wine 基线与私有改动

所有 Wine 模块由同一份源码编译。上游提供中文布局、前台交接、TSF、内存映射查找、显示设备和窗口裁剪修复。
本项目维护共享外框、窗口状态、输入法、PE/CEF 缓存和 WineBth 生命周期等改动。
逻辑 DPI 与物理绘制比例分别处理，私有补丁在重挂时同步子窗，见 [Wine 补丁说明](../patches/wine/README.md)。

构建必须启用 XComposite、XDamage、XRender 和 Shape。缺少 XDamage 时，附属阴影不能参与共享外框，
会引起副屏阴影偏移及外沿输入失败；构建脚本在编译前检查这些配置。
初始化 prefix 的注册表操作禁用 Mono、Gecko 和菜单集成加载，避免新用户启动时出现可选组件安装器。

## 功能待办

### [#23 Wayland 下企业微信截图和会议屏幕共享黑屏](https://github.com/pujx233/wecom-linux/issues/23)

**待开发，下一轮大功能优先评估复用方案，排期未定。**
GNOME Wayland 下，已安装的 `.16` 和原 `.17`（DEB SHA256 前缀 `461aaa9864a1`）对同一动态测试窗的截图均为纯黑。
原 `.17` 的共享选择器没有有效预览，能开始和停止共享。接收端画面尚未验证。同版本重打包后需重新取证。

先按[取帧路径](design-notes.md#wayland-取帧路径)确定每个入口的接入位置。
报告者在 Manjaro KDE Plasma Wayland 双屏环境自报截图、共享和通话可用。
[源码附件](https://github.com/user-attachments/files/35900945/-.-20261205.tar.gz)通过 `LD_PRELOAD`
拦截 `XGetImage`，使用 ScreenCast Portal 和 PipeWire 获取用户授权的画面。
优先审阅 `capture.c`、`hook.c`、Makefile 与测试，从源码独立构建。附件中的预编译库不参与装配。
默认请求显示器的方式仍需评估窗口共享和副屏选择限制。

| 验收场景 | GNOME 与 KDE Wayland 分别验收 |
| --- | --- |
| 企微截图 | 自带工具框选并保存，内容、区域和颜色与目标一致 |
| 选择器 | 桌面和窗口均有真实预览，双屏混合缩放下切换主副屏和选择区域正确 |
| 会议共享 | 独立接收端能看到所选桌面和窗口的持续变化，停止后不再收到画面。缺接收端时单列未验证 |
| 授权与释放 | 只在授权环境中采集。取消、拒绝、撤销授权与停止共享后释放门户会话和 PipeWire 流，再次共享可用 |
| 普通通话 | 独立验证语音、视频、通话结束与再次呼叫 |

## 待解决问题

| Issue | 已有处理 | 仍需验证或处理 |
| --- | --- | --- |
| [#3 UI 缩放](https://github.com/pujx233/wecom-linux/issues/3) | 保留自动 DPI、手工设置和旧环境升级逻辑 | 最终包分别验证新目录、旧版升级、同版启动和系统注册表恢复 |
| [#4 GPU 故障](https://github.com/pujx233/wecom-linux/issues/4) | Debian 13 的 Mesa 25.0.7-2+deb13u1 调试符号将提交栈定位到 amdgpu_cs.cpp 第 1995 行。该分支处理重置后提交取消，随后 Xwayland 退出 | RX 6600 与 680M 均有报告。首个 GPU 页错误发生在重置前，仍缺触发它的绘制序列 |
| [#5 黑边与最大化闪黑](https://github.com/pujx233/wecom-linux/issues/5) | 合成事务和待重绘区域修复 | KDE 混合 130%/200% 缩放和连续缩放的实机验收 |
| [#12 拖动抖动](https://github.com/pujx233/wecom-linux/issues/12) | 修复宿主回执覆盖新位置、附属层重入重复位移 | 报告者 GNOME 46 X11 连续拖动场景 |
| [#13 托盘黑块](https://github.com/pujx233/wecom-linux/issues/13) | 闪烁空帧使用透明像素 | 登录态来信与 KDE 托盘实测 |
| [#14 系统通知](https://github.com/pujx233/wecom-linux/issues/14) | 桥接接口可测；此前真实来信没有 NIF_INFO | 普通新消息通知仍未解决，需定位应用实际通知路径 |
| [#15 工作区误最小化](https://github.com/pujx233/wecom-linux/issues/15) | 区分 IconicState 与桌面 HIDDEN 状态 | 双架构工作区隔离检查、本机最小化唤回及报告者工作区场景分别验收 |
| [#16 还原后弹回](https://github.com/pujx233/wecom-linux/issues/16) | 还原提交完整矩形，操作提示早于最大化请求提交；纯刷新保留宿主状态 | 状态定序、主窗按钮和快捷键最大化还原，以及报告者环境分别验收 |
| [#17 边角缩放](https://github.com/pujx233/wecom-linux/issues/17) | 连续主体及外沿输入形状，走应用非客户区消息 | 双架构三种缩放比例的输入检查、本机主窗及预览边角交互分别验收 |
| [#18 CPU 与内存](https://github.com/pujx233/wecom-linux/issues/18) | 合成回执与实际分配尺寸不同不再触发重复配置；保留共享只读缓存、WineBth 修复和映射查找改进 | 最终包长时间空闲 CPU/PSS；共享页不能用 RSS 求和判断 |
| [#19 XFCE DPI](https://github.com/pujx233/wecom-linux/issues/19) | 保留 XSettings DPI/窗口缩放解析 | XFCE 真实会话验收 |
| [#20 Shell 注销](https://github.com/pujx233/wecom-linux/issues/20) | 输入区改为连续区域，避免旧角区触发的指针约束断言 | 隔离 GNOME 输入形状、指针约束及本机窗口操作分别验收 |
| [#21 锁屏后重复任务栏窗口](https://github.com/pujx233/wecom-linux/issues/21) | 本轮纳入窗口生命周期检查 | KDE 锁屏恢复时旧窗不能唤回的复现与定位 |
| [#22 微盘闪烁或打不开](https://github.com/pujx233/wecom-linux/issues/22) | 修复本机复现的黑区、还原失败及反复最大化 | 最终包复测目录浏览、缩放、最小化恢复和重复重开；原报告偶发打不开需原环境复测 |
| [#23 Wayland 共享和截图](https://github.com/pujx233/wecom-linux/issues/23) | 已纳入[功能待办](#功能待办) | 分别验证自带截图、预览、正式共享取帧与接收端 |
| [#24 XFCE 提醒](https://github.com/pujx233/wecom-linux/issues/24) | Xfce Panel 4.20.7 在 Adwaita 下显示闪烁。Yaru 下窗口库读到提醒标志，按钮采样没有变化 | 报告者的主题、面板配置和来信时应用发出的请求待确认 |
| [#25 XFCE 任务栏唤回](https://github.com/pujx233/wecom-linux/issues/25) | Xfwm4 与 XFCE Panel 上，回移前的真实客户端普通主窗首次恢复 8 次中失败 6 次，最大化窗口 6 次均成功 | 当前候选需用真实主窗重测。核对从 Iconic 恢复后再次最小化的请求来源 |
| [#26 XFCE 前台遮挡](https://github.com/pujx233/wecom-linux/issues/26) | 任务栏切换测试中焦点和窗口层级都移交给另一个程序 | 现场复现时核对活动窗口、置顶属性及遮挡窗口归属 |
| [#27 资料卡闪烁](https://github.com/pujx233/wecom-linux/issues/27) | 独立浮窗公布自身的同步计数器，附属装饰继续共享外框 | 需在群成员列表悬停和群图片预览中核对连续绘制 |
| [#28 GNOME 提醒](https://github.com/pujx233/wecom-linux/issues/28) | 后台窗口完全可见时，GNOME 可忽略 EWMH 提醒。任务栏请求同时设置 ICCCM 紧急标志，停止或激活时清除 | 验证真实来信的 Win32 请求和桌面扩展显示 |
| [#29 邮件关窗](https://github.com/pujx233/wecom-linux/issues/29) | 同步消息期间延后 COM 代理的最终释放。建窗、投递或设定计时器失败后，下次入队重新调度。驱动取消息时可越过同一输入队列中其他线程的待处理输入 | 双进程、嵌套消息和共享队列已覆盖。仍需登录后添加附件、立即关窗并检查主界面和草稿 |

旧候选的隔离通过结果用于选择回归场景，不计入本候选的通过数量。
GNOME XWayland 结果不能代替 GNOME 46 X11 或 KDE 的报告者环境。
