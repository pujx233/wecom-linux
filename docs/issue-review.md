# 问题处理进度

[常见问题与处理办法](../UBUNTU.md#桌面常见问题) · [版本变化](../CHANGELOG.md) · [验证结果](wine-validation.md) · [实机复现步骤](../tests/REAL-CLIENT.md)

## Ubuntu 安装与显示

| 现象 | 处理进度 |
| --- | --- |
| [#38](https://github.com/pujx233/wecom-linux/issues/38) Ubuntu 20.04、22.04 无法安装或启动 | 旧包要求 `GLIBC_2.38`。降低依赖后，20.04、22.04、24.04 的 Xorg + Openbox 虚拟机均能[安装并扫码登录](wine-validation.md#ubuntu-登录态专项) |
| Openbox 搜索面板全黑 | 未启用桌面合成时出现。开启合成后，无需重启企业微信，已打开的搜索面板就能显示结果 |
| 微盘中文显示为方框 | 仅安装文泉驿微米黑时，聊天中文正常，微盘缺字。24.04 补装[中文字体](../UBUNTU.md#中文字体)并重启企业微信后恢复。20.04 还出现过空白窗口，原因未明 |
| [#22](https://github.com/pujx233/wecom-linux/issues/22) 微盘闪烁、打不开 | Ubuntu 26.04.1 上多次打开、切换目录、最小化和恢复均正常。报告环境尚未复现，无法确定与 20.04 的空白窗口是否同因 |

## 窗口与多屏

### 缩放和绘制

| 反馈 | 处理进度 |
| --- | --- |
| [#3](https://github.com/pujx233/wecom-linux/issues/3) 缩放异常 | GNOME 双屏下按 200% 启动时使用 192 DPI。会议中切换分辨率或缩放后，窗口仍可能[移位](wine-validation.md#实机结果) |
| [#5](https://github.com/pujx233/wecom-linux/issues/5) 拖动时有黑边、最大化闪黑 | KDE 混合缩放双屏下，文档最大化后顶栏持续发黑的问题已修复。铺满前仍可能短暂露出桌面。[拖动时窗口四周出现黑边](https://github.com/pujx233/wecom-linux/issues/5#issuecomment-7759492941)是另一个现象，仍待复核 |
| [#12](https://github.com/pujx233/wecom-linux/issues/12#issuecomment-7899212514) 拖动标题栏时抖动 | 调整标题栏与正文的相对位置后，GNOME 46 X11 下松手时未再回跳，报告者也已确认改善 |
| [#17](https://github.com/pujx233/wecom-linux/issues/17) 窗口四角无法缩放 | GNOME Wayland 下以 133.33% 和 200% 缩放测试，主窗口四边和四角均能调整大小 |
| [#19](https://github.com/pujx233/wecom-linux/issues/19) XFCE 缩放异常 | 自动模式可读取 Xft 的 96 或 120 DPI。手动指定 144 DPI 时，主窗口可能超出 1600×1000 的工作区 |
| [#39](https://github.com/pujx233/wecom-linux/issues/39) 保存图片至微盘时弹窗发白 | 修正图像写入时的透明度。隔离 XFCE 下能看清目录、图标和按钮，取消后可回到聊天 |
| [#40](https://github.com/pujx233/wecom-linux/issues/40) 主窗口上方圆角发黑 | 标题栏按当前正文轮廓裁剪。隔离 XFCE 下，最大化还原及最小化恢复后，圆角外均显示桌面背景 |

[#39](https://github.com/pujx233/wecom-linux/issues/39) 和 [#40](https://github.com/pujx233/wecom-linux/issues/40) 的报告环境均为 Debian sid、XFCE X11，仍需在该环境复核。绘制与点击区域的关系见[共享外框设计](window-management-refactor.md)。

### 任务栏、托盘与焦点

| 反馈 | 处理进度 |
| --- | --- |
| [#15](https://github.com/pujx233/wecom-linux/issues/15) 切换工作区后最小化、[#16](https://github.com/pujx233/wecom-linux/issues/16#issuecomment-7692805793) 还原后弹回最大化 | 已区分工作区隐藏和主动最小化。GNOME 下切回原工作区后窗口可用，报告者确认还原后不再弹回 |
| [#20](https://github.com/pujx233/wecom-linux/issues/20) 切换企业时 GNOME Shell 退出 | 已移除触发 Mutter 指针约束断言的孤立输入区域。缺少第二个企业账号，本轮未复测切换企业 |
| [#21](https://github.com/pujx233/wecom-linux/issues/21#issuecomment-7796700742) 解锁后出现两个任务栏窗口 | 报告者反馈已无法复现。GNOME 实体双屏解锁后原窗口正常，KDE 实际锁屏仍未复测 |
| [#25](https://github.com/pujx233/wecom-linux/issues/25) XFCE 单击任务栏无法恢复 | 普通窗口和最大化窗口均能单击恢复。从面板移到搜索框后立即点击有时无响应，未最小化也能复现 |
| [#26](https://github.com/pujx233/wecom-linux/issues/26#issuecomment-7883501046) XFCE 主窗口遮挡邮件或微盘 | 切换后焦点和窗口顺序一致，报告者反馈未再遇到遮挡 |
| [#27](https://github.com/pujx233/wecom-linux/issues/27#issuecomment-7664567350) 资料卡和群图片闪烁 | 本机和隔离 XFCE 下未见持续闪烁。报告者近期也未复现，触发条件未确定 |
| [#30](https://github.com/pujx233/wecom-linux/issues/30#issuecomment-7883482772) XFCE 托盘菜单出现在主窗口中央 | 选择“更多操作…”后，菜单在托盘图标旁打开。报告者已确认。其他面板的差异见[托盘菜单](../UBUNTU.md#托盘菜单) |
| [#34](https://github.com/pujx233/wecom-linux/issues/34)、[#36](https://github.com/pujx233/wecom-linux/issues/36#issuecomment-7887178085) KDE 最小化后单击任务栏无法恢复 | Manjaro KDE Wayland 的报告者确认 `5.0.13.8035-12` 可恢复。Ubuntu 26.04 KDE X11 的反馈仍需单独复核 |

## 文件与剪贴板

- [#37](https://github.com/pujx233/wecom-linux/issues/37) **双击 DOCX 无响应**。已为 DOCX、XLSX、PPTX 补充[默认打开方式](design-notes.md#附件打开方式)，保留用户已有设置。实机双击聊天附件时，WPS 能打开 DOCX，Papers 能打开 PDF。
- [#32](https://github.com/pujx233/wecom-linux/issues/32) **复制附件后无法粘贴**。补充文件剪贴板格式后，Thunar 和 Dolphin 均可粘贴带中文和空格的文件，内容与原件一致。
- [#33](https://github.com/pujx233/wecom-linux/issues/33) **另存为打开了 Wine 目录**。文档、桌面、下载和图片使用当前 Linux 用户的 XDG 目录，账号数据仍留在原目录。
- [#7](https://github.com/pujx233/wecom-linux/issues/7) **niri 图片预览**。早期问题与阴影拦截点击有关。当前在 niri 26.04 上，从图片直接移到关闭按钮时仍可能无法关闭或选字。绕经主窗口再移回后正常，尚未确定两次问题是否同因。

## 中文输入

[#35](https://github.com/pujx233/wecom-linux/issues/35) **鼠标移出企业微信后无法输入中文**。报告环境为 Arch Linux、niri Wayland 和 fcitx5-rime。[隔离实验](https://github.com/pujx233/wecom-linux/issues/35#issuecomment-7886536939)中，键盘焦点在外框、输入法上下文绑定在正文时，按键可能绕过输入法。GNOME Wayland 搭配 IBus 和 Rime 未复现，仍需在原环境确认。

## 消息提醒与邮件

系统通知、任务栏提醒和托盘闪烁走不同的接口。本轮缺少可核对的真实来信，以下面板和接口结果只覆盖对应环节。

| 反馈 | 处理进度 |
| --- | --- |
| [#13](https://github.com/pujx233/wecom-linux/issues/13#issuecomment-7692792407) 托盘图标闪烁时变黑 | 闪烁时用透明空帧代替黑块。Plasma 面板探针可恢复彩色图标，GNOME 用户也反馈显示正常 |
| [#14](https://github.com/pujx233/wecom-linux/issues/14) KDE 收不到系统通知 | 通知接口可单独调用，但普通来信时仍未观察到企业微信发出 `NIF_INFO`，横幅缺失问题未解决 |
| [#24](https://github.com/pujx233/wecom-linux/issues/24) XFCE 任务栏无提醒 | 同一面板使用 Adwaita 时可见闪烁，使用 Yaru 时能读到提醒标志，按钮外观没有变化 |
| [#28](https://github.com/pujx233/wecom-linux/issues/28) GNOME 任务栏无提醒 | 后台窗口完全可见时，桌面可能忽略原提醒请求。已补充 ICCCM 紧急标志，仍需核对真实来信和已读后标记清除的情况 |
| [#29](https://github.com/pujx233/wecom-linux/issues/29) 添加附件后关闭邮件卡死 | 实机可保存并重开草稿，正文格式和附件保留。点击关闭或按 Alt+F4 放弃后均可返回主窗口输入 |

## Wayland 截图与会议共享

[#23](https://github.com/pujx233/wecom-linux/issues/23) 中的[反馈和示例](https://github.com/user-attachments/files/35900945/-.-20261205.tar.gz)提供了通过 PipeWire 取帧的思路。截图文件、共享选择器的本地预览和接收端画面需要分别确认。选屏方法见[会议共享](../UBUNTU.md#会议共享)，实现见[Wayland 取帧路径](design-notes.md#wayland-取帧路径)。

| 场景 | 处理进度 |
| --- | --- |
| 截图 | GNOME Wayland 单屏和双屏均能保存图片。取消选屏后遮罩消失，副屏工具栏不再跨屏。KDE 下仍需复测 |
| 共享预览 | 只授权主屏后，在选择器中切到副屏不会再次请求授权，预览全黑。重新选屏并授权两屏后均可预览，部分原生窗口可能不在列表中 |
| 共享和停止 | GNOME 中文界面中，单人会议可以开始共享、从系统停止整屏共享并重新授权。尚无独立接收端确认画面刷新和停止时机 |

## 稳定性与资源占用

- [#4](https://github.com/pujx233/wecom-linux/issues/4) **AMD 显卡故障**。Debian 13、KWin 下的 RX 6600 和 680M 均有报告。日志中的 GPU 页错误早于重置，随后 XWayland 退出。Mesa 中的提交取消发生在重置后，触发首次页错误的绘制操作尚未确定。
- [#18](https://github.com/pujx233/wecom-linux/issues/18) **空闲时 CPU 和内存占用偏高**。图片预览和文档缩到最小时重复调整尺寸导致的满核问题已修复。长时间空闲时 CPU 仍有活动。XFCE 下关闭邮件和微盘后，进程组 PSS 比登录时高 385 MiB，详见[资源占用](wine-validation.md#资源占用)。
