# 问题处理进度

本页按使用场景整理用户反馈、问题原因和待确认的操作。可按 Issue 编号在[实机清单](../tests/REAL-CLIENT.md)中查找复现步骤。打包与回归情况见[验证记录](wine-validation.md)。

## 窗口与多屏

| 问题 | 已有证据或改动 | 待确认 |
| --- | --- | --- |
| [#39 保存至微盘弹窗发白](https://github.com/pujx233/wecom-linux/issues/39) | 旧版把 RGB 正文复制至 ARGB 窗口时清空了透明度，标题栏还会遮住正文。调整客户区提交与标题栏合成后，XFCE 下目录、按钮和标题均可读 | Debian sid 原机复核 |
| [#40 主窗口上方圆角黑块](https://github.com/pujx233/wecom-linux/issues/40) | 标题栏越过正文圆角，恢复窗口时把区域外的黑色带到了屏幕上。现随两个窗口的形状变化重新取交集 | Debian sid 原机复核 |
| [#3 界面缩放](https://github.com/pujx233/wecom-linux/issues/3) | 从两个旧版升级及同版启动通过。自动、临时指定与保留手工 DPI 的路径有单独用例。模拟 GNOME 物理布局且 X11 未提供 DPI 时，200% 主屏取 192 DPI | 双屏会议中缩放回切可将普通主窗放大到跨屏，见会议-3 |
| [#5 拖动黑边、最大化闪黑](https://github.com/pujx233/wecom-linux/issues/5) | 修订版在 GNOME Wayland 下最大化文档和微盘时仍有[短暂局部黑条](wine-validation.md#六项失败)，未见整窗黑屏 | 定位最大化过渡时露出黑色的绘制区域，在 KDE 两屏分别设为 130% 和 200% 时复核 |
| [#12 拖动时标题栏抖动](https://github.com/pujx233/wecom-linux/issues/12) | GNOME 46 X11、120 DPI 下，[修订前首次慢拖](wine-validation.md#120-dpi-标题栏专项)松手后按钮偏移 1 像素。修订版相同起点与大小下首轮及追加 27 轮均未见相对偏移，宽度 1350、1351 时各项按钮操作通过 | 首次偏移的触发条件和报告者的 Intel 显卡环境待复核。鼠标从关闭按钮横移到标题栏空白处时可能保留高亮，移入正文后恢复 |
| [#15 切换工作区后最小化](https://github.com/pujx233/wecom-linux/issues/15) | 本机切换工作区并返回后可恢复，32 位和 64 位隔离组通过 | 报告者的工作区布局 |
| [#16 还原后弹回最大化](https://github.com/pujx233/wecom-linux/issues/16) | 本机应用按钮和系统快捷键可还原。隔离副屏工作区等于整屏时，连续 56 个稳定样点未弹回 | 在报告者桌面复核 |
| [#17 边角无法缩放](https://github.com/pujx233/wecom-linux/issues/17) | 修订版在 GNOME Wayland 200% 下将图片预览和文档窗分别[缩到下限三次](wine-validation.md#50138035-11-窗口尺寸修订)，均可继续操作。133.33% 下主窗和预览的四边四角共 16 次内侧命中，外侧均未误触 | 在报告者的桌面和缩放设置下复核角区命中 |
| [#19 XFCE 缩放异常](https://github.com/pujx233/wecom-linux/issues/19) | XFCE 的 Xft/DPI 为 96，GDK 缩放为 1，自动启动为 96 DPI。临时指定 120 后生效，外框底部超出 1600×1000 桌面 | 复核不同工作区下超出底边的情况 |
| [#20 GNOME Shell 退出](https://github.com/pujx233/wecom-linux/issues/20) | 已移除会触发 Mutter 指针约束断言的孤立角区 | 分别检查隔离会话的输入形状、指针约束和报告环境中的窗口操作 |
| [#21 锁屏后任务栏出现重复窗口](https://github.com/pujx233/wecom-linux/issues/21) | 已纳入窗口生命周期检查，旧窗口无法唤回的原因仍未确定 | 在 KDE 锁屏恢复时跟踪新旧窗口和任务栏条目 |
| [#22 微盘闪烁或打不开](https://github.com/pujx233/wecom-linux/issues/22) | 本机三次打开、进目录、返回和最小化恢复正常，未见持续黑区 | 偶发打不开仍需在报告者环境复现 |
| [#25 XFCE 任务栏唤回失败](https://github.com/pujx233/wecom-linux/issues/25) | XFCE Panel 4.20.7 下普通和最大化主窗各 3 轮单击恢复成功，搜索输入读回一致 | 在报告者的面板配置核对 |
| [#26 XFCE 前台窗口被遮挡](https://github.com/pujx233/wecom-linux/issues/26) | 隔离 XFCE 连续面板切换、调整大小后立即切换均通过，企微和对照程序可分别输入 | 复核报告环境的多窗口遮挡 |
| [#27 资料卡闪烁](https://github.com/pujx233/wecom-linux/issues/27) | 本机及隔离 XFCE 均可移入成员卡，群图片各开关 3 次，未见持续闪烁 | 保留首次映射与持续重绘的区别，复核报告者环境 |
| [#30 XFCE 托盘菜单位置](https://github.com/pujx233/wecom-linux/issues/30) | 修订版在 XFCE 4.20 X11 展开面板菜单后能记住图标位置。GNOME 50.1 Wayland 使用 XEmbed，换边和增减相邻图标后 5 次菜单均与图标对齐。Plasma Wayland 首次进聊天后两次右击未见菜单，稍后[原位复测正常](wine-validation.md#六项失败) | 追踪 Plasma 发出 `ContextMenu` 后首次未显示的原因，补测混合缩放。GNOME 仅提供 SNI 时，点击“更多操作…”仍没有位置 |
| [#36 KDE 单击任务栏无法恢复](https://github.com/pujx233/wecom-linux/issues/36) | KWin 清除隐藏标记后，驱动用旧的最小化样式再次发出请求，导致恢复回执被忽略。开发包在隔离 Plasma Wayland 下交替使用标题栏和任务栏最小化，普通和最大化主窗共 [22 轮单击恢复](wine-validation.md#50138035-12-kde-任务栏恢复)成功 | 在报告者的 Manjaro KDE 环境复核 |

窗口状态、层级与绘制的技术依据见[共享外框设计](window-management-refactor.md)。GNOME Wayland 下的结果只覆盖相应的 XWayland 路径，GNOME 原生 X11、KDE 和 XFCE 的报告需分别核对。

## 文件与剪贴板

- [#37 双击 DOCX 无响应](https://github.com/pujx233/wecom-linux/issues/37)。旧版的 Wine 缺少文件关联，打开请求在送到桌面前就失败。现在 DOCX、XLSX、PPTX 沿用 PDF 的桌面打开路径。Ubuntu 26.04 下已核对 WPS 中的 DOCX 文件名与正文，聊天附件双击仍需用真实样本复核。

- [#32 聊天附件无法粘贴](https://github.com/pujx233/wecom-linux/issues/32)。旧版提供的 URI 列表在 Dolphin 可用，Thunar 提示剪贴板为空。补充复制格式后，两者都能粘贴英文名和含空格的中文名附件，落盘内容与原件一致。
- [#33 另存为的文档目录](https://github.com/pujx233/wecom-linux/issues/33)。旧版的“文档”打开 Wine 用户目录。实测文档、桌面、下载、图片都能保存到指定的 XDG 目录，原账号目录 `Documents/WXWork` 保持不变。

## 消息提醒与邮件

| 问题 | 已有证据或改动 | 待确认 |
| --- | --- | --- |
| [#13 托盘图标变黑](https://github.com/pujx233/wecom-linux/issues/13) | 闪烁时用透明像素显示空帧。32 位和 64 位探针在 Plasma 6.6.7 面板上均验证了纯黑图标、透明空帧和恢复后的彩色图标 | 在 KDE 上接收真实新消息，观察闪烁和已读后的图标 |
| [#14 收不到系统通知](https://github.com/pujx233/wecom-linux/issues/14) | 通知接口可以单独调用。普通来信时仍未观察到应用发出 `NIF_INFO`，问题未解决 | 找到真实消息触发的通知路径 |
| [#24 XFCE 任务栏无提醒](https://github.com/pujx233/wecom-linux/issues/24) | Xfce Panel 4.20.7 在 Adwaita 下可以看到闪烁。Yaru 下能读到提醒标志，按钮画面未变化 | 核对报告者的主题、面板配置及真实来信时的请求 |
| [#28 GNOME 任务栏无提醒](https://github.com/pujx233/wecom-linux/issues/28) | 后台窗口完全可见时，GNOME 可能忽略 EWMH 提醒。现同时设置 ICCCM 紧急标志。另在 Openbox 隔离环境观察到激活后紧急标志偶发残留，已发布的 `-10` 和 `-11` 候选包均能复现，见[验证记录](wine-validation.md) | 在可见、被遮挡和最小化三种状态下，分别记录来信请求及扩展显示效果。另查激活后紧急标志残留的触发时序 |
| [#29 添加附件后关闭邮件卡住](https://github.com/pujx233/wecom-linux/issues/29) | 本机添加中文附件后关窗保存，草稿正文、格式和附件哈希匹配。点击关闭和 Alt+F4 放弃均可返回主窗输入 | 继续跟踪隔离消息等待用例的首次超时 |

## 稳定性与资源占用

### [#4 AMD 显卡故障](https://github.com/pujx233/wecom-linux/issues/4)

Debian 13、KWin 环境中，RX 6600 和 680M 都有报告。Mesa `25.0.7-2+deb13u1` 的调试符号将提交栈定位到 `amdgpu_cs.cpp` 第 1995 行。
该分支处理 GPU 重置后的提交取消，随后 XWayland 退出。首次 GPU 页错误早于重置，尚未找到触发它的绘制序列。

### [#18 空闲时 CPU 与内存占用](https://github.com/pujx233/wecom-linux/issues/18)

已处理小窗口重复配置、蓝牙设备记录和映射查找等问题，保留只读映像共享。长时间空闲时 CPU 占用仍需排查。
图片预览和文档窗缩到下限时，`-10` 和修订前的 `-11` 都能在[隔离探针](wine-validation.md#窗口缩到下限后卡住)中触发重复调整。修订版区分应用的尺寸修正与普通刷新，桌面控制拖动时不回写外框，详见[位置请求与状态更新](window-management-refactor.md#位置请求与状态更新)。本机登录态各实测三次，未再出现持续满核，首次内拖期间 CPU 中位数分别为 10.64% 和 11.65%。
[资源采样](../tests/REAL-CLIENT.md#资源采样与截图判定)分别记录登录、隐藏、打开业务窗口和关闭后的 CPU、PSS 与唤醒趋势。多个进程共享内存时，直接相加 RSS 会重复计算共享页。

## Wayland 截图与会议共享

[#23 Wayland 截图和会议共享黑屏](https://github.com/pujx233/wecom-linux/issues/23) 涉及截图、会议预览和实际共享。以下是排查时的观察结果，各场景需分别确认。

| 场景 | 已观察到的结果 | 待确认 |
| --- | --- | --- |
| 企业微信截图 | 隔离 GNOME Wayland 下，单屏和双屏两侧分别用企微剪刀保存 PNG，位置、色块及标记校验通过。取消或超时会出现黑色选区，可右键退出。副屏选区靠左时工具栏左端可跨屏 | KDE Wayland 选屏与取消授权后的界面 |
| 双屏取帧 | 在隔离 GNOME Wayland 桌面中，32 位程序经 `GetDC(NULL)`、`BitBlt` 读取两屏。请求区域完全落在未授权屏幕时，旧实现会把全黑图当作成功结果。现在该请求失败，整桌面请求只填充已授权部分，重新授权后动态色块恢复 | 授权后同一屏仍然黑屏的反馈、KWin 下的企微选区及接收端画面 |
| 会议选择器 | 同一会话切到未授权屏幕出现黑预览。分别授权后，混合缩放两屏预览和选区各自正确 | 在选择器内切屏时重新申请授权，另查原生 GTK 窗口枚举 |
| 会议共享 | 在单人会议中分别验证动态窗口、纯测试桌面及停止操作，独立接收端停在登录页 | 接收端是否连续刷新，停止后是否中断 |
| 授权与释放 | 取消、撤销、正常停止后系统会话与视频流均已释放，可重新授权。GNOME 撤销后 10 秒企微仍提示共享中 | 门户缺少独立拒绝入口，需复核撤销后的状态同步 |
| 普通通话 | 与屏幕共享分开验收 | 语音、视频、挂断和再次呼叫 |

[报告者附件](https://github.com/user-attachments/files/35900945/-.-20261205.tar.gz)提供了通过 PipeWire 获取授权画面的思路。Wine 通过整屏读取入口接入[系统选屏](design-notes.md#wayland-取帧路径)。
此前 Mutter 把选区窗口限制在副屏，导致主屏图像从副屏原点开始显示。启动器将选区和工具栏声明为覆盖窗口后，两者使用同一套虚拟桌面坐标。

会议选择器先用 `PrintWindow` 获取位图，再尝试注册 DWM 缩略图。Wine 的 `DwmRegisterThumbnail` 返回 `E_NOTIMPL`。
仅对 `wwmapp.exe` 关闭合成能力声明后，选择器可以显示 Win32 窗口位图。实际共享还涉及 DXGI，需在接收端独立验证。
