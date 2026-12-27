# 企业微信 Linux 适配版

企业微信 **5.0.13.8035** 的非官方 Linux 适配版，内置独立的 Wine 运行环境。支持 X11 和 Wayland（通过 XWayland），无需另装 Wine。

**[下载安装包](https://github.com/pujx233/wecom-linux/releases)** · [更新日志](CHANGELOG.md) · [使用说明](UBUNTU.md) · [问题反馈](https://github.com/pujx233/wecom-linux/issues)

## 主要功能

- 支持聊天、邮件、微盘、在线文档和会议。
- 在聊天、搜索和邮件正文中使用系统中文输入法。
- 用系统文件选择器添加和另存附件，在文件管理器中定位文件，跨应用复制图片和文件。
- 双击聊天中的 DOCX、XLSX、PPTX 附件，用系统默认应用打开。
- 启动时自动读取桌面缩放，支持多显示器、任务栏和[系统托盘](UBUNTU.md#托盘菜单)。
- 在 Wayland 下通过系统对话框选择显示器，[截图](UBUNTU.md#wayland-截图)或[发起屏幕共享](UBUNTU.md#会议共享)。

## 下载安装

提供 amd64（x86-64）架构的 DEB 安装包。已在 Ubuntu 20.04、22.04、24.04 和 26.04 上验证中文输入、附件另存和图片预览。[查看测试环境](docs/wine-validation.md)

从[发布页](https://github.com/pujx233/wecom-linux/releases)下载 `com.qq.wecom.spark_5.0.13.8035-13_amd64.deb` 和 `SHA256SUMS`，放在同一目录。升级前请先在企业微信托盘菜单中选择“退出”，原有账号和聊天记录会保留。

在下载目录打开终端，校验通过后安装。

```sh
sha256sum --ignore-missing -c SHA256SUMS &&
  sudo apt install ./com.qq.wecom.spark_5.0.13.8035-13_amd64.deb
```

安装后从应用菜单打开“企业微信”。如需[调整显示缩放](UBUNTU.md#显示缩放)或[查看启动日志](UBUNTU.md#运行配置与用户目录)，请参阅使用说明。

## 已知问题

- 多屏环境下更改分辨率或缩放，主窗口和会议窗口可能移位。文档和微盘最大化时偶尔会短暂闪黑。
- Wayland 会议共享切到未授权的屏幕时，预览会变黑。请重新发起共享并授权目标屏幕。
- 部分桌面没有新消息横幅或任务栏提醒。
- XFCE 下从面板移到搜索框后立即点击，偶尔没有反应。niri 下图片预览的关闭按钮可能失效，可按 Esc 关闭。
- 微盘中文显示为方框时，可尝试[补装中文字体](UBUNTU.md#中文字体)。Ubuntu 20.04 下还可能出现微盘空白、无法关闭的问题。
- 长时间空闲时的 CPU 占用和部分 AMD 显卡上的图形故障仍在排查。

[常见问题与处理办法](UBUNTU.md#桌面常见问题) · [问题处理进度](docs/issue-review.md)

## 问题反馈

遇到兼容性问题，欢迎在 [GitHub Issues](https://github.com/pujx233/wecom-linux/issues) 反馈。请附上安装包版本、发行版、桌面环境、会话类型（X11 或 Wayland）和复现步骤。涉及多屏时，请注明显示器布局和各屏缩放比例。

## 项目文档

- [使用与构建](UBUNTU.md) · [适配设计](docs/design-notes.md) · [共享外框](docs/window-management-refactor.md) · [Wine 补丁](patches/wine/README.md)
- [验证结果](docs/wine-validation.md) · [隔离回归](tests/README.md) · [实机回归](tests/REAL-CLIENT.md)

企业微信、商标和图标属于腾讯。基础适配来自 [tbsangel/archlinux-wine-wecom-setup](https://github.com/tbsangel/archlinux-wine-wecom-setup)。组件来源及许可见[第三方声明](THIRD-PARTY.md)。

## 支持项目

如果这个项目对你有帮助，欢迎请我喝杯咖啡。

<details>
<summary>☕ 请我喝杯咖啡（微信支付）</summary>

<p align="center">
  <img src="docs/wechat-pay.jpg" alt="微信支付赞赏码" width="280">
</p>

</details>
