# 私有 Xlib 的输入法回调修复

企业微信快速输入后立即切换焦点时，IBus 已显示“你好”，Wine 的输入上下文（HIMC）却可能仍保存着“你哈”。此时失焦会提交旧词。

## 回调顺序

Xlib 在 `XSetICValues` 和 `XResetIC` 等待同步应答期间，把回调暂存在输入上下文（IC）的队列里。
原实现解除 `waitCallback` 后，要等到另一个回调到达才处理队列。

[补丁](pending-callbacks.patch)在解析同步结果并清理临时缓冲后立即派发队列。
派发前先移除队首，重入时让新回调排队，保持先进先出。若回调销毁 IC，则释放剩余队列，利用回调栈上的生存标记停止访问已销毁的 IC。即时回调沿用无需分配内存的路径。

## 构建与使用范围

[完整构建](../../UBUNTU.md#准备构建材料)会自动编译私有 Xlib。构建脚本核对 Ubuntu `2:1.8.13-1ubuntu0.1` 两份源码文件的 SHA-256，依次应用发行版的九项补丁和本项目补丁。
随 DEB 提供的 `libX11-wecom-source.tar.zst` 保存对应源码和发行版许可。

如需单独编译，在 `patches/xlib/` 目录执行以下命令。需要 C 编译器、make、patch、pkg-config、Xorg 协议头、xtrans 和 libxcb 开发文件。

```sh
python3 build.py --output /absolute/new-output
```

脚本默认下载 Ubuntu 源码文件。已有这两个文件时可加 `--archives /absolute/xlib-archives` 指定目录。
装配时将 `libX11.so.6` 放入私有 Wine 的 `lib` 目录，`winex11.so` 通过 `$ORIGIN/../..` 查找该库，系统 Xlib 和桌面全局库路径保持不变。
[回调专项](../../tests/run-xim-callbacks.py)检查协议队列、重入和销毁。
