# 绘制完成测试

本目录包含 `CS_OWNDC` / caret 绘制完成与 `apply_window_pos` USER 锁顺序的隔离回归用例。

## `run-own-dc-caret.py`

复用相邻 `frame-composition` 目录的私有 GNOME/Xwayland/PipeWire 会话，验证启用 shared-frame / first-present 策略时，应用写入在 `ReleaseDC` 后可见，且内部 DC 借用不会吞掉既有写入：

```sh
/usr/bin/python3 run-own-dc-caret.py --runtime /absolute/private-wine --output /absolute/new-test-directory
```

用例覆盖先/后创建 caret、仅 caret、仅读回、持有应用 DC 期间 `RDW_ERASENOW`（`WM_ERASEBKGND` 有/无绘制）、擦背景回调重入时的缓存 DC / `CS_CLASSDC` 换绑，以及截短/完整 HWND 的 `GetUpdateRect`/`GetUpdateRgn` 归还检查。

## `run-surface-region-lock.py`

从指定 Wine `dlls/win32u/window.c` 提取生产函数，离线检查进入 surface 区域操作前已释放 USER 锁，并覆盖无 surface、查询失败、RTL、shape/clip 组合及解锁后移除 surface 时的引用平衡：

```sh
python3 run-surface-region-lock.py /absolute/wine/dlls/win32u/window.c /absolute/result.json
```
