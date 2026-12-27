# 桌面复现虚拟机

复现 GNOME 46 原生 X11 拖动、Plasma 混合缩放或锁屏恢复问题时，可用 [vm.py](vm.py) 管理两台独立的 KVM 虚拟机。
[隔离回归](../README.md#选择范围)和[本机实机回归](../REAL-CLIENT.md)都无需创建虚拟机。

| 配置名 | 镜像与桌面 | 复现场景 | SSH | VNC |
| --- | --- | --- | --- | --- |
| `gnome46` | Ubuntu 24.04，GNOME 46，Xorg | #12 连续拖动 | `127.0.0.1:22846` | `127.0.0.1:5919` |
| `plasma6` | Debian 13，Plasma 6，Wayland | #5 混合缩放、#21 锁屏恢复 | `127.0.0.1:22863` | `127.0.0.1:5920` |

每台使用 2 个 vCPU、4 GiB 内存和 28 GiB 稀疏磁盘。镜像、磁盘、SSH 密钥和控制台密码保存在仓库的 `.local-build/desktop-repro/<配置名>/`。
`prepare` 用官方 SHA-256 或 SHA-512 清单校验镜像，将来源和摘要保存为 `source.json`。NoCloud HTTP 端口只绑定本机。
虚拟机自动登录 `repro` 桌面账号。测试企业微信时要在虚拟机内另行扫码。

## 启动与停止

宿主需要 `qemu-system-x86_64`、`qemu-img`、`curl`、OpenSSH、OpenSSL、Python 和 PyYAML，当前用户须能读写 `/dev/kvm`。
以下命令均在宿主的仓库根目录执行。

```sh
python3 tests/environments/vm.py prepare gnome46
python3 tests/environments/vm.py start gnome46
python3 tests/environments/vm.py status gnome46
python3 tests/environments/vm.py ssh gnome46 'cloud-init status'
```

GNOME 使用 VirtIO 2D 和软件渲染。Plasma 的虚拟 KWin 需要 VirtIO 3D 才能分配 GBM 缓冲，否则可能等不到截图帧。
把下面的 `/dev/dri/renderD128` 换成宿主可用的渲染节点。避免让客户进程继承 `LIBGL_ALWAYS_SOFTWARE=1`，否则 Wine 初始化 EGL 设备时可能阻塞。

```sh
python3 tests/environments/vm.py prepare plasma6
python3 tests/environments/vm.py --render-node /dev/dri/renderD128 start plasma6
```

首次启动会安装桌面和测试依赖。虚拟机内的安装日志在 `/var/log/wecom-env-setup.log`，包版本在 `~/qa/packages.txt`。
等 `~/qa/setup-complete` 出现后再运行桌面测试。VNC 连接表中的本地端口，控制台密码保存在对应目录的 `console-password`，权限为 `0600`。
也可通过 QMP 将虚拟机画面保存到宿主。

```sh
python3 tests/environments/vm.py capture plasma6 /absolute/qa/plasma6.ppm
```

完成测试后执行 `python3 tests/environments/vm.py stop gnome46` 请求正常关机，用 `status gnome46` 确认 `running` 为 `false`。
Plasma 使用相应的 `plasma6` 配置名。

## 客体命令

用 `copy` 把受测 DEB 和仓库的 `tests/` 目录传入虚拟机。最后一个参数是虚拟机内的目标路径。
以下以 GNOME 为例，在 Plasma 中运行前也需准备同样的材料。

```sh
python3 tests/environments/vm.py ssh gnome46 'mkdir -p ~/repo'
python3 tests/environments/vm.py copy gnome46 -r tests /home/repro/repo/
python3 tests/environments/vm.py copy gnome46 /absolute/candidate.deb /home/repro/
python3 tests/environments/vm.py ssh gnome46 \
  'sudo apt-get install -y --no-install-recommends /home/repro/candidate.deb'
```

`guest-session.py` 从虚拟机的 `gnome-shell` 或 `plasmashell` 读取当前显示和会话总线地址，再执行命令。

```sh
python3 tests/environments/vm.py ssh gnome46 \
  'python3 ~/repo/tests/environments/guest-session.py xrandr --current'
python3 tests/environments/vm.py ssh plasma6 \
  'python3 ~/repo/tests/environments/guest-session.py kscreen-doctor -j'
```

安装后，Wine 位于 `/opt/apps/com.qq.wecom.spark/files/wine`。为测试程序单独准备空白 prefix，保存在虚拟机的 `~/qa/` 下。
例如在 GNOME 虚拟机中创建 `gnome46-fixture-prefix`，等待该目录的 wineserver 退出后再复制。

```sh
python3 tests/environments/vm.py ssh gnome46 \
  'wine=/opt/apps/com.qq.wecom.spark/files/wine
   export WINEPREFIX="$HOME/qa/gnome46-fixture-prefix" WINESERVER="$wine/bin/wineserver"
   python3 ~/repo/tests/environments/guest-session.py "$wine/bin/wine" wineboot.exe -u &&
   "$WINESERVER" -w'
```

### GNOME 46 原生 X11

使用 `run-existing.py` 在已有的 Xorg 会话中运行[窗口测试](../frame-composition/README.md)。直接运行会启动私有 Mutter Wayland 的脚本，无法复现这里的原生 X11 环境。

```sh
python3 tests/environments/vm.py ssh gnome46 \
  'python3 ~/repo/tests/environments/guest-session.py python3 ~/repo/tests/environments/run-existing.py \
    --runtime /opt/apps/com.qq.wecom.spark/files/wine --output ~/qa/new-frame-roles \
    --prefix ~/qa/gnome46-fixture-prefix --desktop x11 frame-roles'
```

最后一个参数还可选 `create-reparent`、`attached-anchor`、`resize-drawable`、`frame-sync` 或 `host-reentry`。
每组复制一份空白 prefix，约占 679 MiB。通过后待 wineserver 和进程退出，脚本删除副本，保留日志和截图。
`--keep-prefixes` 可保留通过组的副本。失败组默认保留，清理时保留空白基准目录。

### KWin 混合缩放

`guest-kwin.py` 在 Plasma 虚拟机中启动单独的 KWin 会话，提供两个 2560 × 1440 输出。
`kscreen-doctor -j` 应显示缩放为 1.3 和 2。#21 锁屏恢复需使用完整 Plasma 桌面，RX 6600 的 GPU 故障需在对应硬件上复核。

```sh
python3 tests/environments/vm.py ssh plasma6 'python3 ~/repo/tests/environments/guest-kwin.py start'
python3 tests/environments/vm.py ssh plasma6 \
  'python3 ~/repo/tests/environments/guest-kwin.py exec kscreen-doctor -j'
```

运行 `run-existing.py` 时，将 GNOME 示例的外层命令换成 `guest-kwin.py exec`，指定 `--desktop kwin` 及 Plasma 虚拟机中的空白 prefix。
脚本将逻辑坐标截图换算到 XWayland 根窗口坐标，按原用例检查像素。每张截图附带 `.transform.json`，记录原始尺寸、XWayland 尺寸、各屏缩放和坐标转换比例。

## 隐藏与重显

`run-remap-position.py` 对有阴影和无阴影的窗口各执行三种操作。先连续隐藏并重显两次，再检查隐藏期间显式移动，以及最大化后隐藏、重显和还原。
逐步核对 Win32 矩形、X11 外框与正文坐标、窗口身份及附属关系，记录 `WM_NORMAL_HINTS`、重力和边距。
未映射时单独记录窗口管理器撤管后的坐标，重显后窗口必须回到应用指定的位置。

沿用上述 KWin 会话，把 `--prefix` 改为虚拟机内已有的空白 prefix。`--bits 32` 检查 32 位应用，`--case` 可选单组。通过后保留副本用 `--keep-prefixes`。

```sh
python3 tests/environments/vm.py ssh plasma6 \
  'python3 ~/repo/tests/environments/guest-kwin.py exec python3 ~/repo/tests/environments/run-remap-position.py \
    --runtime /opt/apps/com.qq.wecom.spark/files/wine --output ~/qa/new-remap64 \
    --prefix ~/qa/plasma6-base-prefix --bits 64'
```

结束后关闭独立的 KWin 会话。

```sh
python3 tests/environments/vm.py ssh plasma6 'python3 ~/repo/tests/environments/guest-kwin.py stop'
```
