# 使用与构建

企业微信 Linux 适配版提供 amd64（x86-64）DEB 安装包，内置 Wine 12.0-rc2。直接安装即可使用，无需另装 Wine。

- **日常使用**　[安装与升级](#安装与升级) · [用户目录与日志](#运行配置与用户目录) · [文件和附件](#文件和附件) · [托盘菜单](#托盘菜单)
- **显示与共享**　[显示缩放](#显示缩放) · [中文字体](#中文字体) · [Wayland 截图](#wayland-截图) · [会议共享](#会议共享)
- **问题排查**　[桌面常见问题](#桌面常见问题) · [常用开关](#常用开关) · [系统依赖](#系统依赖)
- **从源码构建**　[准备材料](#准备构建材料) · [构建 Wine 与辅助程序](#构建-wine-与辅助程序) · [打包 DEB](#打包-deb)

## 安装与使用

### 安装与升级

1. 升级前，右键点击托盘里的企业微信图标，选择“退出”。只关闭主窗口时，企业微信可能仍在后台运行。
2. 按[下载安装](README.md#下载安装)中的步骤校验安装包并用 `apt` 安装。建议保留推荐依赖，尤其是中文字体。Wayland 桌面还需安装 `xwayland`。
3. 从应用菜单打开“企业微信”。首次启动会创建独立的用户目录。升级时会保留原有账号和聊天记录。

若提示旧版仍在运行，请从[托盘菜单](#托盘菜单)退出旧版后再启动。更新中途退出时，下次启动会继续同步程序文件和配置。

### 运行配置与用户目录

| 内容 | 默认路径 |
| --- | --- |
| 企业微信、Wine 和初始模板 | `/opt/apps/com.qq.wecom.spark/files` |
| 账号数据与 Wine 配置 | `~/.local/share/wecom/prefix` |
| 启动日志 | `~/.local/share/wecom/logs/launch.log` |
| 用户目录初始化日志 | `~/.local/share/wecom/prefix/wecom-startup.log` |

设置了 `XDG_DATA_HOME` 时，用户目录和日志都在 `$XDG_DATA_HOME/wecom` 下。启动器检测到缺少 `system.reg` 时，会从模板补齐缺失文件。请保留原用户目录，其中包含聊天记录。

遇到启动问题时，可在终端查看安装包版本和最近的日志。公开反馈前，请隐去账号、企业名称和聊天内容。

```sh
dpkg-query -W com.qq.wecom.spark
data="${XDG_DATA_HOME:-$HOME/.local/share}/wecom"
tail -n 50 "$data/logs/launch.log" "$data/prefix/wecom-startup.log"
```

### 文件和附件

- 双击聊天中的 DOCX、XLSX 或 PPTX 附件，默认由 Linux 桌面的关联应用打开。若已在 Wine 中指定打开方式，升级后会保留原设置。
- 在聊天中复制附件后，可直接粘贴到 Dolphin、Thunar 等文件管理器。要找已下载的文件，可在企业微信中选择“打开文件夹”。
- 选择或另存附件时优先使用系统文件对话框。需要额外控件时会打开 Wine 的文件对话框，其中的桌面、文档、下载和图片目录会读取当前用户的 XDG 目录设置。更改保存位置不会移动原有的 `Documents/WXWork` 账号目录。

### 托盘菜单

| 桌面 | 如何打开企业微信菜单 |
| --- | --- |
| KDE Plasma | 右键点击托盘图标 |
| GNOME Wayland | 面板支持传统托盘图标且启动时能读取桌面缩放时，右键点击图标即可。若只显示面板菜单，选择“更多操作…” |
| XFCE | 右键点击图标，在面板菜单中选择“更多操作…” |

GNOME AppIndicators 可在企业微信运行时切换传统托盘支持。面板未提供图标位置时，菜单可能出现在主窗口中间或工作区上方。更改桌面缩放后若菜单位置有偏差，请完全退出并重新启动企业微信。

### 显示缩放

企业微信默认在启动时读取桌面缩放，依次查询 XSettings、X 资源和桌面显示配置。运行中更改缩放后，完全退出再启动即可应用新设置。再次点击启动器只会唤回已打开的窗口。

如需单独调整企业微信的字号和窗口大小，可在退出后指定 `WECOM_DPI`。取值为 48 到 768 的整数。以下命令以 120 DPI（125%）启动。

```sh
WECOM_DPI=120 /opt/apps/com.qq.wecom.spark/files/start.sh
```

下次按默认方式启动会重新检测桌面缩放。若需固定为 120 DPI，请在启动命令中保留该变量。

若直接修改过 Wine 注册表中的 `LogPixels`，或启动配置丢失、损坏，启动器会保留注册表中的 DPI。要改回自动检测，请退出后执行以下命令。

```sh
WECOM_DPI=auto /opt/apps/com.qq.wecom.spark/files/start.sh
```

**运行中跟随桌面缩放** 是实验功能，默认关闭，仅适用于 GNOME Wayland 的自动 DPI 模式。试用时请先退出企业微信，再执行以下命令。切换缩放时，已打开的会议窗口可能显示不全。

```sh
WECOM_DPI=auto WECOM_TRACK_DESKTOP_DPI=1 /opt/apps/com.qq.wecom.spark/files/start.sh
```

要关闭此功能，请移除 `WECOM_TRACK_DESKTOP_DPI` 或设为 `0`，再完全退出并重启企业微信。

### 中文字体

聊天窗口能显示中文，微盘侧栏却只显示方框时，请完全退出企业微信，补装中文字体后再启动。

```sh
sudo apt install fonts-noto-cjk
```

Ubuntu 20.04 下还可能遇到微盘空白、窗口无法关闭的问题，补装字体不一定能解决。若在 niri 下只有系统标题栏缺字，可参考源码仓库中的[标题栏字体补丁](https://github.com/pujx233/wecom-linux/tree/main/extras/xwayland-satellite-fonts)。

启动器优先使用 `zh_CN.UTF-8`，不可用时改用 `C.UTF-8`。语言环境变化后，启动器会重新导入中文字体替换表。

### Wayland 截图

1. 点击企业微信的截图工具。
2. 在系统对话框中选择要截取的显示器并授权。
3. 回到企业微信，在这台显示器上框选并保存。取消授权后可重新点击截图工具。

若无法选屏，请确认桌面提供 ScreenCast Portal 和 PipeWire，并已安装以下组件。

```sh
sudo apt install python3-gi gir1.2-gstreamer-1.0 gir1.2-gst-plugins-base-1.0 gstreamer1.0-pipewire
```

截图助手在停止读取画面 2 秒后关闭视频流和授权会话。下次截图时，系统可能再次要求选屏。

### 会议共享

在 Wayland 下发起共享时，先在系统选屏对话框中授权，再到企业微信中选择共享内容。需要在多台显示器之间切换时，若系统允许多选，建议一次勾选所有要共享的屏幕。开始共享时若系统再次询问，请选择实际要共享的屏幕。

- **切换显示器后预览全黑**　只授权主屏后，直接点击副屏缩略图不会再次请求授权。请关闭共享选择器，重新发起共享，在系统对话框中勾选副屏。
- **找不到某个 Linux 窗口**　部分原生窗口不会出现在列表中。可改选窗口所在的屏幕，共享前请确认屏幕上没有无关内容。
- **从系统停止共享后仍显示共享中**　在企业微信中点击“结束共享”。

### 桌面常见问题

| 现象 | 处理办法 |
| --- | --- |
| Openbox 的搜索面板全黑 | 若 X11 会话没有运行合成器，可安装 `xcompmgr` 并在终端执行 `xcompmgr -n`。已有合成器时无需另启 |
| XFCE 从面板移到搜索框后第一次点击无效 | 将指针移入搜索框，稍停再点击 |
| niri 图片预览无法选取文字或点击关闭 | 将指针移到主窗口露出的区域，再移回预览。也可按 Esc 关闭预览 |
| GNOME 双屏恢复分辨率后主窗口或会议窗口移位 | 先调好分辨率和缩放再发起会议。窗口已移位时，可手动拖回原处 |

其他桌面问题见[问题处理进度](docs/issue-review.md)。[反馈问题](README.md#问题反馈)时，请注明安装包版本、桌面环境和复现步骤。

### 常用开关

先完全退出企业微信，再在启动命令前设置环境变量。例如，临时改用 Wine 文件对话框可执行以下命令。退出后从应用菜单重新启动即可恢复默认设置。

```sh
WINE_NATIVE_FILE_DIALOGS=0 /opt/apps/com.qq.wecom.spark/files/start.sh
```

| 环境变量 | 默认值 | 用途 |
| --- | --- | --- |
| `WECOM_TRACK_DESKTOP_DPI` | `0` | 设为 `1` 试用[运行中跟随桌面缩放](#显示缩放) |
| `WECOM_SCREENCAST` | `1` | Wayland 下调用系统选屏。设为 `0` 改用 X11 取图，可能无法取得桌面画面 |
| `WINE_NATIVE_FILE_DIALOGS` | `1` | 优先使用系统文件对话框。设为 `0` 使用 Wine 对话框 |
| `WINE_NATIVE_FILE_MANAGER` | `1` | 设为 `0` 停止调用 Linux 文件管理器定位文件 |
| `WECOM_SHARED_CEF_IMAGE` | `1` | 设为 `0` 关闭 `libcef.dll` 的共享只读缓存 |
| `WECOM_SHARED_PE_IMAGE` | `1` | 设为 `0` 关闭其他 PE 文件的共享只读缓存，不影响 `libcef.dll` |
| `WECOM_CEF_IME_FIX` | `1` | 设为 `0` 关闭 CEF 的 IMM32 输入法适配 |
| `WECOM_DISABLE_UPDATER` | `0` | 设为 `1` 禁用应用内自动更新程序（`WXWorkUpgrader.exe`），由 DEB 升级控制版本；设为 `0` 或移除后重启恢复 |
| `WECOM_PRUNE_DUMPS` | `1` | 启动前清理转储目录下的旧 `.dmp`/`.mdmp`（保留最近 10 个、7 天内、50 MiB 内），不影响聊天和账号数据；设为 `0` 关闭 |

### 系统依赖

32 位 Windows 程序通过 WoW64 运行，无需安装 i386 系统库。内置 Wine 的媒体模块带有所需的 FFmpeg 库，默认播放仍使用系统 GStreamer 插件。

本版 DEB 要求 `libc6` 2.29 或更高版本，最低实测环境为 Ubuntu 20.04（glibc 2.31）。各桌面的验证范围见[验证说明](docs/wine-validation.md)。在下载目录执行以下命令可查看完整依赖。

```sh
dpkg-deb -f com.qq.wecom.spark_5.0.13.8035-13_amd64.deb Depends Recommends Suggests
```

| 类型 | 主要组件 |
| --- | --- |
| 必需 | Bash、Python 3.8 或更高版本、X11、字体库、D-Bus、GnuTLS、CA 证书、XDG Portal、PulseAudio 或 ALSA |
| 推荐 | XWayland、Python GI、`fonts-noto-cjk`、OpenGL 或 Vulkan、GStreamer 及其 libav 和 PipeWire 插件、打印及设备库 |
| 可选 | 扫描仪、相机导入、智能卡、OpenCL、SMB、ODBC（`libodbc2` 或 `libodbc1`）等扩展 |

## 从源码构建

### 准备构建材料

在项目根目录用同一个 Bash 会话依次执行下列命令。构建机需要 Git、tar、gzip、xz、curl、Docker、Python 3.9 或更高版本、`i686-w64-mingw32-gcc`、Binutils、支持 `-Zzstd` 和 `--threads-max` 的 `dpkg-deb`、`desktop-file-validate` 和新版 7-Zip（`7zz`）。

| 材料 | 来源与用途 |
| --- | --- |
| 基包 | 从 [5.0.13.8035-12 发布页](https://github.com/pujx233/wecom-linux/releases/tag/v5.0.13.8035-12)下载 DEB，打包时从中提取未登录模板和图标。其他可用基包的 SHA-256 见[构建清单](packaging/release.json)中的 `base_package_sha256` |
| Wine、私有 Xlib 和私有依赖的源码归档 | 从本版 DEB 的 `/usr/share/doc/com.qq.wecom.spark/` 目录取得。Wine 和 Xlib 的归档随包分发，另需 Ubuntu 的两份源码文件来编译 Xlib |
| 企业微信安装器 | 按构建清单中的 `installer_url` 下载 Windows 安装器，打包脚本会核对 `installer_sha256` |

将 `work` 和 `base` 改为本机绝对路径。示例使用单独的工作目录。已安装本版且保留了文档时，直接使用随包安装的源码归档。

```bash
work=/absolute/wecom-build
base=/absolute/com.qq.wecom.spark_5.0.13.8035-12_amd64.deb
materials=/usr/share/doc/com.qq.wecom.spark
rev=$(cat patches/wine/base-revision)
mkdir -p "$work/xlib-archives"
```

若未安装本版，或安装时排除了文档目录，可从本版 DEB 提取材料。以下两条命令仅在这种情况下执行。

```bash
dpkg-deb -x /absolute/com.qq.wecom.spark_5.0.13.8035-13_amd64.deb "$work/unpacked"
materials="$work/unpacked/usr/share/doc/com.qq.wecom.spark"
```

复制源码归档并下载企业微信安装器。私有依赖的文件名和 SHA-256 见[源码清单](patches/wine/private.sha256)。

```bash
xlib_source="$work/libX11-wecom-source.tar.zst"
installer="$work/WeCom_5.0.13.8035.exe"
cp "$materials/libX11-wecom-source.tar.zst" "$xlib_source"
cp "$materials/wine-$rev.tar.gz" "$work/"
cp -r "$materials/private" "$work/"
curl -fL "$(python3 -c 'import json; print(json.load(open("packaging/release.json"))["installer_url"])')" \
  -o "$installer"
```

<details>
<summary>单独准备 Wine 和 Xlib 源码归档（可选）</summary>

若已从本版 DEB 复制归档，跳过此步。也可以从基包发布页下载 `libX11-wecom-source.tar.zst`，从包含[指定提交](patches/wine/base-revision)的 Wine Git 仓库生成 Wine 归档。两份归档的 SHA-256 必须与构建清单一致。

```bash
wine_repo=/absolute/wine-source
curl -fL https://github.com/pujx233/wecom-linux/releases/download/v5.0.13.8035-12/libX11-wecom-source.tar.zst \
  -o "$xlib_source"
git -C "$wine_repo" archive --format=tar --prefix="wine-$rev/" "$rev" |
  gzip -n -4 > "$work/wine-$rev.tar.gz"
```

</details>

下载编译私有 Xlib 所需的两份 Ubuntu 源码文件。[构建脚本](patches/xlib/build.py)校验文件后依次应用发行版补丁和项目的输入法补丁。

```bash
for file in libx11_1.8.13.orig.tar.gz libx11_1.8.13-1ubuntu0.1.diff.gz; do
  curl -fL "https://archive.ubuntu.com/ubuntu/pool/main/libx/libx11/$file" \
    -o "$work/xlib-archives/$file"
done
```

### 构建 Wine 与辅助程序

[准备脚本](patches/wine/sdk/prepare-context)校验私有依赖归档，下载并核对 Ubuntu 20.04 软件包，再提取 Linux UAPI 头文件。首次运行时请指定新的 `sdk-context` 目录。下载中断后可在原目录继续，已通过校验的软件包会被复用。

```bash
bash patches/wine/sdk/prepare-context "$work/private" "$work/sdk-context"
docker build --network none -t wecom-wine-sdk "$work/sdk-context"
```

构建容器使用 Ubuntu 20.04 的 Python 3.8、glibc 2.31 和 unixODBC 开发文件，编译时无需联网。

`$work/new-output` 必须是尚不存在的路径。[构建脚本](patches/wine/build.sh)依次应用 [Wine 补丁](patches/wine/README.md)，编译私有依赖、Wine 的 Unix 模块和 32、64 位 Windows 组件，再编译私有 Xlib。

```bash
docker run --rm --network none --user "$(id -u):$(id -g)" \
  -v "$PWD:/adapter:ro" -v "$work:/work" \
  wecom-wine-sdk sh /adapter/patches/wine/build.sh \
  "/work/wine-$rev.tar.gz" /work/xlib-archives /work/new-output
bash helpers/build.sh "$work/helpers"
```

[装配器](packaging/assemble-wine.py)核对源码树，执行 `make install DESTDIR=...`，再加入私有 Xlib 和键盘布局库。打包时使用以下两个目录。

- `$work/new-output/wine` 存放完整运行库，`wecom-build.json` 记录构建来源。
- `$work/helpers` 存放独立的状态栏字体工具 `set-status-font.exe`。打包时按 `helpers_sha256` 校验，日常启动不调用该工具。

### 打包 DEB

打包机需安装 `python3-gi`、`gir1.2-gdkpixbuf-2.0` 和 `librsvg2-common`，用于把企业微信自带的 SVG 标志绘制成托盘图标。

`--stage` 指向尚不存在的目录。若 7-Zip 命令名或路径不同，可增加 `--archiver /absolute/7zip/7z`。自行修改源码后，需按实际构建结果更新构建清单中的源码、补丁和组件指纹。

```bash
python3 packaging/package.py \
  --base-package "$base" \
  --runtime "$work/new-output/wine" --helpers "$work/helpers" \
  --wine-source "$work/wine-$rev.tar.gz" \
  --private-source "$work/private" --xlib-source "$xlib_source" \
  --installer "$installer" \
  --stage "$work/stage" \
  --output "$work/com.qq.wecom.spark_5.0.13.8035-13_amd64.deb"
```

[打包脚本](packaging/package.py)装配模板、客户端、运行库和辅助程序，剥离 Wine PE 调试节并校验其余区段，最后对重复文件去重。终端输出安装包文件名、SHA-256 和字节数。项目文档随包安装到 `/usr/share/doc/com.qq.wecom.spark/adapter/`。
