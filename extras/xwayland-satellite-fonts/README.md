# niri 下的中文标题栏

若应用内的中文正常，只有 niri 下额外的 25 像素标题栏显示方框，请检查 xwayland-satellite。该标题栏由桥接器绘制，调整 Wine 的 Tahoma 或 CaptionFont 不会改变它。企业微信 DEB 不包含此补丁，也不会替换系统桥接器。

xwayland-satellite 0.8.2 和 0.8.3 的客户端装饰只使用 Open Sans，遇到缺失的字形时无法切换字体。[字体回退补丁](font-fallback.patch)保留原字体，缺字时按 Fontconfig 的排序选取包含该字形的字体。它可按索引读取 TTC 集合中的字体，按需缓存字体，并在绘制时按标题栏边界裁剪。所有应用共用同一套规则。

## 构建

补丁基于[上游 v0.8.3](https://github.com/Supreeeme/xwayland-satellite/tree/b83eab900644e4c7c77982ce3d44cb490f0c5e1d)，沿用 [MPL-2.0 许可证](LICENSE)。请先安装包含中文的字体，例如 Noto Sans CJK。构建时需启用 `fontconfig`，关闭该特性时仍使用上游嵌入字体。

在 xwayland-satellite 的源码仓库中执行以下命令，将补丁路径换成本目录下的实际路径。

```sh
git checkout v0.8.3
patch -p1 < /absolute/path/font-fallback.patch
cargo test --locked --lib --features fontconfig
cargo build --locked --release --features fontconfig
```

## 验证

补丁在[标题栏绘制模块](https://github.com/Supreeeme/xwayland-satellite/blob/v0.8.3/src/server/decoration.rs)中增加了两个测试，分别检查中文字符能否显示不同字形，以及缩放或窗口过小时字形能否正确裁剪。隔离的 Fedora 和 niri 环境中，原先显示为相同方框的四个中文字符均可辨认，英文标题像素保持不变。

若缺字出现在微盘或其他应用内容区，参见[中文字体](../../UBUNTU.md#中文字体)。Wine 文件对话框的字体由 Wine 单独处理。
