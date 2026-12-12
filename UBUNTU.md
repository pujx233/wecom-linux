# 使用与构建

本文档说明企业微信 DEB 包（内置私有 Wine 11.20，
wineserver 协议 993）的运行配置与从源码构建方法。构建组件指纹见
[packaging/release.json](packaging/release.json)，验证摘要见 [packaging/validation.json](packaging/validation.json)。

## 运行配置与用户目录

- **安装路径**：`/opt/apps/com.qq.wecom.spark/files`（包含私有 Wine 与未登录模板）。
- **用户数据**：`${XDG_DATA_HOME:-$HOME/.local/share}/wecom/prefix`（日志位于相邻 `logs` 目录）。
- **升级与唤回**：
  - 同一安装包可唤回现有窗口。替换 DEB 后先关闭旧程序。启动器确认仅剩后台服务后才清理，无法确认会话状态时停止启动。
  - 空闲启动按清单核对私有 PE。应用、模块或字体更新中断时，下次空闲启动会重新同步未完成的部分。
  - 空闲启动会自动扫描 WeMail 缓存版本目录，校验指纹通过后整目录原子更新。
  - 若用户目录缺失 `system.reg`，空闲启动会从模板补齐缺失文件并保留已有数据。

### DPI 与 Locale

启动器依次读取 XSettings、X resources 和桌面显示配置自动设置 DPI，并保留用户手工修改的值。退出客户端后可手动覆盖或恢复自动检测：

```sh
WECOM_DPI=120 /opt/apps/com.qq.wecom.spark/files/start.sh
WECOM_DPI=auto /opt/apps/com.qq.wecom.spark/files/start.sh
```

自动模式在启动时读取桌面 DPI。GNOME Wayland 可用 `WECOM_TRACK_DESKTOP_DPI=1` 实验性地启用运行中跟踪。
开启后向已打开的窗口同步 DPI 变化；本候选的真实会议场景仍待实机回归。显式设置 DPI 时优先采用手工值。

初始化、升级与启动统一使用可用的 UTF-8 locale（优先 `zh_CN.UTF-8`，否则回退 `C.UTF-8`）；locale 变化时自动重导中文字体回退表。

WeMail、Flutter 的嵌入界面 DPI 与会议初始线程 DPI 由空闲 prefix 初始化统一配置，
同值启动不重复写注册表。程序始终使用包内 Wine 与 wineserver。

### 常用开关

| 环境变量 | 默认值 | 说明 |
| --- | --- | --- |
| `WECOM_TRACK_DESKTOP_DPI` | `0` | 设为 `1` 在 GNOME Wayland 的自动 DPI 模式下实验性地跟踪桌面缩放 |
| `WINE_NATIVE_FILE_DIALOGS` | `1` | 设为 `0` 强制使用 Wine 文件对话框（默认按需走 XDG Portal，需 Shell View 时自动回退） |
| `WINE_NATIVE_FILE_MANAGER` | `1` | 设为 `0` 关闭 Linux 默认文件管理器定位 |
| `WECOM_SHARED_CEF_IMAGE` | `1` | 设为 `0` 关闭 `libcef.dll` 共享只读缓存 |
| `WECOM_SHARED_PE_IMAGE` | `1` | 设为 `0` 关闭其他 PE 的只读节共享缓存，`libcef.dll` 由上一个开关独立控制 |
| `WECOM_CEF_IME_FIX` | `1` | 设为 `0` 关闭 CEF 107 IMM32 开关（需完全重启生效） |


niri 标题栏中文缺字的可选补丁位于源码仓库的 `extras/xwayland-satellite-fonts/`。

## 系统依赖

核心 glibc 下限由包内 ELF 符号自动计算（当前为 **2.38**）。Unix 模块为 amd64，32 位 Windows 程序通过 WoW64 运行，无需安装 i386 系统库或系统 Wine。

