# 变更日志

## 5.0.13.8035-13

### 安装与升级

- 降低 glibc 版本要求，解决 Ubuntu 20.04 和 22.04 因缺少 `GLIBC_2.38` 而无法安装或启动的问题。[#38](https://github.com/pujx233/wecom-linux/issues/38)
- 修复企业微信退出过程中再次启动可能打不开的问题。主程序 `WXWork.exe` 缺失时，下次启动会自动恢复。
- 启动记录损坏后仍保留手动设置的 DPI。需要恢复自动缩放时，可设置 `WECOM_DPI=auto` 后启动。
- 支持读取系统默认键盘布局和 `/etc/xkb` 下的自定义规则。

### 附件与微盘

- 双击聊天中的 DOCX、XLSX、PPTX 附件，可以用系统默认应用打开。升级时保留已有的自定义打开方式。[#37](https://github.com/pujx233/wecom-linux/issues/37)
- 修复 XFCE 下将聊天图片保存至微盘时，弹窗内容发白的问题。[#39](https://github.com/pujx233/wecom-linux/issues/39)
- 另存附件时，切换目录会清除原来的选择。取消保存或拒绝覆盖后，不会再保存到先前选中的文件。

### 窗口与托盘

- 修复 KDE Plasma 双屏使用不同缩放比例时，文档最大化后顶栏持续发黑的问题。连续放大窗口时，右边缘的颜色不再铺满新增区域。[#5](https://github.com/pujx233/wecom-linux/issues/5)
- 修复主窗口上方圆角发黑、标题栏未随正文刷新的问题。[#40](https://github.com/pujx233/wecom-linux/issues/40)
- 切换独立窗口后，当前窗口不再被主窗口遮挡。取消调整窗口大小后，原来的窗口边缘不再拦截点击。
- 缩短首次打开托盘菜单的等待时间。在 XFCE 下，主窗口最小化后也可以按 Esc 关闭托盘菜单。

### 截图与会议

- 修复 GNOME Wayland 下取消选屏后残留黑色遮罩、副屏截图工具栏跨屏的问题。[#23](https://github.com/pujx233/wecom-linux/issues/23)
- 系统选屏支持多选时，可一次授权多台显示器，再在会议中预览和选择共享屏幕。GNOME 中文界面下，取消授权或从系统停止整屏共享后可回到原会议。
- 修复旧版 GStreamer 未提供视频帧布局信息时无法获取画面的问题。授权后若连续 5 秒收不到画面，截图工具会结束等待。

切换到未授权的屏幕时，仍需重新发起共享。其他限制见[问题处理进度](docs/issue-review.md)。

## 历史版本

| 版本 | 主要变化 |
| --- | --- |
| [5.0.13.8035-12](https://github.com/pujx233/wecom-linux/releases/tag/v5.0.13.8035-12) | 修复 KDE Plasma 下多次最小化后单击任务栏无法恢复主窗口的问题。升级时清理旧版残留的适配脚本和配置 |
| [5.0.13.8035-11](https://github.com/pujx233/wecom-linux/releases/tag/v5.0.13.8035-11) | 修复图片和文档窗口缩到最小时卡死的问题，改善标题栏显示与托盘菜单定位。支持将附件粘贴到 Thunar，另存时使用 Linux 用户目录 |
| [5.0.13.8035-10](https://github.com/pujx233/wecom-linux/releases/tag/v5.0.13.8035-10) | 内置 Wine 升级至 12.0-rc2，支持 Wayland 选屏截图。修复添加附件后关闭邮件卡死、XFCE 任务栏唤回失败和会议窗口开错屏的问题 |
| [5.0.13.8035-8~rc12](https://github.com/pujx233/wecom-linux/releases/tag/v5.0.13.8035-8-rc12) | 企业微信升级至 5.0.13.8035。改善高分屏、工作区切换和锁屏恢复时的窗口显示，支持在文件对话框中手动输入路径 |
| [5.0.13.6005-8~rc3](https://github.com/pujx233/wecom-linux/releases/tag/v5.0.13.6005-8-rc3) | 修复中文候选框上下跳动的问题，启动时自动选择 UTF-8 语言环境并配置中文字体 |
| [5.0.13.6005-7](https://github.com/pujx233/wecom-linux/releases/tag/v5.0.13.6005-7) | 改善聊天、搜索、邮件正文的中文输入和跨应用图片复制，修复摄像头枚举崩溃、文档侧栏白屏和 GNOME X11 截图错屏的问题 |
| [5.0.13.6005-6](https://github.com/pujx233/wecom-linux/releases/tag/v5.0.13.6005-6) | 修复会议组件加载失败、会议界面重复缩放、图片预览阴影挡住点击的问题，减少重复设备通知和内存占用 |
| [5.0.13.6005-5](https://github.com/pujx233/wecom-linux/releases/tag/v5.0.13.6005-5) | 再次启动可唤回已有窗口。改善菜单、成员资料卡和预览窗口的显示 |
| [5.0.13.6005-4](https://github.com/pujx233/wecom-linux/releases/tag/v5.0.13.6005-4) | 提供独立 DEB 安装包，内置 Wine 11.20，支持系统文件选择器、文件复制、中文字体配置和 DPI 自动检测 |
