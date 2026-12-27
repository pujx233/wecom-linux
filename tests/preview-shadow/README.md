# 附属装饰层输入回归

[正式回归](../README.md#选择范围)中的 `preview-shadow` 检查图片预览的阴影是否挡住点击。
[policy.c](policy.c) 在独立的 Wine 用户目录中创建主窗口、阴影和标题栏。驱动按 `WINE_X11_FRAME_DECORATION_CLASSES` 识别装饰窗口，分别处理 X11 输入形状和 Win32 命中，保留应用原有的窗口样式。

在 `tests/preview-shadow/` 中单独运行。

```sh
python3 run.py --runtime /absolute/wine --output /absolute/new-qa
```

1. 在阴影伸出主体的区域调用 `WindowFromPoint`。阴影挂接或更换所有者后应穿透，解除挂接后应命中阴影自身。
2. 等外框和正文可见、GNOME 映射动画结束、窗口变换恢复原值，确认原生指针命中目标外框。分别点击正文和标题栏，核对消息接收窗口。
3. 解除所有者关系后单击独立窗口，只有目标窗口的点击计数应增加。
