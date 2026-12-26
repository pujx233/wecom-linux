# 企业微信 Linux 适配版

在 Linux 上使用企业微信 **5.0.13.8035**。本项目是非官方适配版，内置 Wine 12.0-rc2，支持 X11 和 Wayland（通过 XWayland），无需另装 Wine。

**5.0.13.8035-13~glibc231.3+review2 兼容性测试版**　面向 Ubuntu 20.04、22.04、24.04 和 26.04。修复了“保存至微盘”弹窗发白、主窗口上方圆角出现黑块和双击 DOCX 附件无法打开的问题。[查看完整变更](CHANGELOG.md)

## 下载安装

适用于 amd64（x86-64）系统。各版本的安装和启动结果见[验证说明](docs/wine-validation.md)。Wayland 会话还需安装 XWayland。

本次测试包尚未发布。正式发布请查看[发布页](https://github.com/pujx233/wecom-linux/releases)。把 `com.qq.wecom.spark_5.0.13.8035-13~glibc231.3+review2_amd64.deb` 和 `SHA256SUMS` 放在同一目录。升级时请先完全退出企业微信。

在下载目录打开终端，校验通过后安装。

```sh
sha256sum --ignore-missing -c SHA256SUMS &&
  sudo apt install ./com.qq.wecom.spark_5.0.13.8035-13~glibc231.3+review2_amd64.deb
```

安装后从应用菜单打开“企业微信”。升级会保留账号和聊天数据。默认用户目录为 `~/.local/share/wecom/prefix`，日志位置和配置方法见[使用说明](UBUNTU.md#运行配置与用户目录)。

## 主要功能

- **聊天与邮件**　使用系统中文输入法。在聊天框中更换字体会保留未选定的拼音，切到搜索框时会取消这次输入。
- **文件与剪贴板**　双击 DOCX、XLSX 或 PPTX 附件可用系统默认应用打开。用系统文件对话框选择附件，在文件管理器中定位文件，在企业微信和其他应用之间复制文件或图片。
- **窗口与缩放**　拖动窗口边角调整大小，在主窗口、邮件、微盘和图片预览之间切换。启动时自动读取桌面缩放，也可[手动设置 DPI](UBUNTU.md#显示缩放)。
- **托盘**　在 KDE Plasma 或支持传统托盘图标的 GNOME Wayland 面板上，右键点击图标即可打开企微菜单。使用 GNOME AppIndicators 时，可以在运行中切换传统托盘支持。XFCE 用户在面板菜单中选择“更多操作…”。
- **截图**　在 Wayland 下点击截图工具，先在系统对话框中选择显示器，再回到企业微信框选并保存。[查看截图依赖和操作步骤](UBUNTU.md#wayland-截图)
- **会议**　从主屏或副屏发起会议。会议窗口首次在发起屏幕上打开，隐藏后再打开时保留上次位置。

## 已知限制

- 文档和微盘窗口最大化时，局部可能短暂出现黑条。KDE Plasma 下首次进入聊天后，右击托盘图标偶尔没有反应，稍后重试可打开菜单。
- 取消 Wayland 系统选屏后可能留下黑色选区，右击可退出。在副屏左边缘截图时，工具栏可能跨到主屏。
- 如果 GNOME 面板关闭了传统托盘支持，或启动时无法读取屏幕缩放，仍需点击“更多操作…”。此时面板不提供图标位置，菜单会在主窗口中间或工作区上方打开。
- 展开文件类型列表后连按两次 Esc 取消，键盘焦点可能转到其他应用。
- 会议中更改分辨率或缩放，窗口可能移位或放大。双屏间拖动窗口时，输入法候选框偶尔会留在原屏。
- 会议共享时直接切到未授权的屏幕，预览可能变黑。请退出选择器，重新发起共享并授权目标屏幕。部分 Linux 原生窗口可能不在列表中，接收端画面仍待验证。
- 在系统中撤销共享授权后，企微可能仍显示共享中。请再点击企微的“结束共享”。
- 部分桌面上，新消息可能没有系统通知或任务栏提醒。长时间空闲时的 CPU 占用仍在排查。
- KDE 混合缩放下有窗口黑边或闪黑的报告，GNOME 46 X11 下的标题栏拖动修复仍待在报告者的 Intel 显卡上复核。部分 AMD 显卡用户还报告了图形故障。

各桌面环境的具体症状见[问题处理进度](docs/issue-review.md)，打包与回归情况见[验证记录](docs/wine-validation.md)。

## 问题反馈与文档

遇到问题可先查[已有反馈](https://github.com/pujx233/wecom-linux/issues)。提交问题时请附上安装包版本、发行版、桌面环境、X11 或 Wayland 会话类型和复现步骤。涉及多屏时，请注明主副屏布局及各屏缩放比例。

- [使用与构建](UBUNTU.md) · [设计说明](docs/design-notes.md) · [Wine 补丁](patches/wine/README.md)
- [隔离回归](tests/README.md) · [实机回归](tests/REAL-CLIENT.md)

企业微信、商标和图标属于腾讯。基础适配来自 [tbsangel/archlinux-wine-wecom-setup](https://github.com/tbsangel/archlinux-wine-wecom-setup)。组件来源及许可见[第三方声明](THIRD-PARTY.md)。

## 支持项目

如果这个项目对你有帮助，欢迎请我喝杯咖啡。

<details>
<summary>☕ 请我喝杯咖啡（微信支付）</summary>

<p align="center">
  <img src="docs/wechat-pay.jpg" alt="微信支付赞赏码" width="280">
</p>

</details>
