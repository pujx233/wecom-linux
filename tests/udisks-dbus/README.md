# UDisks 设备通知回归

无关服务发送属性变化时，Wine 不应刷新磁盘列表。[正式回归](../README.md#选择范围)的 `udisks` 组检查 D-Bus 信号的实际投递，以及回调是否触发设备刷新或移除。

在 `tests/udisks-dbus/` 中运行。需要 `cc`、`pkg-config`、libdbus 开发文件和 `dbus-run-session`。

```sh
python3 run-match.py --source /absolute/wine-source/dlls/mountmgr.sys/dbus.c --out /absolute/new-result-dir
```

脚本从指定的 `dbus.c` 提取订阅规则和 `udisks_filter`，在私有 D-Bus 会话中建立三个连接。设备操作由计数器代替，测试不启动 Wine、不连接宿主系统总线，也不操作实际磁盘。
每个用例由同一发送者在待测信号之后发送一个定向信号。收到定向信号再计数，避免把尚未到达的消息误判为已过滤。

16 项检查覆盖以下情况。

- 无关发送者的 128 条属性通知不得触发刷新。旧规则在相同条件下会刷新 128 次。
- 排除错误路径、仅前缀相同的路径和错误成员名。检查合法的属性变化与失效、接口添加与移除。
- UDisks2 服务名称换主后，区分新旧发送者。回退到 UDisks1 时，检查设备添加、变化和移除。

`result.json` 记录投递、刷新、移除次数以及源码和测试程序指纹。此组不测 `GetManagedObjects` 的耗时，不验证实际设备枚举、挂载或 Windows 盘符。Drive 属性变化未传播到关联 Block 的行为需另行检查。
