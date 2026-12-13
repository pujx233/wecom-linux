# 可选的 xwayland-satellite 中文标题栏补丁

适用于 niri 下由 xwayland-satellite 绘制的标题栏。企业微信 DEB 不包含这项宿主修改。

xwayland-satellite 0.8.2 和 0.8.3 的客户端装饰只用一个 Open Sans 字体，缺少字形时没有回退。
这条额外的 25 像素标题栏不属于 Wine，修改 Wine 的 Tahoma 或 CaptionFont 不能补齐它。

此补丁基于上游 v0.8.3（b83eab900644e4c7c77982ce3d44cb490f0c5e1d），保留原字体，
缺字时按 Fontconfig 的排序选择覆盖该字符的字体，支持 TTC face index，并按需缓存字体。
绘制按目标边界裁剪。它不区分应用、标题或字符语言。

## 构建

以下命令在 xwayland-satellite 源码仓库中执行。将补丁路径替换为本目录的 [font-fallback.patch](font-fallback.patch)。

```sh
git checkout v0.8.3
patch -p1 < /absolute/path/font-fallback.patch
cargo test --locked --lib --features fontconfig
cargo build --locked --release --features fontconfig
```

系统仍需安装覆盖中文的字体，例如 Noto Sans CJK。未启用 fontconfig 时保留上游嵌入字体行为。
## 已有验证

在隔离的 Fedora/niri 测试容器中，原版将四个中文字符显示为相同的缺字方块，应用补丁后四个字符均有对应字形，英文标题像素保持不变。
当时还检查了不同缩放比例、小尺寸窗口下的边界裁剪和上游单元测试。Wine 文件对话框使用独立的适配路径。

[上游源码](https://github.com/Supreeeme/xwayland-satellite/blob/v0.8.3/src/server/decoration.rs)
沿用 [MPL-2.0 许可证](LICENSE)。
