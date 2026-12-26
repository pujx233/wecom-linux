# 来源与第三方许可

本项目是非官方的企业微信 Linux 适配版。企业微信、商标和图标属于腾讯。
企业微信、微软运行库和字体的使用与再分发仍遵循各自许可。未登录模板保留安装器中的 `License` 目录和随附的第三方声明。

## Wine 与私有 Xlib

内置的 Wine 基于上游提交 [a2dbe4e6354d](https://github.com/wine-mirror/wine/commit/a2dbe4e6354dfa797077a08d9674ddd274530a98)，对外版本为 12.0-rc2。
Wine 及本项目对 Wine 的修改按 LGPL-2.1-or-later 使用。完整原始源码、累计补丁、构建脚本和 [Wine 许可证](licenses/Wine-COPYING.LIB)随 DEB 提供。

私有 libX11 基于 Ubuntu `2:1.8.13-1ubuntu0.1`，保留发行版的九项补丁，并修复 XIM 同步请求中的回调滞留。
该库只供包内 Wine 加载，系统 libX11 保持不变。对应源码随 DEB 提供，详见 [libX11 许可](licenses/libX11-COPYING)和[构建说明](patches/xlib/README.md)。

## Wine 的私有依赖

`winedmo.so` 包含 FFmpeg 8.0.4 的静态库，使用 [LGPL 2.1](licenses/FFmpeg-COPYING.LGPLv2.1) 配置，详见[许可说明](licenses/FFmpeg-LICENSE.md)。
`wpcap.so` 包含 [libpcap](licenses/libpcap-LICENSE) 的静态库。包内的 [libxkbregistry](licenses/libxkbcommon-LICENSE) 来自 libxkbcommon，包含 [libxml2](licenses/libxml2-Copyright) 的静态库。
[布局解析补丁](patches/wine/xkbregistry-dtd.patch)去掉传给 libxml2 的 DTD 末尾空字节。
构建 FFmpeg 使用 [NASM](licenses/nasm-LICENSE)。各组件的[源码清单](patches/wine/private.sha256)和[构建步骤](UBUNTU.md#构建-wine-与辅助程序)随包提供，源文件位于 `/usr/share/doc/com.qq.wecom.spark/private/`。

## 基础适配与客户端组件

安装、启动、输入法、字体和窗口助手以 [tbsangel/archlinux-wine-wecom-setup](https://github.com/tbsangel/archlinux-wine-wecom-setup/tree/f0ad4711049476bb2d87b40acaff53ca5ee58124) 为基础。
本项目保留上游来源，未给授权范围不明确的上游文件添加新许可。

CEF、Chromium 和 V8 的权利归各自上游及第三方版权所有者。
[CEF 补丁](patches/cef/patch-cef-x86.py)只对指纹匹配的厂商 x86 CEF 回移 [V8 保护值检查](https://github.com/v8/v8/commit/df1eaa2bd84bf9cc8ff2d6b5e7ca53290546e4ab)和 [Chromium 光标坐标修订](https://github.com/chromium/chromium/commit/fe73f3f71c1cc1be0734906e841922d9a60c0f0a)。
修改后 DLL 的原厂签名失效。`WXWork.exe` 保持原样。提交应用商店审核时需披露这项修改和非官方构建身份。

[邮件窗口适配](runtime/patch-wemail.py)核对并修改配套的 `WeMail.exe` 和 `platforms/qwindows.dll`，用于避免邮件辅助窗口抢占焦点。
修改范围见[会议与邮件](docs/design-notes.md#会议与邮件)。

## 可选的 xwayland-satellite 补丁

源码仓库的 `extras/xwayland-satellite-fonts/` 提供基于 [xwayland-satellite v0.8.3](https://github.com/Supreeeme/xwayland-satellite/tree/b83eab900644e4c7c77982ce3d44cb490f0c5e1d) 的字体回退补丁。
上游采用 MPL-2.0，许可证随该目录提供。企业微信安装包不分发或替换系统桥接器二进制。
