# 可选的系统 IBus 修复

本目录针对两种不同的系统输入法问题。两项修改都不随企业微信 DEB 安装。GNOME Wayland 使用 IBus 时，企业微信可以通过[私有 XIM 前端](../../runtime/compat/ibus-xim.py)输入中文，日常使用无需修改系统服务。

| 现象 | 适用范围 | 对应修改 |
| --- | --- | --- |
| 切换输入引擎时 `ibus-daemon` 崩溃 | Ubuntu `ibus 1.5.34~rc2-1`，调用栈涉及 `create_engine_ready_cb()` 或 `cancelled_idle_cb()` | [取消请求时的竞态](#取消请求时的竞态) |
| IBus 重启后原生应用能恢复中文输入，依赖系统 XIM 的应用却不能 | GNOME Wayland 会话中由 XWayland 启动脚本拉起的 `ibus-x11` | [XIM 生命周期](#xim-生命周期) |

## 取消请求时的竞态

`bus_engine_proxy_new()` 同时等待引擎工厂就绪、超时和取消。原来的 `cancelled_cb()` 把取消操作排到主循环空闲时执行，却继续监听工厂通知和超时。若另一条路径先完成并释放任务，随后到达的回调就会访问已释放的对象。崩溃栈顶可能是 `g_task_return_error()`。

[补丁](ibus-cancel-task.patch)在排入空闲回调前停止监听工厂通知，移除超时事件，只让 `cancelled_idle_cb()` 完成请求。断开取消信号的操作仍在空闲回调中执行，以免死锁。

补丁取自 [IBus PR #2958](https://github.com/ibus/ibus/pull/2958) 的提交 `14ec1665333d74cc696453e4ba12bc10840dabd1`，仅保留该版本使用的 Autotools 文件。相关故障见 [IBus #2957](https://github.com/ibus/ibus/issues/2957)。

## 守护进程的构建与验证

使用 Ubuntu `1.5.34~rc2-1` 源码包并保留发行版补丁。在 IBus 源码根目录应用补丁，路径换成本目录中补丁的实际位置。

```sh
patch -p1 < /absolute/path/ibus-cancel-task.patch
```

按发行版方式准备好 Autotools 构建环境并完成配置后，可单独编译守护进程。以下示例保留 Ubuntu 使用的 `-DEMOJI_DICT`，直接链接 amd64 系统的 `libibus-1.0.so.5`。

```sh
make -j6 -C bus ibus-daemon \
  'ibus_daemon_CFLAGS=$(AM_CFLAGS) -DEMOJI_DICT' \
  libibus=/usr/lib/x86_64-linux-gnu/libibus-1.0.so.5
```

补丁中的 `test-engineproxy` 分别模拟取消后收到工厂通知和取消后超时。修补前两项均触发 ASan 的 `heap-use-after-free`，修补后均通过 ASan 和 LeakSanitizer 检查。测试程序单独启用检测，日常守护进程不需要链接 ASan。

[启动脚本](ibus-daemon-guard.sh)供用户级服务覆盖使用。它检查发行版的 IBus 版本，再按 `~/.local/lib/wecom-ibus-cancel/compatible.sha256` 校验系统守护进程、系统 libibus 和同目录中的修订版 `ibus-daemon`。校验通过才执行修订版，否则运行 `/usr/bin/ibus-daemon`。

校验清单和用户级覆盖文件 `50-wecom-cancel-fix.conf` 取决于本机二进制和服务参数，仓库不提供通用副本。启用时只替换服务的可执行文件，保留原参数和重启规则，无需覆盖系统守护进程、输入模块或词典。

## XIM 生命周期

GNOME Wayland 的发行版脚本只在 XWayland 启动时执行一次 `ibus-x11`。重启 IBus 后，原来的 XIM 前端随之退出，依赖它的应用无法继续输入。

[用户服务](org.freedesktop.IBus.X11.service)将 `ibus-x11` 的生命周期与 GNOME 会话中的 IBus 服务关联。

- [60-xim-lifecycle.conf](60-xim-lifecycle.conf)通过 `Wants` 拉起前端。`After` 和 `PartOf` 让前端在守护进程启动后运行，并随守护进程重启或停止。
- 前端单独退出时由 systemd 重建。启动参数中不使用会结束守护进程的 `--kill-daemon`。注销 GNOME 会话时，前端随 `gnome-session-initialized.target` 停止。
- [10-ibus-x11](10-ibus-x11)在 XWayland 启动时导入当前会话的 `DISPLAY` 和 `XAUTHORITY`，启动同一个用户服务，避免重复创建前端。非 GNOME Wayland 会话或未配置该服务时，脚本沿用发行版的启动方式。X11 会话继续使用发行版守护进程的 `--xim`。

以下步骤会替换系统的 XWayland 启动脚本。请先备份 `/etc/xdg/Xwayland-session.d/10-ibus-x11`，若已有同名用户服务或覆盖文件也请备份。再在 `extras/host-ibus/` 目录执行以下命令。

```sh
mkdir -p "$HOME/.config/systemd/user/org.freedesktop.IBus.session.GNOME.service.d"
install -m 0644 org.freedesktop.IBus.X11.service "$HOME/.config/systemd/user/"
install -m 0644 60-xim-lifecycle.conf \
  "$HOME/.config/systemd/user/org.freedesktop.IBus.session.GNOME.service.d/"
sudo install -m 0755 10-ibus-x11 /etc/xdg/Xwayland-session.d/10-ibus-x11
systemctl --user daemon-reload
```

重新登录 GNOME Wayland 并启动 XWayland 应用后，可用 `systemctl --user status org.freedesktop.IBus.X11.service` 查看前端状态。已有验证覆盖同一会话内的守护进程重启和前端恢复，未覆盖完整注销再登录。

## 撤销

- **XIM 前端管理**　恢复备份的系统脚本。移除新增的用户服务和 `60-xim-lifecycle.conf`，有旧配置时恢复备份。
- **守护进程补丁**　若使用了 `50-wecom-cancel-fix.conf`，撤销该覆盖配置，恢复系统守护进程的启动路径。

执行 `systemctl --user daemon-reload` 后重新登录桌面。
