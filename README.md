# 企业微信 Linux 适配版

## 版本

企业微信 **5.0.13.8035**，内置私有 **Wine 11.20**（amd64，glibc >= 2.38，wineserver 协议 964）。
当前测试版为 **5.0.13.8035-8~rc12**（预发布）。

## 主要修复

- **输入法**：修复聊天/搜索串词、快速输入提交旧词、候选框抖动、邮件正文输入及 IBus 重启重连。
- **窗口与交互**：修复主窗四角缩放、菜单/阴影显示、niri 黑斑、切工作区误最小化、锁屏覆盖 Dock、WeMail 辅助窗抢焦点及托盘黑块。
- **文件与剪贴板**：接入 XDG 原生文件对话框与文件管理器，修复附件另存为、手输路径选择、图片复制及 32/64 位剪贴板兼容。
- **会议与稳定性**：修复会议启动、视频设置崩溃、高 DPI 二次缩放及 GNOME 46 X11 截图错屏；降低后台 CPU 与内存占用，支持无感升级与前缀自动维护。

## 已知限制

- Wayland 屏幕共享和部分 XWayland 截图仍为黑屏（待接入 Portal/PipeWire 采集后端）。
- 从副屏发起快速会议仍可能打开在主屏。已开的每显示器 DPI 感知窗口和分数缩放仍待完善。
- 更改分辨率并切换主屏后，普通主窗口偶发保留切屏过程中的异常尺寸。
- 双屏 200% 下显式跨屏/横跨双屏全屏受原版 Mutter 索引问题限制；托盘“更多操作”菜单可能居中。
- 聊天框未提交拼音直接切搜索偶发误提交组合文本；退出“显示桌面”后主窗可能保持最小化，需从托盘唤回。
- 快速最大化、还原或拖动时偶发短暂旧画面；少数旧硬件 GPU 故障（#4）及特定环境拖动抖动（#12）尚未复现定位。

## 安装

从 [GitHub Releases](https://github.com/pujx233/wecom-linux/releases/tag/v5.0.13.8035-8-rc12) 下载 DEB 和 `SHA256SUMS`：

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
