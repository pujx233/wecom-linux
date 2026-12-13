# 桌面复现虚拟机

这些环境只用于复核指定桌面的问题。[默认隔离回归](../README.md#选择范围)和[本机实机回归](../REAL-CLIENT.md)都无需创建虚拟机。

`vm.py` 管理两台独立的 KVM 虚拟机。镜像、稀疏磁盘、SSH 密钥和控制台密码位于
`.local-build/desktop-repro/<profile>/`，每台使用 2 个 vCPU、4 GiB 内存和 28 GiB 虚拟磁盘。
客体账号为 `repro`，桌面自动登录；企业微信使用客体中新建的应用目录，需要单独扫码登录。

| Profile | 官方镜像与桌面 | 用途 | SSH | VNC |
| --- | --- | --- | --- | --- |
| `gnome46` | Ubuntu 24.04，GNOME 46，原生 Xorg | #12 连续拖动 | `127.0.0.1:22846` | `127.0.0.1:5919` |
| `plasma6` | Debian 13，Plasma 6，Wayland | #5 混合缩放、#21 锁屏恢复 | `127.0.0.1:22863` | `127.0.0.1:5920` |

每台虚拟机另有只绑定本地的 NoCloud HTTP 端口。官方镜像使用下载时保存的 SHA256 或 SHA512 清单校验，
来源和实际摘要保存在 `source.json`。客体内的包版本见 `~/qa/packages.txt`。

## 启动与停止

宿主需要现有的 `qemu-system-x86_64`、`qemu-img`、`curl`、OpenSSH、OpenSSL 和 Python PyYAML，
当前用户应有 `/dev/kvm` 读写权限。在仓库根目录运行：

```sh
python3 tests/environments/vm.py prepare gnome46
python3 tests/environments/vm.py start gnome46
python3 tests/environments/vm.py ssh gnome46 'cloud-init status'
python3 tests/environments/vm.py status gnome46
python3 tests/environments/vm.py stop gnome46
```

把 profile 改为 `plasma6` 即可操作另一台。首次启动安装桌面与测试依赖，日志位于客体
`/var/log/wecom-env-setup.log`；`~/qa/setup-complete` 存在后才能运行桌面测试。
`stop` 请求客体正常关机，完成后 `status` 返回 `running: false`。

KWin 虚拟输出的 OpenGL 合成需要 VirtIO 3D。当前机器的 Intel 渲染节点为 `/dev/dri/renderD128`，
启动 Plasma 客体时使用：

```sh
python3 tests/environments/vm.py --render-node /dev/dri/renderD128 start plasma6
```

纯 2D VirtIO 的 render 节点不能分配 KWin 虚拟合成所需的 GBM 缓冲，会引起截图等帧超时。
客户进程也不能继承 `LIBGL_ALWAYS_SOFTWARE=1`，否则 Wine 的显式 EGL 设备初始化可能阻塞。

VNC 可直接连接表中的本地端口。控制台密码保存在对应目录的 `console-password`，权限为 `0600`。
截图使用 QMP，不依赖宿主桌面：

```sh
python3 tests/environments/vm.py capture plasma6 /absolute/qa/plasma6.ppm
```

## 客体命令

测试源码和候选包使用 `copy` 传入客体，最后一个参数为客体路径：

```sh
python3 tests/environments/vm.py copy gnome46 /absolute/candidate.deb /home/repro/
python3 tests/environments/vm.py ssh gnome46 \
  'sudo apt-get install -y --no-install-recommends /home/repro/candidate.deb'
```

`guest-session.py` 从客体 `gnome-shell` 或 `plasmashell` 读取当前用户的
显示与会话总线地址，然后执行指定命令。例如源码放在 `~/repo` 时：

```sh
python3 tests/environments/vm.py ssh gnome46 \
  'python3 ~/repo/tests/environments/guest-session.py xrandr --current'
python3 tests/environments/vm.py ssh plasma6 \
  'python3 ~/repo/tests/environments/guest-session.py kscreen-doctor -j'
```

通用 Wine fixture 使用空白 prefix。安装候选 DEB 后，运行库位于
`/opt/apps/com.qq.wecom.spark/files/wine`。每组结果单独保存在客体 `~/qa/` 下，
测试命令与断言见 [窗口与合成测试](../frame-composition/README.md)。

GNOME 46 X11 的复现使用现有客体会话。`run-existing.py` 可在该会话复用角色、创建时重设父节点、附属坐标、
resize drawable 与 frame sync 等 fixture 的断言；它把空白 prefix 复制到每组独立结果目录。
成功组在本组 wineserver 和进程退出后删除复制的 prefix，结果、日志和截图继续保留。
`--keep-prefixes` 保留成功组的 prefix；失败组默认保留。每个空白复制约占 679 MiB，
连续复跑时应先归档结果，再清理已退出的失败组，保留空白基准 prefix。

```sh
python3 tests/environments/vm.py ssh gnome46 \
  'python3 ~/repo/tests/environments/guest-session.py python3 ~/repo/tests/environments/run-existing.py \
    --runtime /opt/apps/com.qq.wecom.spark/files/wine --output ~/qa/new-frame-roles \
    --prefix ~/qa/gnome46-fixture-prefix --desktop x11 frame-roles'
```

会自行启动私有 Mutter Wayland 的原始脚本不能代表原生 X11。KWin 使用 `guest-kwin.py` 启动客体内的独立
虚拟会话，提供两个 2560 × 1440 输出，实际缩放分别为 1.3 和 2：

```sh
python3 tests/environments/vm.py ssh plasma6 'python3 ~/repo/tests/environments/guest-kwin.py start'
python3 tests/environments/vm.py ssh plasma6 \
  'python3 ~/repo/tests/environments/guest-kwin.py exec kscreen-doctor -j'
python3 tests/environments/vm.py ssh plasma6 'python3 ~/repo/tests/environments/guest-kwin.py stop'
```

KWin 的 fixture 使用相同 `run-existing.py`，外层改为 `guest-kwin.py exec`，`--desktop` 改为 `kwin`。
该适配器把 KWin 逻辑坐标截图转换为 XWayland 根窗口坐标，保留现有 fixture 的像素断言。
每张截图另存 `.transform.json`，记录原始尺寸、XWayland 尺寸、各输出缩放和横纵变换比例。
混合缩放保存 `kscreen-doctor -j` 的实际输出，分别确认 `scale: 1.3` 和 `scale: 2`。
完整 Plasma 会话与虚拟 KWin 会话分别保留；#21 锁屏恢复使用完整 Plasma 会话。
GNOME 客体使用 VirtIO 2D 与软件渲染，Plasma 客体使用 VirtIO 3D。它们适合窗口、缩放与生命周期复现；
RX 6600 的 GPU 故障仍需对应硬件环境。

## 隐藏与重显

`run-remap-position.py` 在现有客体会话运行六种严格位置场景：有阴影和无阴影窗口的两次隐藏重显、
隐藏期间显式移动，以及最大化、还原和最大化状态的隐藏重显。它核对 Win32 矩形、原生 frame/body 坐标、
窗口身份与附属关系，保存 `WM_NORMAL_HINTS`、重力和边距属性。未映射时的 WM 撤管坐标单独记录，
重显后必须回到应用指定位置。

```sh
python3 tests/environments/vm.py ssh plasma6 \
  'python3 ~/repo/tests/environments/guest-kwin.py exec python3 ~/repo/tests/environments/run-remap-position.py \
    --runtime ~/candidate-wine --output ~/qa/new-remap64 --prefix ~/qa/plasma6-base-prefix --bits 64'
```

`--bits 32` 检查 32 位应用；`--case` 可选择单组。成功组默认删除复制的 prefix，
`--keep-prefixes` 可保留，失败组继续保留供定位。
