# 附属装饰层输入回归

[正式回归](../README.md#选择范围)中的 `preview-shadow` 组使用 `policy.c` 在独立的 Wine 用户目录中创建主窗口、阴影和标题栏。
驱动按 `WINE_X11_FRAME_DECORATION_CLASSES` 声明的装饰角色同时处理 X11 输入形状和 Win32 命中测试，应用样式保持原值。
回归检查附着关系、输入形状、正文与标题层点击，以及独立窗口的输入行为。
用 `WindowFromPoint` 检查阴影露在主体之外的区域。挂接和更换所有者时应穿透，解除挂接后应能命中自身。
点击前等待目标外框和正文可见，并确认原生鼠标命中目标外框。
私有 GNOME 会话保留窗口动画。点击前确认目标的映射动画已结束、变换恢复原值。
解除所有者关系后以一次点击检查输入投递，并要求其他窗口的点击计数保持不变。

单独运行时，在 `tests/preview-shadow/` 目录执行以下命令。

```sh
python3 run.py --runtime /path/to/wine --output /path/to/new-result-directory
```