| 分类 | 内容 |
| --- | --- |
| Depends | `bash`、`coreutils`、`util-linux`、`python3`、`xdg-utils`、`file`、X11/字体/D-Bus/GnuTLS/CA 证书、XDG Portal、PulseAudio 或 ALSA |
| Recommends | `xwayland`、`python3-gi`、`fonts-noto-cjk`、OpenGL/Vulkan、GStreamer/FFmpeg 8、打印及设备库 |
| Suggests | 扫描仪、相机导入、智能卡、OpenCL、SMB、ODBC 等扩展 |

## 构建 Wine 与辅助程序

对外版本固定为 Wine 11.20。源码提交见 [base-revision](patches/wine/base-revision)。
原始归档 SHA256 为 `68bddd845a17d1f182eaf4a8d707723249f114e6ec95ef65c3aaa018e31b1d62`。也可直接使用 DEB 随附的归档。

```sh
mkdir -p /absolute/build-area
rev=$(cat patches/wine/base-revision)
git -C /absolute/wine-source archive --format=tar --prefix="wine-$rev/" "$rev" |
  gzip -n -4 > "/absolute/build-area/wine-$rev.tar.gz"
mkdir -p /absolute/build-area/xlib-archives
curl -fL https://archive.ubuntu.com/ubuntu/pool/main/libx/libx11/libx11_1.8.13.orig.tar.gz \
  -o /absolute/build-area/xlib-archives/libx11_1.8.13.orig.tar.gz
curl -fL https://archive.ubuntu.com/ubuntu/pool/main/libx/libx11/libx11_1.8.13-1ubuntu0.1.diff.gz \
  -o /absolute/build-area/xlib-archives/libx11_1.8.13-1ubuntu0.1.diff.gz
docker build -t wecom-wine-sdk patches/wine
docker run --rm --network none --user "$(id -u):$(id -g)" \
  -v "$PWD:/adapter:ro" -v /absolute/build-area:/work \
  wecom-wine-sdk sh /adapter/patches/wine/build.sh \
  "/work/wine-$rev.tar.gz" /work/xlib-archives /work/new-output
bash helpers/build.sh /absolute/helper-output
```

辅助程序使用发布清单记录的 PE 时间戳，构建结果按 `helpers_sha256` 核对。

`build.sh` 在干净目录重放补丁，使用同一份源码和 `--enable-archs=i386,x86_64` 构建整个 Wine。
[装配器](packaging/assemble-wine.py)验证源码树，执行 `make install DESTDIR=...` 并加入私有 Xlib。
完整运行库在 `/absolute/build-area/new-output/wine`，其中 `wecom-build.json` 记录源码、补丁和接口版本。
当前 GDI ABI 为 113，服务端协议为 993。基包只提供未登录模板与图标，模板中的 Wine 文件随运行库更新。

## 打包 DEB

安装器解压使用现代 7-Zip；可用 `--archiver /absolute/7zip/7z` 显式指定构建工具。

`packaging/package.py` 从已校验的基包（公开版本见 `release.json` 的 `base_package_sha256`）提取未登录模板，装配官方安装器、Wine 运行库与辅助程序，剥离 Wine PE 调试节并校验运行段一致，同时对包内重复文件去重：

```sh
python3 packaging/package.py \
  --base-package /absolute/com.qq.wecom.spark_5.0.13.8035-8.rc12_amd64.deb \
  --runtime /absolute/build-area/new-output/wine \
  --helpers /absolute/verified-helpers \
  --wine-source "/absolute/build-area/wine-$rev.tar.gz" \
  --xlib-source /absolute/libX11-wecom-source.tar.zst \
  --installer /absolute/WeCom_5.0.13.8035.exe \
  --stage /absolute/new-stage \
  --output /absolute/wecom-candidate_amd64.deb
```

自行重编译后，更新 [packaging/release.json](packaging/release.json) 中对应的组件指纹再打包。运行回归测试见 [tests/README.md](tests/README.md)。
