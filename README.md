# 企业微信 Linux 适配版

## 版本

企业微信 **5.0.13.8035**，开发候选采用私有 **Wine 11.20**（amd64，wineserver 协议 993）。
当前候选的包版本见 [构建清单](packaging/release.json)，实际受测组件见 [验证摘要](packaging/validation.json)。
已发布 RC12 使用 Wine 11.20。

## 实现范围与当前状态

- **Wine 基线**使用上游 [a2dbe4e6354d](https://github.com/wine-mirror/wine/commit/a2dbe4e6354dfa797077a08d9674ddd274530a98)。
  Wine 对外版本保持 11.20，服务端、Unix 驱动和两种架构的 Windows 组件均由这一份源码构建。
- **窗口**：共享原生外框统一显示主体、阴影和附属标题栏；主体加系统边框构成连续输入区域，八方向缩放经过正常非客户区消息，纯阴影外围点击穿透。
- **窗口更新**：位置、刷新和首次创建在共同入口分类，任务栏变化只更新对应字段；外框布局与画面合成分别处理，绘制保留宿主已经接受的位置和状态。
- **输入与文件**：集成 IMM32/XIM、候选框定位、原生文件对话框、文件管理器及跨位数剪贴板适配。
- **运行与升级**：保留共享只读 PE 缓存、设备生命周期修复；按清单更新包内私有模块，保留账号与聊天数据。

## 已知限制

- #16、#17、#19、#20 的通用契约与本机功能按 [验证记录](docs/wine11.20-validation.md) 验收，报告者桌面环境仍需分别验证。
- KDE 混合缩放下拖动黑边、最大化闪黑（#5）和 GNOME 46 X11 标题栏抖动（#12）仍待定位或验收。
- Debian 13 / KWin / RX 6600 的 GPU 故障（#4）、普通来信桌面通知（#14）和长时间空闲 CPU 占用（#18）仍未解决。
- Wayland 屏幕共享和部分 XWayland 截图仍黑屏；副屏会议选屏、运行中切换 DPI、分辨率变化后尺寸恢复仍待完善。
- 聊天切到搜索时可能带入未提交的拼音。退出“显示桌面”和 XFCE 面板唤回普通主窗仍需独立验证。

逐项证据、已删除的绕行方案和上游复用判断见 [Issue 复核](docs/issue-review.md)。

## 安装

已发布的 RC12 可从 [GitHub Releases](https://github.com/pujx233/wecom-linux/releases/tag/v5.0.13.8035-8-rc12) 下载 DEB 和 `SHA256SUMS`：

```sh
sha256sum -c SHA256SUMS
sudo apt install ./com.qq.wecom.spark_5.0.13.8035-8.rc12_amd64.deb
```

在应用菜单启动“企业微信”。升级保留原账号和聊天数据，用户目录位于 `~/.local/share/wecom/prefix`。

## 文档

- [使用与构建](UBUNTU.md) · [变更日志](CHANGELOG.md) · [设计说明](docs/design-notes.md)
- [Wine 补丁说明](patches/wine/README.md) · [回归测试](tests/README.md) · [验证摘要](packaging/validation.json) · [第三方许可](THIRD-PARTY.md)

企业微信和图标属于腾讯，基础适配来自 [tbsangel/archlinux-wine-wecom-setup](https://github.com/tbsangel/archlinux-wine-wecom-setup)。
问题反馈请提交至 [GitHub Issues](https://github.com/pujx233/wecom-linux/issues)。

## 支持项目

如果这个项目对你有帮助，欢迎请我喝杯咖啡。

<details>
<summary>☕ 请我喝杯咖啡（微信支付）</summary>

<p align="center">
  <img src="docs/wechat-pay.jpg" alt="微信支付赞赏码" width="280">
</p>

</details>
