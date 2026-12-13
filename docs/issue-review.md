# 问题处理进度

本页按使用场景整理用户反馈、问题原因和待确认的操作。可按 Issue 编号在[实机清单](../tests/REAL-CLIENT.md)中查找复现步骤。打包与回归情况见[验证记录](wine-validation.md)。

## 窗口与多屏

| 问题 | 已有证据或改动 | 待确认 |
| --- | --- | --- |
| [#3 界面缩放](https://github.com/pujx233/wecom-linux/issues/3) | 从两个旧版升级及同版启动通过。自动、临时指定与保留手工 DPI 的路径有单独用例 | 双屏会议中缩放回切可将普通主窗放大到跨屏，见会议-3 |
| [#5 拖动黑边、最大化闪黑](https://github.com/pujx233/wecom-linux/issues/5) | 已调整合成时机和重绘区域，处理了部分黑边 | KDE 两屏分别设为 130% 和 200% 时连续拖动、缩放和最大化 |
| [#12 拖动时标题栏抖动](https://github.com/pujx233/wecom-linux/issues/12) | 已处理旧位置覆盖新请求、附属层重复位移两条路径 | 报告者使用的 GNOME 46 X11 连续拖动场景 |
| [#15 切换工作区后最小化](https://github.com/pujx233/wecom-linux/issues/15) | 本机切换工作区并返回后可恢复，32 位和 64 位隔离组通过 | 报告者的工作区布局 |
| [#16 还原后弹回最大化](https://github.com/pujx233/wecom-linux/issues/16) | 本机应用按钮和系统快捷键可还原。隔离副屏工作区等于整屏时，连续 56 个稳定样点未弹回 | 在报告者桌面复核 |
| [#17 边角无法缩放](https://github.com/pujx233/wecom-linux/issues/17) | 本机 133% 下贴边拖动，主窗和预览四边四角均可调整。主窗向内约 3 像素时仅 3 个方向触发，预览仍为 8 个 | 核对主窗角区的有效宽度和取整 |
| [#19 XFCE 缩放异常](https://github.com/pujx233/wecom-linux/issues/19) | XFCE 的 Xft/DPI 为 96，GDK 缩放为 1，自动启动为 96 DPI。临时指定 120 后生效，外框底部超出 1600×1000 桌面 | 复核不同工作区下超出底边的情况 |
| [#20 GNOME Shell 退出](https://github.com/pujx233/wecom-linux/issues/20) | 已移除会触发 Mutter 指针约束断言的孤立角区 | 分别检查隔离会话的输入形状、指针约束和报告环境中的窗口操作 |
| [#21 锁屏后任务栏出现重复窗口](https://github.com/pujx233/wecom-linux/issues/21) | 已纳入窗口生命周期检查，旧窗口无法唤回的原因仍未确定 | 在 KDE 锁屏恢复时跟踪新旧窗口和任务栏条目 |
| [#22 微盘闪烁或打不开](https://github.com/pujx233/wecom-linux/issues/22) | 本机三次打开、进目录、返回和最小化恢复正常，未见持续黑区 | 偶发打不开仍需在报告者环境复现 |
| [#25 XFCE 任务栏唤回失败](https://github.com/pujx233/wecom-linux/issues/25) | XFCE Panel 4.20.7 下普通和最大化主窗各 3 轮单击恢复成功，搜索输入读回一致 | 在报告者的面板配置核对 |
| [#26 XFCE 前台窗口被遮挡](https://github.com/pujx233/wecom-linux/issues/26) | 隔离 XFCE 连续面板切换、调整大小后立即切换均通过，企微和对照程序可分别输入 | 复核报告环境的多窗口遮挡 |
| [#27 资料卡闪烁](https://github.com/pujx233/wecom-linux/issues/27) | 本机及隔离 XFCE 均可移入成员卡，群图片各开关 3 次，未见持续闪烁 | 保留首次映射与持续重绘的区别，复核报告者环境 |

窗口状态、层级与绘制的技术依据见[共享外框设计](window-management-refactor.md)。GNOME Wayland 下的结果只覆盖相应的 XWayland 路径，GNOME 原生 X11、KDE 和 XFCE 的报告需分别核对。

## 消息提醒与邮件

| 问题 | 已有证据或改动 | 待确认 |
| --- | --- | --- |
| [#13 托盘图标变黑](https://github.com/pujx233/wecom-linux/issues/13) | 闪烁时用透明像素显示空帧 | 在 KDE 上接收真实新消息，观察闪烁和已读后的图标 |
| [#14 收不到系统通知](https://github.com/pujx233/wecom-linux/issues/14) | 通知接口可以单独调用。普通来信时仍未观察到应用发出 `NIF_INFO`，问题未解决 | 找到真实消息触发的通知路径 |
| [#24 XFCE 任务栏无提醒](https://github.com/pujx233/wecom-linux/issues/24) | Xfce Panel 4.20.7 在 Adwaita 下可以看到闪烁。Yaru 下能读到提醒标志，按钮画面未变化 | 核对报告者的主题、面板配置及真实来信时的请求 |
| [#28 GNOME 任务栏无提醒](https://github.com/pujx233/wecom-linux/issues/28) | 后台窗口完全可见时，GNOME 可能忽略 EWMH 提醒。现同时设置 ICCCM 紧急标志，激活或停止时清除 | 在可见、被遮挡和最小化三种状态下，分别记录来信请求及扩展显示效果 |
| [#29 添加附件后关闭邮件卡住](https://github.com/pujx233/wecom-linux/issues/29) | 本机添加中文附件后关窗保存，草稿正文、格式和附件哈希匹配。点击关闭和 Alt+F4 放弃均可返回主窗输入 | 继续跟踪隔离消息等待用例的首次超时 |

## 稳定性与资源占用

### [#4 AMD 显卡故障](https://github.com/pujx233/wecom-linux/issues/4)

Debian 13、KWin 环境中，RX 6600 和 680M 都有报告。Mesa `25.0.7-2+deb13u1` 的调试符号将提交栈定位到 `amdgpu_cs.cpp` 第 1995 行。
该分支处理 GPU 重置后的提交取消，随后 XWayland 退出。首次 GPU 页错误早于重置，尚未找到触发它的绘制序列。

### [#18 空闲时 CPU 与内存占用](https://github.com/pujx233/wecom-linux/issues/18)

已处理小窗口重复配置、蓝牙设备记录和映射查找等问题，保留只读映像共享。长时间空闲时 CPU 占用仍需排查。
[资源采样](../tests/REAL-CLIENT.md#资源采样与截图判定)分别记录登录、隐藏、打开业务窗口和关闭后的 CPU、PSS 与唤醒趋势。多个进程共享内存时，直接相加 RSS 会重复计算共享页。

## Wayland 截图与会议共享

[#23 Wayland 截图和会议共享黑屏](https://github.com/pujx233/wecom-linux/issues/23) 涉及截图、会议预览和实际共享。以下是排查时的观察结果，各场景需分别确认。

| 场景 | 已观察到的结果 | 待确认 |
| --- | --- | --- |
| 企业微信截图 | 三张图均经企微选区和保存，位置、色块及标记校验通过。取消系统授权后出现过黑色选区，右键退出 | KDE Wayland 选屏与取消授权后的界面 |
| 会议选择器 | 同一会话切到未授权屏幕出现黑预览。分别授权后，混合缩放两屏预览和选区各自正确 | 在选择器内切屏时重新申请授权，另查原生 GTK 窗口枚举 |
| 会议共享 | 在单人会议中分别验证动态窗口、纯测试桌面及停止操作，独立接收端停在登录页 | 接收端是否连续刷新，停止后是否中断 |
| 授权与释放 | 取消、撤销、正常停止后系统会话与视频流均已释放，可重新授权。GNOME 撤销后 10 秒企微仍提示共享中 | 门户缺少独立拒绝入口，需复核撤销后的状态同步 |
| 普通通话 | 与屏幕共享分开验收 | 语音、视频、挂断和再次呼叫 |

[报告者附件](https://github.com/user-attachments/files/35900945/-.-20261205.tar.gz)提供了通过 PipeWire 获取授权画面的思路。Wine 通过整屏读取入口接入[系统选屏](design-notes.md#wayland-取帧路径)。
此前 Mutter 把选区窗口限制在副屏，导致主屏图像从副屏原点开始显示。启动器将选区和工具栏声明为覆盖窗口后，两者使用同一套虚拟桌面坐标。

会议选择器先用 `PrintWindow` 获取位图，再尝试注册 DWM 缩略图。Wine 的 `DwmRegisterThumbnail` 返回 `E_NOTIMPL`。
仅对 `wwmapp.exe` 关闭合成能力声明后，选择器可以显示 Win32 窗口位图。实际共享还涉及 DXGI，需在接收端独立验证。
