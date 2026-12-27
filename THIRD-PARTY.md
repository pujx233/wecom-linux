# 来源与第三方许可

本项目是由社区维护的非官方企业微信 Linux 适配版。企业微信、商标和图标属于腾讯。企业微信、微软运行库和字体的使用与再分发遵循各自许可。未登录模板保留了安装器中的 `License` 目录和随附的第三方声明。

## Wine 与私有 Xlib

- **Wine 12.0-rc2**　基于[上游提交 a2dbe4e6354d](https://github.com/wine-mirror/wine/commit/a2dbe4e6354dfa797077a08d9674ddd274530a98)。Wine 及本项目对 Wine 的修改采用 LGPL-2.1-or-later。DEB 包含上游源码、[补丁与构建脚本](patches/wine/README.md)和 [Wine 许可证](licenses/Wine-COPYING.LIB)。
- **libX11**　基于 Ubuntu `2:1.8.13-1ubuntu0.1`，保留发行版的九项补丁，并修复 XIM 同步请求中的回调滞留。私有库仅供包内 Wine 加载，系统 libX11 保持不变。对应源码随 DEB 提供，详见 [libX11 许可](licenses/libX11-COPYING)和[构建说明](patches/xlib/README.md)。

## Wine 的私有依赖

| 组件与许可 | 使用方式 |
| --- | --- |
| [FFmpeg 8.0.4](licenses/FFmpeg-LICENSE.md) | 采用 [LGPL 2.1](licenses/FFmpeg-COPYING.LGPLv2.1) 配置，静态链接到 `winedmo.so` |
| [NASM](licenses/nasm-LICENSE) | 构建 FFmpeg 时使用 |
| [libpcap](licenses/libpcap-LICENSE) | 静态链接到 `wpcap.so` |
| [libxkbcommon](licenses/libxkbcommon-LICENSE) | 提供键盘布局库 `libxkbregistry.so.0`。[布局解析补丁](patches/wine/xkbregistry-dtd.patch)去掉传给 libxml2 的 DTD 末尾空字节 |
| [libxml2](licenses/libxml2-Copyright) | 静态链接到 `libxkbregistry.so.0` |

Wine 和私有 Xlib 的源码归档位于 `/usr/share/doc/com.qq.wecom.spark/`，上表各组件的归档位于该目录下的 `private/`。具体文件见[源码清单](patches/wine/private.sha256)，编译方法见[构建 Wine 与辅助程序](UBUNTU.md#构建-wine-与辅助程序)。

## 基础适配与客户端组件

安装、启动、输入法、字体和窗口助手以 [tbsangel/archlinux-wine-wecom-setup](https://github.com/tbsangel/archlinux-wine-wecom-setup/tree/f0ad4711049476bb2d87b40acaff53ca5ee58124) 为基础。本项目保留上游来源，未给授权范围不明确的上游文件添加新许可。

企业微信主程序 `WXWork.exe` 保持原样。以下修改仅针对指纹匹配的客户端组件。

- **内嵌浏览器**　[CEF 补丁](patches/cef/patch-cef-x86.py)对厂商提供的 x86 `libcef.dll` 回移 [V8 保护值检查](https://github.com/v8/v8/commit/df1eaa2bd84bf9cc8ff2d6b5e7ca53290546e4ab)和 [Chromium 光标坐标修订](https://github.com/chromium/chromium/commit/fe73f3f71c1cc1be0734906e841922d9a60c0f0a)。修改后该 DLL 的原厂签名失效。提交应用商店审核时需披露这项修改和非官方构建身份。CEF、Chromium 和 V8 的权利归各自上游及第三方版权所有者。
- **内置邮件**　[邮件窗口适配脚本](runtime/patch-wemail.py)修改配套的 `WeMail.exe` 和 `platforms/qwindows.dll`，避免邮件辅助窗口抢占焦点。修改范围见[邮件辅助窗口](docs/design-notes.md#邮件辅助窗口)。

## 可选的 xwayland-satellite 补丁

源码仓库的 `extras/xwayland-satellite-fonts/` 提供基于 [xwayland-satellite v0.8.3](https://github.com/Supreeeme/xwayland-satellite/tree/b83eab900644e4c7c77982ce3d44cb490f0c5e1d) 的字体回退补丁。上游采用 MPL-2.0，许可证随该目录提供。企业微信安装包不分发或替换系统桥接器二进制。
