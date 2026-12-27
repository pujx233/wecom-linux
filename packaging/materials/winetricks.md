# 旧版运行库与字体材料

本页记录企业微信 5.0.13.6005、Wine 11.20 和 x64 CEF 5.0.79.5483 的旧版模板。版本与文件指纹见[配套材料清单](versions.json)。当前 DEB 已包含运行库和字体，安装和构建请直接参阅[使用与构建](../../UBUNTU.md)。

以下命令只用于制作旧模板。将 `WECOM_PREFIX` 设为已初始化的模板目录，使用独立的 Wine 用户目录，避免改动日常账号和聊天数据。

```bash
WECOM_PREFIX=/absolute/wecom-template
```

## 微软 DLL

| 组件 | 模板配置 | 用途 |
| --- | --- | --- |
| VC14 运行库 | `winetricks vcrun2022` | 提供 CEF 所需的 MSVCP、VCRUNTIME、CONCRT 等运行库 |
| UCRT | `winetricks ucrtbase2019` | 提供通用 C 运行库 |
| D3DCompiler | `winetricks d3dcompiler_47` | 提供 CEF 图形组件所需的编译器 |
| CEF 的 `vcruntime140_1`、`dbghelp` | 为三个 CEF 进程指定 Wine 内建实现 | 省去 CEF 目录中的同名 DLL |
| CEF 的 46 个 API-set 文件 | 使用 Wine 的 API-set 解析 | 将 API 名称解析到系统模块，省去单独的转发文件 |
| 主程序与 WeMail 的本地 DLL、manifest | 保留安装器原件 | 清单指定了本地加载路径，全局 DLL 设置无法替代这些文件 |
| x86 RichEdit | `winetricks riched30`，配合 `riched20=n,b` | 修复聊天编辑框中文显示为方框的问题，同时安装配套的 `msls31.dll` |

## CEF 运行库配置

```bash
env WINEPREFIX="$WECOM_PREFIX" WINE=/usr/bin/wine WINESERVER=/usr/bin/wineserver \
  winetricks -q vcrun2022 ucrtbase2019 d3dcompiler_47
```

厂商提供的 89 个 CEF 文件中，可省去 11 个由 Winetricks 提供的运行库、46 个 API-set 文件和两个由 Wine 提供内建实现的 DLL。[应用配置](../../runtime/configs/cef-builtin.reg)限定了内建实现适用的进程，其他 DLL 的加载顺序见[环境配置](../../runtime/configs/dll-overrides.txt)。

VC 和 UCRT 运行库即使文件名相同，版本也可能与厂商原件不同。`vcrun2015`、`vcrun2017`、`vcrun2019`、`vcrun2022` 和 `vcrun2026` 是同类配方，旧模板只安装 `vcrun2022`。Qt 缩放、窗口、字体和跨进程输入仍需分别适配。

保留企业微信配套的 CEF、Qt、ANGLE、SwiftShader 和业务插件，以及主程序自带的 VC10、VC12、D3DX 和 GDI+。WebView2 无法替代这里的 CEF。

## RichEdit 安装

先备份模板中的原始 x86 DLL，再安装 `riched30` 并核对生成文件。

```bash
env WINEPREFIX="$WECOM_PREFIX" WINE=/usr/bin/wine WINESERVER=/usr/bin/wineserver \
  winetricks -q riched30
sha256sum "$WECOM_PREFIX/drive_c/windows/syswow64/riched20.dll"
```

`syswow64` 存放 x86 DLL。模板使用的 `riched20.dll` 版本为 **5.30.23.1200**，SHA-256 见 [versions.json](versions.json)。名为 `riched20` 的 Winetricks 配方提供另一版本。

## 字体安装

西文字体使用以下组合。

```bash
env WINEPREFIX="$WECOM_PREFIX" WINE=/usr/bin/wine WINESERVER=/usr/bin/wineserver \
  winetricks -q corefonts calibri consolas tahoma micross
```

中文字体使用 Adobe [Source Han Sans 2.005R](https://github.com/adobe-fonts/source-han-sans/releases/tag/2.005R) 和 [Source Han Serif 2.003R](https://github.com/adobe-fonts/source-han-serif/releases/tag/2.003R) 的 CN 子集，各取 Regular 和 Bold 两个 OTF 文件。安装前按 [fonts.json](fonts.json) 核对四个文件的名称与 SHA-256。

不同发行形式的思源字体可能使用不同的字体族名称。替换文件时，还需核对注册表、GDI 与 DirectWrite 映射和 StatusFont 引用的字体族。

字体文件、安装器和 DLL 均不随源码仓库分发。[Winetricks 上游](https://github.com/Winetricks/winetricks/blob/master/src/winetricks)更新配方后，复现旧模板时仍按上述版本和文件指纹选择组件。
