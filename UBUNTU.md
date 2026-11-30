# 使用与构建

本文档说明企业微信 DEB 包（当前版本 `5.0.13.8035-8~rc12`，内置私有 Wine 11.20，wineserver 协议 964）的运行配置与从源码构建方法。构建组件指纹见 [packaging/release.json](packaging/release.json)，验证摘要见 [packaging/validation.json](packaging/validation.json)。

## 运行配置与用户目录

- **安装路径**：`/opt/apps/com.qq.wecom.spark/files`（包含私有 Wine 与未登录模板）。
- **用户数据**：`${XDG_DATA_HOME:-$HOME/.local/share}/wecom/prefix`（日志位于相邻 `logs` 目录）。
- **升级与唤回**：
  - 企微运行时再次启动会唤回现有窗口并延后升级；退出客户端后，下次启动自动清理该 prefix 残留的 Wine 后台服务，再按包内 `wine-prefix-files.json` 同步 26 个 32/64 位 Wine PE、应用文件与字体，同时保留账号与聊天数据。
  - 空闲启动会自动扫描 WeMail 缓存版本目录，校验指纹通过后整目录原子更新。
  - 若用户目录缺失 `system.reg`，空闲启动会从模板补齐缺失文件并保留已有数据。

### DPI 与 Locale

启动器依次读取 XSettings、X resources 和桌面显示配置自动设置 DPI，并保留用户手工修改的值。退出客户端后可手动覆盖或恢复自动检测：

```sh
WECOM_DPI=120 /opt/apps/com.qq.wecom.spark/files/start.sh
WECOM_DPI=auto /opt/apps/com.qq.wecom.spark/files/start.sh
```

自动模式在启动时读取桌面 DPI。GNOME Wayland 可用 `WECOM_TRACK_DESKTOP_DPI=1` 实验性地启用运行中跟踪。
开启后新建的每显示器 DPI 感知窗口可读取最新 DPI，已打开的会议窗切换缩放仍有裁切。显式设置 DPI 时优先采用手工值。

初始化、升级与启动统一使用可用的 UTF-8 locale（优先 `zh_CN.UTF-8`，否则回退 `C.UTF-8`）；locale 变化时自动重导中文字体回退表。

### 常用开关

| 环境变量 | 默认值 | 说明 |
| --- | --- | --- |
| `WECOM_TRACK_DESKTOP_DPI` | `0` | 设为 `1` 在 GNOME Wayland 的自动 DPI 模式下实验性地跟踪桌面缩放 |
| `WINE_NATIVE_FILE_DIALOGS` | `1` | 设为 `0` 强制使用 Wine 文件对话框（默认按需走 XDG Portal，需 Shell View 时自动回退） |
| `WINE_NATIVE_FILE_MANAGER` | `1` | 设为 `0` 关闭 Linux 默认文件管理器定位 |
| `WECOM_SHARED_CEF_IMAGE` | `1` | 设为 `0` 关闭 `libcef.dll` 共享只读缓存 |
| `WECOM_SHARED_PE_IMAGE` | `1` | 设为 `0` 关闭通用 PE 只读节共享缓存 |
| `WECOM_CEF_IME_FIX` | `1` | 设为 `0` 关闭 CEF 107 IMM32 开关（需完全重启生效） |
| `WECOM_MAIL_PRELOAD` | `1` | 在 5.0.13.8035 设为 `0`，跳过部分邮件、话题和文档窗口预加载（实验性） |

预加载设置在下次完整启动时生效。打开相关功能或后台查询话题状态时，企微仍可启动所需进程。

niri 标题栏中文缺字的可选补丁位于源码仓库的 `extras/xwayland-satellite-fonts/`。

## 系统依赖

核心 glibc 下限由包内 ELF 符号自动计算（当前为 **2.38**）。Unix 模块为 amd64，32 位 Windows 程序通过 WoW64 运行，无需安装 i386 系统库或系统 Wine。

| 分类 | 内容 |
| --- | --- |
| Depends | `bash`、`coreutils`、`util-linux`、`python3`、`xdg-utils`、`file`、X11/字体/D-Bus/GnuTLS/CA 证书、XDG Portal、PulseAudio 或 ALSA |
| Recommends | `xwayland`、`python3-gi`、`fonts-noto-cjk`、OpenGL/Vulkan、GStreamer/FFmpeg 8、打印及设备库 |
| Suggests | 扫描仪、相机导入、智能卡、OpenCL、SMB、ODBC 等扩展 |

## 构建 Wine 与辅助程序

原始 Wine 11.20 归档 SHA256：`98b21b4ebdf7d9e2baa4a3508514285cf449f455603f82d3364b014c0e79b793`。

```sh
docker build -t wecom-wine-sdk patches/wine
docker run --rm --user "$(id -u):$(id -g)" \
  -v "$PWD:/adapter:ro" -v /absolute/build-area:/work \
  wecom-wine-sdk sh /adapter/patches/wine/build.sh \
  /work/wine-11.20.tar.gz /work/new-output
bash helpers/build.sh /absolute/helper-output
```

辅助程序使用发布清单记录的 PE 时间戳，构建结果按 `helpers_sha256` 核对。

`build.sh` 同时构建 Unix 模块、双架构 Windows PE（含 `slwga.dll`、`msftedit.dll`、`ole32.dll`、`user32.dll` 等共 37 个组件）以及私有 `libX11.so.6`。保持 GDI ABI 112 与 wineserver 协议 964，按 [packaging/release.json](packaging/release.json) 装配到运行库目录。

## 打包 DEB

`packaging/package.py` 从已校验的基包（公开版本见 `release.json` 的 `base_package_sha256`）提取未登录模板，装配官方安装器、Wine 运行库与辅助程序，剥离 Wine PE 调试节并校验运行段一致，同时对包内重复文件去重：

```sh
python3 packaging/package.py \
  --base-package /absolute/com.qq.wecom.spark_5.0.13.6005-8.rc3_amd64.deb \
  --runtime /absolute/verified-wine-runtime \
  --helpers /absolute/verified-helpers \
  --wine-source /absolute/wine-11.20.tar.gz \
  --xlib-source /absolute/libX11-wecom-source.tar.zst \
  --installer /absolute/WeCom_5.0.13.8035.exe \
  --stage /absolute/new-stage \
  --output /absolute/com.qq.wecom.spark_5.0.13.8035-8.rc12_amd64.deb
```

自行重编译后，更新 [packaging/release.json](packaging/release.json) 中对应的组件指纹再打包。运行回归测试见 [tests/README.md](tests/README.md)。
