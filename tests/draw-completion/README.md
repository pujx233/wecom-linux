# 绘制完成测试

应用释放设备上下文（DC）后画面没有更新时，先检查 `own-dc`。排查窗口区域更新时的锁顺序，用 `surface-lock`。
两组均可通过[统一入口](../README.md#统一入口)选择。以下独立命令在 `tests/draw-completion/` 中执行。

## 设备上下文与画面更新

`own-dc` 属于正式回归，复用[窗口与合成测试](../frame-composition/README.md)的独立 GNOME、XWayland 和 PipeWire 会话。
启用共享外框和首帧策略后，应用调用 `ReleaseDC` 时应能看到已绘制的内容。仅读取画面或移动插入符时应保留原有画面。应用持有 DC 期间的采样仅供观察。

```sh
/usr/bin/python3 run-own-dc-caret.py --runtime /absolute/private-wine --output /absolute/new-test-directory
```

- 分别在取得 DC 前后创建插入符，并对照仅创建插入符和仅读取画面的情况。
- 应用持有 DC 时请求 `RDW_ERASENOW`，分别让 `WM_ERASEBKGND` 绘制或跳过绘制。回调重入时检查缓存 DC 与 `CS_CLASSDC` 重新绑定的行为。
- 用截短和完整的 HWND 调用 `GetUpdateRect`、`GetUpdateRgn`，检查 DC 是否正确归还。

## 区域更新与 USER 锁

开发组 `surface-lock` 从 Wine 的 `window.c` 提取 `update_surface_region()`，离线检查进入绘图表面区域操作前是否已释放 USER 锁。
覆盖无绘图表面、查询失败、从右到左的布局、形状与裁剪区域组合，以及解锁后移除表面时的引用计数。
调用方是否仍持有外层 USER 锁，需单独检查。

```sh
python3 run-surface-region-lock.py /absolute/wine/dlls/win32u/window.c /absolute/result.json
```
