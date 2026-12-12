# 附属装饰层输入回归

`policy.c` 在独立 Wine prefix 中创建真实 owner、阴影和标题层。
驱动按 `WINE_X11_FRAME_DECORATION_CLASSES` 声明的装饰角色处理原生输入，应用样式保持原值。
回归检查附着关系、输入形状、正文与标题层点击，以及独立窗口的输入行为。
点击前等待目标外框和正文可见，并确认原生鼠标命中目标外框。
私有 GNOME 会话保留窗口动画；点击前确认目标的映射动画已结束、变换恢复原值。
解除 owner 后以一次点击检查输入投递，并要求其他窗口的点击计数保持不变。

```sh
python3 run.py --runtime /path/to/wine --output /path/to/new-result-directory
```
