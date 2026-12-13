# 绘制完成测试

[统一入口](../README.md#选择范围)将绘制结果检查 `own-dc` 列入正式回归，将 USER 锁顺序检查 `surface-lock` 列入开发专项。以下命令在 `tests/draw-completion/` 目录执行。

## `run-own-dc-caret.py`

复用[窗口与合成测试](../frame-composition/README.md)的私有 GNOME、XWayland 和 PipeWire 会话。启用共享外框和首帧策略后，应用在释放设备上下文（`ReleaseDC`）时应能看到已绘制内容，内部借用设备上下文应保留原有画面。

```sh
/usr/bin/python3 run-own-dc-caret.py --runtime /absolute/private-wine --output /absolute/new-test-directory
```

用例覆盖先/后创建 caret、仅 caret、仅读回、持有应用 DC 期间 `RDW_ERASENOW`（`WM_ERASEBKGND` 有/无绘制）、擦背景回调重入时的缓存 DC / `CS_CLASSDC` 换绑，以及截短/完整 HWND 的 `GetUpdateRect`/`GetUpdateRgn` 归还检查。

## `run-surface-region-lock.py`

从指定 Wine `dlls/win32u/window.c` 提取生产函数，离线检查进入 surface 区域操作前已释放 USER 锁，并覆盖无 surface、查询失败、RTL、shape/clip 组合及解锁后移除 surface 时的引用平衡。

```sh
python3 run-surface-region-lock.py /absolute/wine/dlls/win32u/window.c /absolute/result.json
```
