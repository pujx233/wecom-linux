# 来源与第三方许可

本项目是非官方企业微信 Linux 适配，企业微信、商标及图标属于腾讯。
企业微信、微软运行库及字体不因本仓库公开而转为开源，使用和再分发仍按各自许可。
安装器内 License 目录和随附第三方声明保留在未登录模板中。

Wine 源码取自 Wine 项目的 [a2dbe4e6354d](https://github.com/wine-mirror/wine/commit/a2dbe4e6354dfa797077a08d9674ddd274530a98)。
私有构建的对外版本为 11.20，Wine 及本项目对 Wine 的修改按 LGPL-2.1-or-later 使用。
完整 Wine 原始源码、对应净补丁、构建脚本和 COPYING.LIB 随 DEB 提供。
不通过替换系统库来运行本软件。

包内私有 libX11 基于 Ubuntu `2:1.8.13-1ubuntu0.1`，保留发行版的九项补丁，
另修复 XIM 同步请求中的回调滞留。只供该 Wine 运行库加载，不替换系统 libX11。
许可见 `licenses/libX11-COPYING`，精确源码随 DEB 提供。
构建及源码校验见 `patches/xlib`。

安装、启动、输入法、字体和窗口助手以 tbsangel/archlinux-wine-wecom-setup 的
f0ad4711049476bb2d87b40acaff53ca5ee58124 为基础，保留来源；没有为未明确授权的上游文件追加新许可。

CEF / Chromium / V8 属于各自上游和第三方版权所有者。patches/cef/patch-cef-x86.py 对固定厂商 x86 CEF
回补 V8 保护值检查及 Chromium 光标坐标修订，输出 DLL 的原厂签名失效。WXWork.exe 未修改。
补丁来源：

- https://github.com/v8/v8/commit/df1eaa2bd84bf9cc8ff2d6b5e7ca53290546e4ab
- https://github.com/chromium/chromium/commit/fe73f3f71c1cc1be0734906e841922d9a60c0f0a

本预览版包含该 CEF 兼容修订；投稿时明确披露给审核者，不声称是腾讯官方构建。

## xwayland-satellite 补丁

`extras/xwayland-satellite-fonts` 提供基于上游 v0.8.3
（b83eab900644e4c7c77982ce3d44cb490f0c5e1d）的可选字体回退源码补丁。
上游采用 MPL-2.0，许可证随该目录提供。企业微信安装包不分发或替换系统的桥接器二进制。

上游源码：https://github.com/Supreeeme/xwayland-satellite
