# 使用与构建

企业微信 Linux 适配版 5.0.13.8035-13~glibc231.3+review2 内置 Wine 12.0-rc2。安装与升级见[下载安装](README.md#下载安装)。

- [运行配置与用户目录](#运行配置与用户目录) · [显示缩放](#显示缩放) · [Wayland 截图](#wayland-截图) · [常用开关](#常用开关)
- [系统依赖](#系统依赖) · [准备构建材料](#准备构建材料) · [构建 Wine 与辅助程序](#构建-wine-与辅助程序) · [打包 DEB](#打包-deb)

## 运行配置与用户目录

| 用途 | 默认位置 |
| --- | --- |
| 客户端、私有 Wine 和初始化模板 | `/opt/apps/com.qq.wecom.spark/files` |
| 用户数据与 Wine 配置 | `~/.local/share/wecom/prefix` |
| 启动日志 | `~/.local/share/wecom/logs/launch.log` 和 `~/.local/share/wecom/prefix/wecom-startup.log` |

设置了 `XDG_DATA_HOME` 时，用户数据和日志位于 `$XDG_DATA_HOME/wecom` 下。再次启动同一版本会唤回已有窗口。
DOCX、XLSX、PPTX 和 PDF 附件默认交给系统应用打开。若桌面上也无法打开同一文件，请先为该类型选择默认应用。

升级前请完全退出企业微信。下次启动时，启动器会更新应用文件、Wine 组件和字体，并保留账号及聊天数据。

启动器会核对正在运行的版本。若提示旧版仍在运行，请退出旧版后重新打开。
上次更新中断时，启动器会继续同步未完成的部分。若 `system.reg` 缺失，启动器会从模板补齐缺失的文件。

## 显示缩放

默认在启动时读取桌面 DPI。启动器依次查询 XSettings、X 资源和桌面显示配置，并保留直接在 Wine 注册表中手动设置的 DPI。
如果文字或窗口大小不合适，先完全退出企业微信，再按需选择一条命令启动。

`WECOM_DPI` 可取 48 到 768 之间的整数。下面的命令只在本次启动时使用 120 DPI。
完全退出后，下次不指定该变量时恢复自动检测。每次都要使用 120 DPI 时，请在启动命令中保留该变量。

```sh
WECOM_DPI=120 /opt/apps/com.qq.wecom.spark/files/start.sh
```

如果曾直接修改注册表中的 `LogPixels`，可用以下命令恢复自动检测。

```sh
WECOM_DPI=auto /opt/apps/com.qq.wecom.spark/files/start.sh
```

**运行中跟随桌面缩放** 是实验功能，默认关闭，仅适用于 GNOME Wayland 会话的自动 DPI 模式。设置 `WECOM_TRACK_DESKTOP_DPI=1` 后重新启动即可试用。要恢复默认行为，请移除该变量或设为 `0`，再完全退出并重新启动。切换缩放后，已打开的会议窗口可能出现裁切。

### 中文字体

启动器优先使用 `zh_CN.UTF-8`，不可用时选择 `C.UTF-8`。语言环境变化后，启动器会重新导入中文字体替换表。
若 niri 下只有系统标题栏缺字，可参考源码仓库的 `extras/xwayland-satellite-fonts/README.md`。该补丁需单独安装。

## Wayland 截图

在 Wayland 下，企业微信使用系统选屏对话框获取截图权限。

1. 在企业微信中点击截图工具。
2. 在系统对话框中选择一台显示器并授权。每次授权只覆盖所选屏幕。
3. 回到企业微信，在这台显示器上框选并保存截图。

桌面需要提供 ScreenCast Portal 和 PipeWire，还需安装 `python3-gi`、`gir1.2-gstreamer-1.0`、`gir1.2-gst-plugins-base-1.0` 和 `gstreamer1.0-pipewire`。
停止读取 2 秒后，截图助手关闭视频流和授权会话。取消授权后若选区变黑，右键退出再试。
会议中要改为共享另一台显示器，请退出选择器，重新发起共享并授权目标屏幕。
会议窗口预览和接收端画面的进度见[截图与会议共享](docs/issue-review.md#wayland-截图与会议共享)。

## 常用开关

完全退出企业微信后，在启动命令前指定环境变量。下表列出各开关的默认设置。

| 环境变量 | 默认值 | 用途 |
| --- | --- | --- |
| `WECOM_TRACK_DESKTOP_DPI` | `0` | 设为 `1` 开启[实验性 DPI 跟踪](#显示缩放) |
| `WECOM_SCREENCAST` | `1` | Wayland 下使用系统选屏。设为 `0` 可对照 X11 取图路径 |
| `WINE_NATIVE_FILE_DIALOGS` | `1` | 优先使用系统文件对话框，需要 Shell 视图时转用 Wine。设为 `0` 始终使用 Wine |
| `WINE_NATIVE_FILE_MANAGER` | `1` | 设为 `0` 关闭用 Linux 默认文件管理器定位文件的功能 |
| `WECOM_SHARED_CEF_IMAGE` | `1` | 设为 `0` 关闭 `libcef.dll` 的共享只读缓存 |
| `WECOM_SHARED_PE_IMAGE` | `1` | 设为 `0` 关闭其他 PE 文件的共享只读缓存，`libcef.dll` 单独控制 |
| `WECOM_CEF_IME_FIX` | `1` | 设为 `0` 关闭 CEF 107 的 IMM32 输入法适配 |

## 系统依赖

当前构建面向 amd64。32 位 Windows 程序通过 WoW64 运行，无需安装 i386 系统库或系统 Wine。
私有 Wine 的媒体模块自带所需的 FFmpeg 库，默认播放路径仍使用系统 GStreamer 插件。
打包时按 ELF 符号计算 glibc 的最低版本。具体依赖见[打包脚本](packaging/package.py)生成的 DEB 控制信息。

| 类型 | 主要组件 |
| --- | --- |
| 必需 | Bash、Python 3.8 或更高版本、X11、字体库、D-Bus、GnuTLS、CA 证书、XDG Portal、PulseAudio 或 ALSA |
| 推荐 | XWayland、Python GI、中日韩字体、OpenGL 或 Vulkan、GStreamer 及其 libav 和 PipeWire 插件、打印及设备库 |
| 可选 | 扫描仪、相机导入、智能卡、OpenCL、SMB、ODBC 等扩展 |

## 准备构建材料

以下步骤在仓库根目录的同一个 Bash 会话中执行。主机需有 Git、gzip、curl、Docker、Python 3.9 或更高版本、`i686-w64-mingw32-gcc`、Binutils、支持 `-Zzstd` 和 `--threads-max` 的 `dpkg-deb`、`desktop-file-validate` 和新版 7-Zip（`7zz`）。

准备包含[指定提交](patches/wine/base-revision)的本地 Wine Git 仓库。打包还需要一个[基包](https://github.com/pujx233/wecom-linux/releases/tag/v5.0.13.8035-12)来提取未登录模板和图标。可用基包的 SHA-256 列在[构建清单](packaging/release.json)的 `base_package_sha256` 中。

将 `wine_repo`、`base` 和 `work` 改为本机绝对路径，为本次构建选择新的工作目录。

```sh
wine_repo=/absolute/wine-source
base=/absolute/com.qq.wecom.spark_5.0.13.8035-12_amd64.deb
work=/absolute/wecom-build
rev=$(cat patches/wine/base-revision)
mkdir -p "$work/xlib-archives"
```

从基包发布页下载私有 Xlib 源码归档，也可从基包的 `usr/share/doc/com.qq.wecom.spark/` 目录取出同名文件。打包时会按 `xlib_source_bundle.sha256` 校验归档。Wine 源码和企业微信安装器使用当前版本的构建清单。

```sh
xlib_source="$work/libX11-wecom-source.tar.zst"
curl -fL https://github.com/pujx233/wecom-linux/releases/download/v5.0.13.8035-12/libX11-wecom-source.tar.zst \
  -o "$xlib_source"
git -C "$wine_repo" archive --format=tar --prefix="wine-$rev/" "$rev" |
  gzip -n -4 > "$work/wine-$rev.tar.gz"
installer="$work/WeCom_5.0.13.8035.exe"
curl -fL "$(python3 -c 'import json; print(json.load(open("packaging/release.json"))["installer_url"])')" \
  -o "$installer"
```

编译私有 Xlib 另需 Ubuntu 的两个源码文件。[Xlib 构建脚本](patches/xlib/build.py)校验这两个文件，再应用发行版补丁和项目的输入法补丁。

```sh
for file in libx11_1.8.13.orig.tar.gz libx11_1.8.13-1ubuntu0.1.diff.gz; do
  curl -fL "https://archive.ubuntu.com/ubuntu/pool/main/libx/libx11/$file" \
    -o "$work/xlib-archives/$file"
done
```

## 构建 Wine 与辅助程序

使用本次兼容性测试包内的 `private` 源码目录。未安装时，先用 `dpkg-deb -x` 解包，再从解包目录的 `usr/share/doc/com.qq.wecom.spark/` 复制该目录。
准备 SDK 时下载并核验 Ubuntu 20.04 依赖，随后在断网容器内编译。SDK 使用 glibc 2.31 和 unixODBC 开发文件。如需使用 ODBC，另行安装 `libodbc2` 或 `libodbc1`。

```sh
cp -r /usr/share/doc/com.qq.wecom.spark/private "$work/private"
bash patches/wine/sdk/prepare-context "$work/private" "$work/sdk-context"
docker build --network none -t wecom-wine-sdk "$work/sdk-context"
docker run --rm --network none --user "$(id -u):$(id -g)" \
  -v "$PWD:/adapter:ro" -v "$work:/work" \
  wecom-wine-sdk sh /adapter/patches/wine/build.sh \
  "/work/wine-$rev.tar.gz" /work/xlib-archives /work/new-output
```

[构建脚本](patches/wine/build.sh)在新目录中按顺序应用补丁，从同一份源码构建 Wine 的 Unix 模块和 32、64 位 Windows 组件。
私有库由该脚本构建一次。编译器使用已校验的 Wine 归档时间写入 PE 头，安装目录与临时构建路径分开。
[装配器](packaging/assemble-wine.py)核对源码树，执行 `make install DESTDIR=...`，再加入私有 Xlib 和键盘布局库。
完整运行库位于 `$work/new-output/wine`，其中的 `wecom-build.json` 记录构建来源。
独立的状态栏字体工具不参与日常启动。以下打包步骤会编译该工具，并按 `helpers_sha256` 校验。

## 打包 DEB

打包机需要安装 `python3-gi`、`gir1.2-gdkpixbuf-2.0` 和 `librsvg2-common`，用于将企微自带的 SVG 标志绘制成托盘图标。运行时无需解析 SVG。

确认本次构建的源码、补丁和组件指纹与构建清单一致。自行修改源码后，需按实际构建结果更新对应指纹。
`--stage` 指向尚不存在的目录。若 7-Zip 命令名或路径不同，可增加 `--archiver /absolute/7zip/7z`。

```sh
bash helpers/build.sh "$work/helpers"
python3 packaging/package.py \
  --base-package "$base" \
  --runtime "$work/new-output/wine" --helpers "$work/helpers" \
  --wine-source "$work/wine-$rev.tar.gz" \
  --private-source "$work/private" --xlib-source "$xlib_source" \
  --installer "$installer" \
  --stage "$work/stage" \
  --output "$work/com.qq.wecom.spark_5.0.13.8035-13~glibc231.3+review2_amd64.deb"
```

[打包脚本](packaging/package.py)装配模板、客户端、运行库和辅助程序，剥离 Wine PE 调试节并校验其余区段，最后对重复文件去重。
打包时会将项目文档一并复制到 `/usr/share/doc/com.qq.wecom.spark/adapter/`。成包后的测试范围和结果见仓库的[验证说明](docs/wine-validation.md)。
